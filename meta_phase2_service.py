"""Versioned administrator evidence, exact historical FX and reporting ownership."""
from datetime import datetime,date,timedelta
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from zoneinfo import ZoneInfo
import hashlib,json,re
from fastapi import HTTPException
from sqlalchemy import func,inspect
from models import SalesOrder
from meta_intelligence_models import MetaIntelligencePolicy as Policy
from meta_phase2_models import MetaFxRate as Fx,MetaAdDestination as Destination,MetaReadinessEvidence as Evidence,MetaPurchaseOwnership as Ownership
from settings import settings
import meta_capi_verification as verification

CHANNELS={'WHATSAPP_API','WHATSAPP_NON_API','WEBSITE','MESSENGER','INSTAGRAM_DIRECT','MIXED','UNKNOWN'}

def ready(db):return {'meta_readiness_evidence','meta_fx_rates','meta_ad_destinations','meta_purchase_ownership','meta_event_verifications','meta_capi_receipts','meta_ads_metric_evidence'}.issubset(inspect(db.connection()).get_table_names())
def reason(value,minimum=10):
    if not isinstance(value,str) or not minimum<=len(value.strip())<=1000:raise HTTPException(422,'Provide an actual evidence reference/reason')
    from whatsapp_referral_service import SECRET_PATTERN
    if SECRET_PATTERN.search(value):raise HTTPException(422,'Do not enter credentials')
    return value.strip()

def config(db):
    p=db.get(Policy,1);return p.data if p else {}

def save_fx(db,user,p):
    try:
        day=date.fromisoformat(p['date']);value=Decimal(str(p['rate']));version=p['version']
        if type(version) is not int or not value.is_finite() or not 0<value<=100000 or value!=value.quantize(Decimal('.0000000001')) or day>datetime.now(ZoneInfo('Asia/Colombo')).date():raise ValueError()
    except (KeyError,ValueError,InvalidOperation,TypeError):raise HTTPException(422,'Exact dated USD/LKR rate and expected version required') from None
    current=db.query(Fx).filter_by(currency='USD',effective_date=day).order_by(Fx.version.desc()).with_for_update().first()
    if (current.version if current else 0)!=version:raise HTTPException(409,'FX history changed; reload')
    r=Fx(currency='USD',effective_date=day,rate=value,version=version+1,source=reason(p.get('source')),reason=reason(p.get('reason')),actor_id=user.id)
    db.add(r);return r

def rate_map(db,start,end):
    if not ready(db):return {}
    rows=db.query(Fx).filter(Fx.currency=='USD',Fx.effective_date.between(start,end)).order_by(Fx.version).all()
    return {v.effective_date:v for v in rows}

def converted(fact,rates):
    if fact.spend is None:return None
    if fact.currency=='LKR':return Decimal(fact.spend).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    if fact.currency!='USD' or fact.report_date not in rates:return None
    return (Decimal(fact.spend)*rates[fact.report_date].rate).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)

def destination_map(db,account):
    if not ready(db):return {}
    rows=db.query(Destination).filter_by(account_id=account).order_by(Destination.version).all()
    return {v.ad_id:v for v in rows}

def save_destination(db,user,p):
    account=p.get('account_id','').removeprefix('act_');aid=p.get('ad_id');version=p.get('version')
    if not re.fullmatch('[0-9]{1,40}',account) or not isinstance(aid,str) or not re.fullmatch('[0-9]{1,40}',aid) or p.get('channel') not in CHANNELS or type(version) is not int:raise HTTPException(422,'Exact account/ad IDs, reviewed destination and version required')
    account='act_'+account
    current=db.query(Destination).filter_by(account_id=account,ad_id=aid).order_by(Destination.version.desc()).with_for_update().first()
    if (current.version if current else 0)!=version:raise HTTPException(409,'Destination changed; reload')
    row=Destination(account_id=account,ad_id=aid,channel=p['channel'],version=version+1,reason=reason(p.get('reason')),actor_id=user.id);db.add(row);return row

def ownership_binding(order,configuration):
    return hashlib.sha256(json.dumps([order.id,order.crm_conversation_id,order.customer_id,order.sales_channel,order.shopify_order_id,order.shopify_draft_order_id,configuration.get('dataset_id'),configuration.get('waba_id'),configuration.get('phone_id')],sort_keys=True).encode()).hexdigest()

def ownership(db,order):
    if not ready(db):return 'UNVERIFIED'
    row=db.query(Ownership).filter_by(order_id=order.id).order_by(Ownership.version.desc()).first()
    if not row or row.binding!=ownership_binding(order,config(db)):return 'UNVERIFIED'
    return row.decision

def save_ownership(db,user,p):
    order=db.query(SalesOrder).filter_by(id=p.get('order_id')).with_for_update().first()
    if not order:raise HTTPException(404,'Order not found')
    if 'expected_binding' in p and p['expected_binding']!=ownership_binding(order,config(db)):raise HTTPException(409,'Order identity, mirroring or integration changed; reopen the evidence review')
    decision=p.get('decision');version=p.get('version')
    if decision not in {'CRM_WHATSAPP','SHOPIFY','BLOCKED'} or type(version) is not int:raise HTTPException(422,'Explicit reporting owner/version required')
    if decision=='CRM_WHATSAPP' and (not order.crm_conversation_id or order.sales_channel in {'POS','EXTERNAL'}):raise HTTPException(409,'Non-WhatsApp orders cannot be assigned messaging purchase ownership')
    existing=db.query(Ownership).filter_by(order_id=order.id).order_by(Ownership.version.desc()).first()
    if (existing.version if existing else 0)!=version:raise HTTPException(409,'Ownership changed; reload')
    row=Ownership(order_id=order.id,decision=decision,version=version+1,binding=ownership_binding(order,config(db)),evidence=reason(p.get('evidence'),30),actor_id=user.id)
    db.add(row);return row

def import_api_evidence(db,user,artifact):
    configuration=config(db)
    if not verification.valid_artifact(artifact,configuration):raise HTTPException(422,'Read-only verification artifact is stale, mismatched or invalid')
    row=Evidence(kind='API_VERIFICATION',binding=verification.binding(configuration),data=artifact,actor_id=getattr(user,'id',None));db.add(row);return row

def review(db,user,p):
    kind=p.get('kind')
    if kind not in {'PRIVACY_DATA_SHARING','AD_ACCOUNT_ASSOCIATION'}:raise HTTPException(422,'Unsupported review type')
    row=Evidence(kind=kind,binding=verification.binding(config(db)),data={'reference':reason(p.get('reference'),30),'provenance':'ADMINISTRATOR_REVIEWED'},actor_id=user.id);db.add(row);return row

def readiness(db):
    configuration=config(db);errors=[]
    configuration_ok=True
    try:verification.configuration(configuration)
    except verification.VerificationError as e:configuration_ok=False;errors.append(str(e))
    binding=verification.binding(configuration)
    rows=db.query(Evidence).filter_by(binding=binding).order_by(Evidence.created_at.desc()).all() if ready(db) else []
    api=next((r for r in rows if r.kind=='API_VERIFICATION' and verification.valid_artifact(r.data,configuration)),None)
    rejection=next((r for r in rows if r.kind=='CREDENTIAL_REJECTED'),None)
    if api and rejection and datetime.fromisoformat(api.data['evidence']['checked_at'])<=rejection.created_at:api=None
    from meta_capi_readiness import privacy_policy
    privacy=privacy_policy(db)
    ads=next((r for r in rows if r.kind=='AD_ACCOUNT_ASSOCIATION'),None)
    import meta_conversions_client as contract
    if not contract.reviewed_contract():errors.append('OFFICIAL_API_CONTRACT_UNVERIFIED')
    if not api:errors.append('DATASET_WABA_ASSOCIATION_UNVERIFIED')
    if not privacy['verified']:errors.append('PRIVACY_DATA_SHARING_UNVERIFIED')
    if not ads:errors.append('AD_ACCOUNT_DATASET_ASSOCIATION_UNVERIFIED')
    prerequisites_ready=not errors
    ownership_rows=db.query(Ownership).order_by(Ownership.version).all() if ready(db) else []
    latest={r.order_id:r for r in ownership_rows}
    reviewed=0;unverified=0
    ownership_query=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.is_not(None))
    total_scope=ownership_query.count()
    for order in ownership_query.limit(10000):
        r=latest.get(order.id)
        if r and r.binding==ownership_binding(order,configuration):reviewed+=1
        else:unverified+=1
    if total_scope>10000:errors.append('NARROW_OWNERSHIP_REVIEW_SCOPE')
    if not reviewed or unverified:errors.append('SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED')
    enabled=all([settings.META_AD_ATTRIBUTION_ENABLED,settings.META_CONVERSIONS_API_ENABLED,settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED,settings.META_CONVERSIONS_LIVE_SEND_ENABLED])
    return {'configured':configuration_ok,
        'prerequisites_ready':prerequisites_ready,'ownership':{'status':'RECONCILED_PER_ORDER' if reviewed and not unverified else 'REVIEW_REQUIRED','reviewed_orders':reviewed,'unverified_orders':unverified},'api_verified':bool(api),'official_contract_verified':bool(contract.reviewed_contract()),'test_ready':False,'live_ready':not errors,'live_enabled':not errors and enabled,
        'privacy':privacy,'ad_account_association':{'verified':bool(ads),'source':'ADMINISTRATOR_REVIEWED' if ads else None,'reviewed_at':ads.created_at.isoformat()+'Z' if ads else None},
        'verification_states':{k:api.data['evidence'].get(k) if api else None for k in ['token_permissions_verified','waba_access_verified','dataset_waba_verified','phone_verified','direct_dataset_metadata_status','purchase_submission_authorization','purchase_api_acceptance','stages']},
        'onboarding_guide_reviewed':contract.ONBOARDING_GUIDE_REVIEWED,'official_source_sha256':contract.OFFICIAL_CONTRACT_SHA256,
        'last_api_verification':api.data['evidence']['checked_at'].removesuffix('Z')+'Z' if api else None,'credential_expiry':'UNKNOWN','blockers':errors,
        'dedicated_credentials_present':bool(settings.META_CONVERSIONS_ACCESS_TOKEN),'capi_graph_version':settings.META_CONVERSIONS_GRAPH_API_VERSION,
        'marketing_graph_version':__import__('os').getenv('META_ADS_GRAPH_VERSION','v26.0'),'retention_cleanup':'OPERATOR_DEFERRED','database_write_count':0,'external_api_requests':0}


def event_metadata(db,events,orders):
    """Bounded batched operational projection; never returns click identifiers."""
    from meta_intelligence_models import MetaOpportunityAttribution,MetaReferralEvidence,MetaConversionAttempt
    from meta_phase2_models import MetaCapiReceipt,MetaEventVerification
    ids=[r.id for r in events];order_ids=list(orders)
    attrs={r.order_id:r for r in db.query(MetaOpportunityAttribution).filter(MetaOpportunityAttribution.order_id.in_(order_ids or [-1]))}
    clicks={r.id:r for r in db.query(MetaReferralEvidence).filter(MetaReferralEvidence.id.in_([a.last_referral_id for a in attrs.values() if a.last_referral_id] or [-1]))}
    attempts={r.intent_id:r for r in db.query(MetaConversionAttempt).filter(MetaConversionAttempt.intent_id.in_(ids or [''])).order_by(MetaConversionAttempt.number)}
    receipts={r.intent_id:r for r in db.query(MetaCapiReceipt).filter(MetaCapiReceipt.intent_id.in_(ids or [''])).order_by(MetaCapiReceipt.attempt)}
    verified={key for key, in db.query(MetaEventVerification.intent_id).filter(MetaEventVerification.intent_id.in_(ids or ['']))}
    ownership_rows={r.order_id:r for r in db.query(Ownership).filter(Ownership.order_id.in_(order_ids or [-1])).order_by(Ownership.version)}
    configuration=config(db);result={}
    for event in events:
        a=attrs.get(event.order_id);click=clicks.get(a.last_referral_id) if a else None;attempt=attempts.get(event.id);receipt=receipts.get(event.id);owner=ownership_rows.get(event.order_id);order=orders.get(event.order_id)
        result[event.id]={'opportunity_reference':'OP-'+str(a.opportunity_id) if a else None,'advertisement_reference':click.data.get('source_id') if click else None,'event_type':'Purchase',
            'eligibility_state':'PENDING_VERIFICATION' if event.status=='PENDING' else event.reason or event.status,
            'last_attempt_at':attempt.created_at.isoformat()+'Z' if attempt else event.processing_at.isoformat()+'Z' if event.processing_at else None,
            'meta_trace':receipt.trace_id if receipt else None,'ownership':owner.decision if owner and order and owner.binding==ownership_binding(order,configuration) else 'UNVERIFIED',
            'events_manager':'ADMINISTRATOR_VERIFIED' if event.id in verified else 'UNVERIFIED','advertisement_attribution':'UNVERIFIED'}
    return result
