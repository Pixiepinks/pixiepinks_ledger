"""Local dual-risk acknowledgement, never exclusive ownership or actual Meta acceptance."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import pytest
from fastapi import HTTPException
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,approve_local_reviews,user,mock_complete_contract
from test_meta_customer_permission import payload as consent_payload
from models import SalesOrder,SalesPayment,JournalEntry,User
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt,MetaOpportunityAttribution as Attribution
from meta_phase2_models import MetaReadinessEvidence as Evidence,MetaCapiReceipt as Receipt,MetaPurchaseOwnership as Owner
from settings import settings
import meta_dual_reporting as dual
import meta_capi_readiness as capi
import meta_customer_permission as manual
import meta_conversions_worker as worker


def setup(v,db):
    approve_local_reviews(v,db);manual.save(db,user(v,db),v.order,consent_payload(db,v));db.commit()
    order=db.get(SalesOrder,v.order);order.shopify_order_id='gid://shopify/Order/991';db.commit()
    return order

def review(db,v,**changes):
    order=db.get(SalesOrder,v.order);state=dual.state(db,order)
    return {'action':'dual-reporting-risk','order_id':order.id,'decision':'APPROVE','expected_id':state['evidence_id'],'expected_binding':state['context'],
            'reference':'SYNTHETIC actual business owner commercial risk acceptance record','confirmation':'RECORD_DUAL_REPORTING_RISK_NOT_SEND',
            'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat(),'website_dataset_id':'901',**{key:True for key in dual.ACKS},**changes}


def test_dual_ack_does_not_claim_exclusive_ownership_or_bypass_contract(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        order=setup(v,db);before=[db.query(m).count() for m in [SalesPayment,JournalEntry,Intent,Attempt,Owner]]
        record=capi.save_review(db,user(v,db),review(db,v));db.commit()
        result=capi.preflight(db,order.id)
        assert result['ownership']['dual_reporting']['commercial_acceptance_verified']
        assert not result['ownership']['verified'] and not result['ownership']['exclusive_ownership_verified']
        assert 'SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED' not in result['blockers']
        assert 'FIRST_PARTY_WHATSAPP_CONTRACT_UNVERIFIED' in result['blockers'] and not result['live_ready']
        assert record.data['exclusive_ownership_claimed'] is False
        assert [db.query(m).count() for m in [SalesPayment,JournalEntry,Intent,Attempt,Owner]]==before
    assert not v.sends

@pytest.mark.parametrize('changes',[{key:False} for key in dual.ACKS]+[{'expected_binding':'stale'},{'expected_id':99},{'website_dataset_id':'300'},{'expires_at':'2099-01-01T00:00:00Z'},{'extra':True}])
def test_risk_review_rejects_incomplete_or_stale_input(ready_purchase,changes):
    v=ready_purchase
    with v.sessions() as db:
        setup(v,db)
        with pytest.raises(HTTPException):capi.save_review(db,user(v,db),review(db,v,**changes))
        assert db.query(Evidence).filter_by(kind=dual.KIND).count()==0


def test_risk_revocation_and_customer_withdrawal_preserve_history(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        order=setup(v,db);row=capi.save_review(db,user(v,db),review(db,v));db.commit();original=deepcopy(row.data)
        capi.save_review(db,user(v,db),review(db,v,decision='REVOKE'));db.commit()
        assert not dual.state(db,order)['commercial_acceptance_verified'] and row.data==original
        assert 'SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED' in capi.preflight(db,order.id)['blockers']
        capi.save_review(db,user(v,db),review(db,v));db.commit()
        capi.save_review(db,user(v,db),{'action':'customer-sharing','decision':'OPT_OUT','order_id':order.id,'expected_id':0,'reference':'SYNTHETIC actual customer withdrawal recorded privately','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
        assert not dual.state(db,order)['commercial_acceptance_verified'] and not capi.preflight(db,order.id)['privacy']['verified']


def test_api_requires_admin_csrf_and_preserves_explicit_nonexclusive_ack(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:setup(v,db);p=review(db,v)
    url='/api/meta-intelligence/capi-readiness/review'
    assert v.client.post(url,json=p).status_code==403
    result=v.client.post(url,json=p,headers={'X-CSRF-Token':v.csrf});assert result.status_code==200,result.text
    assert result.json()['transmission_authorized'] is False


def test_mock_acceptance_records_dual_risk_without_financial_or_attribution_changes(ready_purchase,monkeypatch):
    import meta_intelligence_report as legacy
    import unified_advertisement_report as unified
    v=ready_purchase;mock_complete_contract(monkeypatch)
    monkeypatch.setattr(worker.client,'DOCUMENTATION_VERIFIED',True)
    with v.sessions() as db:
        order=setup(v,db);record=capi.save_review(db,user(v,db),review(db,v));db.commit()
        before={column.name:deepcopy(getattr(order,column.name)) for column in SalesOrder.__table__.columns}
        attr=db.get(Attribution,v.op);frozen={column.name:deepcopy(getattr(attr,column.name)) for column in Attribution.__table__.columns}
        payments=[(p.id,p.amount,p.verification_status,p.verified_at) for p in db.query(SalesPayment)]
        report=legacy.report(db)['kpis'];unified_before=unified.report(db)['kpis']
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    assert worker.tick(v.sessions,lambda *args:worker.client.Outcome('ACCEPTED',200,None,'SyntheticTrace',True))
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('Local repeat'))
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);attr=db.get(Attribution,v.op)
        assert {column.name:getattr(order,column.name) for column in SalesOrder.__table__.columns}==before
        assert {column.name:getattr(attr,column.name) for column in Attribution.__table__.columns}==frozen
        assert [(p.id,p.amount,p.verification_status,p.verified_at) for p in db.query(SalesPayment)]==payments
        after=legacy.report(db)['kpis']
        for key in set(report)-{'accepted','attention'}:assert report[key]==after[key],key
        unified_after=unified.report(db)['kpis']
        for key in set(unified_before)-{'accepted','attention'}:assert unified_before[key]==unified_after[key],key
        receipt=db.query(Receipt).one();assert receipt.context['dual_reporting_evidence_id']==record.id and not receipt.context['exclusive_ownership_claimed']
        assert receipt.context['potential_cross_dataset_duplicate'] and receipt.context['transport_attempted']
        assert db.query(Intent).count()==db.query(Attempt).count()==1


def rollout_review(db,v,**changes):
    import meta_prospective_authorization as prospective
    event=db.query(Intent).filter_by(order_id=v.order).one()
    return {'action':'prospective-rollout','decision':'APPROVE','expected_id':prospective.state(db)['evidence_id'],
            'reference':'SYNTHETIC separate administrator operational rollout approval','confirmation':'AUTHORIZE_FUTURE_PURCHASES_NOT_BACKLOG',
            'first_event_id':event.id,'website_dataset_id':'901','expires_at':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),**{key:True for key in dual.ACKS},**changes}


def accepted_first(v,db,monkeypatch):
    from meta_phase2_models import MetaEventVerification
    mock_complete_contract(monkeypatch);monkeypatch.setattr(worker.client,'DOCUMENTATION_VERIFIED',True)
    setup(v,db);capi.save_review(db,user(v,db),review(db,v));db.commit()
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    assert worker.tick(v.sessions,lambda *args:worker.client.Outcome('ACCEPTED',200,None,'SyntheticFirstTrace',True))
    first=db.query(Intent).filter_by(order_id=v.order).one();db.refresh(first)
    db.add(MetaEventVerification(intent_id=first.id,actor_id=v.uid,evidence='SYNTHETIC administrator genuine event and operations verification'));db.commit()


def test_prospective_requires_first_acceptance_contract_and_operational_verification(ready_purchase,monkeypatch):
    v=ready_purchase
    with v.sessions() as db:
        setup(v,db)
        with pytest.raises(HTTPException):capi.save_review(db,user(v,db),rollout_review(db,v))
        mock_complete_contract(monkeypatch)
        with pytest.raises(HTTPException):capi.save_review(db,user(v,db),rollout_review(db,v))


def test_prospective_watermarks_block_old_orders_and_backdated_payments(ready_purchase,monkeypatch):
    import meta_prospective_authorization as prospective
    from uuid import uuid4
    v=ready_purchase
    with v.sessions() as db:
        accepted_first(v,db,monkeypatch)
        approval=capi.save_review(db,user(v,db),rollout_review(db,v));db.commit()
        monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0);monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','')
        monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID',approval.id);monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED',True)
        assert prospective.state(db)['rollout_enabled'] and not prospective.allows(db,db.get(SalesOrder,v.order))
        fresh=SalesOrder(internal_order_number='SYNTHETIC-FUTURE',idempotency_key=uuid4().hex,customer_name='Synthetic future',whatsapp_phone='94770000000',created_by='fixture');db.add(fresh);db.flush()
        from meta_intelligence_service import prepare_intent
        intent=prepare_intent(db,fresh.id,datetime.utcnow());db.commit()
        assert prospective.allows(db,fresh)
        intent.event_time=approval.created_at-timedelta(seconds=1);db.commit();assert not prospective.allows(db,fresh)
        intent.event_time=datetime.utcnow();db.commit();assert prospective.allows(db,fresh)
        capi.save_review(db,user(v,db),rollout_review(db,v,decision='REVOKE'));db.commit()
        assert not prospective.allows(db,fresh) and not prospective.state(db)['rollout_enabled']


def test_prospective_worker_sends_only_a_new_eligible_purchase(ready_purchase,monkeypatch):
    from uuid import uuid4
    from models import SalesOrderLine
    from sales_pipeline_models import SalesOpportunity
    from test_meta_intelligence import attach,pay
    import meta_prospective_authorization as prospective
    v=ready_purchase
    with v.sessions() as db:
        accepted_first(v,db,monkeypatch)
        authorization=capi.save_review(db,user(v,db),rollout_review(db,v));db.commit()
        monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0);monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','')
        monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID',authorization.id);monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED',True)
        old=db.get(SalesOpportunity,v.op);old.active_conversation_id=None;db.flush()
        op=SalesOpportunity(conversation_id=v.conversation,active_conversation_id=v.conversation,lead_id=old.lead_id,customer_id=v.customer,assigned_user_id=v.uid,independent=1,channel='WHATSAPP',created_at=datetime.utcnow(),data={'stage':'NEW','product':'Synthetic future','precision':'UNKNOWN'});db.add(op);db.commit();v.op=op.id
    attach(v,offset=0.001,click='synthetic-new-original-click')
    with v.sessions() as db:
        order=SalesOrder(internal_order_number='SYNTHETIC-AUTOMATIC-FUTURE',idempotency_key=uuid4().hex,crm_conversation_id=v.conversation,customer_id=v.customer,customer_name='Synthetic future',whatsapp_phone=db.get(SalesOrder,v.order).whatsapp_phone,created_by=user(v,db).username,order_status='CONFIRMED',payment_status='UNPAID',grand_total=3500,subtotal=3500,currency='LKR',shopify_order_id='gid://shopify/Order/992');db.add(order);db.flush()
        db.add(SalesOrderLine(sales_order_id=order.id,shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/1',product_name_snapshot='Synthetic future',quantity=1,unit_price=3500,line_total=3500))
        op=db.get(SalesOpportunity,v.op);op.order_id=order.id;op.data={**op.data,'order_id':order.id};db.commit();v.order=order.id
    pay(v)
    with v.sessions() as db:
        manual.save(db,user(v,db),v.order,consent_payload(db,v));db.commit()
        result=capi.preflight(db,v.order)
        assert result['eligible_for_preflight'],result['blockers']
        assert not result['ownership']['verified'] and result['ownership']['dual_reporting']['classification']=='ADMIN_ACCEPTED_PROSPECTIVE_DUAL_RISK'
    calls=[]
    assert worker.tick(v.sessions,lambda *args:calls.append(args[0].order_id) or worker.client.Outcome('ACCEPTED',200,None,'SyntheticFutureTrace',True))
    assert calls==[v.order]
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('Future replay'))
    with v.sessions() as db:
        receipt=db.query(Receipt).filter_by(intent_id=__import__('meta_intelligence_service').stable_id(v.order)).one()
        assert receipt.context['prospective_authorization_id']==authorization.id and not receipt.context['exclusive_ownership_claimed']


def test_prospective_adapter_cannot_be_enabled_without_database_authorization_check(ready_purchase,monkeypatch):
    import httpx
    import meta_conversions_client as client
    from test_meta_phase2 import purchase,CONFIG,CONTRACT
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0);monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','')
    event,snapshot=purchase()
    outcome=client.Client(CONFIG,contract=CONTRACT,prospective=True,transport=httpx.MockTransport(lambda r:pytest.fail('No database approval'))).submit(event,snapshot)
    assert outcome.code=='ACTIVATION_SCOPE_BLOCKED' and not outcome.request_attempted


def test_existing_preflight_does_not_allow_another_processing_claim(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        setup(v,db);row=capi.save_review(db,user(v,db),review(db,v));db.commit()
        intent=db.query(Intent).one();intent.status='PROCESSING';intent.attempts=1;intent.processing_at=datetime.utcnow();db.commit()
        assert 'PRIOR_ACCEPTED_UNCERTAIN_OR_TERMINAL_EVENT' in capi.preflight(db,v.order)['blockers']
        assert 'PRIOR_ACCEPTED_UNCERTAIN_OR_TERMINAL_EVENT' in capi.preflight(db,v.order,claim=('different',1,intent.processing_at.isoformat()))['blockers']


def test_risk_expiry_and_changed_purchase_do_not_restore_older_authorizations(ready_purchase,monkeypatch):
    v=ready_purchase
    with v.sessions() as db:
        order=setup(v,db);row=capi.save_review(db,user(v,db),review(db,v));db.commit();original=deepcopy(row.data)
        order.grand_total+=1;db.commit()
        assert not dual.state(db,order)['commercial_acceptance_verified'] and row.data==original
        order.grand_total-=1;db.commit()
        class Later(datetime):
            @classmethod
            def now(cls,tz=None):return datetime.now(tz)+timedelta(hours=1)
        monkeypatch.setattr(dual,'datetime',Later)
        assert not dual.state(db,order)['commercial_acceptance_verified']


def test_prospective_rollout_rejects_wrong_first_receipt_dataset(ready_purchase,monkeypatch):
    import meta_prospective_authorization as prospective
    v=ready_purchase
    with v.sessions() as db:
        accepted_first(v,db,monkeypatch)
        assert prospective.first_verified(db,db.query(Intent).one().id)
        from meta_intelligence_models import MetaIntelligencePolicy
        cfg=db.get(MetaIntelligencePolicy,1);cfg.data={**cfg.data,'dataset_id':'different'};db.commit()
        assert not prospective.first_verified(db,db.query(Intent).one().id)


def test_revocation_between_claim_and_http_stops_transport(ready_purchase,monkeypatch):
    from contextlib import contextmanager
    import httpx
    import meta_conversions_client as adapter
    v=ready_purchase;mock_complete_contract(monkeypatch);monkeypatch.setattr(adapter,'DOCUMENTATION_VERIFIED',True)
    with v.sessions() as db:setup(v,db);capi.save_review(db,user(v,db),review(db,v));db.commit()
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    @contextmanager
    def revoke_at_io_boundary():
        with v.sessions() as db:capi.save_review(db,user(v,db),review(db,v,decision='REVOKE'));db.commit()
        yield
    monkeypatch.setattr(adapter,'private_io',revoke_at_io_boundary)
    original=adapter.Client.__init__
    def mocked(self,config,**kwargs):return original(self,config,transport=httpx.MockTransport(lambda request:pytest.fail('Revoked authorization sent')),**kwargs)
    monkeypatch.setattr(adapter.Client,'__init__',mocked)
    assert worker.tick(v.sessions)
    with v.sessions() as db:
        intent=db.query(Intent).one();receipt=db.query(Receipt).one()
        assert intent.status=='REQUIRES_RECONCILIATION' and intent.reason=='AUTHORIZATION_CHANGED'
        assert receipt.context['transport_attempted'] is False
        assert __import__('meta_production_monitor').summary(db)['potential_cross_dataset_duplicate_receipts']==0
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('Revoked claim replayed'))


def test_unattempted_readiness_block_is_deferred_without_provider_retry(ready_purchase,monkeypatch):
    import meta_prospective_authorization as prospective
    v=ready_purchase
    monkeypatch.setattr(settings,'META_CONVERSIONS_LIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_ORDER_ID',0);monkeypatch.setattr(settings,'META_CONVERSIONS_ACTIVATION_EXPIRES_AT','')
    monkeypatch.setattr(prospective,'state',lambda db:{'rollout_enabled':True,'starts_at':'2020-01-01T00:00:00','order_watermark':0,'evidence_id':1})
    monkeypatch.setattr(worker,'verified_configuration',lambda *args:False)
    assert worker.tick(v.sessions,lambda *args:pytest.fail('Unverified purchase sent'))
    with v.sessions() as db:
        intent=db.query(Intent).one();assert intent.attempts==0 and intent.next_at>datetime.utcnow()
        assert db.query(Attempt).count()==0
    assert not worker.tick(v.sessions,lambda *args:pytest.fail('Busy loop or provider replay'))
