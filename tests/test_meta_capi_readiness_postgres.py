import os,sys,json,subprocess
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
import pytest
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_intelligence import attach,pay
from test_meta_capi_readiness import CONFIG,approve_local_reviews,policy_payload,mock_complete_contract,user
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from meta_phase2_models import MetaReadinessEvidence as Evidence
from models import SalesPayment
from settings import settings
import meta_intelligence_service as original
import meta_capi_readiness as service

@pytest.fixture
def purchase(phase,monkeypatch):
    v=phase
    for flag in original.FLAGS:monkeypatch.setattr(settings,flag,flag not in {'META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED'})
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','dedicated-test-token-DO-NOT-PRINT');monkeypatch.setattr(settings,'META_CONVERSIONS_GRAPH_API_VERSION','v27.0')
    with v.sessions() as db:
        from sales_pipeline_models import SalesOpportunity
        v.conversation=db.get(SalesOpportunity,v.op).conversation_id
        db.add(Policy(id=1,version=1,data={**CONFIG,'page_id':'400','api_number':'+94700000000'}));db.commit()
    attach(v);pay(v)
    return v


def test_readonly_cli_no_transport_or_financial_writes_and_immutable_reviews(purchase):
    v=purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);baseline=[db.query(m).count() for m in [Evidence,Intent,Attempt,SalesPayment]];schema=db.execute(text('SELECT current_schema()')).scalar();db.rollback()
        db.execute(text('SET TRANSACTION READ ONLY'));p=service.preflight(db,v.order);assert p['database_write_count']==p['external_api_requests']==0
        assert [db.query(m).count() for m in [Evidence,Intent,Attempt,SalesPayment]]==baseline
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback()
        row=db.query(Evidence).filter_by(kind=service.POLICY).one();row.data={'decision':'REVOKE'}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
    url=v.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    result=subprocess.run([sys.executable,'-m','scripts.validate_meta_conversions_readonly'],env={**os.environ,'DATABASE_URL':url,'META_CONVERSIONS_ACCESS_TOKEN':'dedicated-test-token-DO-NOT-PRINT'},text=True,capture_output=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    data=json.loads(result.stdout);assert data['transaction_read_only'] and data['database_write_count']==data['external_api_request_count']==0
    assert data['final_readiness']['candidate_summary']['eligible_count']==0 and not data['controlled_test_ready'] and not data['live_ready']
    assert 'private-click' not in result.stdout and 'dedicated-test-token-DO-NOT-PRINT' not in result.stdout and 'SYNTHETIC-REMINDER-ORDER' not in result.stdout


def test_concurrent_one_purchase_preparations_only_one_private_record(purchase,monkeypatch):
    v=purchase;mock_complete_contract(monkeypatch)
    with v.sessions() as db:approve_local_reviews(v,db);review=service.preflight(db,v.order)
    assert review['controlled_test_ready'],review['blockers']
    body={'order_id':v.order,'digest':review['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'}
    def prepare(_):
        with v.sessions() as db:
            try:service.prepare_one(db,user(v,db),body);db.commit();return 'PREPARED'
            except Exception:db.rollback();return 'BLOCKED'
    with ThreadPoolExecutor(3) as pool:results=list(pool.map(prepare,range(3)))
    assert results.count('PREPARED')==1
    with v.sessions() as db:assert db.query(Evidence).filter_by(kind=service.AUTH).count()==1 and db.query(Intent).count()==1 and db.query(Attempt).count()==0


def test_concurrent_privacy_versions_and_transaction_rollback(purchase):
    v=purchase
    def approve(_):
        with v.sessions() as db:
            try:service.save_review(db,user(v,db),policy_payload());db.commit();return True
            except Exception:db.rollback();return False
    with ThreadPoolExecutor(3) as pool:results=list(pool.map(approve,range(3)))
    assert sum(results)==1
    with v.sessions() as db:
        current=service.privacy_policy(db)['evidence_id'];service.save_review(db,user(v,db),{'action':'policy','decision':'REVOKE','expected_id':current,'reference':'SYNTHETIC rollback demonstration no permanent privacy revocation','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.flush();db.rollback()
        assert service.privacy_policy(db)['verified'] and db.query(Evidence).filter_by(kind=service.POLICY).count()==1
