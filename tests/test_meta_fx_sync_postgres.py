from concurrent.futures import ThreadPoolExecutor
from threading import Event
from datetime import datetime,timedelta
from decimal import Decimal
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from fastapi import HTTPException
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_fx_sync import seed_rates,transport
from meta_phase2_models import MetaFxRate,MetaReadinessEvidence
from meta_intelligence_models import MetaIntelligencePolicy
from models import User
from settings import settings
import meta_fx_sync as fx


def prepare(v,monkeypatch):
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');seed_rates(v)
    original=fx.quote;monkeypatch.setattr(fx,'quote',lambda day,**kw:original(day,transport=transport()))
    with v.sessions() as db:
        user=db.get(User,v.uid);fx.check(db,user)
        fx.save_configuration(db,user,{'version':0,'source':fx.SOURCE,'approved':True,'enabled':True,'automatic_recording':True,'time':'00:00','policy':'EXACT','confirmation':'APPROVE_COMMUNITY_INDICATIVE_SOURCE'});db.commit()


def test_pg_readonly_preview_atomic_staleness_and_immutable_provenance(phase,monkeypatch):
    v=phase;prepare(v,monkeypatch);a=str(fx.today()-timedelta(days=1));b=str(fx.today())
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));review=fx.preview(db,a,b)
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert review['database_write_count']==0 and not db.new and not db.dirty
        with pytest.raises(DBAPIError):
            fx.record(db,db.get(User,v.uid),review,review['digest']);db.commit()
        db.rollback()
    with v.sessions() as db:assert db.query(MetaFxRate).count()==0
    with v.sessions() as db:
        user=db.get(User,v.uid);review=fx.preview(db,a,b)
        # Deliberately stale second row: first insert must roll back with the batch.
        review['rows'][-1]['version']=99
        with pytest.raises(HTTPException):fx.record(db,user,review,review['digest'])
        db.rollback()
    with v.sessions() as db:assert db.query(MetaFxRate).count()==0
    with v.sessions() as db:
        review=fx.preview(db,a,b);assert fx.record(db,db.get(User,v.uid),review,review['digest'])['saved']==2;db.commit()
        row=db.query(MetaFxRate).first();assert 'EXACT published' in row.reason and row.source.startswith(fx.ORIGIN)
        row.rate=Decimal('1')
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()


def test_existing_worker_schedule_distributed_lock_and_daily_idempotence(phase,monkeypatch):
    v=phase;prepare(v,monkeypatch);monkeypatch.setattr(settings,'META_FX_AUTO_SYNC_ENABLED',True);monkeypatch.setattr(fx,'_last_tick',0)
    original=fx.quote;entered=Event();release=Event()
    def delayed(*a,**kw):entered.set();assert release.wait(15);return original(*a,**kw)
    monkeypatch.setattr(fx,'quote',delayed)
    with ThreadPoolExecutor(2) as pool:
        first=pool.submit(fx.scheduled_tick,v.sessions);assert entered.wait(10)
        monkeypatch.setattr(fx,'_last_tick',0)
        assert fx.scheduled_tick(v.sessions)=='BUSY';release.set();assert first.result()=='SUCCESS'
    monkeypatch.setattr(fx,'_last_tick',0)
    assert fx.scheduled_tick(v.sessions)=='NOT_DUE'
    with v.sessions() as db:assert db.query(MetaFxRate).count()==2


def test_failure_backoff_survives_worker_restart_and_disabled_approval(phase,monkeypatch):
    v=phase;prepare(v,monkeypatch);monkeypatch.setattr(settings,'META_FX_AUTO_SYNC_ENABLED',True);monkeypatch.setattr(fx,'_last_tick',0)
    original=fx.quote
    monkeypatch.setattr(fx,'quote',lambda day,**kw:{'date':str(day),'published_date':None,'rate':None,'source':fx.iso(day),'classification':'MISSING_UNKNOWN','error':'SOURCE_RESPONSE_UNAVAILABLE_OR_INVALID','non_publication_verified':False})
    assert fx.scheduled_tick(v.sessions)=='FAILED'
    monkeypatch.setattr(fx,'_last_tick',0)
    assert fx.scheduled_tick(v.sessions)=='BACKOFF'
    with v.sessions() as db:
        h=fx.status(db);assert h['alert']=='FX_SYNC_FAILED' and h['retry_after']
        assert db.query(MetaFxRate).count()==0
        user=db.get(User,v.uid);user.is_active=False;db.commit()
    monkeypatch.setattr(fx,'_last_tick',0)
    # Persisted backoff takes precedence; disabled deployment always stops before DB.
    monkeypatch.setattr(settings,'META_FX_AUTO_SYNC_ENABLED',False)
    assert fx.scheduled_tick(lambda:pytest.fail('disabled database access'))=='DISABLED'


def test_optional_railway_status_diagnostic_is_pg_readonly_and_zero_http(phase,monkeypatch):
    import os,sys,subprocess,json
    v=phase;prepare(v,monkeypatch)
    with v.sessions() as db:schema=db.execute(text('SELECT current_schema()')).scalar()
    url=v.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    result=subprocess.run([sys.executable,'-m','scripts.diagnose_ad_intelligence_reconciliation_readonly','--unified-preview','--fx-sync-status'],env={**os.environ,'DATABASE_URL':url,'META_ADS_ACCOUNT_ID':'123'},text=True,capture_output=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    data=json.loads(result.stdout)
    assert data['transaction_read_only'] and data['database_write_count']==data['external_api_requests']==0
    assert not data['fx_synchronization']['effective_enabled']
    assert 'credentials' not in data['fx_synchronization']
