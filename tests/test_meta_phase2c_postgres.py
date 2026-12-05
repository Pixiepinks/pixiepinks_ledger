from concurrent.futures import ThreadPoolExecutor
from threading import Event
import pytest
from sqlalchemy import text
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_phase2 import CONFIG,read_transport
from meta_intelligence_models import MetaIntelligencePolicy as Policy
from meta_phase2_models import MetaReadinessEvidence
from settings import settings
import meta_operations as ops
import meta_capi_verification as verification


def test_scheduled_distributed_lock_freshness_and_restart(phase,monkeypatch):
    v=phase;monkeypatch.setattr(settings,'META_CAPI_AUTO_VERIFY_ENABLED',True);monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','dedicated-test-token-DO-NOT-PRINT')
    with v.sessions() as db:db.add(Policy(id=1,version=1,data={**CONFIG,'automation':{'enabled':True,'interval_hours':12}}));db.commit()
    entered=Event();release=Event();original=verification.verify;calls=[]
    def delayed(config,**kwargs):
        calls.append(1);entered.set();assert release.wait(15);return original(config,transport=read_transport())
    monkeypatch.setattr(verification,'verify',delayed)
    with ThreadPoolExecutor(2) as pool:
        first=pool.submit(ops.scheduled_tick,v.sessions);assert entered.wait(10)
        assert ops.scheduled_tick(v.sessions)=='BUSY';release.set();assert first.result()=='VERIFIED'
    assert len(calls)==1 and ops.scheduled_tick(v.sessions)=='NOT_DUE'
    with v.sessions() as db:
        # Changed binding simulates restart with a new verified asset configuration.
        p=db.get(Policy,1);p.data={**p.data,'page_id':'999'};db.commit()
    monkeypatch.setattr(verification,'verify',lambda *a,**kw:(_ for _ in ()).throw(RuntimeError('synthetic process interruption')))
    with pytest.raises(RuntimeError):ops.scheduled_tick(v.sessions)
    monkeypatch.setattr(verification,'verify',lambda config,**kwargs:original(config,transport=read_transport()))
    assert ops.scheduled_tick(v.sessions)=='VERIFIED'
    with v.sessions() as db:assert db.query(MetaReadinessEvidence).filter_by(kind='API_VERIFICATION').count()==2


def test_ownership_and_referral_projections_enforce_read_only(phase):
    with phase.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        result=ops.ownership_diagnostic(db);referrals=ops.referral_diagnostic(db)
        assert result['database_write_count']==referrals['database_write_count']==0
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert not db.new and not db.dirty

def test_actual_readonly_command_in_disposable_schema(phase):
    import os,subprocess,sys,json
    from pathlib import Path
    with phase.sessions() as db:schema=db.execute(text('SELECT current_schema()')).scalar()
    url=phase.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    env={**os.environ,'DATABASE_URL':url}
    result=subprocess.run([sys.executable,'-m','scripts.diagnose_meta_purchase_ownership_readonly'],env=env,text=True,capture_output=True,timeout=60)
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout);assert data['transaction_read_only']
    assert data['database_write_count']==data['external_api_requests']==0
    assert '94770012301' not in result.stdout
    data['provenance']='SYNTHETIC LOCAL POSTGRESQL TEST; NOT PRODUCTION EVIDENCE'
    Path('docs/meta-phase2c/read-only-synthetic.json').write_text(json.dumps(data,indent=2)+'\n')
