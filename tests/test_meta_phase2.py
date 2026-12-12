from datetime import datetime,timedelta,date,timezone
from decimal import Decimal
from types import SimpleNamespace as N
import json
import pytest,httpx
from test_meta_intelligence import system,reminder,inbox,attach,pay
from settings import settings
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaPurchaseIntent as Intent
from meta_phase2_models import MetaReadinessEvidence,MetaFxRate
from models import User,SalesOrder
import meta_phase2_service as service
import meta_capi_verification as verification
import meta_conversions_client as capi
import meta_intelligence_report as report

CONFIG={'app_id':'100','business_id':'200','waba_id':'90001','phone_id':'80001','account_id':'123','dataset_id':'300'}
@pytest.fixture
def configured(system,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','dedicated-test-token-DO-NOT-PRINT')
    monkeypatch.setattr(settings,'META_CONVERSIONS_GRAPH_API_VERSION','v27.0')
    with system.sessions() as db:db.get(Policy,1) if False else None
    return system

def read_transport(change=None):
    def handler(request):
        assert request.method=='GET' and request.url.host=='graph.facebook.com'
        assert request.headers['Authorization']=='Bearer dedicated-test-token-DO-NOT-PRINT'
        path=request.url.path
        if path.endswith('/me/permissions'):body={'data':[{'permission':p,'status':'granted'} for p in verification.REQUIRED]}
        elif path.endswith('/dataset'):body={'data':[{'id':'300'}]}
        elif path.endswith('/phone_numbers'):body={'data':[{'id':'80001','display_phone_number':'+94 70 000 0000'}]}
        else:body={'id':'300'}
        if change:body=change(path,body)
        return httpx.Response(200,json=body)
    return httpx.MockTransport(handler)

def test_dedicated_verification_binding_and_no_writes(configured,monkeypatch):
    v=configured
    result=verification.verify(CONFIG,transport=read_transport())
    assert result['evidence']['database_write_count']==0 and result['evidence']['external_api_requests']==4
    assert 'dedicated-test-token' not in json.dumps(result)
    assert verification.valid_artifact(result,CONFIG)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','rotated-private-token')
    assert not verification.valid_artifact(result,CONFIG)
    assert not verification.valid_artifact(result,{**CONFIG,'dataset_id':'301'})

@pytest.mark.parametrize('kind',['dataset','phone','permissions','malformed'])
def test_association_and_permission_mismatch_blocks(configured,kind):
    def change(path,body):
        if kind=='dataset' and path.endswith('/dataset'):return {'data':[{'id':'999'}]}
        if kind=='phone' and path.endswith('/phone_numbers'):return {'data':[{'id':'999'}]}
        if kind=='permissions' and path.endswith('/permissions'):return {'data':[]}
        if kind=='malformed' and path.endswith('/dataset'):return {'data':['bad']}
        return body
    with pytest.raises(verification.VerificationError):verification.verify(CONFIG,transport=read_transport(change))


def test_no_dedicated_token_never_falls_back(configured,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','')
    assert settings.META_WHATSAPP_ACCESS_TOKEN
    with pytest.raises(verification.VerificationError,match='DEDICATED'):verification.verify(CONFIG,transport=httpx.MockTransport(lambda r:pytest.fail('fallback used')))

@pytest.mark.parametrize('version',['v26.0','v28.0','https://evil.test'])
def test_version_isolated(configured,monkeypatch,version):
    original=settings.META_GRAPH_API_VERSION;monkeypatch.setattr(settings,'META_CONVERSIONS_GRAPH_API_VERSION',version)
    with pytest.raises(verification.VerificationError):verification.verify(CONFIG,transport=read_transport())
    assert settings.META_GRAPH_API_VERSION==original


def purchase():return N(id='stable-internal-id',event_time=datetime.utcnow()-timedelta(seconds=15)),{'order_id':1,'waba_id':'90001','phone_id':'80001','currency':'LKR','value':'35100.10','ctwa_clid':'actual-synthetic-click','reference':'PP-000010'}
CONTRACT=capi.Contract('a'*64,86400)

def test_exact_numeric_wire_payload_and_token_isolation(configured,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    intent,snapshot=purchase();calls=[]
    def send(r):
        calls.append(r)
        assert r.url.path=='/v27.0/300/events'
        assert r.headers['Authorization']=='Bearer dedicated-test-token-DO-NOT-PRINT'
        body=json.loads(r.content,parse_float=Decimal);event=body['data'][0]
        assert event['custom_data']['value']==Decimal('35100.10') and b'"value":35100.10' in r.content
        assert event['user_data']=={'whatsapp_business_account_id':'90001','ctwa_clid':'actual-synthetic-click'}
        assert not {'event_id','partner_agent','page_id','order_id'}&event.keys()
        return httpx.Response(200,json={'events_received':1,'fbtrace_id':'SafeTrace_123'})
    result=capi.Client(CONFIG,transport=httpx.MockTransport(send),contract=CONTRACT).submit(intent,snapshot)
    assert result.code=='ACCEPTED' and result.trace_id=='SafeTrace_123' and len(calls)==1

@pytest.mark.parametrize('status,data,expected',[(429,{'error':{'code':4}},'RATE_LIMIT'),(400,{'error':{'code':190,'message':'secret'}},'TOKEN_EXPIRED'),(403,{'error':{'code':10}},'PERMISSION_DENIED'),(400,{'error':{'code':100}},'INVALID_PAYLOAD'),(500,{'error':{'code':1}},'UNCERTAIN'),(200,{'events_received':0},'UNCERTAIN')])
def test_transport_outcomes(configured,monkeypatch,status,data,expected):
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    intent,snapshot=purchase()
    outcome=capi.Client(CONFIG,transport=httpx.MockTransport(lambda r:httpx.Response(status,json=data)),contract=CONTRACT).submit(intent,snapshot)
    assert outcome.code==expected and 'secret' not in repr(outcome)


def test_timeout_uncertain_and_live_kill_switch(configured,monkeypatch):
    intent,snapshot=purchase()
    def timeout(r):raise httpx.ReadTimeout('private-token')
    client=capi.Client(CONFIG,transport=httpx.MockTransport(timeout),contract=CONTRACT)
    assert client.submit(intent,snapshot).code=='LIVE_SEND_DISABLED'
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    assert client.submit(intent,snapshot).code=='UNCERTAIN'

@pytest.mark.parametrize('offset,reason',[(1,'FUTURE'),(-86401,'EXPIRED')])
def test_contract_window_not_one_second(configured,offset,reason):
    intent,snapshot=purchase();intent.event_time=datetime.utcnow()+timedelta(seconds=offset)
    with pytest.raises(capi.CapiError,match=reason):capi.payload(intent,snapshot,contract=CONTRACT)
    intent.event_time=datetime.utcnow()-timedelta(seconds=120)
    assert capi.payload(intent,snapshot,contract=CONTRACT)['data'][0]['event_name']=='Purchase'


def test_missing_official_source_and_test_support_remain_blocked(configured,monkeypatch):
    intent,snapshot=purchase();monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    assert capi.reviewed_contract() is None
    with pytest.raises(capi.CapiError,match='UNVERIFIED'):capi.Client(CONFIG,transport=httpx.MockTransport(lambda r:pytest.fail('unverified sent'))).submit(intent,snapshot)
    with pytest.raises(capi.CapiError,match='TEST_CODE'):capi.payload(intent,snapshot,contract=CONTRACT,test_code='TEST123')


def test_fx_historical_versions_missing_and_rounding(configured,monkeypatch):
    v=configured;monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');attach(v);pay(v)
    from meta_ads_models import MetaAdsDaily
    today=date.today()
    with v.sessions() as db:
        db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='12345',ad_id='12345',report_date=today,currency='USD',spend=Decimal('10.1234'),source_start=today,source_stop=today,synced_at=datetime.utcnow()));db.commit()
        before=report.report(db);assert before['kpis']['spend'] is None and before['kpis']['spend_usd']=='10.1234'
        user=db.get(User,v.uid);service.save_fx(db,user,{'date':str(today),'rate':'300.1234567890','version':0,'source':'Synthetic reviewed historical statement reference','reason':'Synthetic exact effective date review'});db.commit()
        after=report.report(db);assert after['kpis']['spend']=='3038.27' and after['kpis']['roas'] is not None
        assert after['fx']['sources'][0]['rate']=='300.1234567890'
        with pytest.raises(Exception):service.save_fx(db,user,{'date':str(today),'rate':'301','version':0,'source':'Synthetic review','reason':'Synthetic review'})


def test_reviewed_non_api_ads_are_not_zero_sales(configured,monkeypatch):
    from meta_ads_models import MetaAdsDaily
    v=configured;monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    with v.sessions() as db:
        db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='999',ad_id='999',report_date=date.today(),currency='USD',spend=10,source_start=date.today(),source_stop=date.today(),synced_at=datetime.utcnow()))
        service.save_destination(db,db.get(User,v.uid),{'account_id':'123','ad_id':'999','version':0,'channel':'WHATSAPP_NON_API','reason':'Synthetic reviewed non-API phone destination evidence'})
        db.commit();data=report.report(db,channel='WHATSAPP_NON_API')
        assert data['rows'][0]['inquiries'] is None and data['rows'][0]['paid_orders'] is None and data['rows'][0]['revenue'] is None
        assert data['rows'][0]['spend_usd']=='10.0000'
        assert report.report(db,tracking='tracked')['total']==0


def test_signed_evidence_import_requires_current_binding_and_privacy(configured):
    v=configured
    with v.sessions() as db:
        db.add(Policy(id=1,version=1,data=CONFIG));db.commit()
        artifact=verification.verify(CONFIG,transport=read_transport())
        user=db.get(User,v.uid);service.import_api_evidence(db,user,artifact);db.commit()
        state=service.readiness(db)
        assert state['api_verified'] and not state['live_ready'] and 'OFFICIAL_API_CONTRACT_UNVERIFIED' in state['blockers']
        assert 'DATASET_WABA_ASSOCIATION_UNVERIFIED' not in state['blockers']
        db.get(Policy,1).data={**CONFIG,'phone_id':'999'};db.commit();assert not service.readiness(db)['api_verified']


def test_ownership_is_exact_and_invalidates_on_mirroring_change(configured):
    v=configured
    with v.sessions() as db:
        db.add(Policy(id=1,version=1,data=CONFIG));db.commit()
        user=db.get(User,v.uid);order=db.get(SalesOrder,v.order)
        assert service.ownership(db,order)=='UNVERIFIED'
        service.save_ownership(db,user,{'order_id':order.id,'decision':'CRM_WHATSAPP','version':0,'evidence':'Synthetic reviewed merchant Facebook channel evidence excluding this exact order'})
        db.commit();assert service.ownership(db,order)=='CRM_WHATSAPP'
        order.shopify_order_id='gid://shopify/Order/999';db.commit();assert service.ownership(db,order)=='UNVERIFIED'


def test_worker_respects_full_window(configured,monkeypatch):
    import meta_conversions_worker as worker
    v=configured;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(worker,'verified_configuration',lambda *a:True);monkeypatch.setattr(capi,'DOCUMENTATION_VERIFIED',True);monkeypatch.setattr(capi,'SUBMISSION_WINDOW_SECONDS',86400)
    with v.sessions() as db:db.query(Intent).one().event_time=datetime.utcnow()-timedelta(seconds=120);db.commit()
    assert worker.tick(v.sessions,lambda *a:'ACCEPTED')
    with v.sessions() as db:assert db.query(Intent).one().status=='ACCEPTED_BY_API'


def test_short_and_legacy_shopify_origin_references():
    from shopify_order_lifecycle_service import _ledger_references
    for ref in ['PP-000123','SO-20261201-ABCDEF12']:
        assert _ledger_references({'tags':'ledger-'+ref,'note':'PixiePinks Ledger order '+ref,'note_attributes':[{'name':'PixiePinks Ledger Order','value':ref}]})=={ref}


def test_api_number_and_expired_verification_are_not_green(configured):
    with pytest.raises(verification.VerificationError,match='NUMBER_MISMATCH'):
        verification.verify({**CONFIG,'api_number':'+94701111111'},transport=read_transport())
    data=verification.verify(CONFIG,transport=read_transport())
    assert not verification.valid_artifact(data,CONFIG,now=datetime.utcnow()+timedelta(days=2))


def test_provider_trace_cannot_echo_credentials_or_click(configured,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    intent,snapshot=purchase()
    for trace in ['dedicated-test-token-DO-NOT-PRINT','actual-synthetic-click']:
        value=capi.Client(CONFIG,contract=CONTRACT,transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'events_received':1,'fbtrace_id':trace}))).submit(intent,snapshot)
        assert value.trace_id is None


def test_partial_fx_coverage_never_shows_partial_spend_as_complete(configured,monkeypatch):
    from meta_ads_models import MetaAdsDaily
    v=configured;monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');today=date.today()
    with v.sessions() as db:
        for day in [today,today-timedelta(days=1)]:
            db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='12345',ad_id='12345',report_date=day,currency='USD',spend=10,source_start=day,source_stop=day,synced_at=datetime.utcnow()))
        service.save_fx(db,db.get(User,v.uid),{'date':str(today),'rate':'300','version':0,'source':'Synthetic exact effective date publication','reason':'Reviewed the supplied synthetic source'})
        db.commit();data=report.report(db)
        assert data['kpis']['spend_usd']=='20.0000' and data['kpis']['spend'] is None and data['kpis']['roas'] is None
        assert data['fx']['missing_dates']==[str(today-timedelta(days=1))]


def test_adapter_rejects_wrong_order_even_with_mock_reviewed_contract(configured,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    intent,snapshot=purchase();snapshot['order_id']=configured.order+1
    outcome=capi.Client(CONFIG,contract=CONTRACT,transport=httpx.MockTransport(lambda r:pytest.fail('Different order sent'))).submit(intent,snapshot)
    assert outcome.code=='ACTIVATION_SCOPE_BLOCKED'
