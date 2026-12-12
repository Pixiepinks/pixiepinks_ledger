"""Disposable PostgreSQL only: consistent read-only investigation and CLI output."""
import json,os,subprocess,sys
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_meta_capi_readiness_postgres import purchase,phase,pg,pg_reminder
from test_meta_capi_readiness import approve_local_reviews,user
from test_meta_customer_permission import payload
from models import SalesPayment
from meta_phase2_models import MetaReadinessEvidence as Evidence
from meta_intelligence_models import MetaConversionAttempt as Attempt
import meta_phase2i1_diagnostics as diag
import meta_customer_permission as permission


def test_phase2i1_actual_cli_and_consent_persistence(purchase):
    v=purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);permission.save(db,user(v,db),v.order,payload(db,v));db.commit()
        schema=db.execute(text('SELECT current_schema()')).scalar();before=[db.query(m).count() for m in [Evidence,Attempt,SalesPayment]];db.rollback()
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        result=diag.summary(db)
        row=result['attribution_linked_orders']['rows'][0]
        assert row['permission']['verified'] and row['permission']['binding_components']['historical_component_difference_reconstructable']
        assert row['attribution']['selected_capture']['retained_linkage_valid']
        assert [db.query(m).count() for m in [Evidence,Attempt,SalesPayment]]==before
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        with pytest.raises(DBAPIError):db.execute(text('UPDATE meta_intelligence_policy SET version=version'))
        db.rollback()
    url=v.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    run=subprocess.run([sys.executable,'-m','scripts.validate_meta_conversions_readonly'],env={**os.environ,'DATABASE_URL':url,'SALES_ORDERS_ENABLED':'true','MULTIPLE_SALES_OPPORTUNITIES_ENABLED':'true','META_CONVERSIONS_ACCESS_TOKEN':'dedicated-test-token-DO-NOT-PRINT'},capture_output=True,text=True,timeout=60)
    assert run.returncode==0,run.stdout+run.stderr
    output=json.loads(run.stdout)
    assert output['transaction_read_only'] and output['transaction_isolation']=='repeatable read'
    assert not output['phase2j']['activation']['valid'] and output['phase2j']['activation']['approved_order_id'] is None
    assert output['phase2j']['database_write_count']==output['phase2j']['external_api_requests']==0
    assert output['phase2i1']['database_write_count']==output['phase2i1']['external_api_requests']==0
    assert output['phase2i1']['attribution_linked_orders']['rows'][0]['permission']['verified'],json.dumps(output['phase2i1']['attribution_linked_orders']['rows'][0]['permission'])
    assert not output['phase2i']['live_ready'] and not output['controlled_test_ready']
    for private in ['dedicated-test-token-DO-NOT-PRINT','private-click','"customer_id":','"phone_number":','Never transmit']:assert private not in run.stdout
