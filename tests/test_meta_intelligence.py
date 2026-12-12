"""Prospective signed evidence/local outbox tests. All HTTP/provider calls are synthetic."""
from copy import deepcopy
from datetime import datetime,timedelta,date
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_payment_reminder_flow import inbox,reminder
from models import SalesOrder,SalesPayment,WhatsAppConversationMessage as Message,WhatsAppMessageReferral as Referral,WhatsAppConversation as Conversation,User
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_intelligence_models import MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from settings import settings
import meta_intelligence_service as service
import meta_conversions_worker as worker
import meta_conversions_client as contract
import meta_intelligence_report as reporting

@pytest.fixture
def system(reminder,monkeypatch):
    for name in service.FLAGS:monkeypatch.setattr(settings,name,name not in {'META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED'})
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',reminder.order)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',(datetime.utcnow()+timedelta(minutes=20)).isoformat()+'Z')
    return reminder

def attach(v,*,ad='12345',click='private-click-123',offset=2,bind=True):
    with v.sessions() as db:
        o=db.get(Opportunity,v.op);c=db.get(Conversation,v.conversation)
        m=Message(phone_number=c.phone_number,direction='inbound',message_text='Never transmit this text',whatsapp_message_id='wamid.ad-'+uuid4().hex,created_at=o.created_at-timedelta(seconds=offset));db.add(m);db.flush()
        data={'source_type':'ad','source_id':ad,'headline':'Synthetic bicycle advertisement'}
        if click is not None:data['ctwa_clid']=click
        r=Referral(message_id=m.id,**data);db.add(r);db.flush()
        e=service.capture(db,c,m,data,{'waba_id':'90001','phone_id':'80001'},verified=True);eid=e.id
        if bind:o.data={**o.data,'note':'Synthetic opportunity attribution'}
        db.commit();return eid

def pay(v,amount=3500,*,verified=True,label=True):
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order)
        db.add(SalesPayment(sales_order_id=order.id,payment_method='CASH',amount=amount,currency='LKR',verification_status='VERIFIED' if verified else 'PENDING',payment_date=datetime.utcnow().date(),verified_at=datetime.utcnow() if verified else None))
        if label:order.payment_status='PAID';order.amount_paid=amount
        db.commit()

def post(v,path,p):return v.client.post('/api/meta-intelligence/'+path,json=p,headers={'X-CSRF-Token':v.csrf})

def test_atomic_purchase_and_private_preview(system):
    v=system;eid=attach(v);pay(v)
    with v.sessions() as db:
        a=db.get(Attribution,v.op);assert a.order_id==v.order and a.last_referral_id==eid
        row=db.query(Intent).one();assert row.id==service.stable_id(v.order) and row.snapshot['value']=='3500.00'
        assert db.query(SalesPayment).count()==1
    assert worker.tick(v.sessions)
    r=v.client.get('/api/meta-intelligence/events');assert r.status_code==200
    assert r.json()['rows'][0]['status']=='BLOCKED_CONFIGURATION'
    detail=v.client.get('/api/meta-intelligence/events/'+service.stable_id(v.order))
    assert 'private-click' not in detail.text and '[masked]' in detail.text
    assert 'Never transmit' not in detail.text and 'delivery_address' not in detail.text
    assert not v.sends

@pytest.mark.parametrize('scenario',['draft','partial','unverified','paid_label','pos','external','cancelled','returned','foreign_currency'])
def test_non_qualifying_transitions_never_create_purchase(system,scenario):
    v=system;attach(v)
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order)
        if scenario=='draft':order.order_status='DRAFT'
        if scenario=='pos':order.sales_channel='POS'
        if scenario=='external':order.sales_channel='EXTERNAL'
        if scenario in {'cancelled','returned'}:order.order_status=scenario.upper()
        if scenario=='foreign_currency':order.currency='USD'
        db.commit()
    if scenario=='paid_label':
        with v.sessions() as db:db.get(SalesOrder,v.order).payment_status='PAID';db.commit()
    else:pay(v,100 if scenario=='partial' else 3500,verified=scenario!='unverified')
    with v.sessions() as db:assert db.query(Intent).count()==0


def test_multiple_payments_single_order_event_and_rollback(system):
    v=system;attach(v);pay(v,1000,label=False)
    with v.sessions() as db:assert db.query(Intent).count()==0
    pay(v,2500)
    with v.sessions() as db:
        row=db.query(Intent).one();eventtime=row.event_time
        db.add(SalesPayment(sales_order_id=v.order,payment_method='CASH',amount=10,currency='LKR',verification_status='VERIFIED',payment_date=date.today(),verified_at=datetime.utcnow()));db.flush()
        assert db.query(Intent).count()==1;db.rollback()
        assert db.query(Intent).one().event_time==eventtime
        assert db.query(SalesPayment).count()==2

@pytest.mark.parametrize('scenario,reason',[('missing','MISSING_ATTRIBUTION'),('shopify','CROSS_CHANNEL_DUPLICATE_RISK'),('identity','IDENTITY_CONFLICT')])
def test_blocked_attribution_and_duplicate_risk(system,scenario,reason):
    v=system
    if scenario!='missing':attach(v)
    pay(v)
    if scenario!='missing':
        with v.sessions() as db:
            order=db.get(SalesOrder,v.order)
            if scenario=='shopify':order.shopify_order_id='gid://shopify/Order/777'
            else:order.crm_conversation_id=None
            db.commit()
    worker.tick(v.sessions)
    with v.sessions() as db:assert db.query(Intent).one().reason==reason


def test_refunds_suppress_unsubmitted_and_never_issue_negative_purchase(system):
    v=system;attach(v);pay(v)
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);order.payment_status='PARTIALLY_REFUNDED';order.shopify_total_refunded=100;order.shopify_financial_status='PARTIALLY_REFUNDED';db.commit()
        assert db.query(Intent).one().status=='SUPPRESSED' and db.query(Intent).count()==1


def test_first_last_clicks_and_repeat_intent_do_not_reuse_paid_click(system):
    v=system;first=attach(v,offset=4,ad='111',bind=False);last=attach(v,offset=2,ad='222')
    with v.sessions() as db:
        a=db.get(Attribution,v.op);assert (a.first_referral_id,a.last_referral_id)==(first,last)
        before=(a.first_referral_id,a.last_referral_id)
    attach(v,offset=-60,ad='333')
    with v.sessions() as db:
        a=db.get(Attribution,v.op);assert (a.first_referral_id,a.last_referral_id)==before

@pytest.mark.parametrize('missing',[True,False])
def test_incomplete_or_tied_referrals_remain_unresolved(system,missing):
    v=system
    attach(v,ad='111',offset=2,click=None if missing else 'one',bind=False)
    if not missing:attach(v,ad='222',offset=2,click='two',bind=False)
    with v.sessions() as db:
        o=db.get(Opportunity,v.op);o.data={**o.data,'note':'Resolve exact evidence'};db.commit()
        assert db.get(Attribution,v.op).classification=='PAID_META_UNRESOLVED'

@pytest.mark.parametrize('outcome,expected',[('ACCEPTED','ACCEPTED_BY_API'),('RATE_LIMIT','REQUIRES_RECONCILIATION'),('REJECTED_TEMPORARY','REQUIRES_RECONCILIATION'),('TOKEN_EXPIRED','BLOCKED_CONFIGURATION'),('PERMISSION_DENIED','BLOCKED_CONFIGURATION'),('INVALID_PAYLOAD','FAILED_PERMANENT'),('UNCERTAIN','REQUIRES_RECONCILIATION')])
def test_worker_outcomes_no_blind_retry(system,monkeypatch,outcome,expected):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(worker,'verified_configuration',lambda *a:True);monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True);monkeypatch.setattr(contract,'SUBMISSION_WINDOW_SECONDS',86400)
    calls=[]
    assert worker.tick(v.sessions,lambda *args:calls.append(args) or outcome)
    with v.sessions() as db:
        row=db.query(Intent).one();assert row.status==expected and row.attempts==1 and db.query(Attempt).count()==1
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('unsafe immediate replay'))
    assert len(calls)==1


def test_all_flags_do_not_override_documentation_gate(system,monkeypatch):
    v=system;attach(v);pay(v);monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    assert worker.tick(v.sessions,lambda *a:pytest.fail('Unverified live contract executed'))
    with v.sessions() as db:assert db.query(Intent).one().attempts==0


def test_source_and_permissions_never_expose_click(system):
    v=system;attach(v)
    r=v.client.get(f'/api/meta-intelligence/conversations/{v.conversation}/source');assert r.status_code==200 and 'private-click' not in r.text
    v.login('quick-staff')
    assert v.client.get('/api/meta-intelligence/report').status_code==403
    assert v.client.get('/api/meta-intelligence/settings').status_code==403
    assert v.client.get(f'/api/meta-intelligence/conversations/{v.conversation}/source').status_code==404


def test_report_missing_spend_and_currency_do_not_become_zero(system):
    v=system;attach(v);pay(v)
    with v.sessions() as db:
        value=reporting.report(db);assert value['kpis']['spend'] is None and value['kpis']['roas'] is None
        assert value['kpis']['attributed_revenue']=='3500.00'
        assert not db.dirty


def test_schema_evidence_immutable(system):
    v=system;attach(v)
    with v.sessions() as db:
        db.query(Evidence).first().data={'ctwa_clid':'forged'}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()


def test_disabled_flags_make_no_outbox(system,monkeypatch):
    v=system
    for name in service.FLAGS:monkeypatch.setattr(settings,name,False)
    pay(v)
    with v.sessions() as db:assert db.query(Intent).count()==db.query(Attribution).count()==0
    assert not worker.tick(v.sessions,lambda *a:pytest.fail('disabled'))

from test_whatsapp_referrals import webhook,payload as referral_payload
@pytest.mark.parametrize('kind',['text','image','audio'])
def test_signed_webhook_account_capture_and_duplicate(webhook,monkeypatch,kind):
    client,sessions,_=webhook
    monkeypatch.setattr(settings,'META_AD_REFERRAL_CAPTURE_ENABLED',True)
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001')
    body=referral_payload(kind=kind);body['entry'][0]['id']='90001';body['entry'][0]['changes'][0]['value']['metadata']={'phone_number_id':'80001'}
    assert client.post('/webhook',json=body).status_code==200
    assert client.post('/webhook',json=body).status_code==200
    with sessions() as db:
        e=db.query(Evidence).one();assert e.waba_id=='90001' and e.phone_id=='80001'
        assert 'ctwa_clid' in e.data and 'Never transmit' not in str(e.data)
        assert db.query(Referral).count()==1

@pytest.mark.parametrize('referral',[None,[],{}, {'ctwa_clid':{}}, {'source_id':'not-an-ad','source_type':'post'}])
def test_malformed_referral_does_not_interrupt_ingestion(webhook,monkeypatch,referral):
    client,sessions,_=webhook;monkeypatch.setattr(settings,'META_AD_REFERRAL_CAPTURE_ENABLED',True)
    assert client.post('/webhook',json=referral_payload(referral=referral)).status_code==200
    with sessions() as db:assert db.query(Message).filter_by(direction='inbound').count()==1


def test_repeat_opportunity_without_new_click_does_not_reuse_first_touch(system):
    v=system;attach(v,offset=4,ad='111',bind=False);attach(v,offset=2,ad='222')
    with v.sessions() as db:
        old=db.get(Opportunity,v.op)
        new=Opportunity(conversation_id=old.conversation_id,lead_id=old.lead_id,customer_id=old.customer_id,independent=1,channel='WHATSAPP',created_at=old.created_at+timedelta(seconds=5),data={'stage':'NEW','priority':'MEDIUM','product':'A different synthetic purchase','precision':'UNKNOWN'})
        db.add(new);db.flush()
        assert db.get(Attribution,new.id) is None
        assert db.get(Attribution,old.id).last_referral_id is not None
        db.rollback()


def test_old_verified_receipt_is_not_retimestamped_by_paid_label(system):
    v=system;attach(v)
    with v.sessions() as db:
        db.add(SalesPayment(sales_order_id=v.order,payment_method='CASH',amount=3500,currency='LKR',verification_status='VERIFIED',payment_date=date.today()-timedelta(days=60),verified_at=datetime.utcnow()-timedelta(days=60)))
        db.flush();db.get(SalesOrder,v.order).payment_status='PAID';db.commit()
        assert db.query(Intent).count()==0


def test_settings_version_validation_and_csrf(system):
    v=system
    r=post(v,'settings',{'version':0,'configuration':{'dataset_id':'123','waba_id':'90001','phone_id':'80001'}})
    assert r.status_code==200 and not r.json()['live_ready']
    assert post(v,'settings',{'version':0,'configuration':{}}).status_code==409
    assert post(v,'settings',{'version':1,'configuration':{'access_token':'never-store'}}).status_code==422
    assert v.client.post('/api/meta-intelligence/settings',json={'version':1,'configuration':{}}).status_code==403


def test_unsafe_expired_or_crashed_intents_do_not_repeat(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True);monkeypatch.setattr(worker,'verified_configuration',lambda *a:True);monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True);monkeypatch.setattr(contract,'SUBMISSION_WINDOW_SECONDS',1)
    with v.sessions() as db:
        row=db.query(Intent).one();row.event_time=datetime.utcnow()-timedelta(days=1);db.commit()
    worker.tick(v.sessions,lambda *a:pytest.fail('expired'))
    with v.sessions() as db:
        row=db.query(Intent).one();assert row.status=='EXPIRED';row.status='PROCESSING';row.attempts=1;row.processing_at=datetime.utcnow()-timedelta(minutes=11);db.commit()
    worker.tick(v.sessions,lambda *a:pytest.fail('crashed replay'))
    with v.sessions() as db:assert db.query(Intent).one().status=='REQUIRES_RECONCILIATION'


def test_different_sender_cannot_supply_referral_for_conversation(system):
    v=system
    with v.sessions() as db:
        c=db.get(Conversation,v.conversation)
        m=Message(phone_number='965000000000',direction='inbound',message_text='Different purchaser',whatsapp_message_id=uuid4().hex,created_at=datetime.utcnow());db.add(m);db.flush()
        data={'source_id':'123','source_type':'ad','ctwa_clid':'private-other'}
        db.add(Referral(message_id=m.id,**data));db.flush()
        assert service.capture(db,c,m,data,{'waba_id':'90001','phone_id':'80001'},verified=True) is None
        db.rollback()


def test_admin_evidence_picker_and_optimistic_review(system):
    v=system;eid=attach(v);pay(v)
    r=v.client.get(f'/api/meta-intelligence/orders/{v.order}/attribution')
    assert r.status_code==200 and r.json()['candidates'][0]['id']==eid and 'private-click' not in r.text
    body={'referral_id':eid,'version':r.json()['version'],'reason':'Reviewed the exact synthetic signed source'}
    assert post(v,'attribution/'+str(v.op),body).status_code==200
    assert post(v,'attribution/'+str(v.op),body).status_code==409


def test_foreign_ad_currency_does_not_create_lkr_roas(system,monkeypatch):
    from meta_ads_models import MetaAdsDaily
    v=system;attach(v);pay(v);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    with v.sessions() as db:
        db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='12345',ad_id='12345',report_date=date.today(),currency='USD',spend=10,impressions=1000,link_clicks=50,source_start=date.today(),source_stop=date.today(),synced_at=datetime.utcnow()));db.commit()
        value=reporting.report(db)
        assert value['kpis']['spend'] is None and value['kpis']['roas'] is None and value['rows'][0]['ctr']=='5.00'


def test_sanitized_exports_authorization(system):
    v=system;attach(v);pay(v)
    r=v.client.get('/api/meta-intelligence/export');assert r.status_code==200 and 'private-click' not in r.text and r.headers['cache-control']=='private, no-store'
    r=v.client.get('/api/meta-intelligence/events-export');assert r.status_code==200 and 'ctwa_clid' not in r.text
    v.login('quick-staff');assert v.client.get('/api/meta-intelligence/export').status_code==403
    assert v.client.get('/api/meta-intelligence/events-export').status_code==403


def test_worker_startup_is_independent_of_retail_and_default_off(system,monkeypatch):
    import main,meta_intelligence_worker
    calls=[]
    class Thread:
        def __init__(self,**kwargs):self.kwargs=kwargs
        def start(self):calls.append(self.kwargs['target'])
        def join(self,**kwargs):pass
    monkeypatch.setattr(main.threading,'Thread',Thread)
    for name in service.FLAGS:monkeypatch.setattr(settings,name,False)
    monkeypatch.setattr(main,'_meta_intelligence_thread',None)
    main._start_meta_intelligence_worker();assert not calls
    for name in ['META_AD_ATTRIBUTION_ENABLED','META_CONVERSIONS_API_ENABLED','META_CONVERSIONS_AUTO_PURCHASE_ENABLED']:monkeypatch.setattr(settings,name,True)
    monkeypatch.setattr(settings,'RETAIL_ENABLED',False);monkeypatch.setattr(settings,'POS_ENABLED',False)
    main._start_meta_intelligence_worker();assert calls==[meta_intelligence_worker.worker]
    main._stop_meta_intelligence_worker()


def test_legacy_scheduled_retry_never_resubmits(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    with v.sessions() as db:
        row=db.query(Intent).one();row.status='FAILED_RETRYABLE';row.attempts=1;row.next_at=None;db.commit()
    assert worker.tick(v.sessions,lambda *a:pytest.fail('Legacy submission replayed'))
    with v.sessions() as db:
        row=db.query(Intent).one()
        assert row.status=='REQUIRES_RECONCILIATION' and row.reason=='PRIOR_SUBMISSION_REPLAY_UNVERIFIED' and row.attempts==1
    assert not worker.tick(v.sessions,lambda *a:pytest.fail('Reconciliation replayed'))


def test_live_activation_never_drains_other_pending_orders(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(worker,'verified_configuration',lambda *a:True)
    monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True)
    with v.sessions() as db:
        order=SalesOrder(internal_order_number='SYNTHETIC-BACKLOG',idempotency_key=uuid4().hex,customer_name='Synthetic backlog',whatsapp_phone='94770000000',created_by='fixture');db.add(order);db.flush()
        backlog=service.prepare_intent(db,order.id,datetime.utcnow());backlog.snapshot={'order_id':order.id,'reference':order.internal_order_number,'currency':'LKR','value':'3500.00'};db.commit();backlog_id=backlog.id
        # The chosen genuine order may have been configuration-blocked offline.
        db.query(Intent).filter_by(order_id=v.order).one().status='BLOCKED_CONFIGURATION';db.commit()
    calls=[]
    assert worker.tick(v.sessions,lambda *a:calls.append(a[0].order_id) or 'ACCEPTED')
    assert calls==[v.order]
    assert not worker.tick(v.sessions,lambda *a:pytest.fail('Backlog submission'))
    with v.sessions() as db:assert db.get(Intent,backlog_id).status=='PENDING' and db.get(Intent,backlog_id).attempts==0


@pytest.mark.parametrize('expiry',['','bad','2020-01-01T00:00:00Z','2099-01-01T00:00:00Z','2099-01-01T00:00:00'])
def test_live_activation_invalid_expiry_never_claims(system,monkeypatch,expiry):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT',expiry)
    assert not worker.tick(v.sessions,lambda *a:pytest.fail('Invalid activation sent'))
    with v.sessions() as db:assert db.query(Intent).one().attempts==0


def test_missing_approved_order_never_claims_live_queue(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0)
    assert not worker.tick(v.sessions,lambda *a:pytest.fail('Unscoped live queue'))
    with v.sessions() as db:assert db.query(Intent).one().attempts==0


def test_expiry_change_after_validation_fences_claim_without_http(system,monkeypatch):
    v=system;attach(v);pay(v)
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(contract,'DOCUMENTATION_VERIFIED',True)
    def validate(*args):
        monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','2020-01-01T00:00:00Z')
        return True
    monkeypatch.setattr(worker,'verified_configuration',validate)
    assert worker.tick(v.sessions,lambda *a:pytest.fail('Expired approval submitted'))
    with v.sessions() as db:
        row=db.query(Intent).one();assert row.status=='REQUIRES_RECONCILIATION' and row.reason=='ACTIVATION_CHANGED_AFTER_CLAIM'
