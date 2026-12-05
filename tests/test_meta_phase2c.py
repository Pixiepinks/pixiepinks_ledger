import json
from datetime import datetime,timedelta
import httpx,pytest
from test_meta_phase2 import configured,system,reminder,inbox,CONFIG,read_transport
from test_meta_intelligence import post,attach,pay
from models import User
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaPurchaseIntent
from meta_phase2_models import MetaReadinessEvidence as Evidence
from settings import settings
import meta_operations as ops
import meta_capi_verification as verification

@pytest.fixture
def operations(configured):
    v=configured
    with v.sessions() as db:db.add(Policy(id=1,version=1,data=CONFIG));db.commit()
    return v

def test_one_click_records_evidence_without_event_submission(operations,monkeypatch):
    v=operations;original=verification.verify
    monkeypatch.setattr(verification,'verify',lambda config,**kwargs:original(config,transport=read_transport()))
    assert v.client.post('/api/meta-intelligence/connection-verify').status_code==403
    result=post(v,'connection-verify',{})
    assert result.status_code==200 and result.json()['status']=='VERIFIED'
    assert result.json()['external_api_requests']==4
    state=v.client.get('/api/meta-intelligence/settings').json()
    assert state['api_verified'] and not state['live_ready'] and not state['live_enabled']
    assert post(v,'connection-verify',{}).status_code==429
    with v.sessions() as db:
        assert db.query(Evidence).filter_by(kind='API_VERIFICATION').count()==1
        assert db.query(MetaPurchaseIntent).count()==0
    assert not v.sends

def test_failure_sanitized_and_health_alert(operations,monkeypatch):
    v=operations
    def fail(config,**kwargs):raise verification.VerificationError('DEDICATED_TOKEN_EXPIRED_OR_INVALID',1,[{'stage':'token_permissions','success':False}])
    monkeypatch.setattr(verification,'verify',fail)
    r=post(v,'connection-verify',{});assert r.json()['status']=='UNVERIFIED'
    h=v.client.get('/api/meta-intelligence/operations').json()['health'];assert h['alert']=='VERIFICATION_FAILED'
    assert 'dedicated-test-token' not in json.dumps(h)

def test_schedule_default_off_and_admin_config_bounds(operations):
    v=operations
    assert ops.scheduled_tick(v.sessions)=='DISABLED'
    assert post(v,'verification-schedule',{'version':1,'enabled':True,'interval_hours':1}).status_code==422
    assert post(v,'verification-schedule',{'version':1,'enabled':True,'interval_hours':12}).status_code==200
    assert not v.client.get('/api/meta-intelligence/operations').json()['health']['automation']['enabled']
    assert post(v,'verification-schedule',{'version':1,'enabled':True,'interval_hours':12}).status_code==409
    v.login('quick-staff');assert post(v,'connection-verify',{}).status_code==403

def test_local_diagnostics_never_authorize_or_mutate(operations):
    v=operations;attach(v);pay(v)
    with v.sessions() as db:
        before=db.query(MetaPurchaseIntent).count()
        result=ops.ownership_diagnostic(db);referrals=ops.referral_diagnostic(db)
        assert result['rows'] and all('ADMIN_REVIEW_REQUIRED' in r['classifications'] for r in result['rows'])
        assert result['bulk_approval_enabled'] is False
        assert 'private-click' not in json.dumps(result)+json.dumps(referrals)
        assert referrals['referral_records']==1
        assert not db.new and not db.dirty and db.query(MetaPurchaseIntent).count()==before

def test_binding_change_invalidates_operations_health(operations):
    v=operations
    with v.sessions() as db:
        ops.verify_and_record(db,db.get(User,v.uid),transport=read_transport())
        p=db.get(Policy,1);p.data={**p.data,'page_id':'999'};db.commit()
        assert ops.health(db)['alert']=='VERIFICATION_STALE'

def test_mandatory_failure_invalidates_previously_verified_api(operations):
    v=operations
    with v.sessions() as db:
        ops.verify_and_record(db,db.get(User,v.uid),transport=read_transport())
        # The failed refresh represents a later worker attempt (cooldown bypassed only in test).
        prior=db.query(Evidence).filter_by(kind='API_VERIFICATION').one()
        # Immutable evidence is never edited; monkeypatch clock is unnecessary for
        # scheduled refresh because configuration changes invalidate its binding.
        p=db.get(Policy,1);p.data={**p.data,'page_id':'999'};db.commit()
        def failure(r):return httpx.Response(400,json={'error':{'code':190,'message':'DO_NOT_EXPOSE'}})
        ops.verify_and_record(db,db.get(User,v.uid),transport=httpx.MockTransport(failure))
        assert ops.health(db)['alert']=='VERIFICATION_FAILED'
        import meta_phase2_service
        assert not meta_phase2_service.readiness(db)['api_verified']
        assert 'DO_NOT_EXPOSE' not in json.dumps(ops.health(db))


def test_schedule_does_not_enable_live_or_historical_flags(operations,monkeypatch):
    v=operations
    monkeypatch.setattr(settings,'META_CAPI_AUTO_VERIFY_ENABLED',True)
    assert post(v,'verification-schedule',{'version':1,'enabled':True,'interval_hours':12}).status_code==200
    assert not settings.META_CONVERSIONS_LIVE_SEND_ENABLED and not settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED
    with v.sessions() as db:
        assert ops.verify_and_record(db,scheduled=True)['status']=='POSTGRESQL_REQUIRED'

def test_destination_review_conflict_is_proposed_never_overwritten(operations):
    from meta_phase2_service import save_destination
    v=operations;attach(v)
    with v.sessions() as db:
        config=db.get(Policy,1);config.data={**config.data,'account_id':'123'};db.commit()
        save_destination(db,db.get(User,v.uid),{'account_id':'123','ad_id':'12345','channel':'WEBSITE','version':0,'reason':'Synthetic administrator reviewed destination evidence'});db.commit()
        import os
        old=os.environ.get('META_ADS_ACCOUNT_ID');os.environ['META_ADS_ACCOUNT_ID']='123'
        try:
            rows=ops.destination_diagnostic(db)['rows'];row=next(r for r in rows if r['ad_id']=='12345')
            assert row['conflict'] and row['reviewed_destination']=='WEBSITE' and row['proposed_destination']=='WEBSITE'
            assert row['api_metadata_verified'] is False and not db.new and not db.dirty
        finally:
            if old is None:os.environ.pop('META_ADS_ACCOUNT_ID',None)
            else:os.environ['META_ADS_ACCOUNT_ID']=old

def test_weekend_fx_does_not_silently_carry_forward():
    from datetime import date
    from decimal import Decimal
    from types import SimpleNamespace
    import meta_phase2_service as phase2
    saturday=date(2026,11,28);friday=date(2026,11,27)
    fact=SimpleNamespace(currency='USD',spend=Decimal('10.01'),report_date=saturday)
    assert phase2.converted(fact,{friday:SimpleNamespace(rate=Decimal('315.12'))}) is None
    assert phase2.converted(fact,{saturday:SimpleNamespace(rate=Decimal('315.12'))})==Decimal('3154.35')


def test_reviewed_mixed_destination_is_not_automatic_api_provenance(operations):
    import meta_phase2_service as phase2
    v=operations
    with v.sessions() as db:
        phase2.save_destination(db,db.get(User,v.uid),{'account_id':'123','ad_id':'88','channel':'MIXED','version':0,'reason':'Synthetic actual reviewed mixed destination evidence'})
        db.commit();assert phase2.destination_map(db,'act_123')['88'].channel=='MIXED'

def test_ownership_date_filters_use_colombo_day(operations):
    from models import SalesOrder
    v=operations
    with v.sessions() as db:
        db.get(SalesOrder,v.order).created_at=datetime(2026,11,27,20,0);db.commit()
        assert ops.ownership_diagnostic(db,date_from='2026-11-28',date_to='2026-11-28')['total']==1
        assert ops.ownership_diagnostic(db,date_from='2026-11-27',date_to='2026-11-27')['total']==0

def test_shopify_sync_and_pos_do_not_prove_reporting_ownership(operations):
    from models import SalesOrder
    v=operations;attach(v);pay(v)
    with v.sessions() as db:
        o=db.get(SalesOrder,v.order);o.shopify_order_id='111';o.shopify_sync_status='SYNCED';db.commit()
        before=db.query(MetaPurchaseIntent).count()
        row=ops.ownership_diagnostic(db)['rows'][0]
        assert 'POSSIBLE_DUPLICATE_REPORTING' in row['classifications']
        assert row['ownership']=='UNVERIFIED' and row['shopify_reporting_evidence']=='UNAVAILABLE_IN_LOCAL_MIRROR'
        o.sales_channel='POS';db.commit()
        row=ops.ownership_diagnostic(db)['rows'][0]
        assert 'NON_WHATSAPP_ORDER' in row['classifications'] and 'CRM_WHATSAPP_CANDIDATE' not in row['classifications']
        assert db.query(MetaPurchaseIntent).count()==before and not db.new and not db.dirty

def test_verification_worker_failure_does_not_stop_existing_outbox(monkeypatch):
    import meta_intelligence_worker,meta_conversions_worker
    called=[]
    monkeypatch.setattr(ops,'scheduled_tick',lambda *a:(_ for _ in ()).throw(RuntimeError('synthetic unavailable')))
    monkeypatch.setattr(meta_conversions_worker,'tick',lambda *a:called.append('existing-outbox'))
    monkeypatch.setattr(settings,'META_MARKETING_API_ENABLED',False)
    meta_intelligence_worker.tick(None)
    assert called==['existing-outbox']

def test_order_review_rejects_stale_mirroring_context(operations):
    from models import SalesOrder
    import meta_phase2_service as phase2
    from fastapi import HTTPException
    v=operations
    with v.sessions() as db:
        row=ops.ownership_diagnostic(db)['rows'][0]
        db.get(SalesOrder,v.order).shopify_order_id='222';db.commit()
        with pytest.raises(HTTPException) as caught:
            phase2.save_ownership(db,db.get(User,v.uid),{'order_id':v.order,'decision':'CRM_WHATSAPP','version':0,'expected_binding':row['review_binding'],'evidence':'Synthetic administrator evidence for exact historical context'})
        assert caught.value.status_code==409
        assert not db.new
