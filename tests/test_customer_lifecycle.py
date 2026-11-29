from datetime import datetime
from uuid import uuid4
from decimal import Decimal
import pytest
from fastapi import HTTPException
from models import Customer,SalesOrder,SalesPayment,User,Lead,JournalEntry
from sales_pipeline_models import SalesOpportunity as O,SalesPipelineEvent as E
from test_sales_pipeline import fixture
from test_whatsapp_quick_messages import inbox
from test_retail_postgres import pg
import customer_lifecycle as lc
import multiple_opportunities as multi
import sales_pipeline as pipeline
from settings import settings

@pytest.fixture
def enabled(fixture,monkeypatch):
    for name in ['CUSTOMER_LIFECYCLE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','CUSTOMER_LIFECYCLE_REPORTING_ENABLED']:monkeypatch.setattr(settings,name,True)
    return fixture

def order(db,cid,**kw):
    o=SalesOrder(internal_order_number='S-'+uuid4().hex,idempotency_key=uuid4().hex,customer_id=cid,customer_name='Synthetic',whatsapp_phone='94770000000',created_by='test',order_status='PROCESSING',payment_status='PAID',grand_total=Decimal('350'),currency='LKR',shopify_sync_status='SYNCED',**kw);db.add(o);db.flush()
    db.add(SalesPayment(sales_order_id=o.id,payment_method='CASH',amount=Decimal('350'),currency='LKR',verification_status='VERIFIED',payment_date=datetime.now().date(),verified_at=datetime.utcnow()));db.flush();return o

@pytest.mark.parametrize('count',[0,1,2,3])
def test_verified_classification_independent_of_lead_and_loyalty(enabled,count):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic',phone='94770000000');db.add(c);db.flush()
        for _ in range(count):order(db,c.id)
        before=(db.query(SalesPayment).count(),db.query(JournalEntry).count());value=lc.projection(db,c.id)
        assert value['qualifying_count']==count
        assert value['classification']==('NEW' if count==0 else 'PAID' if count==1 else 'REPEAT')
        assert before==(db.query(SalesPayment).count(),db.query(JournalEntry).count())

@pytest.mark.parametrize('change',['pending','partial','cancelled','full_refund','partial_refund','uncertain','test'])
def test_financial_exclusions(enabled,change):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();o=order(db,c.id)
        if change=='pending':db.query(SalesPayment).one().verification_status='PENDING'
        if change=='partial':db.query(SalesPayment).one().amount=100
        if change=='cancelled':o.order_status='CANCELLED'
        if change in {'full_refund','partial_refund'}:o.shopify_total_refunded=350 if change=='full_refund' else 50
        if change=='uncertain':o.shopify_lifecycle_status='RECONCILIATION_REQUIRED'
        if change=='test':o.sales_channel='TEST'
        db.flush();value=lc.projection(db,c.id)
        assert value['qualifying_count']==(1 if change=='partial_refund' else 0)
        if change=='partial_refund':assert value['lifetime_net']=='300.00'

def test_multiple_independent_idempotent_and_no_financial_writes(enabled):
    _,sessions,ids,_,old=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();key=uuid4().hex;lead=db.query(Lead).one();previous=lead.status
        first=multi.create(db,u,ids[0],{'product':'First'},key);db.flush()
        assert multi.create(db,u,ids[0],{'product':'First'},key).id==first.id
        second=multi.create(db,u,ids[0],{'product':'Second'},uuid4().hex);db.flush()
        multi.update(db,u,first,{'version':first.version,'stage':'PAYMENT'},uuid4().hex)
        assert pipeline.stage(first,lead)=='PAYMENT' and pipeline.stage(second,lead)=='NEW'
        assert lead.status==previous
        assert db.query(SalesOrder).count()==db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
        multi.select(db,u,ids[0],first.id,uuid4().hex);db.flush();assert second.active_conversation_id is None
        assert second.data['stage']=='NEW'

def test_manual_won_requires_financial_evidence(enabled):
    _,sessions,ids,_,_=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();o=multi.create(db,u,ids[0],{},uuid4().hex)
        with pytest.raises(HTTPException):multi.update(db,u,o,{'version':o.version,'stage':'CONFIRMED'},uuid4().hex)

def test_gate_and_owner_permissions(enabled,monkeypatch):
    _,sessions,ids,_,_=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-agent').one()
        with pytest.raises(HTTPException):multi.create(db,u,ids[0],{},uuid4().hex)
        monkeypatch.setattr(settings,'MULTIPLE_SALES_OPPORTUNITIES_ENABLED',False)
        with pytest.raises(HTTPException) as e:multi.create(db,u,ids[0],{},uuid4().hex)
        assert e.value.status_code==404

def migration():
    import importlib.util
    spec=importlib.util.spec_from_file_location('lc_migration','alembic/versions/20261129_63_customer_lifecycle.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def test_postgresql_additive_migration_rollback_audit(pg):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text,inspect
    engine,sessions,uid=pg;m=migration()
    with engine.begin() as conn:
        conn.execute(text('DROP TABLE customer_lifecycle_events'));conn.execute(text('DROP TABLE customer_lifecycle_policy'))
        for col in ['customer_id','assigned_user_id','channel','independent']:conn.execute(text('ALTER TABLE sales_opportunities DROP COLUMN '+col+' CASCADE'))
        m.op=Operations(MigrationContext.configure(conn));m.upgrade()
        assert {'customer_id','assigned_user_id','channel','independent'}<={c['name'] for c in inspect(conn).get_columns('sales_opportunities')}
        m.downgrade();m.upgrade()
    with sessions() as db:
        from sales_pipeline_models import CustomerLifecycleEvent
        db.add(CustomerLifecycleEvent(actor_id=uid,action='TEST',detail={},key=uuid4().hex));db.commit()
    with pytest.raises(Exception):
        with engine.begin() as conn:conn.execute(text('UPDATE customer_lifecycle_events SET action=\'BAD\''))
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:m.op=Operations(MigrationContext.configure(conn));m.downgrade()

def test_postgresql_creation_concurrency_and_rollback(pg,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from models import WhatsAppConversation as C
    engine,sessions,uid=pg
    for name in ['SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED']:monkeypatch.setattr(settings,name,True)
    with sessions() as db:
        c=C(phone_number='94770000001',assigned_to_user_id=uid);db.add(c);db.flush();db.add(Lead(customer_name='Synthetic',mobile=c.phone_number,whatsapp_conversation_id=c.id,status='NEW'));db.commit();cid=c.id
    key=uuid4().hex
    def create(_):
        with sessions() as db:
            o=multi.create(db,db.get(User,uid),cid,{'product':'Synthetic'},key);db.commit();return o.id
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(create,range(2)))
    assert ids[0]==ids[1]
    with sessions() as db:
        before=db.query(O).count();multi.create(db,db.get(User,uid),cid,{},uuid4().hex);db.rollback();assert db.query(O).count()==before
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==0

def test_policy_permissions_versioning_and_projection_no_points(enabled):
    from loyalty_models import LoyaltyMember,LoyaltyAudit
    from sales_pipeline_models import CustomerLifecyclePolicy
    _,sessions,_,_,_=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();agent=db.query(User).filter_by(username='quick-agent').one()
        body={'version':0,'criteria':dict(lc.DEFAULT)};key=uuid4().hex
        with pytest.raises(HTTPException):lc.update_policy(db,agent,body,key)
        lc.update_policy(db,u,body,key);lc.update_policy(db,u,body,key)
        assert db.get(CustomerLifecyclePolicy,1).version==1
        with pytest.raises(HTTPException):lc.update_policy(db,u,body,uuid4().hex)
        before=(db.query(LoyaltyMember).count(),db.query(LoyaltyAudit).count())
        c=Customer(name='Synthetic');db.add(c);db.flush();order(db,c.id)
        lc.projection(db,c.id);lc.projection(db,c.id)
        assert before==(db.query(LoyaltyMember).count(),db.query(LoyaltyAudit).count())

def test_api_permissions_feature_gates_and_selection(enabled,monkeypatch):
    client,sessions,ids,csrf,_=enabled
    r=client.post('/crm/sales-pipeline/api/conversations/'+str(ids[0])+'/new',json={'product':'Synthetic'},headers={'X-CSRF-Token':csrf,'Idempotency-Key':uuid4().hex});assert r.status_code==200,r.text
    oid=r.json()['opportunity']['id']
    r=client.get('/crm/sales-pipeline/api/conversations/'+str(ids[0])+'/opportunities');assert r.status_code==200 and r.json()['selected_id']==oid
    assert client.get('/api/customer-lifecycle/admin').status_code==200
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_REPORTING_ENABLED',False);assert client.get('/api/customer-lifecycle/report').status_code==404
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_ENABLED',False);assert client.get('/api/customer-lifecycle/admin').status_code==404

def test_independent_payment_completion_targets_exact_opportunity(enabled):
    _,sessions,ids,_,_=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();first=multi.create(db,u,ids[0],{},uuid4().hex);second=multi.create(db,u,ids[0],{},uuid4().hex)
        c=Customer(name='Synthetic');db.add(c);db.flush();o=order(db,c.id,crm_conversation_id=ids[0]);first.order_id=o.id;first.data={**first.data,'order_id':o.id};db.commit()
        o.amount_paid=350;db.commit();db.refresh(first);db.refresh(second)
        assert first.data['stage']=='CONFIRMED' and second.data['stage']=='NEW'
        assert lc.projection(db,c.id)['classification']=='PAID'
        multi.update(db,u,second,{'version':second.version,'stage':'CLOSED','closed_reason':'Not needed'},uuid4().hex);db.commit()
        assert lc.projection(db,c.id)['classification']=='PAID'

def test_readonly_diagnostic_postgresql(pg,monkeypatch,capsys):
    from scripts import validate_customer_lifecycle_readonly as script
    from sqlalchemy import text
    engine,sessions,uid=pg
    with engine.begin() as conn:conn.execute(text('CREATE TABLE alembic_version(version_num VARCHAR(32))'));conn.execute(text("INSERT INTO alembic_version VALUES ('20261129_63')"))
    monkeypatch.setattr(script,'SessionLocal',sessions);script.main()
    import json
    result=json.loads(capsys.readouterr().out);assert result['transaction_read_only'] is True
    assert result['database_write_count']==result['shopify_request_count']==0

def test_unresolved_historical_association_is_not_hidden(enabled):
    _,sessions,ids,_,oid=enabled
    with sessions() as db:
        lead=db.query(Lead).one();lead.status='DELIVERED';db.commit();u=db.query(User).filter_by(username='quick-admin').one()
        with pytest.raises(HTTPException):multi.create(db,u,ids[0],{},uuid4().hex)
        assert db.get(O,oid).active_conversation_id==ids[0]

def test_customer_opportunity_without_conversation_and_classification(enabled):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic overseas purchaser',phone='447700900001');db.add(c);db.flush();order(db,c.id);u=db.query(User).filter_by(username='quick-admin').one()
        first=multi.create_customer(db,u,c.id,{'product':'First','channel':'ONLINE'},uuid4().hex);second=multi.create_customer(db,u,c.id,{'product':'Second','channel':'POS'},uuid4().hex)
        multi.update(db,u,second,{'version':second.version,'stage':'CLOSED'},uuid4().hex)
        assert first.data['stage']=='NEW' and lc.projection(db,c.id)['classification']=='PAID'
        assert len(pipeline.batch(db,[first,second]))==2

@pytest.mark.parametrize('status',['REFUNDED','PARTIALLY_REFUNDED'])
def test_refund_status_without_amount_fails_closed(enabled,status):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();o=order(db,c.id);o.payment_status=status;db.flush()
        assert lc.projection(db,c.id)['qualifying_count']==0

def test_explicit_customer_identity_conflict_and_no_phone_merge(enabled):
    from loyalty_models import LoyaltyOrderIdentity
    _,sessions,ids,_,_=enabled
    with sessions() as db:
        a=Customer(name='A',phone='447700900001');b=Customer(name='B',phone='94770000000');db.add_all([a,b]);db.flush();o=order(db,a.id);db.add(LoyaltyOrderIdentity(order_id=o.id,customer_id=b.id,reason='Synthetic conflict',actor_id=db.query(User).filter_by(username='quick-admin').one().id));db.flush()
        assert lc.projection(db,a.id)['qualifying_count']==lc.projection(db,b.id)['qualifying_count']==0
        u=db.query(User).filter_by(username='quick-admin').one()
        with pytest.raises(HTTPException):multi.create(db,u,ids[0],{'customer_id':a.id},uuid4().hex)
        assert db.query(Customer).count()==2

def test_reviewed_standalone_order_association_no_financial_changes(enabled):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();u=db.query(User).filter_by(username='quick-admin').one();o=multi.create_customer(db,u,c.id,{},uuid4().hex);sale=order(db,c.id);db.flush()
        evidence=multi.customer_order_evidence(db,u,o.id,sale.id);p={'digest':evidence['digest'],'version':o.version,'reason':'Reviewed exact purchaser','confirmed':True};key=uuid4().hex
        before=(db.query(SalesOrder).count(),db.query(SalesPayment).count(),db.query(JournalEntry).count())
        multi.associate_customer_order(db,u,o.id,sale.id,p,key);multi.associate_customer_order(db,u,o.id,sale.id,p,key)
        assert o.order_id==sale.id and o.data['stage']=='CONFIRMED'
        assert before==(db.query(SalesOrder).count(),db.query(SalesPayment).count(),db.query(JournalEntry).count())
        second=multi.create_customer(db,u,c.id,{},uuid4().hex)
        with pytest.raises(HTTPException):multi.customer_order_evidence(db,u,second.id,sale.id)


def test_purchase_history_uses_frozen_product_and_variant(enabled):
    from models import SalesOrderLine
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();o=order(db,c.id)
        db.add(SalesOrderLine(sales_order_id=o.id,shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/1',product_name_snapshot='Frozen product',variant_name_snapshot='Pink',quantity=1,unit_price=350,line_total=350));db.flush();db.expire(o,['lines'])
        assert lc.projection(db,c.id)['orders'][0]['product']=='Frozen product / Pink'

@pytest.mark.parametrize('status,expected',[('QUEUED',0),('REVIEW',0),('COMPLETE',1)])
def test_pos_requires_existing_completion_contract(enabled,status,expected):
    from pos_models import POSRegister,POSSession,POSCart,POSCheckout
    _,sessions,_,_,_=enabled
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();c=Customer(name='Synthetic POS');db.add(c);db.flush();o=order(db,c.id,sales_channel='POS');o.amount_paid=350
        r=POSRegister(shop='synthetic',name='Synthetic',location_id='gid://shopify/Location/1');db.add(r);db.flush()
        session=POSSession(id=uuid4().hex,shop='synthetic',register_id=r.id,cashier_id=u.id,opening_float=0,status='OPEN');db.add(session);db.flush()
        cart=POSCart(id=uuid4().hex,shop='synthetic',session_id=session.id,actor_id=u.id,payload={},quote={});db.add(cart);db.flush()
        db.add(POSCheckout(id=uuid4().hex,shop='synthetic',cart_id=cart.id,sales_order_id=o.id,reference='POS-SYNTHETIC-'+uuid4().hex,request_key=uuid4().hex,actor_id=u.id,session_id=session.id,frozen={},frozen_hash='0'*64,status=status,completed_at=datetime.utcnow() if status=='COMPLETE' else None));db.flush()
        assert lc.projection(db,c.id)['qualifying_count']==expected

def test_duplicate_verified_receipts_do_not_inflate_sales(enabled):
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();o=order(db,c.id)
        db.add(SalesPayment(sales_order_id=o.id,payment_method='CASH',amount=350,currency='LKR',verification_status='VERIFIED',payment_date=datetime.now().date(),verified_at=datetime.utcnow()));db.flush()
        value=lc.projection(db,c.id);assert value['qualifying_count']==1 and value['lifetime_net']=='350.00'

def test_classification_observation_audit_is_explicit_and_idempotent(enabled):
    from sales_pipeline_models import CustomerLifecycleEvent
    _,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();u=db.query(User).filter_by(username='quick-admin').one();order(db,c.id)
        key=uuid4().hex;p={'reason':'Reviewed synthetic source evidence'};before=(db.query(SalesPayment).count(),db.query(JournalEntry).count())
        assert lc.review_snapshot(db,u,c.id,p,key)['classification']=='PAID';lc.review_snapshot(db,u,c.id,p,key)
        assert db.query(CustomerLifecycleEvent).filter_by(key=key).count()==1
        assert before==(db.query(SalesPayment).count(),db.query(JournalEntry).count())

def test_disabling_writes_preserves_standalone_history(enabled,monkeypatch):
    client,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();u=db.query(User).filter_by(username='quick-admin').one();o=multi.create_customer(db,u,c.id,{},uuid4().hex);db.commit();oid=o.id
    monkeypatch.setattr(settings,'MULTIPLE_SALES_OPPORTUNITIES_ENABLED',False)
    detail=client.get('/crm/sales-pipeline/api/'+str(oid));assert detail.status_code==200,detail.text
    assert detail.json()['can_edit'] is False
    board=client.get('/crm/sales-pipeline/api').json();assert any(v['id']==oid for values in board['columns'].values() for v in values)

def test_lost_filter_keeps_closed_independent_opportunities(enabled):
    client,sessions,_,_,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic');db.add(c);db.flush();u=db.query(User).filter_by(username='quick-admin').one();o=multi.create_customer(db,u,c.id,{},uuid4().hex);multi.update(db,u,o,{'version':o.version,'stage':'CLOSED'},uuid4().hex);db.commit();oid=o.id
    data=client.get('/crm/sales-pipeline/api?outcome=lost').json()
    assert any(v['id']==oid for v in data['columns']['CLOSED'])

def test_existing_order_association_appears_without_backfill(enabled):
    client,sessions,ids,_,oid=enabled
    with sessions() as db:
        c=Customer(name='Synthetic existing customer');db.add(c);db.flush();cid=c.id;sale=order(db,cid,crm_conversation_id=ids[0]);o=db.get(O,oid);o.order_id=sale.id;o.data={**o.data,'order_id':sale.id};db.commit()
    result=client.get('/api/customer-lifecycle/customers/'+str(cid));assert result.status_code==200,result.text
    assert any(v['id']==oid for v in result.json()['opportunities'])
    with sessions() as db:assert db.get(O,oid).customer_id is None
