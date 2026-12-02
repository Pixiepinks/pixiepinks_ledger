"""Disposable PostgreSQL migration, audit, read-only and concurrent capture."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from decimal import Decimal
from datetime import datetime
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from alembic.operations import Operations
from alembic.migration import MigrationContext
from test_retail_postgres import pg
from test_loyalty import payload
from models import Customer,User,SalesOrder,SalesPayment
from external_sales_models import SalesAttribution as A,ExternalSalesEvent as Audit
from settings import settings
import external_sales_service as s
import external_sales_targets as targets
import external_sales_reporting as reports


def migration():
    spec=importlib.util.spec_from_file_location('external66','alembic/versions/20261202_66_external_sales.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def configured(pg,monkeypatch):
    engine,sessions,uid=pg
    for name in ['EXTERNAL_SALES_ENABLED','MULTI_CHANNEL_REPORTING_ENABLED','SALES_TARGETS_ENABLED','SALES_ORDERS_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_PAYMENT_TRACKING_ENABLED']:monkeypatch.setattr(settings,name,True)
    import main
    monkeypatch.setattr(main,'resolve_inbox_product',lambda *args:{'id':'gid://shopify/Product/1','variant_id':'gid://shopify/ProductVariant/1','title':'Synthetic product','variant_title':'Default','price':'4500','currency':'LKR'})
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):migration().upgrade()
    with sessions() as db:
        user=db.get(User,uid);c=Customer(name='Existing buyer',phone='94771234567');db.add(c);db.flush();cid=c.id
        account=s.configure(db,user,{'code':'WA_BUSINESS','name':'Synthetic channel','account_identifier':uuid4().hex,'enabled':True,'reason':'Synthetic configuration'});db.commit();aid=account.id
    return engine,sessions,uid,cid,aid


def test_migration_upgrade_empty_rollback_and_immutable_history(pg,monkeypatch):
    engine,sessions,uid=pg;m=migration()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):m.upgrade();m.upgrade();m.downgrade();m.upgrade()
    with sessions() as db:
        s.audit(db,db.get(User,uid),'SYNTHETIC','acceptance');db.commit()
        with pytest.raises(DBAPIError):db.execute(text('DELETE FROM external_sales_events'));db.commit()
        db.rollback();assert db.query(Audit).count()==1
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):m.downgrade()


def test_concurrent_same_and_distinct_order_capture(pg,monkeypatch):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch);p={'channel_id':aid,'order':payload(cid)};key=uuid4().hex
    def worker(k):
        with sessions() as db:
            row,created=s.create_order(db,db.get(User,uid),p,k);db.commit();return row.id
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(worker,[key,key]))
    assert len(set(ids))==1
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(worker,[uuid4().hex,uuid4().hex]))
    assert len(set(ids))==2
    with sessions() as db:assert db.query(SalesOrder).count()==db.query(A).count()==3


def test_pending_claims_serialize_against_same_order(pg,monkeypatch):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch)
    with sessions() as db:o,_=s.create_order(db,db.get(User,uid),{'channel_id':aid,'order':payload(cid)},uuid4().hex);db.commit();oid=o.id
    import sales_payment_service as payments
    def claim(i):
        with sessions() as db:
            try:
                p,created=payments.record_payment_claim(db,oid,{'payment_method':'BANK_TRANSFER','amount':'3000','payment_reference':'synthetic-'+str(i),'payment_date':'2026-12-02'},'synthetic',uuid4().hex);return p.id
            except payments.PaymentValidationError:return None
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(claim,[1,2]))
    assert sum(i is not None for i in ids)==1
    with sessions() as db:assert db.query(SalesPayment).one().verification_status=='PENDING'


def test_concurrent_overlapping_targets_have_one_winner(pg,monkeypatch):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch)
    p={'scope':'BUSINESS','scope_id':0,'period':'MONTHLY','start':'2026-12-01','end':'2026-12-31','metric':'confirmed_value','amount':'100000','reason':'Synthetic race'}
    def worker(i):
        with sessions() as db:
            try:t=targets.save(db,db.get(User,uid),p);db.commit();return t.id
            except HTTPException as e:db.rollback();assert e.status_code==409;return None
    with ThreadPoolExecutor(2) as pool:ids=list(pool.map(worker,[1,2]))
    assert sum(i is not None for i in ids)==1


def test_enforced_readonly_reporting_and_diagnostic(pg,monkeypatch):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch)
    with engine.begin() as conn:conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'));conn.execute(text("INSERT INTO alembic_version VALUES ('20261202_66')"))
    with sessions() as db:
        user=db.get(User,uid);s.assign(db,user,aid,{'user_id':uid,'active':True,'reason':'Synthetic approved staff only'});o,_=s.create_order(db,user,{'channel_id':aid,'order':payload(cid),'confirm':True},uuid4().hex);db.commit()
    monkeypatch.setattr(settings,'MULTI_CHANNEL_REPORTING_ENABLED',False);monkeypatch.setattr(settings,'SALES_TARGETS_ENABLED',False)
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        out=reports.report(db,db.get(User,uid),{'period':'year'},internal=True);assert out['totals']['confirmed_orders']==1
        from scripts.validate_external_sales_readonly import inspect_readiness
        result=inspect_readiness(db);assert result['database_write_count']==result['external_api_request_count']==0 and result['migration']=='20261202_66'
        assert result['staff_ready'] and result['active_capture_ready'] and not result['reporting_enabled'] and not result['targets_enabled']
        assert len(result['staff_readiness'])==1 and not inspect_readiness(db,['unassigned-synthetic'])['expected_staff_ready']
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        with pytest.raises(DBAPIError):db.execute(text("UPDATE sales_orders SET customer_name='not written'"))
        db.rollback()


def test_api_pos_and_external_same_variant_do_not_double_deduct(pg,monkeypatch):
    from threading import Barrier
    from test_pos_postgres import setup as pos_setup
    from test_pos import newcart,cash
    from retail_models import RetailVariant
    from models import WhatsAppConversation
    from sales_order_service import create_draft
    import pos_service
    import main
    r=pos_setup(pg,monkeypatch)
    for flag in ['EXTERNAL_SALES_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    with r.sessions() as db:
        user=db.get(User,r.uid);customer=Customer(name='Existing buyer',phone='94771234567');db.add(customer);conversation=WhatsAppConversation(phone_number='94771234567');db.add(conversation);db.flush();cid=customer.id;conversation_id=conversation.id
        account=s.configure(db,user,{'code':'WA_BUSINESS','name':'Synthetic external account','account_identifier':uuid4().hex,'enabled':True,'reason':'Synthetic concurrent channels'});db.commit();aid=account.id
        variant=db.query(RetailVariant).one();product={'id':variant.product_id,'variant_id':variant.variant_id,'title':variant.title,'variant_title':variant.variant_title,'price':str(variant.price),'currency':'LKR'}
    monkeypatch.setattr(main,'resolve_inbox_product',lambda *args:dict(product))
    cart,version=newcart(r);barrier=Barrier(3)
    def worker(kind):
        barrier.wait()
        with r.sessions() as db:
            user=db.get(User,r.uid)
            if kind=='EXTERNAL':row,_=s.create_order(db,user,{'channel_id':aid,'order':payload(cid)},uuid4().hex)
            elif kind=='API':
                p=payload(cid,crm_conversation_id=conversation_id);p['lines'][0]['unit_price']=product['price'];row,_=create_draft(db,p,user.username,uuid4().hex,commit=False)
            else:row=pos_service.checkout(db,user,cart,version,uuid4().hex,cash(),r.pos)
            db.commit();return row.id
    with ThreadPoolExecutor(3) as pool:list(pool.map(worker,['API','POS','EXTERNAL']))
    assert pos_service.dispatch_one(r.sessions,r.pos)
    with r.sessions() as db:
        assert db.query(SalesOrder).count()==3 and db.query(A).filter(A.order_id.is_not(None)).count()==1
        assert db.query(SalesPayment).count()==1
    assert len(r.pos.calls)==1 and not r.remote.mutations


def test_two_distinct_assigned_representatives_capture_concurrently(pg,monkeypatch):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch)
    with sessions() as db:
        reps=[User(username='synthetic-representative-'+str(i),password_hash='not-a-login',role='STAFF',section_access=['external.access','external.create']) for i in range(2)];db.add_all(reps);db.flush();ids=[u.id for u in reps]
        for rid in ids:s.assign(db,db.get(User,uid),aid,{'user_id':rid,'active':True,'reason':'Synthetic concurrent staff'})
        db.commit()
    def capture(rid):
        with sessions() as db:
            o,_=s.create_order(db,db.get(User,rid),{'channel_id':aid,'order':payload(cid)},uuid4().hex);db.commit();return o.id
    with ThreadPoolExecutor(2) as pool:orders=list(pool.map(capture,ids))
    assert len(set(orders))==2
    with sessions() as db:assert {a.creator_id for a in db.query(A)}==set(ids) and db.query(SalesPayment).count()==0
