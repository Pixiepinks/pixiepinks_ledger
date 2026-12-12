"""Phase 2I synthetic evidence; no test proves actual Meta acceptance."""
from datetime import datetime,timedelta
import hashlib,hmac,json,copy
import pytest
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,approve_local_reviews,user,policy_payload
from test_meta_customer_permission import payload
from test_meta_intelligence import attach,pay
from models import SalesOrder,SalesPayment,WhatsAppConversation as Conversation,User
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaOpportunityAttribution as Attribution,MetaReferralEvidence as Referral,MetaIntelligencePolicy as Policy
import meta_phase2i_diagnostics as diag
import meta_customer_permission as permission
import meta_capi_readiness as capi
from settings import settings


def test_explanations_are_readonly_private_and_show_contract_only_candidate(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);permission.save(db,user(v,db),v.order,payload(db,v));db.commit()
        money=copy.deepcopy(db.query(Intent).one().snapshot)
        result=diag.summary(db);text=json.dumps(result)
        assert result['signed_capture_scan']['valid_retained_click_linkages']==1
        assert result['candidate_scope']['category_counts']['contract_only_blocked']==1
        assert result['manual_permission_records']['rows'][0]['matching']['verified']
        assert not db.new and not db.dirty and db.query(Intent).one().snapshot==money
        for private in ['private-click','Never transmit','dedicated-test-token-DO-NOT-PRINT','"message_text":','"customer_id":','"phone_number":']:assert private not in text
        assert result['database_write_count']==result['external_api_requests']==0 and not result['live_ready']
    assert not v.sends


def test_current_policy_reapproval_explains_manual_approval_rejection_without_rebinding(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);row,_=permission.save(db,user(v,db),v.order,payload(db,v));db.commit();original=copy.deepcopy(row.data)
        p=policy_payload();p['expected_id']=capi.privacy_policy(db)['evidence_id'];capi.save_review(db,user(v,db),p);db.commit()
        explanation=diag.permission(db,db.get(SalesOrder,v.order))
        assert 'GLOBAL_POLICY_EVIDENCE_CHANGED' in explanation['rejection_reasons']
        assert 'INTEGRATION_OR_PURCHASE_REVIEW_BINDING_CHANGED' in explanation['rejection_reasons'] and not explanation['verified']
        assert row.data==original and not db.dirty


def test_changed_opportunity_context_and_decline_are_explained(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);row,_=permission.save(db,user(v,db),v.order,payload(db,v));db.commit()
        permission.save(db,user(v,db),v.order,payload(db,v,'DECLINED'));db.commit()
        older=diag.permission(db,db.get(SalesOrder,v.order),record=row)
        assert not older['verified'] and 'RECORD_NOT_EFFECTIVE_LATEST_APPLICABLE_DECISION' in older['rejection_reasons']
        op=db.get(Opportunity,v.op);op.order_id=None;op.data={**op.data,'order_id':None};db.commit()
        p=diag.permission(db,db.get(SalesOrder,v.order));assert 'CANONICAL_PURCHASE_CONTEXT_CHANGED' in p['rejection_reasons'] and not p['verified']


def test_later_click_is_explained_never_assigned_to_older_purchase(ready_purchase):
    v=ready_purchase
    attach(v,offset=-30,bind=False)
    with v.sessions() as db:
        from meta_intelligence_models import MetaReferralEvidence
        # Existing original attribution stays pinned. Diagnostics must not repair it.
        attr=db.get(Attribution,v.op);before=attr.last_referral_id
        result=capi.preflight(db,v.order)
        assert result['investigation']['attribution']['cohort']['captures_after_opportunity_creation']==1
        assert attr.last_referral_id==before and not db.new and not db.dirty


def test_truncated_categories_are_not_full_counts(ready_purchase,monkeypatch):
    v=ready_purchase
    with v.sessions() as db:
        # Reuse existing summary's bounded SQL path; duplicate order stubs need no fabricated payment.
        from uuid import uuid4
        rows=[SalesOrder(internal_order_number='SYNTHETIC-TRUNCATED-'+str(i),idempotency_key=uuid4().hex,customer_name='Synthetic',whatsapp_phone='94770000000',crm_conversation_id=v.conversation,created_by='synthetic') for i in range(101)]
        db.add_all(rows);db.commit()
        state=capi.phase2.readiness(db)
        monkeypatch.setattr(capi,'preflight',lambda *a,**k:{'eligible_for_preflight':False,'controlled_test_ready':False,'live_ready':False,'blockers':['ORIGINAL_SIGNED_WHATSAPP_AD_REFERRAL_REQUIRED']})
        result=capi.candidate_summary(db,state=state)
        assert result['truncated'] and result['category_counts'] is None and result['eligible_count'] is None
        assert result['categories_in_examined_scope']['missing_attribution']==100


def test_signed_webhook_to_new_canonical_order_and_original_payment(configured,monkeypatch):
    v=configured
    from test_whatsapp_referrals import payload as inbound
    with v.sessions() as db:
        old=db.get(Opportunity,v.op);old.created_at=datetime.utcnow()-timedelta(seconds=10)
        phone=db.get(Conversation,v.conversation).phone_number;db.add(Policy(id=1,version=1,data={**__import__('test_meta_phase2').CONFIG,'page_id':'400','api_number':'+94700000000'}));db.commit()
    body=inbound(mid='wamid.synthetic-phase2i');entry=body['entry'][0];entry['id']='90001';value=entry['changes'][0]['value'];value['metadata']={'phone_number_id':'80001'};value['messages'][0]['from']=phone;value['messages'][0]['timestamp']=str(int(datetime.utcnow().timestamp()))
    raw=json.dumps(body).encode();signature='sha256='+hmac.new(settings.META_APP_SECRET.encode(),raw,hashlib.sha256).hexdigest()
    assert v.client.post('/webhook',content=raw,headers={'Content-Type':'application/json','X-Hub-Signature-256':signature}).status_code==200
    with v.sessions() as db:
        assert db.query(Referral).count()==1
        old=db.get(Opportunity,v.op);old.active_conversation_id=None;db.flush()
        op=Opportunity(conversation_id=v.conversation,active_conversation_id=v.conversation,lead_id=old.lead_id,customer_id=v.customer,assigned_user_id=v.uid,independent=1,channel='WHATSAPP',created_at=datetime.utcnow(),data={'stage':'NEW','product':'Synthetic product','precision':'UNKNOWN'});db.add(op);db.commit();oid=op.id;version=op.version
    token=v.client.get('/api/sales-orders/csrf').json()['csrf_token']
    request={'customer_id':v.customer,'customer_name':'Synthetic purchaser','whatsapp_phone':phone,'crm_conversation_id':v.conversation,'delivery_method':'PICKUP','lines':[{'shopify_product_id':'gid://shopify/Product/1','shopify_variant_id':'gid://shopify/ProductVariant/1','quantity':1}]}
    response=v.client.post('/api/sales-orders',json=request,headers={'X-CSRF-Token':token,'Idempotency-Key':'synthetic-phase2i-order','X-Sales-Pipeline-Opportunity':str(oid),'X-Sales-Pipeline-Version':str(version)})
    assert response.status_code==201,response.text
    v.order=response.json()['order']['id'];v.op=oid
    with v.sessions() as db:
        from sales_order_service import transition_order
        order=db.get(SalesOrder,v.order)
        transition_order(db,order,'AWAITING_CUSTOMER_CONFIRMATION',user(v,db).username,'Synthetic actual customer confirmation');
        transition_order(db,order,'CONFIRMED',user(v,db).username,'Synthetic genuine purchase workflow');db.commit()
    pay(v)
    with v.sessions() as db:
        approve_local_reviews(v,db);permission.save(db,user(v,db),v.order,payload(db,v));db.commit()
        result=capi.preflight(db,v.order)
        assert result['signed_attribution'] and result['privacy']['verified'] and result['ownership']['verified']
        assert set(result['blockers'])<=diag.CONTRACT_BLOCKS,result['blockers']
        intent=db.query(Intent).filter_by(order_id=v.order).one();payment=db.query(SalesPayment).filter_by(sales_order_id=v.order,verification_status='VERIFIED').one()
        assert intent.event_time==payment.verified_at and intent.attempts==0
    assert not v.sends


def test_checklist_cannot_mark_unknown_age_or_conflicting_identity_verified(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        result=capi.preflight(db,v.order)
        result['blockers']+=['EVENT_SUBMISSION_AGE_UNVERIFIED','CAPTURED_CUSTOMER_IDENTITY_CONFLICT','FROZEN_PURCHASE_CHANGED']
        checks={row['key']:row['status'] for row in diag.checklist(result)}
        assert checks['event_age']==checks['canonical_customer']==checks['duplicate_prevention']=='BLOCKED'
