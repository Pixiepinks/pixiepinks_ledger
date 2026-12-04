"""Disposable PostgreSQL upgrade/rollback, immutable snapshots and outbox concurrency."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from types import SimpleNamespace as N
from uuid import uuid4
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from alembic.operations import Operations
from alembic.migration import MigrationContext
from test_retail_postgres import pg
from test_payment_reminder_flow import contract,reader
from models import User,Customer,Lead,SalesOrder,SalesPayment,WhatsAppConversation as C
from sales_pipeline_models import SalesOpportunity as O,SalesPipelineEvent
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderPermission as Permission,PaymentReminderOperation as Operation,PaymentReminderEvent as Event
from settings import settings
import payment_reminder_service as service,payment_reminder_meta as meta,payment_reminder_worker as worker

def migration():
    spec=importlib.util.spec_from_file_location('payment67','alembic/versions/20261203_67_payment_reminders.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

@pytest.fixture
def pg_reminder(pg,monkeypatch):
    engine,sessions,uid=pg
    for flag in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-pg-secret');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001');monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic')
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):migration().upgrade()
    cfg=contract()
    with sessions() as db:
        u=db.get(User,uid);c=C(phone_number='94770012301',customer_name='Synthetic PG',assigned_to_user_id=uid,last_customer_message_at=datetime.utcnow());customer=Customer(name='Synthetic PG',phone=c.phone_number);db.add_all([c,customer]);db.flush()
        lead=Lead(lead_no=uuid4().hex,customer_name='Synthetic PG',mobile=c.phone_number,status='PAYMENT_PENDING',whatsapp_conversation_id=c.id);db.add(lead);db.flush()
        order=SalesOrder(internal_order_number='SYNTHETIC-PG-REMINDER',idempotency_key=uuid4().hex,crm_conversation_id=c.id,crm_lead_id=lead.id,customer_id=customer.id,customer_name=customer.name,whatsapp_phone=c.phone_number,created_by=u.username,order_status='CONFIRMED',payment_status='UNPAID',grand_total=3500,subtotal=3500,currency='LKR');db.add(order);db.flush()
        o=O(conversation_id=c.id,active_conversation_id=c.id,lead_id=lead.id,customer_id=customer.id,assigned_user_id=uid,independent=1,channel='WHATSAPP',order_id=order.id,version=0,data={'stage':'PAYMENT','order_id':order.id,'product':'Synthetic PG','priority':'MEDIUM','precision':'UNKNOWN'});db.add(o);db.flush();db.add(SalesPipelineEvent(opportunity_id=o.id,actor_id=uid,previous={},current=o.data,key=uuid4().hex));db.add(Permission(opportunity_id=o.id,actor_id=uid,allowed=True,evidence='Synthetic explicit permission',commitment='Synthetic genuine commitment'));db.add(Policy(id=1,version=1,data=cfg,verification=meta.verify(cfg,get=reader(cfg),asset=lambda url:cfg['flow_json'])));db.commit();oid=o.id;order_id=order.id
    return N(engine=engine,sessions=sessions,uid=uid,op=oid,order=order_id)


def test_additive_upgrade_empty_rollback_retains_core(pg):
    engine,sessions,uid=pg;m=migration()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):m.upgrade();m.upgrade();m.downgrade();m.upgrade()
    with sessions() as db:assert db.get(User,uid) and db.query(Operation).count()==0


def test_populated_downgrade_refused_and_audit_immutable(pg_reminder):
    v=pg_reminder
    with v.sessions() as db:service.audit(db,db.get(User,v.uid),'SYNTHETIC_AUDIT');db.commit()
    with v.sessions() as db:
        with pytest.raises(DBAPIError):db.execute(text("DELETE FROM payment_reminder_events"));db.commit()
        db.rollback();assert db.query(Event).count()==1
    with pytest.raises(RuntimeError):
        with v.engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):migration().downgrade()


def test_concurrent_preview_reserves_one_obligation(pg_reminder):
    v=pg_reminder
    def task(_):
        with v.sessions() as db:
            b=service.preview(db,db.get(User,v.uid),{'ids':[v.op]},uuid4().hex);return b.id
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(task,range(2)))
    with v.sessions() as db:
        assert db.query(Operation).count()==1 and len(set(ids))==2
        op=db.query(Operation).one();assert op.active_obligation=='order:'+str(v.order)
        with pytest.raises(DBAPIError):db.execute(text("UPDATE payment_reminder_operations SET snapshot='{}'"));db.commit()
        db.rollback()


def test_concurrent_worker_claim_and_no_transaction_during_provider(pg_reminder):
    v=pg_reminder
    with v.sessions() as db:
        u=db.get(User,v.uid);b=service.preview(db,u,{'ids':[v.op]},uuid4().hex);service.approve(db,u,b.id,{'version':b.version,'confirmation':'SEND APPROVED REMINDERS'})
    calls=[]
    def send(payload):
        # A separate transaction can lock the commercial order while transport is active.
        with v.sessions() as other:
            other.execute(text("SET LOCAL lock_timeout='500ms'"));other.query(SalesOrder).filter_by(id=v.order).with_for_update().one();other.commit()
        calls.append(payload);return 'SUBMITTED','wamid.pg-reminder',None
    with ThreadPoolExecutor(2) as pool:list(pool.map(lambda _:worker.dispatch_one(v.sessions,send),range(2)))
    assert len(calls)==1
    with v.sessions() as db:assert db.query(Operation).one().status=='ACCEPTED' and db.query(SalesPayment).count()==0


def test_readonly_readiness_enforced_without_provider_requests(pg_reminder,monkeypatch):
    from scripts.validate_payment_reminder_flow_readonly import inspect_readiness
    v=pg_reminder
    monkeypatch.setattr(meta,'graph_get',lambda *a:pytest.fail('read-only diagnostic contacted Meta'))
    with v.engine.begin() as conn:
        conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'));conn.execute(text("INSERT INTO alembic_version VALUES ('20261203_67')"))
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));out=inspect_readiness(db)
        assert out['schema_ready'] and out['migration']=='20261203_67' and out['audit_protection']
        assert out['database_write_count']==out['external_api_request_count']==out['whatsapp_sends']==out['shopify_mutations']==0
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        with pytest.raises(DBAPIError):db.execute(text('UPDATE payment_reminder_policy SET version=3'))
        db.rollback()


def test_alembic_head_upgrade_and_empty_downgrade(pg):
    from alembic import command
    from alembic.config import Config
    engine,sessions,uid=pg
    m=migration()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):m.downgrade()
    cfg=Config('alembic.ini');command.stamp(cfg,'20261202_66');command.upgrade(cfg,'head');command.downgrade(cfg,'20261202_66');command.upgrade(cfg,'head')
    with sessions() as db:
        from alembic.script import ScriptDirectory
        assert db.execute(text('SELECT version_num FROM alembic_version')).scalar()==ScriptDirectory.from_config(cfg).get_current_head()
        assert db.get(User,uid) and db.query(Operation).count()==0


def test_parallel_distinct_replies_apply_one_decision_without_financial_mutation(pg_reminder,monkeypatch):
    import json
    from models import WhatsAppConversationMessage as M,JournalEntry
    from payment_reminder_models import PaymentReminderResponse as Response
    import payment_reminder_responses as responses
    v=pg_reminder;monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',False)
    with v.sessions() as db:
        u=db.get(User,v.uid);b=service.preview(db,u,{'ids':[v.op]},uuid4().hex);service.approve(db,u,b.id,{'version':b.version,'confirmation':'SEND APPROVED REMINDERS'})
    assert worker.dispatch_one(v.sessions,lambda p:('SUBMITTED','wamid.concurrent-reply',None))
    with v.sessions() as db:op=db.query(Operation).one();token=service.flow_token(op);cid=op.conversation_id
    def reply(i):
        with v.sessions() as db:
            c=db.get(C,cid);m=M(phone_number=c.phone_number,direction='inbound',message_text='Synthetic response',whatsapp_message_id='wamid.reply-'+str(i),created_at=datetime.utcnow());db.add(m);db.flush()
            responses.inbound(db,c,m,{'verified':True,'phone_id':'80001','waba_id':'90001','response_json':json.dumps({'flow_token':token,'payment_decision':'pay'})},datetime.utcnow());db.commit()
    with ThreadPoolExecutor(2) as pool:list(pool.map(reply,range(2)))
    with v.sessions() as db:
        assert db.query(Response).count()==2
        assert db.query(Response).filter_by(category='WILL_PAY').count()==1
        assert db.query(Response).filter_by(reason='STALE_OR_DUPLICATE_RESPONSE').count()==1
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
        assert db.get(O,v.op).version==0 and db.get(SalesOrder,v.order).order_status=='CONFIRMED'


def test_inbox_response_and_http_completion_follow_same_lock_order(pg_reminder,monkeypatch):
    import threading,time,json
    from models import WhatsAppConversationMessage as M
    import payment_reminder_responses as responses
    v=pg_reminder;monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',False)
    with v.sessions() as db:
        u=db.get(User,v.uid);b=service.preview(db,u,{'ids':[v.op]},uuid4().hex);service.approve(db,u,b.id,{'version':b.version,'confirmation':'SEND APPROVED REMINDERS'})
        op=db.query(Operation).one();token=service.flow_token(op);cid=op.conversation_id
    locked=threading.Event();errors=[];threads=[]
    def reply():
        try:
            with v.sessions() as db:
                db.execute(text("SET LOCAL lock_timeout='3s'"));c=db.query(C).filter_by(id=cid).with_for_update().one();locked.set();time.sleep(.2)
                m=M(phone_number=c.phone_number,direction='inbound',message_text='Synthetic response',whatsapp_message_id='wamid.lock-response',reply_to_whatsapp_message_id='wamid.lock-order',created_at=datetime.utcnow());db.add(m);db.flush()
                responses.inbound(db,c,m,{'verified':True,'phone_id':'80001','waba_id':'90001','response_json':json.dumps({'flow_token':token,'payment_decision':'pay'})},datetime.utcnow());db.commit()
        except Exception as exc:errors.append(type(exc).__name__)
    def send(payload):
        t=threading.Thread(target=reply);threads.append(t);t.start();assert locked.wait(3);return 'SUBMITTED','wamid.lock-order',None
    assert worker.dispatch_one(v.sessions,send)
    for t in threads:t.join(5);assert not t.is_alive()
    assert not errors
    with v.sessions() as db:
        assert db.query(Operation).one().status=='ACCEPTED'
        assert db.query(M).filter_by(whatsapp_message_id='wamid.lock-order').count()==1
