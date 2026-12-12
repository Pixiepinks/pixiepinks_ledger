"""Manual purchase decisions in the existing immutable CAPI sharing ledger.

No messaging, financial writes, global-policy approval or conversion transport.
"""
from datetime import datetime
import re
from fastapi import HTTPException
from sqlalchemy import func
from models import SalesOrder,Customer,User,WhatsAppConversation,WhatsAppConversationMessage as Message
from sales_pipeline_models import SalesOpportunity
from meta_phase2_models import MetaReadinessEvidence as Evidence
from settings import settings
import staff_access
import meta_capi_readiness as capi
import meta_phase2_service as phase2
import meta_capi_verification as verification

GRANT='capi.permission.record'
ORIGIN='MANUAL_CUSTOMER_DECISION'
NOTICE='https://pixiepinks.shop/policies/privacy-policy'
CHANNELS={'WHATSAPP','PHONE','IN_PERSON','OTHER_DIRECT'}
DECISIONS={'AGREED':'APPROVE','DECLINED':'DECLINE','WITHDRAWN':'REVOKE'}
LABELS={'APPROVE':'AGREED','DECLINE':'DECLINED','REVOKE':'WITHDRAWN'}


def canonical_context(db,order,*,strict=False):
    customer=db.get(Customer,order.customer_id) if order.customer_id else None
    ops=db.query(SalesOpportunity).filter_by(order_id=order.id).limit(2).all()
    error=None
    if not customer:error='Canonical registered purchaser required; permission was not recorded'
    elif len(ops)>1:error='Ambiguous opportunity association requires review'
    elif ops:
        from opportunity_identity import resolve_many
        identity=resolve_many(db,ops)[ops[0].id]
        if identity.get('identity_conflicts') or identity.get('customer_id')!=customer.id or ops[0].conversation_id!=order.crm_conversation_id or ops[0].data.get('order_id')!=order.id:error='Canonical purchase/opportunity identity requires review'
    from inbox_customer_panel import confirmed_customer_id
    if customer and confirmed_customer_id(db,order)!=customer.id:error='Reviewed historical purchaser identity requires administrator review'
    if error:
        if strict:raise HTTPException(409,error)
        return None
    data={'order_id':order.id,'customer_id':customer.id,'conversation_id':order.crm_conversation_id,'opportunity_id':ops[0].id if ops else None}
    return {**data,'binding':verification.sign(['MANUAL_PURCHASE_IDENTITY',data])}


# Versioned, consent-specific scope. Operational mirroring/status and credentials
# are technical transmission concerns, not a new customer agreement.
SCOPE_VERSION='CAPI_CUSTOMER_PURCHASE_V2'
def scope_components(db,order):
    from decimal import Decimal
    identity=canonical_context(db,order)
    cfg=phase2.config(db);policy=capi.privacy_policy(db)
    money=lambda value:format(Decimal(value or 0).quantize(Decimal('.01')),'f')
    lines=[[line.id,line.shopify_product_id,line.shopify_variant_id,str(Decimal(line.quantity).normalize()),money(line.unit_price),money(line.line_total)] for line in sorted(order.lines,key=lambda line:line.id)]
    values={'canonical_purchase':identity['binding'] if identity else None,
            'purchase_context':[order.sales_channel,order.currency,money(order.grand_total),lines],
            'sharing_purpose':['WHATSAPP_PURCHASE_MEASUREMENT',NOTICE],
            'policy':[policy['evidence_id'],policy['policy_version']],
            'asset_scope':{key:cfg.get(key) or None for key in ('app_id','business_id','waba_id','phone_id','account_id','dataset_id','page_id','api_number')}}
    return {key:verification.sign([SCOPE_VERSION,key,value]) for key,value in values.items()}

def permission_binding(db,order):return verification.sign([SCOPE_VERSION,scope_components(db,order)])

def binding_matches(db,order,row):
    if row.data.get('consent_scope_version')==SCOPE_VERSION:
        return row.binding==permission_binding(db,order) and row.data.get('consent_scope_components')==scope_components(db,order)
    # Historical evidence has no reconstructable component snapshot. Never
    # reinterpret it as V2 or resurrect it after a previous operational mismatch.
    return row.binding==capi.scope_binding(db,order)

def binding_checks(db,order,row):
    version=row.data.get('consent_scope_version') if row else None
    current=scope_components(db,order) if row and version==SCOPE_VERSION else {}
    stored=row.data.get('consent_scope_components') or {} if row else {}
    return {'scheme':version or 'LEGACY_MIXED_OPERATIONAL_SCOPE',
            'binding_matches':bool(row and binding_matches(db,order,row)),
            'component_matches':{key:stored.get(key)==value for key,value in current.items()},
            'historical_component_difference_reconstructable':bool(current),
            'operational_fields_excluded_for_new_records':['shopify_order_id','shopify_draft_order_id','payment_status','order_status','fulfillment_status','verification_refresh','ownership_review'],
            'automatic_historical_rebinding':False}


def latest_decision(db,order,*,legacy_binding=None):
    identity=canonical_context(db,order)
    query=db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['order_id'].as_integer()==order.id).order_by(Evidence.id.desc())
    for row in query.limit(501):
        if row.data.get('origin')==ORIGIN or row.data.get('consent_scope_version')==SCOPE_VERSION:
            if identity and row.data.get('canonical_binding')==identity['binding']:return row
        elif row.binding==(legacy_binding or capi.scope_binding(db,order)):return row
    return None


def require_access(db,user,order,*,write=False):
    if not user or not user.is_active or not staff_access.allowed(user,'sales_orders'):raise HTTPException(403,'Sales order access required')
    if write and not staff_access.allowed(user,GRANT):raise HTTPException(403,'Explicit customer permission recording grant required')
    from external_sales_access import order as external_scope
    external_scope(db,user,order.id)
    if user.role!='ADMIN':
        if order.crm_conversation_id:
            import conversation_access
            if write:conversation_access.require_owned(db,user,order.crm_conversation_id)
            else:conversation_access.require_visible(db,user,order.crm_conversation_id)
        elif order.created_by!=user.username:raise HTTPException(404,'Purchase permission context not available')
    if write and order.sales_channel in {'POS','EXTERNAL'}:raise HTTPException(409,'This permission workflow covers CRM purchases; existing POS/external workflows are unchanged')


def configuration(db,user):
    ready=phase2.ready(db);policy=capi.privacy_policy(db) if ready else {'verified':False,'evidence_id':0,'policy_version':None}
    return {'available':ready,'can_record':staff_access.allowed(user,GRANT),'actor_id':user.id,'policy_url':NOTICE,'policy_version':policy['policy_version'],'policy_evidence_id':policy['evidence_id'],'global_privacy_approved':policy['verified'],'permission_authorizes_transmission':False}


def state(db,user,order):
    require_access(db,user,order)
    cfg=configuration(db,user);identity=canonical_context(db,order);row=latest_decision(db,order) if cfg['available'] else None
    restriction=capi.customer_restriction(db,order) if cfg['available'] else None
    sharing=capi.sharing_status(db,order) if cfg['available'] else {'verified':False}
    recorded=LABELS.get(row.data.get('decision'),'NOT_RECORDED') if row else 'NOT_RECORDED'
    withdrawn=bool(restriction and (restriction.data.get('decision')=='OPT_OUT' or not row or row.id<restriction.id))
    current='WITHDRAWN' if withdrawn else recorded
    token=verification.sign([user.id,order.id,identity['binding'] if identity else None,cfg['policy_evidence_id'],row.id if row else 0,restriction.id if restriction else 0,permission_binding(db,order)])
    can_record=cfg['can_record']
    if can_record:
        try:require_access(db,user,order,write=True)
        except HTTPException:can_record=False
    messages=[]
    conv=db.get(WhatsAppConversation,order.crm_conversation_id) if order.crm_conversation_id else None
    if conv:
        messages=[{'id':m.id,'at':m.created_at.isoformat()+'Z'} for m in db.query(Message).filter_by(phone_number=conv.phone_number,direction='inbound').order_by(Message.created_at.desc(),Message.id.desc()).limit(20)]
    return {**cfg,'order_id':order.id,'customer_id':identity['customer_id'] if identity else None,'status':current,'recorded_status':recorded,'context':token,'evidence_id':row.id if row else 0,'canonical_identity_ready':bool(identity),'customer_wide_withdrawal':bool(restriction and restriction.data.get('decision')=='OPT_OUT'),'fresh_permission_required':withdrawn,'sharing_authorized':sharing['verified'],'can_record':can_record,'last_confirmation':{'at':row.created_at.isoformat()+'Z','staff_id':row.actor_id,'policy_version':row.data.get('policy_version'),'policy_evidence_id':row.data.get('policy_evidence_id'),'channel':row.data.get('collection_channel'),'message_id':row.data.get('message_id'),'request_key':row.data.get('request_key')} if row else None,'messages':messages,'history':history(db,order,identity),'database_write_count':0,'external_api_requests':0}


def history(db,order,identity):
    """Scoped immutable decision metadata; never copy private message contents."""
    if not identity or not phase2.ready(db):return []
    found=[]
    for row in db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['order_id'].as_integer()==order.id).order_by(Evidence.id.desc()).limit(25):
        if row.data.get('origin')==ORIGIN and row.data.get('canonical_binding')==identity['binding']:
            found.append({'id':row.id,'decision':LABELS.get(row.data.get('decision')),'at':row.created_at.isoformat()+'Z','staff_id':row.actor_id,'policy_version':row.data.get('policy_version'),'channel':row.data.get('collection_channel'),'message_id':row.data.get('message_id')})
    return found


def save(db,user,order_id,p):
    allowed={'decision','context','policy_version','policy_evidence_id','channel','message_id','note','request_key','agreement_confirmed'}
    if not isinstance(p,dict) or set(p)!=allowed:raise HTTPException(422,'Exact manual customer decision fields required')
    capi.lock_reviews(db)  # same lock as administrator policy/sharing/withdrawal changes
    current_user=db.query(User).filter_by(id=user.id).populate_existing().one_or_none()
    order=db.query(SalesOrder).filter_by(id=order_id).populate_existing().with_for_update().one_or_none()
    if not order:raise HTTPException(404,'Order not found')
    require_access(db,current_user,order,write=True)
    identity=canonical_context(db,order,strict=True);current=state(db,current_user,order)
    decision=p.get('decision');key=p.get('request_key')
    if not isinstance(decision,str) or decision not in DECISIONS or type(p.get('agreement_confirmed')) is not bool or p['agreement_confirmed']!=(decision=='AGREED'):raise HTTPException(422,'Record the actual explicit customer decision; unchecked is not agreement or refusal')
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9-]{32,36}',key):raise HTTPException(422,'Permission request identity required')
    signature=verification.sign({'actor_id':user.id,'order_id':order_id,'payload':p})
    prior=db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['request_key'].as_string()==key).first()
    if prior:
        if prior.actor_id!=user.id or prior.data.get('request_signature')!=signature or current['evidence_id']!=prior.id:raise HTTPException(409,'Permission retry changed or was superseded; review the current decision')
        return prior,True
    if type(p.get('policy_evidence_id')) is not int or p.get('context')!=current['context'] or p.get('policy_evidence_id')!=current['policy_evidence_id']:raise HTTPException(409,'Customer, policy or permission context changed; review before saving')
    if decision=='AGREED' and current['customer_wide_withdrawal']:raise HTTPException(409,'Customer-wide withdrawal remains active; staff cannot override it')
    version=p.get('policy_version')
    if version is not None and (not isinstance(version,str) or not 1<=len(version.strip())<=100):raise HTTPException(422,'Record the actual published privacy policy version/date')
    if decision=='AGREED' and not version:raise HTTPException(422,'Published privacy policy version/date required for agreement')
    if not isinstance(p.get('channel'),str) or p.get('channel') not in CHANNELS:raise HTTPException(422,'Select the actual permission collection channel')
    note=p.get('note');message_id=p.get('message_id')
    if not isinstance(note,str) or len(note)>500:raise HTTPException(422,'Use a brief factual evidence note, not a conversation copy')
    from whatsapp_referral_service import SECRET_PATTERN
    token=settings.META_CONVERSIONS_ACCESS_TOKEN
    if SECRET_PATTERN.search(note) or token and token in note or re.search(r'ctwa_clid\s*[:=]|bearer\s',note,re.I):raise HTTPException(422,'Do not enter credentials or click identifiers in permission evidence')
    if message_id is not None:
        if type(message_id) is not int or p['channel']!='WHATSAPP':raise HTTPException(422,'Use an actual inbound WhatsApp message reference')
        conv=db.get(WhatsAppConversation,order.crm_conversation_id) if order.crm_conversation_id else None
        msg=db.get(Message,message_id)
        if not conv or not msg or msg.direction!='inbound' or msg.phone_number!=conv.phone_number:raise HTTPException(422,'Message must belong to the exact linked customer conversation')
    elif len(note.strip())<10:raise HTTPException(422,'Select a supporting message or enter a factual evidence note (10–500 characters)')
    record=Evidence(kind=capi.SHARING,binding=permission_binding(db,order),actor_id=user.id,created_at=datetime.utcnow(),data={'consent_scope_version':SCOPE_VERSION,'consent_scope_components':scope_components(db,order),'origin':ORIGIN,'decision':DECISIONS[decision],'order_id':order.id,'customer_id':identity['customer_id'],'opportunity_id':identity['opportunity_id'],'conversation_id':identity['conversation_id'],'canonical_binding':identity['binding'],'responsible_staff_id':user.id,'policy_version':version.strip() if version else None,'policy_evidence_id':current['policy_evidence_id'],'policy_url':NOTICE,'collection_channel':p['channel'],'message_id':message_id,'reference':note.strip(),'request_key':key,'request_signature':signature,'recording_grant':GRANT})
    db.add(record);db.flush()
    from meta_intelligence_service import audit
    audit(db,user,'CAPI_MANUAL_PERMISSION_RECORDED',order_id=order.id,evidence_id=record.id,decision=decision)
    return record,False


def summary(db):
    query=db.query(Evidence).filter(Evidence.kind==capi.SHARING,Evidence.data['origin'].as_string()==ORIGIN)
    counts=dict(query.with_entities(Evidence.data['decision'].as_string(),func.count()).group_by(Evidence.data['decision'].as_string()).all())
    return {'record_count':query.count(),'decision_counts':counts,'outbound_transport_present':False,'permission_alone_authorizes_conversion':False,'policy_url':NOTICE}
