from datetime import datetime,timedelta,date
from decimal import Decimal
import pytest,json
from test_meta_ads import sessions,configured,seed,tick,FakeClient,Daily,Sync,P,O,R,M,C
from meta_intelligence_models import MetaPurchaseIntent
from meta_phase2_models import MetaFxRate
import unified_advertisement_report as unified


def paid(db):
    cid,oid=seed(db);order=db.get(O,oid);order.payment_status='PAID';db.commit();return cid,oid

def test_revenue_without_any_intents_and_missing_fx(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        paid(db)
        for f in db.query(Daily):f.currency='USD'
        db.get(Sync,'act_123').currency='USD';db.commit()
        result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='1000.00'
        # Competing historical ads are explicitly quarantined rather than using phone last-touch.
        assert result['kpis']['historical_verified_revenue']=='0'
        assert result['kpis']['unattributed_revenue']=='1000.00'
        assert result['kpis']['roas'] is None and result['fx']['missing_dates']
        assert db.query(MetaPurchaseIntent).count()==0 and not db.new and not db.dirty
        assert '94771234999' not in json.dumps(result) and 'Buyer' not in json.dumps(result)


def test_exact_conversation_historical_revenue_and_decimal_fx(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        paid(db)
        for r in db.query(R):r.source_id='33'
        for f in db.query(Daily):f.currency='USD'
        db.get(Sync,'act_123').currency='USD'
        # Existing versioned FX rows are only synthetic fixture evidence.
        from models import User
        u=User(username='synthetic-fx-admin',password_hash='fake',role='ADMIN');db.add(u);db.flush()
        for day, in db.query(Daily.report_date).distinct():db.add(MetaFxRate(currency='USD',effective_date=day,rate=Decimal('315.125'),version=1,source='SYNTHETIC approved historical quote',reason='SYNTHETIC exact date',actor_id=u.id))
        db.commit();result=unified.report(db)
        assert result['kpis']['historical_verified_revenue']=='1000.00'
        assert result['kpis']['strict_verified_revenue']=='0'
        assert result['kpis']['verified_paid_orders']==1
        assert result['kpis']['roas'] is None # Historical association never becomes API ROAS.
        assert result['reconciliation']['legacy_ad_associated_verified_lkr']=='1000.0'
        assert result['orders'][0]['attribution_standard']=='HISTORICAL_EXACT_CONVERSATION'
        assert not result['orders'][0]['capi_authorized_by_reporting']

@pytest.mark.parametrize('change,reason',[({'payment_status':'UNPAID'},'PAYMENT_NOT_VERIFIED'),({'order_status':'CANCELLED'},'ORDER_NOT_VALID'),({'sales_channel':'SYNTHETIC'},'TEST_ORDER'),({'shopify_payment_reconciliation_status':'UNCERTAIN'},'PAYMENT_RECONCILIATION_REQUIRED')])
def test_financial_exclusions_independent_of_legacy_labels(sessions,change,reason):
    with sessions() as db:
        _,oid=paid(db);order=db.get(O,oid)
        for key,value in change.items():setattr(order,key,value)
        db.commit();result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='0'
        assert result['orders'][0]['financial_blocker']==reason


def test_multiple_receipts_not_multiple_orders_and_partial_payment(sessions):
    with sessions() as db:
        _,oid=paid(db);p=db.query(P).one();p.amount=400;db.commit()
        assert unified.report(db)['kpis']['verified_paid_orders']==0
        db.add(P(sales_order_id=oid,payment_method='BANK_TRANSFER',amount=600,currency='LKR',payment_date=date.today(),verification_status='VERIFIED',verified_at=datetime.utcnow(),verified_by='synthetic'));db.commit()
        assert unified.report(db)['kpis']['canonical_verified_revenue']=='1000.00'
        assert unified.report(db)['kpis']['verified_paid_orders']==1


def test_historical_rows_never_become_signed_and_repeat_clicks_are_classified(sessions):
    with sessions() as db:
        paid(db)
        for r in db.query(R):r.ctwa_clid='private-click-synthetic';r.source_id='33'
        db.commit();data=unified.collect(db)
        assert data['referrals'] and all(r['evidence_type']=='HISTORICAL_RETAINED' for r in data['referrals'])
        assert all('REPEATED_REFERRAL' in r['classifications'] for r in data['referrals'])
        assert 'private-click-synthetic' not in json.dumps(data['referrals'])
        assert not db.new and not db.dirty

def strict_fixture(db):
    from sales_pipeline_models import SalesOpportunity
    from meta_intelligence_models import MetaReferralEvidence,MetaOpportunityAttribution
    cid,oid=paid(db);order=db.get(O,oid)
    for ref in db.query(R):ref.source_id='33'
    ref=db.query(R).order_by(R.id.desc()).first();msg=db.get(M,ref.message_id);ref.ctwa_clid='private-signed-click-sentinel';msg.whatsapp_message_id='signed-provider-unique'
    op=SalesOpportunity(conversation_id=cid,active_conversation_id=cid,lead_id=order.crm_lead_id,order_id=oid,version=0,data={'stage':'CONFIRMED','order_id':oid},created_at=order.created_at-timedelta(hours=1));db.add(op);db.flush()
    ev=MetaReferralEvidence(referral_id=ref.id,message_id=msg.id,provider_id=msg.whatsapp_message_id,conversation_id=cid,waba_id='1',phone_id='2',occurred_at=msg.created_at,data={'source_id':'33','source_type':'ad','ctwa_clid':ref.ctwa_clid});db.add(ev);db.flush()
    db.add(MetaOpportunityAttribution(opportunity_id=op.id,order_id=oid,first_referral_id=ev.id,last_referral_id=ev.id,classification='PAID_META_CONFIRMED',reason='SYNTHETIC signed provenance fixture'));db.commit();return cid,oid,op.id


def test_strict_finance_never_needs_intent_and_overlap_is_not_added(sessions):
    with sessions() as db:
        strict_fixture(db);result=unified.report(db)
        assert result['kpis']['strict_verified_revenue']=='1000.00'
        assert result['kpis']['historical_verified_revenue']=='1000.00'
        assert result['kpis']['attributed_revenue']=='1000.00'
        assert result['kpis']['verified_paid_orders']==1
        assert db.query(MetaPurchaseIntent).count()==0 and not db.new and not db.dirty
        assert 'private-signed-click-sentinel' not in json.dumps(result)


def test_fully_refunded_preserves_gross_and_refund_and_has_zero_net(sessions):
    with sessions() as db:
        _,oid=paid(db);order=db.get(O,oid);order.payment_status='REFUNDED';order.shopify_financial_status='REFUNDED';order.shopify_total_refunded=1000;db.commit()
        result=unified.report(db)
        assert result['kpis']['gross_verified_revenue']=='1000.00'
        assert result['kpis']['refunds']=='1000.00'
        assert result['kpis']['canonical_verified_revenue']=='0'
        assert result['kpis']['verified_paid_orders']==0


def test_same_shopify_order_cannot_be_attached_to_two_local_orders(sessions):
    from sqlalchemy.exc import IntegrityError
    with sessions() as db:
        cid,oid=paid(db);db.get(O,oid).shopify_order_id='gid://shopify/Order/99';db.commit()
        other=O(customer_name='Synthetic duplicate candidate',whatsapp_phone='94771234999',internal_order_number='SO-2',idempotency_key='dup2',crm_conversation_id=cid,grand_total=1000,currency='LKR',created_by='synthetic',shopify_order_id='gid://shopify/Order/99');db.add(other)
        with pytest.raises(IntegrityError):db.commit()
        db.rollback();assert unified.report(db)['kpis']['canonical_verified_revenue']=='1000.00'

def test_colombo_order_and_verification_date_views_preserve_original_times(sessions):
    with sessions() as db:
        _,oid=paid(db);order=db.get(O,oid);order.created_at=datetime(2026,11,27,20);p=db.query(P).one();p.verified_at=datetime(2026,11,29,3)
        for message in db.query(M):message.created_at=datetime(2026,11,27,18)
        for ref in db.query(R):ref.source_id='33'
        db.commit();original=[m.created_at for m in db.query(M).order_by(M.id)]
        assert unified.report(db,'2026-11-28','2026-11-28')['kpis']['canonical_verified_revenue']=='1000.00'
        assert unified.report(db,'2026-11-28','2026-11-28',date_basis='verification')['kpis']['canonical_verified_revenue']=='0'
        assert unified.report(db,'2026-11-29','2026-11-29',date_basis='verification')['kpis']['canonical_verified_revenue']=='1000.00'
        assert [m.created_at for m in db.query(M).order_by(M.id)]==original and not db.new and not db.dirty

def test_missing_cached_metrics_are_not_zero_or_partial_totals(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        for fact in db.query(Daily):fact.currency='USD';fact.spend=None;fact.link_clicks=None
        db.commit();result=unified.report(db)
        assert result['kpis']['spend_usd'] is None and result['kpis']['spend'] is None
        row=next(r for r in result['rows'] if r['id']=='33')
        assert row['ctr'] is None and row['cpc'] is None and row['roas'] is None

def test_conflicting_provider_identity_is_not_resolved_by_first_row(sessions):
    with sessions() as db:
        paid(db)
        refs=db.query(R).order_by(R.id).all();refs[-1].source_id='99';db.commit()
        result=unified.report(db)
        assert result['kpis']['historical_verified_revenue']=='0'
        classified=unified.collect(db)['referrals']
        assert any('CONFLICTING_ATTRIBUTION' in row['classifications'] for row in classified)


def test_zero_spend_does_not_need_fabricated_fx(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        for f in db.query(Daily):f.currency='USD';f.spend=0
        db.commit();result=unified.report(db)
        assert Decimal(result['kpis']['spend_usd'])==0 and Decimal(result['kpis']['spend'])==0
        assert result['kpis']['roas'] is None and result['fx']['missing_dates']==[]

def test_conflicting_registered_customer_identity_quarantines_attribution_only(sessions,monkeypatch):
    from settings import settings
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    from models import Customer
    from sales_pipeline_models import SalesOpportunity
    with sessions() as db:
        _,oid,opid=strict_fixture(db)
        one=Customer(name='Synthetic A',phone='94770000001');two=Customer(name='Synthetic B',phone='94770000002');db.add_all([one,two]);db.flush()
        db.get(O,oid).customer_id=one.id;db.get(SalesOpportunity,opid).customer_id=two.id;db.commit()
        result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='1000.00'
        assert result['kpis']['strict_verified_revenue']=='0' and result['kpis']['historical_verified_revenue']=='0'
        assert 'CANONICAL_IDENTITY_CONFLICT' in result['orders'][0]['attribution_blockers']


def test_existing_order_uniqueness_prevents_ambiguous_opportunity_links(sessions):
    from sales_pipeline_models import SalesOpportunity
    from sqlalchemy.exc import IntegrityError
    with sessions() as db:
        cid,oid,_=strict_fixture(db)
        db.add(SalesOpportunity(conversation_id=cid,order_id=oid,independent=1,version=0,data={'stage':'CONFIRMED','order_id':oid}))
        with pytest.raises(IntegrityError):db.commit()
        db.rollback();result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='1000.00' and result['kpis']['verified_paid_orders']==1
        assert result['kpis']['strict_verified_revenue']=='1000.00'


def test_repeat_purchase_is_two_orders_not_two_people_or_duplicate_receipts(sessions):
    with sessions() as db:
        cid,_,_=strict_fixture(db)
        order=O(internal_order_number='SO-2',idempotency_key='repeat-order',customer_name='Synthetic repeat purchase',whatsapp_phone='94771234999',crm_conversation_id=cid,order_status='CONFIRMED',payment_status='PAID',grand_total=1000,currency='LKR',created_by='synthetic');db.add(order);db.flush()
        from sales_pipeline_models import SalesOpportunity
        db.add(SalesOpportunity(conversation_id=cid,order_id=order.id,independent=1,version=0,data={'stage':'CONFIRMED','order_id':order.id}))
        db.add(P(sales_order_id=order.id,payment_method='CASH',amount=1000,currency='LKR',payment_date=date.today(),verification_status='VERIFIED',verified_at=datetime.utcnow(),verified_by='synthetic'));db.commit()
        result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='2000.00' and result['kpis']['verified_paid_orders']==2
        assert result['kpis']['attributed_revenue']=='2000.00' and result['kpis']['strict_verified_revenue']=='1000.00'
        assert result['kpis']['historical_leads']==1

def test_exact_current_opportunity_link_can_report_without_persisting_attribution_order(sessions):
    from meta_intelligence_models import MetaOpportunityAttribution
    with sessions() as db:
        _,_,opid=strict_fixture(db);db.get(MetaOpportunityAttribution,opid).order_id=None;db.commit()
        result=unified.report(db)
        assert result['kpis']['strict_verified_revenue']=='1000.00'
        assert result['orders'][0]['strict_link_derived_without_persistence']
        assert db.get(MetaOpportunityAttribution,opid).order_id is None
        assert db.query(MetaPurchaseIntent).count()==0 and not db.dirty
