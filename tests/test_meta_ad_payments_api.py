from decimal import Decimal
from datetime import timedelta
from uuid import uuid4
from test_meta_ad_payments import ledger,configured,system,reminder,inbox,payment
from test_meta_intelligence import post
from meta_ad_payments_models import AdPayment,AdAllocation,AdPaymentEvidence
from meta_intelligence_models import MetaPurchaseIntent
from settings import settings
from test_referral_preview_service import image_bytes
import meta_ad_payments as s


def test_admin_csrf_accounts_lifecycle_and_allocation_preview(ledger,monkeypatch):
    v=ledger
    assert v.client.post('/api/meta-intelligence/ad-payments/create',json=payment()).status_code==403
    row=post(v,'ad-payments/create',payment()).json();pid=row['id']
    for action in ['submit','approve']:
        current=v.client.get('/api/meta-intelligence/ad-payments/'+pid).json()
        assert post(v,'ad-payments/'+pid+'/transition',{'revision':current['revision'],'action':action,'reason':'SYNTHETIC reviewed bank evidence and reference','confirmation':'APPROVE_AD_PAYMENT'}).status_code==200
    req={'from':str(s.today()-timedelta(days=1)),'to':str(s.today()),'usd':'50'}
    preview=post(v,'ad-payments/'+pid+'/allocation-preview',req).json()
    with v.sessions() as db:assert db.query(AdAllocation).count()==0
    r=post(v,'ad-payments/'+pid+'/allocate',{**req,'digest':preview['digest'],'confirmation':'ALLOCATE_REVIEWED_AD_PAYMENT','request_key':uuid4().hex});assert r.status_code==200,r.text
    assert v.client.get('/api/meta-intelligence/ad-payments-export').status_code==200
    assert v.client.get('/api/meta-intelligence/ad-payments?account_id=act_999').status_code==404
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','999');assert v.client.get('/api/meta-intelligence/ad-payments/'+pid).status_code==404
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');v.login('quick-staff');assert v.client.get('/api/meta-intelligence/ad-payments').status_code==403
    with v.sessions() as db:assert db.query(MetaPurchaseIntent).count()==0
    assert not v.sends


def test_private_evidence_is_authorized_and_frozen_after_review(ledger,monkeypatch):
    v=ledger;row=post(v,'ad-payments/create',payment()).json();pid=row['id']
    # Reuse the actual existing bounded image normalizer, not a public storage URL.
    result=v.client.post('/api/meta-intelligence/ad-payments/'+pid+'/evidence/BANK_DEDUCTION?revision='+str(row['revision']),content=image_bytes(),headers={'X-CSRF-Token':v.csrf,'Content-Type':'image/png'})
    assert result.status_code==200,result.text
    eid=result.json()['id'];response=v.client.get('/api/meta-intelligence/ad-payment-evidence/'+str(eid))
    assert response.status_code==200 and response.headers['Cache-Control']=='private, no-store'
    assert response.headers['Content-Disposition'].startswith('attachment;')
    current=v.client.get('/api/meta-intelligence/ad-payments/'+pid).json()
    assert post(v,'ad-payments/'+pid+'/transition',{'revision':current['revision'],'action':'submit','reason':'SYNTHETIC administrator submitted private evidence'}).status_code==200
    assert v.client.post('/api/meta-intelligence/ad-payments/'+pid+'/evidence/BANK_DEDUCTION?revision='+str(current['revision']),content=image_bytes(),headers={'X-CSRF-Token':v.csrf,'Content-Type':'image/png'}).status_code==409
    v.login('quick-staff');assert v.client.get('/api/meta-intelligence/ad-payment-evidence/'+str(eid)).status_code==403


def test_flag_default_off_and_preview_never_seeds_policy(ledger,monkeypatch):
    v=ledger;p={'rate':'350.0000','effective_from':'2026-11-06','effective_to':'2026-12-05','enabled':True,'reason':'SYNTHETIC historical management assumption'}
    result=post(v,'ad-payments/default-preview',p);assert result.status_code==200 and result.json()['database_write_count']==0
    with v.sessions() as db:assert db.query(__import__('meta_ad_payments_models').AdDefaultRate).count()==0
    monkeypatch.setattr(settings,'META_AD_PAYMENTS_ENABLED',False);assert v.client.get('/api/meta-intelligence/ad-payments').status_code==404
