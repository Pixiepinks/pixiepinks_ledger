"""Synthetic provider fixtures; live verification is a separate committed artifact."""
from datetime import date,datetime,timedelta
from decimal import Decimal
import json
import httpx
import pytest
from fastapi import HTTPException
from test_meta_phase2 import configured,system,reminder,inbox
from test_meta_intelligence import post
from test_meta_ads import seed,Daily,O,R
from meta_phase2_models import MetaFxRate,MetaReadinessEvidence
from meta_intelligence_models import MetaIntelligencePolicy,MetaPurchaseIntent
from models import User
from settings import settings
import meta_fx_sync as fx


def transport(status=200,change=None):
    def send(request):
        assert request.method=='GET' and request.url.host=='cdn.jsdelivr.net'
        day=str(request.url).split('@')[-1].split('/')[0]
        body={'date':day,'usd':{'lkr':'310.125'}}
        return httpx.Response(status,json=change(body) if change else body)
    return httpx.MockTransport(send)

@pytest.mark.parametrize('day',[date(2026,11,6),date(2026,11,7),date(2026,11,8),date(2026,11,24)])
def test_actual_contract_shape_exact_dates_even_on_weekends(day):
    r=fx.quote(day,transport=transport());assert r['rate']=='310.125' and r['published_date']==str(day)
    assert r['classification']=='PUBLISHED_DAILY_SNAPSHOT' and not r['non_publication_verified']

@pytest.mark.parametrize('value',['NaN','Infinity','-1','0','100001','1.12345678901',None,True,{},'not a rate'])
def test_invalid_provider_rates_fail_closed(value):
    result=fx.quote(date(2026,11,6),transport=transport(change=lambda b:{**b,'usd':{'lkr':value}}))
    assert result['rate'] is None and result['error']

@pytest.mark.parametrize('code',[301,403,404,429,500])
def test_unexplained_failure_is_never_a_holiday_or_derived_rate(code):
    r=fx.quote(date(2026,11,7),transport=transport(status=code));assert r['rate'] is None and not r['non_publication_verified'] and r['classification']=='MISSING_UNKNOWN'


def test_wrong_date_and_oversized_response_are_rejected():
    assert fx.quote(date(2026,11,6),transport=transport(change=lambda b:{**b,'date':'2026-11-05'}))['rate'] is None
    assert fx.quote(date(2026,11,6),transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'x'*64001)))['rate'] is None


def seed_rates(v):
    with v.sessions() as db:
        _,oid=seed(db);db.get(O,oid).payment_status='PAID'
        for r in db.query(R):r.source_id='33'
        user=db.query(User).filter_by(role='ADMIN').first()
        for i in range(2):
            day=fx.today()-timedelta(days=i)
            db.add(Daily(account_id='act_123',level='ad',entity_id='33',ad_id='33',ad_name='SYNTHETIC FX ad',campaign_id='11',campaign_name='SYNTHETIC campaign',report_date=day,currency='USD',spend=10,source_start=day,source_stop=day,synced_at=datetime.utcnow()))
        db.commit();return user.id


def approve(v,enabled=False):
    status=v.client.get('/api/meta-intelligence/fx-sync').json()
    return post(v,'fx-sync/settings',{'version':status['configuration']['version'],'source':fx.SOURCE,'approved':True,'enabled':enabled,'automatic_recording':True,'policy':'EXACT','time':'08:00','confirmation':'APPROVE_COMMUNITY_INDICATIVE_SOURCE'})


def test_api_reviewed_preview_atomic_idempotence_manual_preservation(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');uid=seed_rates(v)
    original=fx.quote;monkeypatch.setattr(fx,'quote',lambda day,**kw:original(day,transport=transport()))
    assert v.client.post('/api/meta-intelligence/fx-sync/verify',json={}).status_code==403
    assert post(v,'fx-sync/verify',{'url':'http://127.0.0.1'}).status_code==422
    assert post(v,'fx-sync/verify',{}).json()['success']
    assert post(v,'fx-sync/verify',{}).status_code==429
    assert approve(v).status_code==200
    start=str(fx.today()-timedelta(days=1));end=str(fx.today());request={'from':start,'to':end}
    with v.sessions() as db:
        db.add(MetaFxRate(currency='USD',effective_date=fx.today(),rate=Decimal('309.5'),version=1,source='SYNTHETIC manual bank quote',reason='SYNTHETIC approved correction',actor_id=uid));db.commit()
        before=db.query(MetaReadinessEvidence).count();intents=db.query(MetaPurchaseIntent).count()
    preview=post(v,'fx-sync/preview',request);assert preview.status_code==200;data=preview.json()
    assert data['database_write_count']==0 and data['conflicts']==[end] and data['derived_rates']==[]
    with v.sessions() as db:assert db.query(MetaFxRate).count()==1 and db.query(MetaReadinessEvidence).count()==before
    assert post(v,'fx-sync/record',{**request,'digest':data['digest'],'confirmation':'wrong'}).status_code==422
    assert post(v,'fx-sync/record',{**request,'digest':'stale','confirmation':'RECORD_REVIEWED_EXACT_FX'}).status_code==409
    response=post(v,'fx-sync/record',{**request,'digest':data['digest'],'confirmation':'RECORD_REVIEWED_EXACT_FX'});assert response.status_code==200 and response.json()['saved']==1
    assert post(v,'fx-sync/record',{**request,'digest':data['digest'],'confirmation':'RECORD_REVIEWED_EXACT_FX'}).status_code==409
    repeat=post(v,'fx-sync/preview',request).json()
    assert post(v,'fx-sync/record',{**request,'digest':repeat['digest'],'confirmation':'RECORD_REVIEWED_EXACT_FX'}).json()['saved']==0
    with v.sessions() as db:
        assert db.query(MetaFxRate).count()==2 and db.query(MetaFxRate).filter_by(effective_date=fx.today()).one().rate==Decimal('309.5')
        assert db.query(MetaPurchaseIntent).count()==intents
    assert not settings.META_FX_AUTO_SYNC_ENABLED and not v.sends
    v.login('quick-staff');assert v.client.get('/api/meta-intelligence/fx-sync').status_code==403
    assert post(v,'fx-sync/preview',request).status_code==403


def test_settings_reject_calendar_invention_and_stale_versions(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    original=fx.quote;monkeypatch.setattr(fx,'quote',lambda day,**kw:original(day,transport=transport()))
    assert approve(v).status_code==409
    assert post(v,'fx-sync/verify',{}).status_code==200
    assert approve(v).status_code==200
    p={'version':v.client.get('/api/meta-intelligence/fx-sync').json()['configuration']['version'],'source':fx.SOURCE,'approved':True,'enabled':False,'automatic_recording':False,'policy':'PREVIOUS_PUBLISHED_BUSINESS_DAY','time':'08:00','confirmation':'APPROVE_COMMUNITY_INDICATIVE_SOURCE'}
    assert post(v,'fx-sync/settings',p).status_code==409
    assert post(v,'fx-sync/settings',{**p,'policy':'EXACT','time':'25:00'}).status_code==422
    assert post(v,'fx-sync/settings',{**p,'policy':'EXACT','version':0}).status_code==409
    assert post(v,'fx-sync/settings',{**p,'policy':'EXACT','source':'https://evil.test'}).status_code==422


def test_bounded_dates_and_disabled_worker_make_no_requests(monkeypatch):
    for a,b in [('2026-11-01','2026-12-05'),('bad','2026-12-05'),('2026-12-05','2026-11-06')]:
        with pytest.raises(HTTPException):fx.days(a,b)
    monkeypatch.setattr(settings,'META_FX_AUTO_SYNC_ENABLED',False)
    assert fx.scheduled_tick(lambda:pytest.fail('disabled worker accessed database'))=='DISABLED'


def test_live_source_artifact_is_distinct_from_mocked_fixtures():
    from pathlib import Path
    artifact=json.loads(Path('docs/meta-phase2f/source-evidence/historical-live-verification.json').read_text())
    assert artifact['actual_public_http_requests']==len(artifact['rows'])==30
    assert artifact['production_database_writes']==0
    assert all(r['source'].startswith(fx.ORIGIN) for r in artifact['rows'])
    assert all(not r['non_publication_verified'] for r in artifact['rows'])


def test_provider_retry_after_and_source_binding_invalidate_old_approval(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    r=fx.quote(date(2026,11,6),transport=httpx.MockTransport(lambda req:httpx.Response(429,headers={'Retry-After':'7200'})))
    assert r['rate'] is None and r['retry_after_seconds']==7200
    with v.sessions() as db:
        db.add(MetaIntelligencePolicy(id=1,version=1,data={'fx_sync':{'approved':True,'enabled':True,'automatic_recording':True,'source_binding':'old-contract'}}));db.commit()
        assert not fx.configuration(db)['approved'] and not fx.status(db)['effective_enabled']


def test_public_source_probe_cli_never_records_or_activates(monkeypatch,capsys):
    from scripts import verify_meta_fx_source_readonly as command
    original=fx.quote;monkeypatch.setattr(fx,'quote',lambda day:original(day,transport=transport()))
    monkeypatch.setattr('sys.argv',['verify','--date-from','2026-11-06','--date-to','2026-11-07'])
    assert command.main()==0
    data=json.loads(capsys.readouterr().out)
    assert data['database_write_count']==0 and not data['automatic_activation'] and data['public_get_attempts']==2


def test_shared_source_cache_prevents_duplicate_calls_and_honors_retry_after(monkeypatch):
    original=httpx.Client;calls=[]
    def send(req):calls.append(str(req.url));return httpx.Response(429,headers={'Retry-After':'7200'})
    monkeypatch.setattr(httpx,'Client',lambda **kw:original(**{**kw,'transport':httpx.MockTransport(send)}))
    fx._cache.clear()
    try:
        first=fx.quote(date(2026,11,6));second=fx.quote(date(2026,11,6),refresh=True)
        assert first==second and len(calls)==1
    finally:fx._cache.clear()
