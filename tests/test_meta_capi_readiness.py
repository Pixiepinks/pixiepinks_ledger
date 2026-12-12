"""Synthetic evidence; mocked contracts never prove live Meta acceptance."""
from datetime import datetime,timedelta
from types import SimpleNamespace
import json
import pytest
from fastapi import HTTPException
from test_meta_phase2 import configured,system,reminder,inbox,read_transport,CONFIG
from test_meta_intelligence import attach,pay
from models import User,SalesOrder,WhatsAppConversation,MarketingConsent,SalesPayment
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt,MetaReferralEvidence as Referral
from meta_phase2_models import MetaReadinessEvidence as Evidence
from settings import settings
import meta_phase2_service as phase2
import meta_capi_verification as verification
import meta_capi_readiness as service
import meta_conversions_client as contract

@pytest.fixture
def ready_purchase(configured,monkeypatch):
    v=configured
    config={**CONFIG,'page_id':'400','api_number':'+94700000000'}
    with v.sessions() as db:db.add(Policy(id=1,version=1,data=config));db.commit()
    attach(v);pay(v)
    return v

def user(v,db):return db.get(User,v.uid)
def policy_payload():
    return {'action':'policy','decision':'APPROVE','expected_id':0,'reference':'SYNTHETIC private compliance review ticket reference','notice':'SYNTHETIC applicable privacy notice reviewed and published','purpose':'SYNTHETIC limited messaging purchase measurement purpose','legal_basis':'SYNTHETIC reviewed legal basis and actual permission evidence','permission_requirement':'SYNTHETIC actual permission requirement and evidence process','opt_out_process':'SYNTHETIC separate data sharing withdrawal and opt out process','minimization':'SYNTHETIC only verified click purchase amount and account identity','policy_version':'synthetic-v1','expires_at':(datetime.utcnow()+timedelta(days=30)).isoformat(),'confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'}

def approve_local_reviews(v,db):
    phase2.import_api_evidence(db,user(v,db),verification.verify(phase2.config(db),transport=read_transport()))
    phase2.review(db,user(v,db),{'kind':'AD_ACCOUNT_ASSOCIATION','reference':'SYNTHETIC reviewed exact dataset and ad account association'})
    service.save_review(db,user(v,db),policy_payload());db.flush()
    p=service.preflight(db,v.order)
    service.save_review(db,user(v,db),{'action':'sharing','decision':'APPROVE','order_id':v.order,'expected_id':0,'reference':'SYNTHETIC exact customer permission evidence ticket review','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'})
    service.save_review(db,user(v,db),{'action':'ownership','decision':'CRM_WHATSAPP','order_id':v.order,'expected_id':0,'reference':'SYNTHETIC reviewed no external or previous purchase reporting','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE','not_previously_reported':True,'owner_version':p['owner_version'],'expected_binding':p['ownership_binding']});db.commit()


def mock_complete_contract(monkeypatch):
    monkeypatch.setattr(contract,'reviewed_contract',lambda:contract.Contract('synthetic-reviewed-contract',86400))
    monkeypatch.setattr(service,'controlled_method',lambda:'SYNTHETIC_MOCK_ONLY_NOT_A_REAL_META_METHOD')


def test_real_contract_unresolved_and_no_flags_can_make_it_complete(ready_purchase,monkeypatch):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);before=db.query(Intent).one().snapshot.copy()
        p=service.preflight(db,v.order)
        assert 'OFFICIAL_API_CONTRACT_UNVERIFIED' in p['blockers'] and not p['controlled_test_ready']
        assert p['purchase_value']=='3500.00' and p['payload_preview']['data'][0]['custom_data']['value']=='3500.00'
        output=json.dumps(p);assert 'private-click' not in output and 'Never transmit' not in output and settings.META_CONVERSIONS_ACCESS_TOKEN not in output
        assert db.query(Intent).one().snapshot==before and not db.new and not db.dirty
        with pytest.raises(HTTPException):service.prepare_one(db,user(v,db),{'order_id':v.order,'digest':p['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'})
        assert db.query(Evidence).filter_by(kind=service.AUTH).count()==0


def test_policy_approval_expiry_revocation_and_stale_versions(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);assert service.privacy_policy(db)['verified'] and service.sharing_status(db,db.get(SalesOrder,v.order))['verified']
        p=policy_payload()
        with pytest.raises(HTTPException):service.save_review(db,user(v,db),p)
        current=service.privacy_policy(db)['evidence_id']
        service.save_review(db,user(v,db),{'action':'policy','decision':'REVOKE','expected_id':current,'reference':'SYNTHETIC policy approval revoked by authorized administrator','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
        assert not service.privacy_policy(db)['verified'] and not service.sharing_status(db,db.get(SalesOrder,v.order))['verified']
        assert db.query(Evidence).filter_by(kind=service.POLICY).count()==2

@pytest.mark.parametrize('scenario',['opt_out','marketing_optin_only','unsigned','wrong_waba','non_api','association','financial','future','accepted','uncertain','currency','shopify','pos','external'])
def test_individual_candidate_blockers_preserve_finance_and_no_sends(ready_purchase,monkeypatch,scenario):
    v=ready_purchase;mock_complete_contract(monkeypatch)
    with v.sessions() as db:
        approve_local_reviews(v,db);order=db.get(SalesOrder,v.order);intent=db.query(Intent).one();click=db.query(Referral).one()
        if scenario=='opt_out':db.get(WhatsAppConversation,v.conversation).ad_flow_opted_out=True
        if scenario=='marketing_optin_only':
            current=service.scope_review(db,service.SHARING,order);service.save_review(db,user(v,db),{'action':'sharing','decision':'REVOKE','order_id':v.order,'expected_id':current.id,'reference':'SYNTHETIC no CAPI permission despite unrelated marketing opt in','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'})
        if scenario=='unsigned':
            from meta_intelligence_models import MetaOpportunityAttribution
            db.get(MetaOpportunityAttribution,v.op).last_referral_id=None
        if scenario=='wrong_waba':
            # Rebind config, never forge or modify immutable signed evidence.
            cfg=db.get(Policy,1);cfg.data={**cfg.data,'waba_id':'999'}
        if scenario=='non_api':phase2.save_destination(db,user(v,db),{'account_id':'123','ad_id':'12345','channel':'WHATSAPP_NON_API','version':0,'reason':'SYNTHETIC reviewed non API destination'})
        if scenario=='association':
            from sales_pipeline_models import SalesOpportunity
            op=db.get(SalesOpportunity,v.op);op.data={**op.data,'order_id':None}
        if scenario=='financial':order.payment_status='UNPAID'
        if scenario=='future':intent.event_time=datetime.utcnow()+timedelta(days=1)
        if scenario=='accepted':intent.status='ACCEPTED_BY_API'
        if scenario=='uncertain':intent.status='REQUIRES_RECONCILIATION'
        if scenario=='currency':order.currency='USD'
        if scenario=='shopify':order.shopify_order_id='gid://shopify/Order/synthetic'
        if scenario=='pos':order.sales_channel='POS'
        if scenario=='external':order.sales_channel='EXTERNAL'
        db.commit();p=service.preflight(db,v.order)
        assert p['blockers'] and not p['eligible_for_preflight'] and not p['controlled_test_ready']
        assert db.query(SalesPayment).count()==1 and db.query(Attempt).count()==0
    assert not v.sends


def test_single_preparation_fresh_digest_and_no_outbox_enqueue(ready_purchase,monkeypatch):
    v=ready_purchase;mock_complete_contract(monkeypatch)
    with v.sessions() as db:
        approve_local_reviews(v,db);p=service.preflight(db,v.order)
        assert p['eligible_for_preflight'],p['blockers'];assert p['controlled_test_ready']
        assert service.workspace(db)['controlled_test_ready'] and not service.workspace(db)['live_ready']
        before=db.query(Intent).one().status
        for invalid in [{'order_ids':[v.order],'digest':p['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'},{'order_id':v.order,'digest':'stale','confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'}]:
            with pytest.raises(HTTPException):service.prepare_one(db,user(v,db),invalid)
        row=service.prepare_one(db,user(v,db),{'order_id':v.order,'digest':p['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'});db.commit()
        assert row.data['transmission_authorized'] is False and db.query(Intent).one().status==before and db.query(Attempt).count()==0
        with pytest.raises(HTTPException):service.prepare_one(db,user(v,db),{'order_id':v.order,'digest':p['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'})
    assert not v.sends


def test_admin_csrf_and_public_preflight_never_authorizes_sending(ready_purchase):
    v=ready_purchase
    assert v.client.get('/api/meta-intelligence/capi-readiness').status_code==200
    response=v.client.get('/api/meta-intelligence/purchase-preflight/'+str(v.order));assert response.status_code==200
    assert 'private-click' not in response.text and response.json()['database_write_count']==0
    assert v.client.post('/api/meta-intelligence/capi-readiness/review',json=policy_payload()).status_code==403
    response=v.client.post('/api/meta-intelligence/prepare-one-purchase',json={'order_id':v.order,'digest':response.json()['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'},headers={'X-CSRF-Token':v.csrf});assert response.status_code==409
    v.login('quick-staff');assert v.client.get('/api/meta-intelligence/capi-readiness').status_code==403
    assert v.client.get('/api/meta-intelligence/purchase-preflight/'+str(v.order)).status_code==403

@pytest.mark.parametrize('change',['expiry','asset_change','policy_revoked','sharing_revoked','admin_disabled','policy_unknown_field','secret','expired_event'])
def test_evidence_cannot_be_reused_after_material_change(ready_purchase,monkeypatch,change):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db)
        if change=='expiry':monkeypatch.setattr(service,'now',lambda:datetime.utcnow()+timedelta(days=31))
        if change=='asset_change':
            p=db.get(Policy,1);p.data={**p.data,'dataset_id':'999'};db.commit()
        if change=='policy_revoked':
            service.save_review(db,user(v,db),{'action':'policy','decision':'REVOKE','expected_id':service.privacy_policy(db)['evidence_id'],'reference':'SYNTHETIC revoked actual data sharing privacy approval evidence','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
        if change=='sharing_revoked':
            service.save_review(db,user(v,db),{'action':'sharing','decision':'REVOKE','order_id':v.order,'expected_id':service.sharing_status(db,db.get(SalesOrder,v.order))['evidence_id'],'reference':'SYNTHETIC exact customer sharing permission revoked evidence','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
        if change=='admin_disabled':user(v,db).is_active=False;db.commit()
        if change in {'policy_unknown_field','secret'}:
            p=policy_payload();p['expected_id']=service.privacy_policy(db)['evidence_id']
            if change=='policy_unknown_field':p['accept_contract_anyway']=True
            else:p['reference']='SYNTHETIC unsafe credential '+settings.META_CONVERSIONS_ACCESS_TOKEN
            with pytest.raises(HTTPException):service.save_review(db,user(v,db),p)
            return
        if change=='expired_event':monkeypatch.setattr(service,'now',lambda:datetime.utcnow()+timedelta(days=8))
        p=service.preflight(db,v.order);assert not p['eligible_for_preflight']
        if change=='expired_event':assert 'EXPIRED_PURCHASE_EVENT' in p['blockers']
        else:assert not p['privacy']['verified']


def test_revocation_cannot_resurrect_on_restoring_old_configuration(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);cfg=dict(db.get(Policy,1).data)
        db.get(Policy,1).data={**cfg,'dataset_id':'999'};db.commit()
        service.save_review(db,user(v,db),{'action':'policy','decision':'REVOKE','expected_id':service.privacy_policy(db)['evidence_id'],'reference':'SYNTHETIC global privacy policy approval expressly revoked','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
        db.get(Policy,1).data=cfg;db.commit();assert not service.privacy_policy(db)['verified']


def test_customer_withdrawal_survives_config_change_and_renewal_requires_fresh_grant(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);order=db.get(SalesOrder,v.order)
        common={'action':'customer-sharing','order_id':v.order,'confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE','reference':'SYNTHETIC verified canonical customer withdrawal evidence'}
        row=service.save_review(db,user(v,db),{**common,'expected_id':0,'decision':'OPT_OUT'});db.commit()
        assert 'CUSTOMER_CAPI_OPTED_OUT' in service.preflight(db,v.order)['blockers']
        cfg=db.get(Policy,1);original=dict(cfg.data);cfg.data={**original,'dataset_id':'999'};db.commit();assert service.customer_restriction(db,order).id==row.id
        cfg.data=original;db.commit()
        service.save_review(db,user(v,db),{**common,'expected_id':row.id,'decision':'REOPEN_REVIEW'});db.commit()
        assert not service.sharing_status(db,order)['verified']  # No resurrected grant.


def test_legacy_privacy_reference_is_retained_but_never_capi_permission(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        phase2.review(db,user(v,db),{'kind':'PRIVACY_DATA_SHARING','reference':'SYNTHETIC retained legacy privacy document reference only'});db.commit()
        assert not phase2.readiness(db)['privacy']['verified'] and not service.sharing_status(db,db.get(SalesOrder,v.order))['verified']
    assert v.client.get('/api/meta-intelligence/capi-readiness/history').status_code==200


def test_worker_still_blocks_customer_withdrawal_with_live_flags_enabled_in_mock(ready_purchase,monkeypatch):
    import meta_conversions_worker as worker
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db)
        service.save_review(db,user(v,db),{'action':'customer-sharing','order_id':v.order,'decision':'OPT_OUT','expected_id':0,'confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE','reference':'SYNTHETIC customer withdrew all CAPI data sharing permission'});db.commit()
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True)
    assert worker.tick(v.sessions,lambda *args:pytest.fail('Withdrawn customer must never reach transport'))
    with v.sessions() as db:assert db.query(Attempt).count()==0 and db.query(Intent).one().status=='BLOCKED_CONFIGURATION'


def test_verified_submission_window_is_not_click_attribution_and_fields_stay_minimal(ready_purchase):
    v=ready_purchase
    assert contract.SUBMISSION_WINDOW_SECONDS==604800 and contract.reviewed_contract() is None
    evidence=service.contract_evidence();assert 'seven days' in evidence['guide_supported_claims']['timestamp']
    assert 'used for targeting and ads measurement' in evidence['test_event_measurement_effect']
    with v.sessions() as db:
        p=service.preflight(db,v.order);event=p['payload_preview']['data'][0]
        assert set(event)=={'event_name','event_time','action_source','messaging_channel','user_data','custom_data'}
        assert set(event['user_data'])=={'whatsapp_business_account_id','ctwa_clid'}
        assert event['user_data']['ctwa_clid']=='[masked]' and set(event['custom_data'])=={'currency','value'}


def test_private_click_replacement_invalidates_masked_preflight_digest(ready_purchase,monkeypatch):
    from meta_intelligence_models import MetaOpportunityAttribution
    v=ready_purchase;mock_complete_contract(monkeypatch)
    with v.sessions() as db:approve_local_reviews(v,db);old=service.preflight(db,v.order)
    eid=attach(v,click='private-click-rotated',offset=1)
    with v.sessions() as db:
        db.get(MetaOpportunityAttribution,v.op).last_referral_id=eid;db.commit();fresh=service.preflight(db,v.order)
        assert fresh['payload_preview']==old['payload_preview'] and fresh['digest']!=old['digest']
        with pytest.raises(HTTPException):service.prepare_one(db,user(v,db),{'order_id':v.order,'digest':old['digest'],'confirmation':'PREPARE_ONE_PURCHASE_NOT_SEND'})
        assert 'private-click-rotated' not in json.dumps(fresh)


def test_disabled_worker_never_replaces_original_purchase_amount(ready_purchase):
    import meta_conversions_worker as worker
    v=ready_purchase
    with v.sessions() as db:
        row=db.query(Intent).one();row.snapshot={**row.snapshot,'value':'3400.00'};db.commit()
    assert worker.tick(v.sessions,lambda *args:pytest.fail('No transport allowed'))
    with v.sessions() as db:
        row=db.query(Intent).one();assert row.snapshot['value']=='3400.00' and row.reason=='ORIGINAL_FINANCIAL_SNAPSHOT_CHANGED_OR_UNAVAILABLE'
        assert row.status=='SUPPRESSED' and db.query(Attempt).count()==0


def test_legacy_agreement_is_retained_but_first_purchase_requires_v2(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);order=db.get(SalesOrder,v.order)
        legacy=Evidence(kind=service.SHARING,binding=service.scope_binding(db,order),actor_id=v.uid,data={'order_id':order.id,'decision':'APPROVE'})
        db.add(legacy);db.commit()
        assert service.sharing_status(db,order)['verified']
        result=service.preflight(db,order.id)
        assert 'V2_CUSTOMER_PERMISSION_REQUIRED' in result['blockers'] and not result['live_ready']
        assert legacy.data=={'order_id':order.id,'decision':'APPROVE'}
    assert not v.sends
