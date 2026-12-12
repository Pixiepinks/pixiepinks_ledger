"""Bounded, sanitized purchase investigation. No intent creation or external IO."""
from sqlalchemy import func
from models import SalesOrder,SalesPayment
from sales_pipeline_models import SalesOpportunity
from meta_intelligence_models import MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent
from settings import settings
import meta_capi_readiness as capi
import meta_customer_permission as manual
from customer_lifecycle import purchase


def stamp(value):return value.isoformat()+'Z' if value else None

def order_details(db,order,state=None):
    result=capi.preflight(db,order.id,state=state)
    ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all();op=ops[0] if len(ops)==1 else None
    intent=db.query(Intent).filter_by(order_id=order.id).first()
    financial,error=purchase(db,order)
    latest=db.query(func.max(SalesPayment.verified_at)).filter_by(sales_order_id=order.id,verification_status='VERIFIED',currency=order.currency).scalar()
    qualified=bool(financial and not error and order.payment_status=='PAID' and financial['refunded']==0)
    reasons=[]
    if not intent:
        if order.sales_channel in {'POS','EXTERNAL'}:reasons.append('CHANNEL_NOT_IN_CRM_PURCHASE_HOOK')
        if not all(getattr(settings,key) for key in ('META_AD_ATTRIBUTION_ENABLED','META_CONVERSIONS_API_ENABLED','META_CONVERSIONS_AUTO_PURCHASE_ENABLED')):reasons.append('PURCHASE_CAPTURE_FLAGS_CURRENTLY_DISABLED_HISTORICAL_STATE_UNKNOWN')
        if error:reasons.append('CURRENT_FINANCIAL_QUALIFICATION_FAILED')
        if not qualified:reasons.append('CURRENT_VERIFIED_FULL_UNREFUNDED_PAYMENT_REQUIRED')
        if not latest:reasons.append('ORIGINAL_VERIFIED_RECEIPT_TIMESTAMP_UNAVAILABLE')
        reasons.append('HISTORICAL_HOOK_FLAGS_TIMING_AND_FLUSH_STATE_NOT_RECONSTRUCTABLE_FROM_CURRENT_RECORD')
    permission=result['investigation']['permission'];attr=result['investigation']['attribution']
    return {'order_id':order.id,'reference':order.internal_order_number,'opportunity_reference':'OP-'+str(op.id) if op else None,
            'attribution':attr,'opportunity_created_at':stamp(op.created_at) if op else None,'order_created_at':stamp(order.created_at),
            'latest_verified_receipt_at':stamp(latest),'verified_payment_completion_at':stamp(intent.event_time) if intent and 'ORIGINAL_VERIFIED_PURCHASE_TIMESTAMP_UNAVAILABLE' not in result['blockers'] else stamp(latest) if not intent and qualified else None,
            'completion_time_basis':'ORIGINAL_INTENT' if intent else 'CURRENT_QUALIFIED_LATEST_RECEIPT_NOT_REPLAY_AUTHORIZATION' if qualified else 'UNVERIFIED',
            'identity_checks':{'exact_opportunity_order':bool(op and op.data.get('order_id')==order.id),'conversation_matches':bool(op and op.conversation_id==order.crm_conversation_id),'canonical_purchaser_matches':manual.canonical_context(db,order) is not None,'selected_signed_referral_matches':result['signed_attribution']},
            'purchase_intent_present':bool(intent),'missing_intent_reasons':reasons,'historical_intent_creation_permitted':False,
            'permission':permission,'shopify':{'order_associated':bool(order.shopify_order_id),'draft_associated':bool(order.shopify_draft_order_id),
            'ownership_verified':result['ownership']['verified'],'native_purchase_behavior':'NOT_VERIFIED_FROM_LOCAL_MIRROR',
            'classification':'MIRRORED_OWNERSHIP_REQUIRES_EXTERNAL_EVIDENCE' if order.shopify_order_id or order.shopify_draft_order_id else 'NO_LOCAL_MIRROR_EXCLUSIVE_OWNERSHIP_STILL_REQUIRES_REVIEW'},
            'distinctions':{'permission_recorded':permission['record_count']>0,'permission_currently_verified':permission['verified'],
            'advertisement_referral_available':attr['selected_capture']['capture_present'],'purchase_attribution_verified':result['signed_attribution'],
            'shopify_ownership_verified':result['ownership']['verified'],'eligible_except_external_contract':bool(result['blockers']) and set(result['blockers'])<=__import__('meta_phase2i_diagnostics').CONTRACT_BLOCKS,
            'fully_eligible_for_transmission':result['live_ready']},'blockers':result['blockers']}


def summary(db):
    # Use attribution.order_id, rather than the latest order list, to inspect every
    # retained historical association, including dangling or conflicting ones.
    ids=db.query(Attribution.order_id).filter(Attribution.order_id.is_not(None)).distinct()
    total=ids.count();selected=[oid for oid, in ids.order_by(Attribution.order_id).limit(200)]
    state=capi.phase2.readiness(db);details=[]
    for oid in selected:
        order=db.get(SalesOrder,oid)
        detail=order_details(db,order,state) if order else {'order_id':oid,'blockers':['ATTRIBUTION_REFERENCES_MISSING_ORDER']}
        attrs=db.query(Attribution).filter_by(order_id=oid).order_by(Attribution.opportunity_id).limit(201).all()
        detail['retained_attribution_associations']=[{'opportunity_reference':'OP-'+str(a.opportunity_id),'classification':a.classification if a.classification in {'PAID_META_CONFIRMED','PAID_META_UNRESOLVED','ORGANIC','UNKNOWN'} else 'UNRECOGNIZED_CLASSIFICATION','selected_capture_present':bool(a.last_referral_id)} for a in attrs[:200]]
        detail['attribution_association_scan_truncated']=len(attrs)>200;details.append(detail)
    return {'mode':'READ_ONLY','attribution_linked_orders':{'total':total,'examined':len(selected),'truncated':total>200,'rows':details},
            'permission_scope':{'new_record_version':manual.SCOPE_VERSION,'legacy_records_rewritten':False,'historical_component_reconstruction':'UNAVAILABLE_FOR_LEGACY_HASH_ONLY_EVIDENCE',
            'confirmed_code_defect':'LEGACY_PERMISSION_SCOPE_INCLUDES_SHOPIFY_DRAFT_AND_ORDER_IDENTIFIERS','payment_dispatch_delivery_status_directly_in_legacy_hash':False,
            'technical_ownership_gate_preserved':True},'future_purchase_readiness':{'physical_delivery_required_for_intent':False,'historical_intents_backfilled':False,'official_contract':capi.contract_evidence(),'controlled_method':capi.controlled_method(),'live_sending_enabled':settings.META_CONVERSIONS_LIVE_SEND_ENABLED},'database_write_count':0,'external_api_requests':0}
