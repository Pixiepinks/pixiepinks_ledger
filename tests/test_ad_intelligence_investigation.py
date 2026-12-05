"""Investigation-only regression records; no application reporting changes."""
import json
from sqlalchemy import text
from test_meta_ads import sessions,configured,seed,tick,FakeClient,Daily,Sync,P
from scripts.diagnose_ad_intelligence_reconciliation_readonly import investigate


def test_confirmed_order_and_lkr_revenue_are_separate_from_usd_headline(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        seed(db)
        for fact in db.query(Daily):fact.currency='USD'
        db.get(Sync,'act_123').currency='USD';db.commit()
        result=investigate(db,ad_id='33')
        assert result['legacy_summary']['confirmed_orders']==1
        assert result['legacy_summary']['verified_orders']==1
        assert result['legacy_summary']['revenue']==0
        assert result['legacy_verified_revenue_in_other_currencies']['LKR']=='1000.0'
        assert result['legacy_order_reconciliation'][0]['excluded_from_account_currency_revenue']
        assert result['historical_evidence']['retained_formatted_ctwa_clid_count']==0
        assert result['intelligence_summary']['attributed_paid_orders']==0
        assert result['database_write_count']==result['external_api_requests']==0
        output=json.dumps(result)
        for private in ['Buyer','94771234999','Hello']:assert private not in output
        assert not db.new and not db.dirty


def test_verified_label_without_reviewer_is_not_old_verified_revenue(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        seed(db);db.query(P).one().verified_by=None;db.commit()
        result=investigate(db,ad_id='33',opportunity_id=923)
        assert result['legacy_summary']['confirmed_orders']==1
        assert result['legacy_summary']['verified_orders']==0
        assert 'VERIFIED_LABEL_MISSING_TIMESTAMP_OR_REVIEWER' in result['legacy_order_reconciliation'][0]['legacy_financial_blockers']
        assert result['target_opportunity']['status']=='NOT_FOUND'


def test_financial_output_has_receipt_evidence_and_original_currency_totals(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        seed(db);result=investigate(db,ad_id='33')
        assert result['verified_revenue_by_original_currency']['LKR']=='1000.00'
        assert result['capi_intent_revenue_dependency']['legacy_verified_orders_with_no_intent']==1
        receipt=result['legacy_order_reconciliation'][0]['receipt_evidence'][0]
        assert receipt['has_verification_timestamp'] and receipt['has_verifying_actor']
        assert 'verified_by' not in receipt


def test_cli_rejects_sqlite_without_creating_database(tmp_path):
    import os,subprocess,sys
    missing=tmp_path/'must-not-be-created.db'
    result=subprocess.run([sys.executable,'-m','scripts.diagnose_ad_intelligence_reconciliation_readonly'],env={**os.environ,'DATABASE_URL':'sqlite:///'+str(missing)},text=True,capture_output=True,timeout=30)
    assert result.returncode==2
    assert json.loads(result.stdout)=={'status':'INVESTIGATION_UNAVAILABLE','error_class':'RuntimeError','database_write_count':0,'external_api_requests':0}
    assert not missing.exists()


def test_invalid_cli_arguments_do_not_echo_private_values():
    import subprocess,sys
    result=subprocess.run([sys.executable,'-m','scripts.diagnose_ad_intelligence_reconciliation_readonly','--opportunity-id','PRIVATE_CREDENTIAL_PHONE_SENTINEL'],text=True,capture_output=True,timeout=30)
    assert result.returncode==2 and 'PRIVATE_CREDENTIAL_PHONE_SENTINEL' not in result.stdout+result.stderr
    assert json.loads(result.stderr)['status']=='INVALID_ARGUMENTS'
