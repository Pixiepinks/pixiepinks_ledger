from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
import importlib.util
from alembic.operations import Operations
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
import pytest
from test_retail_postgres import pg
from test_payment_reminder_postgres import pg_reminder
from test_meta_intelligence import attach,pay
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaReferralEvidence as Evidence,MetaConversionAttempt as Attempt
from sales_pipeline_models import SalesOpportunity as Opportunity
from models import SalesOrder,SalesPayment
from settings import settings
import meta_intelligence_service as service
import meta_conversions_worker as worker
import meta_conversions_client as contract

def migration():
    spec=importlib.util.spec_from_file_location('meta68','alembic/versions/20261204_68_meta_intelligence.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

@pytest.fixture
def system(pg_reminder,monkeypatch):
    v=pg_reminder
    for name in service.FLAGS:monkeypatch.setattr(settings,name,name not in {'META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED'})
    with v.engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):migration().upgrade()
    with v.sessions() as db:v.conversation=db.get(Opportunity,v.op).conversation_id
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',v.order)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',(datetime.utcnow()+timedelta(minutes=20)).isoformat()+'Z')
    return v

def test_atomic_intent_rolls_back_with_payment(system):
    v=system;attach(v)
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);order.payment_status='PAID'
        db.add(SalesPayment(sales_order_id=order.id,payment_method='CASH',amount=3500,currency='LKR',verification_status='VERIFIED',payment_date=datetime.utcnow().date(),verified_at=datetime.utcnow()));db.flush()
        assert db.query(Intent).count()==1
        db.rollback()
    with v.sessions() as db:assert db.query(Intent).count()==db.query(SalesPayment).count()==0


def test_concurrent_same_order_only_one_intent(system):
    v=system;attach(v)
    def create(_):
        with v.sessions() as db:
            row=service.prepare_intent(db,v.order,datetime.utcnow());db.commit();return row.id
    with ThreadPoolExecutor(max_workers=5) as pool:ids=list(pool.map(create,range(8)))
    assert len(set(ids))==1
    with v.sessions() as db:assert db.query(Intent).count()==1


def test_concurrent_delivery_only_one_mock_submission(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True);monkeypatch.setattr(worker,'verified_configuration',lambda *a:True);monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True);monkeypatch.setattr(contract,'SUBMISSION_WINDOW_SECONDS',86400)
    calls=[]
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda _:worker.tick(v.sessions,lambda *a:calls.append(1) or 'ACCEPTED'),range(8)))
    assert len(calls)==1
    with v.sessions() as db:assert db.query(Intent).one().status=='ACCEPTED_BY_API' and db.query(Attempt).count()==1


def test_evidence_immutable_and_readonly_validator(system):
    from scripts.validate_meta_conversions_readonly import validate
    v=system;attach(v);pay(v)
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));value=validate(db)
        assert value['schema_ready'] and value['database_write_count']==value['external_api_request_count']==0
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
    with v.sessions() as db:
        db.query(Evidence).first().waba_id='999'
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()


def test_empty_upgrade_rollback_and_populated_guard(pg):
    engine,sessions,_=pg;m=migration()
    newer_spec=importlib.util.spec_from_file_location('meta69_fixture','alembic/versions/20261205_69_meta_phase2.py');newer=importlib.util.module_from_spec(newer_spec);newer_spec.loader.exec_module(newer)
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            # Reconstruct this older revision only after dropping empty later children.
            newer.downgrade()
            m.upgrade();m.downgrade();m.upgrade()
            newer.upgrade()
    # Schema-only rollback is permitted; production evidence is retained.


def test_populated_downgrade_guard(system):
    v=system;attach(v)
    with v.engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError,match='Retain Meta evidence'):migration().downgrade()
