"""Isolated PostgreSQL JSON retention, read-only diagnostic, concurrent confirmation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from sqlalchemy import text
from test_ad_flows_postgres_review import postgres_review
from test_shopify_collection_sends import product
from models import CustomerQuestionRun as Run,CustomerQuestionProductSend as Item,CustomerQuestionEvent as Event,WhatsAppConversation as C,WhatsAppConversationMessage as M
from settings import settings
import customer_questions as q
import question_delivery_details as delivery
import bicycle_flow_reliability as flow
from scripts.validate_bicycle_flow_readonly import inspect_runs


def test_postgres_readonly_diagnostic_and_concurrent_confirmation_once(postgres_review,monkeypatch):
    engine,sessions=postgres_review
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a:product(1))
    with sessions() as db:
        c=db.query(C).one();cid=c.id;c.last_customer_message_at=datetime.utcnow()
        definition={'title':'Synthetic bicycle','steps':[{'key':'bike','type':'products','service':{'collect_delivery':True,'charge':'1800.00'}}]}
        chosen={'product_id':product(1)['id'],'variant_id':product(1)['variant_id'],'title':'Synthetic Bicycle','price':'45000.00','currency':'LKR',
            'greasing_service':{'accepted':True,'charge':'1800.00','quoted_total':'46800.00','currency':'LKR'}}
        run=Run(conversation_id=cid,flow_id=1,definition=definition,status='QUEUED',step=0,answers={'bike':chosen},token='initial',created_by='review-admin',version=0)
        db.add(run);db.flush();delivery.begin(run)
        d=dict(delivery.selected(run)['delivery_details']);d.update(stage='review',status='REVIEW',name='Synthetic Recipient',address='123 Synthetic Road\nNugegoda',city='Nugegoda',phone1='+94771234567',phone2='',purchaser_name='Synthetic Purchaser',purchaser_whatsapp='+94770000001')
        delivery.save(run,d);run.status='WAITING';run.provider_id='wamid.synthetic.review';run.updated_at=datetime.utcnow()-timedelta(seconds=1)
        db.add(Item(run_id=run.id,step=0,position=delivery.position(run),status='SENT',provider_id=run.provider_id,created_at=datetime.utcnow()-timedelta(seconds=1)))
        db.commit();rid=run.id;token=run.token
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        result=inspect_runs(db,details=True)
        assert result['session_counts']=={'enrolled':1} and result['external_requests']==result['database_writes']==0
        assert 'Synthetic Recipient' not in str(result) and '+9477' not in str(result)
        assert db.get(Run,rid).answers['bike']['delivery_details']['address']=='123 Synthetic Road\nNugegoda'
        db.rollback()
    def confirm(_):
        with sessions() as db:
            c=db.get(C,cid)
            m=M(phone_number=c.phone_number,direction='inbound',message_text='Confirm order',response_kind='question_reply',reply_to_whatsapp_message_id='wamid.synthetic.review')
            db.add(m);db.flush();q.inbound(db,c,m,f'ppq:{token}:0:0');db.commit()
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(confirm,range(2)))
    with sessions() as db:
        assert db.get(Run,rid).status=='COMPLETE'
        assert db.query(Event).filter_by(run_id=rid,action='DELIVERY_CONFIRMED').count()==1
        assert db.get(C,cid).unread_count==3 and db.get(C,cid).phone_number=='94770000001'


def test_standalone_railway_diagnostic_enforces_readonly_without_startup(postgres_review,monkeypatch,capsys):
    import json
    from scripts import validate_bicycle_flow_readonly as diagnostic
    engine,sessions=postgres_review
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)'))
        conn.execute(text("INSERT INTO alembic_version VALUES ('20261215_73')"))
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions)
    diagnostic.main(['--details'])
    result=json.loads(capsys.readouterr().out)
    assert result['status']=='READ_ONLY_CHECK_COMPLETE' and result['transaction_read_only'] is True
    assert result['migration']=='20261215_73' and result['external_requests']==result['database_writes']==0
    assert 'Preserved thread' not in str(result) and '94770000001' not in str(result)
