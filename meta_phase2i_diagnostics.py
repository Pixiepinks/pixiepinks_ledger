"""Read-only Phase 2I explanations. Never binds clicks, repairs consent or creates intents."""
from collections import Counter
from datetime import datetime
import re
from sqlalchemy import func
from models import SalesOrder,User,WhatsAppConversationMessage as Message,WhatsAppMessageReferral as Raw
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_intelligence_models import MetaReferralEvidence as Referral,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from meta_phase2_models import MetaReadinessEvidence as Evidence
import meta_capi_readiness as capi
import meta_customer_permission as manual
import meta_intelligence_service as original
import staff_access

CONTRACT_BLOCKS={'OFFICIAL_API_CONTRACT_UNVERIFIED','FIRST_PARTY_WHATSAPP_CONTRACT_UNVERIFIED','OFFICIAL_WHATSAPP_TEST_METHOD_UNVERIFIED','WHATSAPP_TEST_METHOD_UNVERIFIED'}


def click_checks(db,row):
    if not row:return {'capture_present':False,'click_present':False,'retained_linkage_valid':False}
    raw=db.get(Raw,row.referral_id);message=db.get(Message,row.message_id)
    click=row.data.get('ctwa_clid')
    valid_click=isinstance(click,str) and bool(re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',click))
    valid=bool(raw and message and raw.message_id==row.message_id and message.whatsapp_message_id==row.provider_id and message.direction=='inbound' and message.created_at==row.occurred_at and raw.ctwa_clid==click and raw.source_id==row.data.get('source_id') and row.data.get('source_type')=='ad' and re.fullmatch('[0-9]{1,40}',str(row.data.get('source_id',''))) and valid_click)
    return {'capture_present':True,'click_present':valid_click,'retained_linkage_valid':valid}


def permission(db,order,record=None):
    policy=capi.privacy_policy(db);identity=manual.canonical_context(db,order)
    latest=capi.scope_review(db,capi.SHARING,order);restriction=capi.customer_restriction(db,order)
    records=db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['order_id'].as_integer()==order.id).order_by(Evidence.id.desc()).limit(501).all()
    row=record or latest or next((r for r in records if r.data.get('origin')==manual.ORIGIN),None)
    reasons=[]
    if not policy['verified']:reasons.append('GLOBAL_POLICY_NOT_CURRENTLY_APPROVED')
    if not records:reasons.append('NO_PURCHASE_PERMISSION_RECORD')
    if row:
        if not identity or row.data.get('canonical_binding')!=identity['binding']:reasons.append('CANONICAL_PURCHASE_CONTEXT_CHANGED')
        if row.data.get('customer_id')!=order.customer_id:reasons.append('CUSTOMER_ASSOCIATION_CHANGED')
        if row.data.get('conversation_id')!=order.crm_conversation_id:reasons.append('CONVERSATION_ASSOCIATION_CHANGED')
        if identity and row.data.get('opportunity_id')!=identity['opportunity_id']:reasons.append('OPPORTUNITY_ASSOCIATION_CHANGED')
        if row.data.get('policy_evidence_id')!=policy['evidence_id']:reasons.append('GLOBAL_POLICY_EVIDENCE_CHANGED')
        if row.data.get('policy_version')!=policy['policy_version']:reasons.append('NOTICE_VERSION_MISMATCH')
        if row.data.get('policy_url')!=manual.NOTICE:reasons.append('NOTICE_REFERENCE_MISMATCH')
        actor=db.get(User,row.actor_id)
        if not actor or not actor.is_active or not staff_access.allowed(actor,manual.GRANT):reasons.append('RECORDING_STAFF_AUTHORIZATION_NOT_CURRENT')
        if not manual.binding_matches(db,order,row):reasons.append('INTEGRATION_OR_PURCHASE_REVIEW_BINDING_CHANGED')
        if latest and latest.id>row.id:reasons.append('MANUAL_RECORD_SUPERSEDED_BY_LATER_DECISION')
        if row.data.get('decision')!='APPROVE':reasons.append('LATEST_MANUAL_DECISION_NOT_AGREEMENT')
    if restriction:
        if restriction.data.get('decision')=='OPT_OUT':reasons.append('CUSTOMER_WIDE_WITHDRAWAL_ACTIVE')
        elif not latest or latest.id<restriction.id:reasons.append('FRESH_AGREEMENT_REQUIRED_AFTER_REOPEN_REVIEW')
    status=capi.sharing_status(db,order)
    verified=status['verified'] and (record is None or latest is not None and latest.id==record.id)
    if record is not None and (not latest or latest.id!=record.id):reasons.append('RECORD_NOT_EFFECTIVE_LATEST_APPLICABLE_DECISION')
    if not verified and not reasons:reasons.append('NO_CURRENT_APPLICABLE_APPROVAL')
    return {'verified':verified,'effective_current_agreement_verified':status['verified'],'record_count':db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['order_id'].as_integer()==order.id).count(),'examined_record_count':len(records),'record_scan_truncated':len(records)>500,'manual_record_present':bool(row and row.data.get('origin')==manual.ORIGIN),'manual_evidence_id':row.id if row else None,'applicable_evidence_id':latest.id if latest else None,'current_policy_evidence_id':policy['evidence_id'],'rejection_reasons':sorted(set(reasons)) if not verified else [],'automatic_rebinding_permitted':False,'binding_components':manual.binding_checks(db,order,row)}


def explain_order(db,order,result):
    ops=db.query(Opportunity).filter_by(order_id=order.id).limit(2).all();op=ops[0] if len(ops)==1 else None
    attr=db.get(Attribution,op.id) if op else None;selected=db.get(Referral,attr.last_referral_id) if attr and attr.last_referral_id else None
    reasons=[];cohort={}
    if not op:reasons.append('MISSING_OR_AMBIGUOUS_ORDER_OPPORTUNITY')
    else:
        if op.data.get('order_id')!=order.id or op.conversation_id!=order.crm_conversation_id:reasons.append('ORDER_OPPORTUNITY_ASSOCIATION_MISMATCH')
        query=db.query(Referral).filter(Referral.conversation_id==op.conversation_id)
        previous=db.query(func.max(Opportunity.created_at)).filter(Opportunity.conversation_id==op.conversation_id,Opportunity.id!=op.id,Opportunity.created_at<=op.created_at).scalar()
        lower=max(op.created_at-original.WINDOW,previous) if previous else op.created_at-original.WINDOW
        before=query.filter(Referral.occurred_at<=op.created_at,Referral.occurred_at>lower)
        consumed=db.query(Attribution.last_referral_id).filter(Attribution.last_referral_id.is_not(None),Attribution.opportunity_id!=op.id)
        cohort={'same_conversation_captures':query.count(),'captures_after_opportunity_creation':query.filter(Referral.occurred_at>op.created_at).count(),'captures_in_original_opportunity_window':before.count(),'window_captures_consumed_by_other_opportunities':before.filter(Referral.id.in_(consumed)).count(),'order_predates_first_capture':False}
        first=query.order_by(Referral.occurred_at).first()
        cohort['order_predates_first_capture']=bool(first and order.created_at<first.occurred_at)
        if not attr:reasons.append('NO_RETAINED_OPPORTUNITY_ATTRIBUTION')
        else:
            if attr.order_id!=order.id:reasons.append('ATTRIBUTION_ORDER_ASSOCIATION_MISMATCH')
            if attr.classification!='PAID_META_CONFIRMED':reasons.append('ATTRIBUTION_NOT_CONFIRMED_SIGNED_CLICK')
            if not attr.last_referral_id:reasons.append('NO_RETAINED_SELECTED_REFERRAL')
        if cohort['captures_after_opportunity_creation'] and not cohort['captures_in_original_opportunity_window']:reasons.append('CAPTURES_POSTDATE_THIS_PURCHASE_OPPORTUNITY')
        if not cohort['same_conversation_captures']:reasons.append('NO_CAPTURED_REFERRAL_FOR_EXACT_CONVERSATION')
        if cohort['order_predates_first_capture']:reasons.append('ORDER_PREDATES_AVAILABLE_CAPTURE')
    checks=click_checks(db,selected)
    if selected and not checks['click_present']:reasons.append('SELECTED_REFERRAL_MISSING_VALID_ORIGINAL_CLICK')
    if selected and not checks['retained_linkage_valid']:reasons.append('SELECTED_REFERRAL_RAW_MESSAGE_LINKAGE_INVALID')
    if not result['signed_attribution']:reasons.append('ORIGINAL_SIGNED_ATTRIBUTION_NOT_VERIFIED')
    return {'attribution':{'classification':attr.classification if attr else None,'reason':attr.reason if attr and attr.reason in {'LOCAL_30_DAY_OPPORTUNITY_CREATION_MODEL','NO_VERIFIED_CLICK_FOR_THIS_INTENT'} else 'PRIVATE_REFERENCE_OMITTED' if attr else None,'selected_capture':checks,'cohort':cohort,'rejection_reasons':sorted(set(reasons)),'historical_repair_permitted':False},'permission':permission(db,order),'ownership':{'verified':result['ownership']['verified'],'mirrored_shopify_order':bool(order.shopify_order_id),'mirrored_shopify_draft':bool(order.shopify_draft_order_id),'native_selective_exclusion_verified':False,'dual_reporting':result['ownership'].get('dual_reporting'),'reporting_authorized':result['ownership'].get('reporting_authorized',False)},'production_cause_requires_actual_readonly_output':True}


def checklist(result):
    blocks=set(result['blockers']);details=result['investigation'];attr=details['attribution'];items=[]
    def add(key,passed,action):items.append({'key':key,'status':'VERIFIED' if passed else 'BLOCKED','administrator_action':action})
    add('original_signed_referral',result['signed_attribution'],'Review the exact signed message/capture; never assign a newer click to an older purchase.')
    add('original_ctwa_clid',attr['selected_capture']['click_present'] and attr['selected_capture']['retained_linkage_valid'],'A missing original click cannot be fabricated; inspect the signed referral cohort.')
    add('opportunity_order_linkage',not blocks&{'AMBIGUOUS_OR_MISSING_OPPORTUNITY','EXPLICIT_ORDER_OPPORTUNITY_IDENTITY_UNVERIFIED','EXPLICIT_SIGNED_ATTRIBUTION_REQUIRED'},'Review the exact canonical opportunity and existing order association.')
    add('canonical_customer',not blocks&{'CANONICAL_CUSTOMER_IDENTITY_UNVERIFIED','AMBIGUOUS_OR_MISSING_OPPORTUNITY','CAPTURED_CUSTOMER_IDENTITY_CONFLICT'},'Resolve identity through existing authorized review; do not infer from names/phones.')
    add('verified_payment',bool(result['purchase_value']) and not blocks&{'VERIFIED_FULL_PAYMENT_REQUIRED','ORIGINAL_FINANCIAL_SNAPSHOT_MISMATCH','ORIGINAL_VERIFIED_PURCHASE_TIMESTAMP_UNAVAILABLE','ORIGINAL_PURCHASE_INTENT_REQUIRED'},'Use genuine verified full payment and its original completion time; do not retimestamp.')
    add('customer_permission',details['permission']['verified'],'Review the purchase-specific permission rejection reasons; obtain real evidence, never rebind automatically.')
    add('privacy_policy',not blocks&{'PRIVACY_DATA_SHARING_UNVERIFIED'},'Administrator reviews current structured notice, legal basis and expiry separately.')
    add('reporting_authorization',result['ownership'].get('reporting_authorized',result['ownership']['verified']),'Review exclusive ownership or a separate current administrator dual-reporting risk authorization; commercial acceptance is not Meta platform permission.')
    add('event_age',not blocks&{'EXPIRED_PURCHASE_EVENT','FUTURE_PURCHASE_EVENT','ORIGINAL_PURCHASE_INTENT_REQUIRED','EVENT_SUBMISSION_AGE_UNVERIFIED','PURCHASE_PRECEDES_REFERRAL'},'Use a new genuine eligible purchase; never alter the original event time.')
    add('whatsapp_payload',result['payload_validation']=='VALIDATED','Resolve the official contract and original evidence; provisional preview is not submission approval.')
    add('duplicate_prevention',not blocks&{'PRIOR_ACCEPTED_UNCERTAIN_OR_TERMINAL_EVENT','PRIOR_ACCEPTED_OR_UNCERTAIN_ATTEMPT','PURCHASE_IDENTITY_MISMATCH','FROZEN_PURCHASE_CHANGED'},'Review the original event/attempt; uncertain submissions cannot be replayed.')
    add('official_contract',not blocks&CONTRACT_BLOCKS,'Obtain authoritative first-party WhatsApp evidence; do not use a partner placeholder or a harmless-sandbox claim.')
    return items


def categories(results):
    counts=Counter({k:0 for k in ['fully_eligible','contract_only_blocked','missing_attribution','missing_permission','unverified_ownership','expired_events','other_blockers']})
    covered=CONTRACT_BLOCKS|{'EXPLICIT_SIGNED_ATTRIBUTION_REQUIRED','ORIGINAL_SIGNED_WHATSAPP_AD_REFERRAL_REQUIRED','CUSTOMER_CAPI_SHARING_UNVERIFIED','SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED','EXPIRED_PURCHASE_EVENT'}
    for r in results:
        b=set(r['blockers']);counts['fully_eligible']+=not b;counts['contract_only_blocked']+=bool(b) and b<=CONTRACT_BLOCKS
        counts['missing_attribution']+=bool(b&{'EXPLICIT_SIGNED_ATTRIBUTION_REQUIRED','ORIGINAL_SIGNED_WHATSAPP_AD_REFERRAL_REQUIRED'})
        counts['missing_permission']+='CUSTOMER_CAPI_SHARING_UNVERIFIED' in b;counts['unverified_ownership']+='SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED' in b
        counts['expired_events']+='EXPIRED_PURCHASE_EVENT' in b;counts['other_blockers']+=bool(b-covered)
    return dict(counts)


def summary(db):
    refs=db.query(Referral).order_by(Referral.id).limit(5001).all();truncated=len(refs)>5000;refs=refs[:5000]
    valid=sum(click_checks(db,r)['retained_linkage_valid'] for r in refs)
    query=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.is_not(None));total=query.count();orders=query.order_by(SalesOrder.id.desc()).limit(100).all()
    state=capi.phase2.readiness(db);views=[capi.preflight(db,o.id,state=state) for o in orders];ids={o.id for o in orders}
    manual_query=db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['origin'].as_string()==manual.ORIGIN)
    manual_rows=manual_query.order_by(Evidence.id.desc()).limit(201).all();manual_details=[]
    for row in manual_rows[:200]:
        oid=row.data.get('order_id');order=db.get(SalesOrder,oid) if type(oid) is int else None
        manual_details.append({'evidence_id':row.id,'order_id':oid if type(oid) is int else None,'in_examined_order_scope':oid in ids,'decision':row.data.get('decision'),'matching':permission(db,order,record=row) if order else {'rejection_reasons':['ORDER_NOT_FOUND']}})
    intents=db.query(Intent).order_by(Intent.created_at.desc()).limit(201).all();intent_details=[]
    for intent in intents[:200]:
        order=db.get(SalesOrder,intent.order_id)
        view=capi.preflight(db,order.id,state=state) if order else None
        intent_details.append({'order_id':intent.order_id,'state':intent.status,'reason':intent.reason,'attempts':intent.attempts,'blockers':view['blockers'] if view else ['ORDER_NOT_FOUND'],'investigation':view['investigation'] if view else None})
    return {'mode':'READ_ONLY','captured_referrals':db.query(Referral).count(),'signed_capture_scan':{'examined':len(refs),'truncated':truncated,'valid_retained_click_linkages':None if truncated else valid,'valid_in_examined_scope':valid},'linkage_coverage':{'opportunities':db.query(Opportunity).count(),'attribution_rows':db.query(Attribution).count(),'attribution_with_selected_capture':db.query(Attribution).filter(Attribution.last_referral_id.is_not(None)).count(),'attribution_linked_orders':db.query(Attribution).filter(Attribution.order_id.is_not(None)).count()},'candidate_scope':{'total':total,'examined':len(orders),'truncated':total>100,'category_counts':categories(views) if total<=100 else None,'categories_in_examined_scope':categories(views),'categories_overlap':True},'manual_permission_records':{'total':manual_query.count(),'truncated':len(manual_rows)>200,'rows':manual_details},'intents':{'total':db.query(Intent).count(),'truncated':len(intents)>200,'rows':intent_details},'contract':capi.contract_evidence(),'controlled_method':capi.controlled_method(),'live_ready':any(r['live_ready'] for r in views),'database_write_count':0,'external_api_requests':0,'raw_customer_identifiers_included':False,'raw_click_identifiers_included':False}
