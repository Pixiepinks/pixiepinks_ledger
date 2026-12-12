"""Disposable PostgreSQL evidence immutability, concurrency and read-only monitoring."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
import json
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_meta_capi_readiness_postgres import purchase,phase,pg,pg_reminder
from test_meta_capi_readiness import user,mock_complete_contract
from test_meta_phase2k import setup,review
from meta_phase2_models import MetaReadinessEvidence as Evidence,MetaCapiReceipt as Receipt
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from models import SalesPayment,SalesOrder
from settings import settings
import meta_capi_readiness as capi
import meta_conversions_worker as worker
import meta_dual_reporting as dual


def test_immutable_dual_evidence_readonly_diagnostic(purchase):
    v=purchase
    with v.sessions() as db:
        setup(v,db);record=capi.save_review(db,user(v,db),review(db,v));db.commit();eid=record.id
        before=[db.query(m).count() for m in [SalesPayment,Intent,Attempt,Evidence]]
        record.data={**record.data,'decision':'REVOKE'}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback();assert db.get(Evidence,eid).data['decision']=='APPROVE'
        db.rollback();db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        from scripts.validate_meta_conversions_readonly import validate
        result=validate(db);output=json.dumps(result,default=str)
        assert result['phase2k']['reporting_authorizations'][0]['commercial_risk_authorization_verified']
        assert result['phase2k']['financial_comparison']['meta_reported_conversion_value'] is None
        assert result['phase2k']['database_write_count']==result['phase2k']['external_api_requests']==0
        assert [db.query(m).count() for m in [SalesPayment,Intent,Attempt,Evidence]]==before
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        for private in ['private-click','Never transmit','dedicated-test-token','"customer_id":']:assert private not in output
        with pytest.raises(DBAPIError):db.execute(text('UPDATE meta_readiness_evidence SET actor_id=actor_id'))
        db.rollback()


def test_concurrent_approved_dual_purchase_claims_exactly_once(purchase,monkeypatch):
    v=purchase;mock_complete_contract(monkeypatch)
    monkeypatch.setattr(worker.client,'DOCUMENTATION_VERIFIED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',v.order)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',(datetime.utcnow()+timedelta(minutes=20)).isoformat()+'Z')
    with v.sessions() as db:setup(v,db);capi.save_review(db,user(v,db),review(db,v));db.commit()
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    calls=[]
    def send(*args):calls.append(1);return worker.client.Outcome('ACCEPTED',200,None,'SyntheticPgTrace',True)
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda _:worker.tick(v.sessions,send),range(8)))
    assert calls==[1]
    with v.sessions() as db:
        assert db.query(Intent).one().attempts==1 and db.query(Receipt).count()==db.query(Attempt).count()==1
        assert db.query(Receipt).one().context['potential_cross_dataset_duplicate']


def test_prospective_approval_persists_and_blocks_existing_backlog(purchase,monkeypatch):
    from test_meta_phase2k import accepted_first,rollout_review
    import meta_prospective_authorization as prospective
    v=purchase
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',v.order)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',(datetime.utcnow()+timedelta(minutes=20)).isoformat()+'Z')
    with v.sessions() as db:
        accepted_first(v,db,monkeypatch);approval=capi.save_review(db,user(v,db),rollout_review(db,v));db.commit();eid=approval.id
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0);monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','')
    monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED',True);monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID',eid)
    with v.sessions() as db:
        state=prospective.state(db);assert state['rollout_enabled'] and state['evidence_id']==eid
        assert not prospective.allows(db,db.get(SalesOrder,v.order))
        approval=db.get(Evidence,eid);approval.data={**approval.data,'order_watermark':0}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('Existing backlog sent'))


def test_complete_prospective_new_purchase_uses_existing_pg_worker(purchase,monkeypatch):
    from test_meta_phase2k import test_prospective_worker_sends_only_a_new_eligible_purchase as run
    v=purchase
    with v.sessions() as db:v.customer=db.get(SalesOrder,v.order).customer_id
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',v.order)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',(datetime.utcnow()+timedelta(minutes=20)).isoformat()+'Z')
    run(v,monkeypatch)
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(lambda _:worker.tick(v.sessions,lambda *args:pytest.fail('Prospective replay')),range(5)))
