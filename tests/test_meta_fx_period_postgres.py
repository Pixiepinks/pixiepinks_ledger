from decimal import Decimal
from datetime import timedelta
from sqlalchemy import text
from test_meta_ad_payments_postgres import pgledger,phase,pg,pg_reminder
from test_meta_ad_payments import default,approve,allocate,payment,user
from meta_ad_payments_models import AdPayment,AdPaymentVersion,AdAllocation,AdDefaultRate
import meta_ad_payments as s
import meta_ad_costs as costs
import unified_advertisement_report as report


def test_postgres_readonly_period_projection_and_approved_history_unchanged(pgledger,monkeypatch):
    # Isolate only the canonical financial view, not cost collection or resolution.
    with pgledger.sessions() as db:
        default(db);default(db,'330',s.today());p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit()
        before=[db.query(model).count() for model in [AdPayment,AdPaymentVersion,AdAllocation,AdDefaultRate]]
        original=report.collect
        def with_activity_only_ad(*args,**kwargs):
            data=original(*args,**kwargs);data['leads']['no-period-cache']={'SYNTHETIC normalized identity'};return data
        monkeypatch.setattr(report,'collect',with_activity_only_ad)
        db.rollback();db.execute(text('SET TRANSACTION READ ONLY'))
        for a,b in [(s.today(),s.today()),(s.today()-timedelta(days=1),s.today()-timedelta(days=1)),(s.today()-timedelta(days=1),s.today())]:
            r=report.report(db,str(a),str(b));w=s.workspace(db,str(a),str(b))
            assert Decimal(r['kpis']['spend'])==Decimal(w['kpis']['actual_lkr'])+Decimal(w['kpis']['estimated_lkr'])
            assert r['kpis']['spend']==r['cost_basis']['total_lkr'] and not r['fx']['missing_dates']
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert [db.query(model).count() for model in [AdPayment,AdPaymentVersion,AdAllocation,AdDefaultRate]]==before
        assert not db.new and not db.dirty

        import os,sys,subprocess,json
        schema=db.execute(text('SELECT current_schema()')).scalar()
        url=pgledger.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
        result=subprocess.run([sys.executable,'-m','scripts.validate_meta_ad_payments_readonly','--date-from',str(s.today()-timedelta(days=1)),'--date-to',str(s.today())],env={**os.environ,'DATABASE_URL':url,'META_ADS_ACCOUNT_ID':'123','META_AD_PAYMENTS_ENABLED':'true','META_DEFAULT_FX_FALLBACK_ENABLED':'true','META_UNIFIED_REPORTING_ENABLED':'true'},capture_output=True,text=True,timeout=60)
        assert result.returncode==0,result.stdout+result.stderr
        evidence=json.loads(result.stdout)
        assert evidence['transaction_read_only'] and evidence['kpi_cost_consistency']['status']=='PASS'
        assert evidence['database_write_count']==evidence['external_api_requests']==0
