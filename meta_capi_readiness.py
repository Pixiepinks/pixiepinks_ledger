"""Evidence-bound CAPI readiness and read-only genuine-purchase preflight.

No network client, financial mutations, historical capture or sending path.
Reviews append to the existing immutable readiness evidence table.
"""
from collections import Counter
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import hashlib,json,re
from sqlalchemy import or_,func
from fastapi import HTTPException
from models import SalesOrder,SalesPayment,User,WhatsAppConversation,WhatsAppConversationMessage,WhatsAppMessageReferral,MarketingConsent
from sales_pipeline_models import SalesOpportunity
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt,MetaReferralEvidence as Referral,MetaOpportunityAttribution as Attribution,MetaIntelligencePolicy as Policy
from meta_phase2_models import MetaReadinessEvidence as Evidence
from settings import settings
import meta_phase2_service as phase2
import meta_capi_verification as verification
import meta_conversions_client as client

POLICY='CAPI_PRIVACY_POLICY'
SHARING='CAPI_ORDER_SHARING'
OWNER='CAPI_OWNERSHIP_REVIEW'
AUTH='CAPI_SINGLE_AUTHORIZATION'
OPTOUT='CAPI_CUSTOMER_OPTOUT'
# The retained guide does not establish a WhatsApp-specific safe test mechanism.
# Only a reviewed source/code change can enable one; no environment/UI override.
def controlled_method():return None

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
def now():return datetime.utcnow()
def utc(value):return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value

def contract_evidence():
    claims={
        'graph_version':'v27.0 in current official WhatsApp guide and Graph dataset reference (retrieved 2026-12-06)',
        'endpoint':'POST /{dataset_id}/events',
        'permissions':'whatsapp_business_management and whatsapp_business_manage_events',
        'purchase_fields':'Purchase, event_time, business_messaging, whatsapp, whatsapp_business_account_id, original ctwa_clid, currency and numeric value',
        'timestamp':'Linked server-event parameters explicitly cover business_messaging: actual UTC Unix seconds; maximum seven days before submission (not clickless attribution window)',
        'currency_value':'WhatsApp guide links shared parameters: valid ISO 4217 three-letter currency including LKR, numeric monetary value; no advertising FX substitution',
        'deduplication':'Guide says Meta does not assist business-messaging deduplication; local order uniqueness remains required',
    }
    unresolved=['FIRST_PARTY_PARTNER_AGENT_UNVERIFIED','WHATSAPP_TEST_METHOD_UNVERIFIED','OPTIONAL_EVENT_ID_ORDER_ID_UNVERIFIED','MESSAGING_RETRY_CONTRACT_UNVERIFIED']
    return {'verified':bool(client.reviewed_contract()),'guide_sha256':client.OFFICIAL_CONTRACT_SHA256,'source':'Retained official guide and linked parameters; source hashes under docs/meta-phase2h and docs/meta-phase2j. Administrator Meta response provenance remains unverified.','review_date':'2026-12-12','guide_supported_claims':claims,'unresolved_requirements':unresolved,'mandatory_submission_blockers':[] if client.reviewed_contract() else ['FIRST_PARTY_PARTNER_AGENT_UNVERIFIED'],'optional_capabilities_not_required_for_minimal_genuine_purchase':['test_event_code','event_id','order_id'],'replay_guarantee_not_assumed':True,'test_method_verified':bool(controlled_method()),'test_event_measurement_effect':'Official using-the-api reference says test_event_code events are used for targeting and ads measurement; not a harmless sandbox','website_capi_is_not_whatsapp_proof':True}

def rows(db,kind,binding):return db.query(Evidence).filter_by(kind=kind,binding=binding).order_by(Evidence.id.desc())
def asset_binding(db):return verification.binding(phase2.config(db))
def latest_policy(db):return db.query(Evidence).filter_by(kind=POLICY).order_by(Evidence.id.desc()).first() if phase2.ready(db) else None

def privacy_policy(db):
    row=latest_policy(db);valid=False
    if row:
        try:valid=row.binding==asset_binding(db) and row.data.get('decision')=='APPROVE' and now()<datetime.fromisoformat(row.data['expires_at']) and bool(db.query(User.id).filter_by(id=row.actor_id,role='ADMIN',is_active=True).first())
        except (ValueError,KeyError,TypeError):pass
    return {'verified':valid,'evidence_id':row.id if row else 0,'policy_version':row.data.get('policy_version') if row else None,'last_verified_at':row.created_at.isoformat()+'Z' if row else None,'expires_at':row.data.get('expires_at') if row else None,'decision':row.data.get('decision') if row else None,'source':'STRUCTURED_ADMINISTRATOR_REVIEW' if row else None,'retention_cleanup':'OPERATOR_DEFERRED'}

def scope_binding(db,order):
    from opportunity_identity import resolve_many
    ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all()
    identity=resolve_many(db,ops).get(ops[0].id,{}) if len(ops)==1 else {}
    return digest([phase2.ownership_binding(order,phase2.config(db)),identity.get('customer_id'),identity.get('identity_conflicts'),latest_policy(db).id if latest_policy(db) else None])

def scope_review(db,kind,order):
    if kind==SHARING:
        from meta_customer_permission import latest_decision
        return latest_decision(db,order,legacy_binding=scope_binding(db,order))
    return rows(db,kind,scope_binding(db,order)).first()

def customer_restriction(db,order):
    if not order.customer_id:return None
    # Deliberately independent of token/assets: rotation cannot erase withdrawal.
    return rows(db,OPTOUT,verification.sign(['CAPI_CUSTOMER_WITHDRAWAL',order.customer_id])).first()


def sharing_status(db,order):
    p=privacy_policy(db);row=scope_review(db,SHARING,order)
    restriction=customer_restriction(db,order)
    from meta_customer_permission import binding_matches
    valid=p['verified'] and bool(row and row.data.get('decision')=='APPROVE' and binding_matches(db,order,row)) and (not restriction or restriction.data.get('decision')=='REOPEN_REVIEW' and row.id>restriction.id)
    if row:
        actor=db.get(User,row.actor_id)
        if row.data.get('origin')=='MANUAL_CUSTOMER_DECISION':
            import staff_access
            from meta_customer_permission import GRANT,NOTICE
            if not actor or not actor.is_active or not staff_access.allowed(actor,GRANT) or row.data.get('policy_version')!=p['policy_version'] or row.data.get('policy_url')!=NOTICE:valid=False
        elif not actor or actor.role!='ADMIN' or not actor.is_active:valid=False
    return {'verified':valid,'evidence_id':row.id if row else 0,'policy_version':p['policy_version'],'last_verified_at':row.created_at.isoformat()+'Z' if row else None,'decision':row.data.get('decision') if row else None,'source':'EXACT_ORDER_CANONICAL_IDENTITY_REVIEW' if row else None}

def duplicate_ownership(db,order):
    owner=phase2.ownership(db,order);review=scope_review(db,OWNER,order)
    mirrored=bool(order.shopify_order_id or order.shopify_draft_order_id)
    # No independently verified selective exclusion of native Shopify CAPI exists.
    approved=owner=='CRM_WHATSAPP' and not mirrored and bool(review and review.data.get('decision')=='CRM_WHATSAPP' and review.data.get('not_previously_reported') is True)
    from meta_dual_reporting import state as dual_state
    dual=dual_state(db,order)
    return {'dual_reporting':dual,'reporting_authorized':approved or dual['commercial_acceptance_verified'],'exclusive_ownership_verified':approved,'verified':approved,'owner':owner,'evidence_id':review.id if review else 0,'shopify_mirrored':mirrored,'native_selective_exclusion':'UNVERIFIED','last_verified_at':review.created_at.isoformat()+'Z' if review else None}

def reference(value,minimum=30):
    value=phase2.reason(value,minimum)
    token=settings.META_CONVERSIONS_ACCESS_TOKEN
    if token and token in value or re.search(r'ctwa_clid|access_token|bearer\s',value,re.I):raise HTTPException(422,'Use a private evidence reference, not identifiers or credentials')
    return value

def lock_reviews(db):
    p=db.query(Policy).filter_by(id=1).with_for_update().first()
    if not p:raise HTTPException(409,'Save reviewed asset configuration first')
    return p

def save_review(db,user,p):
    if isinstance(p,dict) and p.get('action')=='prospective-rollout':
        from meta_prospective_authorization import save
        return save(db,user,p)
    if isinstance(p,dict) and p.get('action')=='dual-reporting-risk':
        from meta_dual_reporting import save
        return save(db,user,p)
    if user.role!='ADMIN' or not user.is_active:raise HTTPException(403,'Administrator required')
    if not isinstance(p,dict):raise HTTPException(422,'Exact review object required')
    action=p.get('action');allowed={'action','expected_id','reference','confirmation','decision'}
    if action=='policy':allowed|={'notice','purpose','legal_basis','permission_requirement','opt_out_process','minimization','policy_version','expires_at'}
    elif action in {'sharing','ownership','customer-sharing'}:allowed|={'order_id'}
    if action=='ownership':allowed|={'owner_version','expected_binding','not_previously_reported'}
    if action not in {'policy','sharing','ownership','customer-sharing'} or set(p)-allowed:raise HTTPException(422,'Unsupported review fields')
    if p.get('confirmation')!='SAVE_REVIEWED_CAPI_EVIDENCE' or type(p.get('expected_id')) is not int:raise HTTPException(422,'Review confirmation and expected evidence version required')
    lock_reviews(db);ref=reference(p.get('reference'));decision=p.get('decision');data={'reference':ref,'decision':decision}
    if action=='policy':
        if decision not in {'APPROVE','REVOKE'}:raise HTTPException(422,'Explicit approval or revocation required')
        current=latest_policy(db);kind=POLICY;binding=asset_binding(db)
        if decision=='APPROVE':
            for key in ['notice','purpose','legal_basis','permission_requirement','opt_out_process','minimization']:data[key]=reference(p.get(key))
            data['policy_version']=reference(p.get('policy_version'),1)
            try:expiry=utc(datetime.fromisoformat(p['expires_at'].replace('Z','+00:00')))
            except (TypeError,ValueError,KeyError):raise HTTPException(422,'Explicit privacy review expiry required') from None
            if not now()<expiry<=now()+timedelta(days=366):raise HTTPException(422,'Privacy review expiry must be within one year')
            data['expires_at']=expiry.isoformat()
    else:
        if type(p.get('order_id')) is not int:raise HTTPException(422,'One exact order required')
        order=db.get(SalesOrder,p['order_id'])
        if not order:raise HTTPException(404,'Order not found')
        binding=scope_binding(db,order);kind=SHARING if action=='sharing' else OWNER;current=scope_review(db,kind,order);data['order_id']=order.id
        if action=='customer-sharing':
            if decision not in {'OPT_OUT','REOPEN_REVIEW'} or not order.customer_id:raise HTTPException(422,'Exact registered customer withdrawal or renewed review required')
            from opportunity_identity import resolve_many
            ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all();identity=resolve_many(db,ops).get(ops[0].id,{}) if len(ops)==1 else {}
            if identity.get('identity_conflicts') or identity.get('customer_id')!=order.customer_id:raise HTTPException(409,'Exact canonical customer association required')
            kind=OPTOUT;binding=verification.sign(['CAPI_CUSTOMER_WITHDRAWAL',order.customer_id]);current=customer_restriction(db,order)
        elif action=='sharing':
            if decision not in {'APPROVE','REVOKE'}:raise HTTPException(422,'Explicit sharing approval or revocation required')
            if decision=='APPROVE' and not privacy_policy(db)['verified']:raise HTTPException(409,'Current structured privacy policy approval required')
            if decision=='APPROVE':
                from opportunity_identity import resolve_many
                ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all();identity=resolve_many(db,ops).get(ops[0].id,{}) if len(ops)==1 else {}
                if not identity.get('customer_id') or identity.get('identity_conflicts') or order.customer_id!=identity['customer_id']:raise HTTPException(409,'Exact registered customer/order identity review required')
            from meta_customer_permission import canonical_context,permission_binding,scope_components,SCOPE_VERSION
            context=canonical_context(db,order,strict=decision=='APPROVE')
            binding=permission_binding(db,order)
            data.update(consent_scope_version=SCOPE_VERSION,consent_scope_components=scope_components(db,order),canonical_binding=context['binding'] if context else None,policy_evidence_id=privacy_policy(db)['evidence_id'],policy_version=privacy_policy(db)['policy_version'],policy_url=__import__('meta_customer_permission').NOTICE)
        else:
            if decision=='CRM_WHATSAPP' and (order.shopify_order_id or order.shopify_draft_order_id):raise HTTPException(409,'Native Shopify selective exclusion unverified; mirrored purchase remains blocked')
            if decision=='CRM_WHATSAPP' and p.get('not_previously_reported') is not True:raise HTTPException(422,'Review prior reporting evidence first')
            data['not_previously_reported']=p.get('not_previously_reported') is True
        # Check before appending either readiness or ownership history.
    if (current.id if current else 0)!=p['expected_id']:raise HTTPException(409,'Readiness evidence changed; refresh before review')
    if action=='ownership':phase2.save_ownership(db,user,{'order_id':order.id,'decision':decision,'version':p.get('owner_version'),'expected_binding':p.get('expected_binding'),'evidence':ref})
    record=Evidence(kind=kind,binding=binding,data=data,actor_id=user.id);db.add(record)
    from meta_intelligence_service import audit
    audit(db,user,'CAPI_READINESS_REVIEW',kind=kind,decision=decision)
    return record


def preflight(db,order_id,*,state=None,claim=None):
    order=db.get(SalesOrder,order_id)
    if not order:raise HTTPException(404,'Order not found')
    state=state or phase2.readiness(db);blocks=list(state['blockers']);blocks=[b for b in blocks if b not in {'SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED','NARROW_OWNERSHIP_REVIEW_SCOPE'}]
    def block(code):
        if code not in blocks:blocks.append(code)
    ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all();op=ops[0] if len(ops)==1 else None
    if not op:block('AMBIGUOUS_OR_MISSING_OPPORTUNITY')
    if order.sales_channel in {'POS','EXTERNAL'}:block('CHANNEL_NOT_WHATSAPP_API')
    from external_sales_models import SalesAttribution
    if db.query(SalesAttribution.id).filter_by(order_id=order.id).first():block('EXTERNAL_SALES_ISOLATED')
    identity={};click=None;ad=None
    if op:
        from opportunity_identity import resolve_many
        identity=resolve_many(db,[op])[op.id]
        if identity.get('identity_conflicts') or not identity.get('customer_id') or order.customer_id!=identity.get('customer_id'):block('CANONICAL_CUSTOMER_IDENTITY_UNVERIFIED')
        if op.conversation_id!=order.crm_conversation_id or op.data.get('order_id')!=order.id or op.channel not in {None,'WHATSAPP'}:block('EXPLICIT_ORDER_OPPORTUNITY_IDENTITY_UNVERIFIED')
        attr=db.get(Attribution,op.id)
        if not attr or attr.order_id!=order.id or attr.classification!='PAID_META_CONFIRMED':block('EXPLICIT_SIGNED_ATTRIBUTION_REQUIRED')
        else:click=db.get(Referral,attr.last_referral_id) if attr.last_referral_id else None
    cfg=phase2.config(db);signed=False
    if not cfg.get('page_id') or not cfg.get('api_number'):block('CONFIGURED_BUSINESS_IDENTITIES_INCOMPLETE')
    if click:
        raw=db.get(WhatsAppMessageReferral,click.referral_id);message=db.get(WhatsAppConversationMessage,click.message_id)
        signed=bool(raw and message and raw.message_id==click.message_id and message.whatsapp_message_id==click.provider_id and message.direction=='inbound' and click.conversation_id==op.conversation_id and click.occurred_at==message.created_at and click.occurred_at<=op.created_at and click.data.get('source_type')=='ad' and re.fullmatch('[0-9]{1,40}',click.data.get('source_id','')) and click.data.get('ctwa_clid') and raw.ctwa_clid==click.data.get('ctwa_clid') and raw.source_id==click.data.get('source_id'))
        ad=click.data.get('source_id')
        if click.waba_id!=cfg.get('waba_id') or click.phone_id!=cfg.get('phone_id'):block('API_BUSINESS_IDENTITY_MISMATCH')
        if click.customer_id and click.customer_id!=identity.get('customer_id'):block('CAPTURED_CUSTOMER_IDENTITY_CONFLICT')
        dest=phase2.destination_map(db,'act_'+cfg.get('account_id','')).get(ad)
        if dest and dest.channel!='WHATSAPP_API':block('DESTINATION_NOT_WHATSAPP_API')
    if not signed:block('ORIGINAL_SIGNED_WHATSAPP_AD_REFERRAL_REQUIRED')
    conv=db.get(WhatsAppConversation,op.conversation_id) if op and op.conversation_id else None
    if conv and conv.ad_flow_opted_out:block('CUSTOMER_OPTED_OUT')
    consents=db.query(MarketingConsent).filter(or_(MarketingConsent.customer_id==identity.get('customer_id') if identity.get('customer_id') else False,MarketingConsent.conversation_id==order.crm_conversation_id if order.crm_conversation_id else False)).all()
    if any(r.status=='OPTED_OUT' for r in consents):block('CUSTOMER_OPTED_OUT')
    if any(r.identity_conflict for r in consents):block('CUSTOMER_CONSENT_IDENTITY_CONFLICT')
    restriction=customer_restriction(db,order)
    if restriction and restriction.data.get('decision')=='OPT_OUT':block('CUSTOMER_CAPI_OPTED_OUT')
    privacy=sharing_status(db,order)
    if not privacy['verified']:block('CUSTOMER_CAPI_SHARING_UNVERIFIED')
    else:
        from meta_customer_permission import SCOPE_VERSION
        agreement=scope_review(db,SHARING,order)
        if not agreement or agreement.data.get('consent_scope_version')!=SCOPE_VERSION:block('V2_CUSTOMER_PERMISSION_REQUIRED')
    ownership=duplicate_ownership(db,order)
    if not ownership['reporting_authorized']:block('SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED')
    from customer_lifecycle import purchase
    financial,error=purchase(db,order)
    if error:block(error)
    if order.payment_status!='PAID' or financial and (financial['refunded'] or financial['net']<=0):block('VERIFIED_FULL_PAYMENT_REQUIRED')
    if order.currency!='LKR':block('PURCHASE_CURRENCY_NOT_SUPPORTED_LOCALLY')
    intent=db.query(Intent).filter_by(order_id=order.id).first();snapshot=None
    if not intent:block('ORIGINAL_PURCHASE_INTENT_REQUIRED')
    else:
        if intent.id!=__import__('meta_intelligence_service').stable_id(order.id):block('PURCHASE_IDENTITY_MISMATCH')
        own_claim=bool(intent.status=='PROCESSING' and intent.attempts==1 and intent.processing_at and claim==(intent.id,intent.attempts,intent.processing_at.isoformat()))
        if intent.status in {'PROCESSING','ACCEPTED_BY_API','REQUIRES_RECONCILIATION','FAILED_PERMANENT','SUPPRESSED','EXPIRED'} and not own_claim:block('PRIOR_ACCEPTED_UNCERTAIN_OR_TERMINAL_EVENT')
        if db.query(Attempt.id).filter(Attempt.intent_id==intent.id,Attempt.outcome.in_(['ACCEPTED_BY_API','REQUIRES_RECONCILIATION'])).first():block('PRIOR_ACCEPTED_OR_UNCERTAIN_ATTEMPT')
        if intent.event_time>now():block('FUTURE_PURCHASE_EVENT')
        if click and intent.event_time<click.occurred_at:block('PURCHASE_PRECEDES_REFERRAL')
        contract=client.reviewed_contract()
        window=contract.submission_window_seconds if contract else client.SUBMISSION_WINDOW_SECONDS
        if window and (now()-intent.event_time).total_seconds()>window:block('EXPIRED_PURCHASE_EVENT')
        if not window:block('EVENT_SUBMISSION_AGE_UNVERIFIED')
        frozen=intent.snapshot or {}
        if not financial or frozen.get('value')!=str(financial['net']) or frozen.get('currency')!=order.currency or frozen.get('order_id')!=order.id:block('ORIGINAL_FINANCIAL_SNAPSHOT_MISMATCH')
        if signed and financial:
            snapshot={'order_id':order.id,'opportunity_id':op.id,'reference':order.internal_order_number,'value':str(financial['net']),'currency':order.currency,'referral_id':click.id,'ad_id':ad,'waba_id':click.waba_id,'phone_id':click.phone_id,'ctwa_clid':click.data.get('ctwa_clid')}
            if intent.attempts and frozen!=snapshot:block('FROZEN_PURCHASE_CHANGED')
        if not db.query(SalesPayment.id).filter_by(sales_order_id=order.id,verification_status='VERIFIED',verified_at=intent.event_time,currency=order.currency).first():block('ORIGINAL_VERIFIED_PURCHASE_TIMESTAMP_UNAVAILABLE')
    preview=None
    if snapshot and intent:
        try:preview=client.payload(intent,snapshot,masked=True,contract=client.reviewed_contract())
        except client.CapiError as e:block(str(e))
    if not client.reviewed_contract():block('FIRST_PARTY_WHATSAPP_CONTRACT_UNVERIFIED')
    if not preview:block('PAYLOAD_VALIDATION_UNAVAILABLE')
    result={'order_id':order.id,'reference':order.internal_order_number,'opportunity_reference':'OP-'+str(op.id) if op else None,'advertisement_id':ad if isinstance(ad,str) and re.fullmatch('[0-9]{1,40}',ad) else None,'purchase_value':str(financial['net']) if financial else None,'currency':order.currency,'event_time':intent.event_time.isoformat()+'Z' if intent else None,'dataset_id':cfg.get('dataset_id'),'signed_attribution':signed,'customer_data_sharing':{'evidence_id':restriction.id if restriction else 0,'decision':restriction.data.get('decision') if restriction else None},'privacy':privacy,'ownership':ownership,'ownership_binding':phase2.ownership_binding(order,cfg),'owner_version':db.query(func.max(__import__('meta_phase2_models').MetaPurchaseOwnership.version)).filter_by(order_id=order.id).scalar() or 0,'payload_preview':preview,'payload_validation':'VALIDATED_PROVISIONAL' if preview and not client.reviewed_contract() else 'VALIDATED' if preview else 'BLOCKED','blockers':sorted(set(blocks)),'eligible_for_preflight':not blocks,'controlled_test_ready':not blocks and bool(controlled_method()) and bool(intent and not intent.attempts),'live_ready':not blocks and all([settings.META_CONVERSIONS_LIVE_SEND_ENABLED,settings.META_CONVERSIONS_API_ENABLED,settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED,settings.META_AD_ATTRIBUTION_ENABLED]),'attempts':intent.attempts if intent else 0,'state':intent.status if intent else 'NOT_ELIGIBLE','database_write_count':0,'external_api_requests':0}
    if not controlled_method():result['controlled_test_blockers']=['OFFICIAL_WHATSAPP_TEST_METHOD_UNVERIFIED']
    else:result['controlled_test_blockers']=[] if not intent or not intent.attempts else ['CONTROLLED_TEST_REQUIRES_UNATTEMPTED_PURCHASE']
    from meta_phase2i_diagnostics import explain_order,checklist
    result['investigation']=explain_order(db,order,result)
    result['purchase_checklist']=checklist(result)
    permission=result['investigation']['permission'];capture=result['investigation']['attribution']['selected_capture']
    result['readiness_distinctions']={'permission_recorded':permission['record_count']>0,'permission_currently_verified':permission['verified'],'advertisement_referral_available':capture['capture_present'],'purchase_attribution_verified':signed,'shopify_ownership_verified':ownership['verified'],'dual_reporting_risk_authorized':ownership['dual_reporting']['commercial_acceptance_verified'],'eligible_except_external_contract':bool(blocks) and set(blocks)<=__import__('meta_phase2i_diagnostics').CONTRACT_BLOCKS,'fully_eligible_for_transmission':result['live_ready']}
    result['activation_scope']=client.activation_scope()
    import meta_prospective_authorization as prospective
    result['prospective_authorization']=prospective.state(db)
    result['live_ready']=result['live_ready'] and (client.activation_allows(order.id) or prospective.allows(db,order))
    result['readiness_distinctions']['fully_eligible_for_transmission']=result['live_ready']
    result['digest']=verification.sign({'view':result,'private_snapshot':snapshot,'asset_binding':asset_binding(db),'canonical_scope':scope_binding(db,order),'intent_id':intent.id if intent else None})
    return result


def prepare_one(db,user,p):
    if user.role!='ADMIN' or not user.is_active:raise HTTPException(403,'Administrator required')
    if not isinstance(p,dict) or set(p)!={'order_id','digest','confirmation'} or type(p.get('order_id')) is not int:raise HTTPException(422,'Exactly one selected purchase required')
    lock_reviews(db)
    order=db.query(SalesOrder).filter_by(id=p['order_id']).with_for_update().first()
    if not order:raise HTTPException(404,'Order not found')
    intent=db.query(Intent).filter_by(order_id=order.id).with_for_update().first()
    review=preflight(db,order.id)
    if p.get('digest')!=review['digest']:raise HTTPException(409,'Preflight changed; inspect this purchase again')
    if p.get('confirmation')!='PREPARE_ONE_PURCHASE_NOT_SEND':raise HTTPException(422,'Explicit one-purchase preparation confirmation required')
    if not review['controlled_test_ready']:raise HTTPException(409,'Mandatory readiness or official safe testing method unresolved; no event queued or sent')
    existing=rows(db,AUTH,intent.id).first()
    if existing and datetime.fromisoformat(existing.data['expires_at'])>now():raise HTTPException(409,'One-event preparation already exists; no duplicate authorization')
    record=Evidence(kind=AUTH,binding=intent.id,data={'order_id':order.id,'preflight_digest':review['digest'],'expires_at':(now()+timedelta(minutes=10)).isoformat(),'scope':'ONE_PURCHASE_PREPARATION_ONLY','method':controlled_method(),'transmission_authorized':False},actor_id=user.id);db.add(record)
    __import__('meta_intelligence_service').audit(db,user,'CAPI_ONE_PURCHASE_PREPARED',event_id=intent.id)
    return record


def candidates(db,offset=0,q=''):
    if not 0<=offset<=10000 or len(q)>100:raise HTTPException(422,'Narrow candidate search/page')
    query=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.is_not(None))
    if q:query=query.filter(SalesOrder.internal_order_number.contains(q,autoescape=True))
    selected=query.order_by(SalesOrder.created_at.desc(),SalesOrder.id.desc()).offset(offset).limit(25).all()
    state=phase2.readiness(db)
    return {'total':query.count(),'offset':offset,'rows':[preflight(db,o.id,state=state) for o in selected],'scope':'CRM-linked orders; each is inspected, never presumed eligible','database_write_count':0,'external_api_requests':0}


def workspace(db):
    state=phase2.readiness(db);cfg=phase2.config(db);policy=privacy_policy(db);contract=contract_evidence()
    summary=candidate_summary(db,state=state)
    expiry=(utc(datetime.fromisoformat(state['last_api_verification'].replace('Z','+00:00')))+timedelta(hours=24)).isoformat()+'Z' if state['last_api_verification'] else None
    items=[]
    def item(key,passed,source,missing,action,verified_at=None,expiry=None):items.append({'key':key,'status':'VERIFIED' if passed else 'BLOCKED','evidence_source':source,'last_verified_at':verified_at,'missing_requirements':[] if passed else missing,'administrator_action':action,'expires_at':expiry})
    for key in ['dataset_configuration','token_permissions','waba_identity','api_number_identity','connection_verification']:
        passed=(state['configured'] and bool(cfg.get('page_id')) and bool(cfg.get('api_number'))) if key=='dataset_configuration' else state['api_verified'] and (bool(cfg.get('api_number')) if key=='api_number_identity' else True)
        item(key,passed,'Current configured assets' if key=='dataset_configuration' else 'Signed schema-2 read-only verification artifact',['Fresh exact asset/token verification required'],'Review configured assets; run separate read-only verifier and import signed evidence',state['last_api_verification'],expiry or 'Fresh signed check required; existing automatic verification every 12 hours')
    item('ad_account_association',state['ad_account_association']['verified'],'Existing administrator association evidence',['Ad account/dataset association review required'],'Review exact association evidence',state['ad_account_association'].get('reviewed_at'),'Re-review on integration asset or ownership change')
    item('official_contract',contract['verified'],contract['source'],contract['unresolved_requirements'],'Obtain missing official WhatsApp-specific source evidence; code review required',contract['review_date'])
    item('privacy_policy',policy['verified'],'Structured versioned administrator policy evidence',['Privacy notice, purpose, legal basis, permissions, minimization, opt-outs, expiry and revocation review required'],'Review structured CAPI privacy policy; do not reuse marketing opt-in',policy['last_verified_at'],policy['expires_at'])
    item('reporting_authorization',False,'Per-order exclusive ownership OR separate administrator commercial dual-reporting risk review',['Current per-order reporting decision required; commercial acceptance is not Meta platform permission'],'Review the selected purchase. Mirroring remains blocked without a separate current risk authorization; uncertain financial/sync state is never waived.')
    items[-1]['status']='PER_PURCHASE_REVIEW'
    item('controlled_test',bool(summary['controlled_ready_in_examined_scope']),'Verified WhatsApp-specific safe test contract',['No verified safe official testing method'],'Obtain official test procedure and measurement implications before separate authorization')
    item('live_sending',bool(summary['live_ready_in_examined_scope']),'Existing environment kill switch plus all evidence gates',['Expiring exact-order approval and all existing evidence gates required'],'Keep live sending disabled until separately approved exact-order activation; historical backfill stays disabled')
    item('genuine_purchase_candidates',bool(summary['eligible_count']),'Read-only signed attribution/finance/privacy/ownership preflight',['Resolve each candidate blocker; no historical capture fabrication'],'Inspect one genuine purchase, not an advertising payment')
    return {'prospective_authorization':__import__('meta_prospective_authorization').state(db),'activation_scope':client.activation_scope(),'candidate_summary':summary,'checklist':items,'assets':{k:(('***'+str(cfg[k])[-4:]) if k=='api_number' else cfg[k]) for k in verification.IDS+('page_id','api_number') if cfg.get(k)},'privacy':policy,'contract':contract,'blockers':sorted(set(state['blockers'])),'controlled_test_ready':bool(summary['controlled_ready_in_examined_scope']),'live_ready':bool(summary['live_ready_in_examined_scope']),'automatic_connection_verification':{'enabled':settings.META_CAPI_AUTO_VERIFY_ENABLED,'interval_hours':settings.META_CAPI_AUTO_VERIFY_INTERVAL_HOURS},'database_write_count':0,'external_api_requests':0}


def candidate_summary(db,*,state=None):
    state=state or phase2.readiness(db)
    query=db.query(SalesOrder.id).filter(SalesOrder.crm_conversation_id.is_not(None))
    total=query.count();ids=[oid for oid, in query.order_by(SalesOrder.id.desc()).limit(100)]
    counts=Counter();eligible=0;controlled=0;live=0;results=[]
    for oid in ids:
        result=preflight(db,oid,state=state);results.append(result);eligible+=int(result['eligible_for_preflight']);controlled+=int(result['controlled_test_ready']);live+=int(result['live_ready']);counts.update(result['blockers'])
    from meta_phase2i_diagnostics import categories
    return {'category_counts':categories(results) if total<=100 else None,'categories_in_examined_scope':categories(results),'categories_overlap':True,'scope':'Latest 100 CRM-linked orders; counts are complete only when not truncated','total_orders':total,'examined':len(ids),'truncated':total>100,'eligible_count':eligible if total<=100 else None,'eligible_in_examined_scope':eligible,'controlled_ready_in_examined_scope':controlled,'live_ready_in_examined_scope':live,'blocked_counts':dict(sorted(counts.items()))}
