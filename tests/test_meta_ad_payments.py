from datetime import date,timedelta
from decimal import Decimal
from uuid import uuid4
import pytest
from fastapi import HTTPException
from test_meta_phase2 import configured,system,reminder,inbox
from test_meta_ads import Daily,seed,O,R
from meta_ad_payments_models import AdPayment,AdPaymentVersion,AdAllocation,AdDefaultRate
from meta_intelligence_models import MetaPurchaseIntent
from models import User
from settings import settings
import meta_ad_payments as s
import meta_ad_costs as c
import unified_advertisement_report as report

@pytest.fixture
def ledger(configured,monkeypatch):
    monkeypatch.setattr(settings,'META_AD_PAYMENTS_ENABLED',True);monkeypatch.setattr(settings,'META_DEFAULT_FX_FALLBACK_ENABLED',True);monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    with configured.sessions() as db:
        _,oid=seed(db);db.get(O,oid).payment_status='PAID'
        for r in db.query(R):r.source_id='33'
        for i in range(2):
            d=s.today()-timedelta(days=i)
            for aid,amount in [('33','70.1234'),('34','29.8766')]:db.add(Daily(account_id='act_123',level='ad',entity_id=aid,ad_id=aid,ad_name='SYNTHETIC '+aid,campaign_id='11',campaign_name='SYNTHETIC campaign',report_date=d,currency='USD',spend=Decimal(amount),source_start=d,source_stop=d,synced_at=s.datetime.utcnow()))
        db.commit()
    return configured

def user(db):return db.query(User).filter_by(role='ADMIN').first()
def payment(usd='100',lkr='32850',ref=None):return {'account_id':'act_123','reference':ref or uuid4().hex,'payment_date':str(s.today()),'usd':usd,'lkr':lkr,'fees':'50','taxes':'0','bank':'SYNTHETIC bank'}
def approve(db,p):
    for action in ['submit','approve']:s.transition(db,user(db),p.id,{'revision':p.revision,'action':action,'reason':'SYNTHETIC administrator reviewed actual evidence','confirmation':'APPROVE_AD_PAYMENT'});db.flush()
    return p

def default(db,rate='350',a=None,b=None):
    p={'rate':rate,'effective_from':str(a or s.today()-timedelta(days=10)),'effective_to':str(b) if b else None,'enabled':True,'reason':'SYNTHETIC management reporting assumption'}
    preview=s.default_preview(db,p);s.save_default(db,user(db),{**p,'digest':preview['digest'],'confirmation':'SAVE_REVIEWED_DEFAULT_FX','retrospective_confirmation':'APPROVE_RETROSPECTIVE_MANAGEMENT_RATE'});db.flush()

def allocate(db,p,usd='100',key=None):
    request={'from':str(s.today()-timedelta(days=1)),'to':str(s.today()),'usd':usd}
    preview=s.allocation_preview(db,p.id,request);body={**request,'digest':preview['digest'],'confirmation':'ALLOCATE_REVIEWED_AD_PAYMENT','request_key':key or uuid4().hex};s.allocate(db,user(db),p.id,body);db.flush();return body

def test_default_and_actual_costs_conserve_and_keep_revenue_independent(ledger):
    with ledger.sessions() as db:
        default(db);db.commit();before=report.report(db)
        assert Decimal(before['kpis']['spend'])==Decimal('70000')
        p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit()
        after=report.report(db);assert Decimal(after['kpis']['spend'])==Decimal('67850')
        assert after['kpis']['canonical_verified_revenue']==before['kpis']['canonical_verified_revenue']=='1000.00'
        assert Decimal(after['cost_basis']['actual_lkr'])==Decimal('32850')
        assert sum(Decimal(r['spend']) for r in after['rows'] if r['spend'] is not None)==Decimal('67850')
        assert db.query(MetaPurchaseIntent).count()==0


def test_weighted_rates_partial_multiple_payments_and_idempotent_allocation(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment('50','16000')));body=allocate(db,p,'25');assert s.allocate(db,user(db),p.id,body)['idempotent']
        p2=approve(db,s.create(db,user(db),payment('100','34000')));allocate(db,p2,'75');db.commit()
        w=s.workspace(db);assert Decimal(w['kpis']['weighted_all_in_rate'])==Decimal('333.3333')
        assert Decimal(w['kpis']['unallocated_usd'])==Decimal('50') and Decimal(w['kpis']['actual_lkr'])==Decimal('33500')
        assert s.payment_detail(db,*s.load(db,p.id))['reconciliation_status']=='PARTIALLY_RECONCILED'
        with pytest.raises(HTTPException):allocate(db,p,'100')


def test_reversal_correction_and_future_default_preserve_prior_records(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit();old=report.report(db)['kpis']['spend']
        default(db,'330',s.today()+timedelta(days=1));db.commit();assert report.report(db)['kpis']['spend']==old
        detail=s.payment_detail(db,*s.load(db,p.id));s.transition(db,user(db),p.id,{'revision':p.revision,'action':'reverse','reason':'SYNTHETIC wrong bank posting reversed','confirmation':'CONFIRM_RESTATE_AD_PAYMENT','impact_digest':detail['impact_digest']});db.commit()
        assert Decimal(report.report(db)['kpis']['spend'])==Decimal('70000')
        assert db.query(AdAllocation).count()==1 and db.query(AdPaymentVersion).count()==4


def test_dated_rate_priority_and_retrospective_review(ledger):
    from meta_phase2_models import MetaFxRate
    with ledger.sessions() as db:
        db.add(MetaFxRate(currency='USD',effective_date=s.today(),rate=Decimal('300'),version=1,source='SYNTHETIC reviewed dated quote',reason='SYNTHETIC approved correction',actor_id=user(db).id));db.commit()
        p={'rate':'350','effective_from':str(s.today()-timedelta(days=1)),'enabled':True,'reason':'SYNTHETIC fixed historical assumption'};preview=s.default_preview(db,p)
        with pytest.raises(HTTPException):s.save_default(db,user(db),{**p,'digest':preview['digest'],'confirmation':'SAVE_REVIEWED_DEFAULT_FX'})
        db.rollback();default(db);db.commit();assert Decimal(report.report(db)['kpis']['spend'])==Decimal('65000')


def test_validation_duplicates_and_no_full_card_fields(ledger):
    with ledger.sessions() as db:
        p=payment();row=s.create(db,user(db),p);assert s.create(db,user(db),p).id==row.id
        with pytest.raises(HTTPException):s.create(db,user(db),{**p,'lkr':'999'})
        with pytest.raises(HTTPException):s.amounts({**p,'card_number':'1234567890123456'})
        with pytest.raises(HTTPException):s.amounts({**p,'fees':'999999'})
        with pytest.raises(HTTPException):s.transition(db,user(db),row.id,{'action':'approve','reason':'SYNTHETIC review missing version'})
        assert s.calculated(payment())['all_in_rate']=='328.5000'
        assert s.calculated(payment())['fx_only_rate']=='328.0000'

@pytest.mark.parametrize('weights',[{'a':Decimal('1'),'b':Decimal('1'),'c':Decimal('1')},{'a':Decimal('.0001'),'b':Decimal('100.0001')}])
def test_rounding_residual_conserves_every_cent(weights):
    out=c.split(Decimal('32850.01'),weights);assert sum(out.values())==Decimal('32850.01') and all(v>=0 for v in out.values())


def test_correction_requires_reapproval_and_old_allocations_never_reactivate(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit();before=s.payment_detail(db,*s.load(db,p.id))
        s.transition(db,user(db),p.id,{'revision':p.revision,'action':'correct','replacement':{k:v for k,v in payment(lkr='33000').items() if k not in {'reference','account_id'}},'reason':'SYNTHETIC corrected bank total','confirmation':'CONFIRM_RESTATE_AD_PAYMENT','impact_digest':before['impact_digest']});db.commit()
        assert not c.active(db,'act_123') and db.query(AdAllocation).count()==1
        approve(db,p);allocate(db,p);db.commit()
        assert sum(a.lkr for a in c.active(db,'act_123'))==Decimal('33000')
        assert db.query(AdAllocation).count()==2


def test_grouped_and_filtered_costs_share_the_same_account_day_projection(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p,'75');db.commit()
        ad=report.report(db);campaign=report.report(db,level='campaign')
        assert sum(Decimal(r['spend']) for r in ad['rows'])==sum(Decimal(r['spend']) for r in campaign['rows'])
        assert sum(Decimal(r['actual_spend_lkr']) for r in ad['rows'])==Decimal('24637.50')
        one=report.report(db,ad='33');assert one['kpis']['spend']==next(r['spend'] for r in ad['rows'] if r['id']=='33')


def test_old_prepaid_balance_remains_credit_until_eligible_spend_is_selected(ledger):
    with ledger.sessions() as db:
        p=approve(db,s.create(db,user(db),payment('300','98550')));allocate(db,p,'125');db.commit()
        detail=s.payment_detail(db,*s.load(db,p.id));assert Decimal(detail['unallocated_usd'])==Decimal('175')
        assert len(detail['allocations'])==2 and sum(Decimal(r['usd']) for r in detail['allocations'])==Decimal('125')
        with pytest.raises(HTTPException):allocate(db,p,'100')


def test_external_sync_stays_disabled_in_payment_mode_even_if_old_gate_is_set(ledger,monkeypatch):
    import meta_fx_sync
    monkeypatch.setattr(settings,'META_FX_AUTO_SYNC_ENABLED',True)
    assert meta_fx_sync.scheduled_tick(lambda:pytest.fail('Payment mode must not open provider/database sync'))=='DISABLED_PAYMENT_BASED_FX_MODE'


def test_disabling_capture_does_not_erase_approved_actual_costs(ledger,monkeypatch):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit();before=report.report(db)
        monkeypatch.setattr(settings,'META_AD_PAYMENTS_ENABLED',False)
        after=report.report(db);assert after['kpis']['spend']==before['kpis']['spend'] and after['cost_basis']['actual_lkr']==before['cost_basis']['actual_lkr']


def test_strict_roas_uses_only_its_matching_spend_scope_after_reconciliation(ledger,monkeypatch):
    monkeypatch.setattr(settings,'META_AD_ATTRIBUTION_ENABLED',False)
    from sales_pipeline_models import SalesOpportunity
    from meta_intelligence_models import MetaReferralEvidence,MetaOpportunityAttribution
    from test_meta_ads import M
    with ledger.sessions() as db:
        default(db);order=db.query(O).order_by(O.id.desc()).first();ref=db.query(R).order_by(R.id.desc()).first();msg=db.get(M,ref.message_id);msg.whatsapp_message_id='synthetic-strict-signed-message';ref.ctwa_clid='synthetic-private-click'
        op=SalesOpportunity(conversation_id=order.crm_conversation_id,order_id=order.id,version=0,data={'stage':'CONFIRMED','order_id':order.id});db.add(op);db.flush()
        ev=MetaReferralEvidence(referral_id=ref.id,message_id=msg.id,provider_id=msg.whatsapp_message_id,conversation_id=order.crm_conversation_id,waba_id='1',phone_id='2',occurred_at=msg.created_at,data={'source_type':'ad','source_id':'33','ctwa_clid':ref.ctwa_clid});db.add(ev);db.flush();db.add(MetaOpportunityAttribution(opportunity_id=op.id,order_id=order.id,first_referral_id=ev.id,last_referral_id=ev.id,classification='PAID_META_CONFIRMED',reason='SYNTHETIC signed-capture fixture, not live evidence'))
        p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit();result=report.report(db)
        api_row=next(r for r in result['rows'] if r['id']=='33');assert result['kpis']['tracked_spend_lkr']==api_row['spend']
        assert Decimal(result['kpis']['strict_verified_revenue'])==Decimal('1000')
        assert result['kpis']['roas']!=result['kpis']['blended_historical_roas'] and db.query(MetaPurchaseIntent).count()==0


def test_future_default_applies_only_prospectively_and_toggle_is_versioned(ledger):
    from types import SimpleNamespace
    with ledger.sessions() as db:
        default(db);default(db,'330',s.today()+timedelta(days=1));db.commit()
        fs=[SimpleNamespace(id=i,account_id='act_123',level='ad',report_date=s.today()+timedelta(days=i),currency='USD',spend=Decimal('10')) for i in [0,1]]
        resolved=c.resolve(db,fs);assert resolved[0]['total']==Decimal('3500') and resolved[1]['total']==Decimal('3300')
        p={'rate':'330','effective_from':str(s.today()+timedelta(days=1)),'enabled':False,'reason':'SYNTHETIC disable only the future assumption'};preview=s.default_preview(db,p);s.save_default(db,user(db),{**p,'digest':preview['digest'],'confirmation':'SAVE_REVIEWED_DEFAULT_FX'});db.commit()
        resolved=c.resolve(db,fs);assert resolved[0]['total']==Decimal('3500') and resolved[1]['total'] is None


def test_reviewed_noncash_credit_is_not_a_bank_payment_or_fx_quote(ledger):
    with ledger.sessions() as db:
        default(db);record={**payment('50','0'),'kind':'BILLING_CREDIT','fees':'0','taxes':'0'};p=s.create(db,user(db),record)
        s.transition(db,user(db),p.id,{'revision':p.revision,'action':'submit','reason':'SYNTHETIC actual Meta credit memo reviewed'})
        with pytest.raises(HTTPException):s.transition(db,user(db),p.id,{'revision':p.revision,'action':'approve','reason':'SYNTHETIC reviewed credit scope','confirmation':'APPROVE_AD_PAYMENT'})
        s.transition(db,user(db),p.id,{'revision':p.revision,'action':'approve','reason':'SYNTHETIC credit not already included in cached spend','confirmation':'APPROVE_AD_PAYMENT','credit_reviewed':True});allocate(db,p,'50');db.commit()
        w=s.workspace(db);assert Decimal(w['kpis']['usd_paid'])==Decimal('0') and w['kpis']['weighted_all_in_rate'] is None
        assert Decimal(w['kpis']['approved_credit_usd'])==Decimal('50')
        assert s.payment_detail(db,*s.load(db,p.id))['all_in_rate'] is None
        assert Decimal(report.report(db)['kpis']['spend'])==Decimal('52500.01')  # preserve existing per-ad HALF_UP rounding


def test_identified_usd_billing_charges_do_not_become_spendable_credit(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),{**payment(),'non_ad_usd':'20'}));allocate(db,p,'80');db.commit()
        detail=s.payment_detail(db,*s.load(db,p.id))
        assert Decimal(detail['eligible_advertising_usd'])==Decimal('80') and Decimal(detail['unallocated_usd'])==0
        assert Decimal(detail['allocated_lkr'])==Decimal('32850') and detail['all_in_rate']=='328.5000'
        with pytest.raises(HTTPException):allocate(db,p,'1')


def test_changed_cache_is_flagged_instead_of_erasing_actual_bank_history(ledger):
    with ledger.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit()
        fact=db.query(Daily).filter_by(report_date=s.today()-timedelta(days=1),ad_id='33').one();fact.spend=None;db.commit()
        w=s.workspace(db);r=report.report(db)
        assert Decimal(w['kpis']['actual_lkr'])==Decimal('32850') and w['kpis']['outstanding_usd'] is None
        assert w['kpis']['actual_coverage_percent'] is None and w['kpis']['unknown_cost_facts']
        assert r['kpis']['spend'] is None and r['cost_basis']['actual_lkr'] is None
        assert sum(a.lkr for a in c.active(db,'act_123'))==Decimal('32850')
