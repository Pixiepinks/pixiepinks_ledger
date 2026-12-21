"""Only isolated schemas in the explicitly configured localhost test database."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import pytest
from sqlalchemy import text,event
from alembic import command
from alembic.config import Config
from test_ad_flows_postgres_review import postgres_review
from models import SalesOrder,SalesOrderLine,SalesPayment,User
from crm_invoice_models import Invoice,InvoicePolicy,InvoiceSequence,InvoiceArtifact
import crm_invoice_service as service
from crm_invoice_settings import sample_snapshot
from settings import settings

@pytest.fixture
def invoice_pg(postgres_review,monkeypatch):
    engine,sessions=postgres_review
    # Reproduce 73 -> 74 with the invoice tables absent, not just metadata.create_all.
    names=['crm_invoice_audit','crm_invoice_checkout_jobs','crm_invoice_sends','crm_invoice_associations','crm_invoice_artifacts','crm_invoices','crm_invoice_sequences','crm_invoice_policy']
    with engine.begin() as c:
        for name in names:c.execute(text('DROP TABLE '+name+' CASCADE'))
    cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'));command.stamp(cfg,'20261215_73');command.upgrade(cfg,'head');command.upgrade(cfg,'head')
    for flag in ['CRM_INVOICE_ENABLED','CRM_INVOICE_FINAL_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr(service,'product_images',lambda s:([None]*len(s['lines']),[{'state':'UNAVAILABLE'}]*len(s['lines'])))
    with sessions() as db:
        actor=db.query(User).filter_by(username='review-admin').one();uid=actor.id
        db.add(InvoicePolicy(id=1,version=1,data=deepcopy(service.DEFAULT)));db.commit()
    return engine,sessions,uid,cfg


def test_postgres_concurrent_numbering_idempotency_and_immutable_rollback(invoice_pg):
    engine,sessions,uid,cfg=invoice_pg
    def issue(index):
        with sessions() as db:
            user=db.get(User,uid);snap=sample_snapshot();snap.pop('issued_date')
            doc=service.issue(db,user,snap,'synthetic:'+str(index),'PI');db.commit();return doc.id,doc.number
    with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(issue,[1,1,2,3]))
    assert rows[0]==rows[1] and len({r[1] for r in rows})==3
    with sessions() as db:
        assert db.query(Invoice).count()==3 and db.query(InvoiceSequence).one().next_value==4
        with pytest.raises(Exception):db.execute(text("UPDATE crm_invoices SET reason='rewrite'"));db.commit()
        db.rollback()
    command.downgrade(cfg,'20261215_73');command.upgrade(cfg,'head')
    with sessions() as db:assert db.query(Invoice).count()==3 and db.query(InvoiceSequence).one().next_value==4


def test_postgres_diagnostic_readonly_enforcement_no_network_no_private_output(invoice_pg,monkeypatch,capsys):
    engine,sessions,uid,cfg=invoice_pg
    from scripts import validate_crm_invoice_readonly as diagnostic
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions)
    original=diagnostic.report
    observed=[]
    def checked(db):
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        observed.append(True)
        # Real server enforcement, not a reported boolean.
        db.execute(text('SAVEPOINT readonly_probe'))
        with pytest.raises(Exception):db.execute(text("UPDATE crm_invoice_policy SET version=version+1 WHERE id=1"))
        db.execute(text('ROLLBACK TO SAVEPOINT readonly_probe'))
        return original(db)
    monkeypatch.setattr(diagnostic,'report',checked)
    import httpx,requests
    def forbidden(*a,**kw):raise AssertionError('No external requests allowed')
    monkeypatch.setattr(httpx,'request',forbidden);monkeypatch.setattr(requests,'request',forbidden)
    with sessions() as db:before=db.get(InvoicePolicy,1).version
    diagnostic.main();out=capsys.readouterr().out;result=json.loads(out)
    assert observed and result['transaction_read_only'] and result['database_write_count']==result['external_api_request_count']==0
    assert result['migration']=='20261221_74' and result['schema_ready']
    assert service.DEFAULT['bank_account'] not in out and service.DEFAULT['bank_beneficiary'] not in out
    with sessions() as db:assert db.get(InvoicePolicy,1).version==before and not db.query(SalesPayment).count()


def test_postgres_final_concurrency_uses_one_existing_paid_order(invoice_pg):
    engine,sessions,uid,cfg=invoice_pg
    with sessions() as db:
        order=SalesOrder(internal_order_number='PP-SYNTHETIC',idempotency_key='invoice-pg-order',customer_name='Synthetic purchaser',whatsapp_phone='94770000001',order_status='CONFIRMED',payment_status='PAID',subtotal=1000,grand_total=1000,created_by='review-admin')
        order.lines.append(SalesOrderLine(shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/2',product_name_snapshot='Controlled bicycle',quantity=1,unit_price=1000,line_total=1000))
        db.add(order);db.flush();oid=order.id
        db.add(SalesPayment(sales_order_id=oid,payment_method='BANK_TRANSFER',amount=1000,payment_date=datetime.utcnow().date(),verification_status='VERIFIED',verified_by='review-admin'));db.commit()
    def generate(_):
        with sessions() as db:
            user=db.get(User,uid);order=service.source_order(db,user,oid)
            document=service.issue(db,user,service.order_snapshot(db,order),'order:'+str(oid),'INV',order=order);db.commit();return document.id
    with ThreadPoolExecutor(max_workers=3) as pool:ids=list(pool.map(generate,range(3)))
    assert len(set(ids))==1
    with sessions() as db:assert db.query(Invoice).filter_by(kind='INV').count()==1 and db.query(SalesOrder).count()==1 and db.query(SalesPayment).count()==1


def test_postgres_archive_claim_two_workers_one_upload(invoice_pg,monkeypatch):
    from uuid import uuid4
    import crm_invoice_storage as storage
    engine,sessions,uid,cfg=invoice_pg;monkeypatch.setattr(settings,'CRM_INVOICE_ARCHIVE_ENABLED',True)
    with sessions() as db:
        snapshot=sample_snapshot();snapshot.pop('issued_date')
        doc=service.issue(db,db.get(User,uid),snapshot,'synthetic:archive','PI');db.commit();iid=doc.id
    uploads=[];files={}
    class Store:
        def __init__(self,**kw):pass
        def candidate(self):return 'invoice/v1/'+uuid4().hex
        def put(self,key,raw,mime):uploads.append(key);files[key]=raw
        def read(self,key):return files[key]
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:storage.process_one(sessions,Store),range(2)))
    assert sorted(results)==[False,True] and len(uploads)==1
    with sessions() as db:assert db.get(InvoiceArtifact,iid).state=='ARCHIVED' and db.get(InvoiceArtifact,iid).staged is None
