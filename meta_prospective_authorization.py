"""Separate administrator rollout approval, only after verified first API acceptance."""
from datetime import datetime,timedelta,timezone
from sqlalchemy import func
from fastapi import HTTPException
from models import SalesOrder,User
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from meta_phase2_models import MetaReadinessEvidence as Evidence,MetaCapiReceipt as Receipt,MetaEventVerification as Verification
from settings import settings
import meta_capi_verification as verification

KIND='CAPI_PROSPECTIVE_AUTHORIZATION'

def latest(db):return db.query(Evidence).filter_by(kind=KIND).order_by(Evidence.id.desc()).first()

def binding(db):
    import meta_capi_readiness as capi
    return verification.sign(['PROSPECTIVE_PURCHASES_V1',capi.asset_binding(db),capi.privacy_policy(db)['evidence_id']])

def first_verified(db,eid):
    intent=db.get(Intent,eid) if isinstance(eid,str) else None
    if not intent or intent.status!='ACCEPTED_BY_API' or intent.attempts!=1:return False
    receipt=db.query(Receipt).filter_by(intent_id=eid,attempt=1,outcome='ACCEPTED',http_status=200).first()
    attempt=db.query(Attempt).filter_by(intent_id=eid,number=1,outcome='ACCEPTED_BY_API').first()
    if not receipt or not attempt:return False
    import meta_phase2_service as phase2
    cfg=phase2.config(db)
    if receipt.context.get('mode')!='LIVE' or receipt.context.get('dataset_id')!=cfg.get('dataset_id') or receipt.context.get('waba_id')!=cfg.get('waba_id') or receipt.context.get('graph_version')!=settings.META_CONVERSIONS_GRAPH_API_VERSION:return False
    review=db.query(Verification).join(User,User.id==Verification.actor_id).filter(Verification.intent_id==eid,Verification.created_at>=receipt.created_at,User.role=='ADMIN',User.is_active.is_(True)).first()
    return bool(review)

def state(db):
    from meta_dual_reporting import ACKS
    import meta_capi_readiness as capi
    row=latest(db);reasons=[]
    if not row:reasons.append('NO_PROSPECTIVE_ROLLOUT_AUTHORIZATION')
    else:
        actor=db.get(User,row.actor_id)
        if not actor or actor.role!='ADMIN' or not actor.is_active:reasons.append('AUTHORIZING_ADMINISTRATOR_NOT_CURRENT')
        if row.data.get('decision')!='APPROVE':reasons.append('PROSPECTIVE_AUTHORIZATION_REVOKED')
        if row.binding!=binding(db):reasons.append('ROLLOUT_POLICY_OR_INTEGRATION_CHANGED')
        if not first_verified(db,row.data.get('first_event_id')):reasons.append('FIRST_ACCEPTANCE_AND_OPERATIONAL_VERIFICATION_REQUIRED')
        if not all(row.data.get(key) is True for key in ACKS):reasons.append('EXPLICIT_DUAL_REPORTING_RISK_ACCEPTANCE_REQUIRED')
        if not capi.privacy_policy(db)['verified']:reasons.append('CURRENT_PRIVACY_REVIEW_REQUIRED')
        try:
            expiry=datetime.fromisoformat(row.data['expires_at'])
            if expiry.tzinfo is None or datetime.now(timezone.utc)>=expiry:reasons.append('PROSPECTIVE_AUTHORIZATION_EXPIRED')
        except (ValueError,KeyError,TypeError):reasons.append('PROSPECTIVE_EXPIRY_INVALID')
    activation=[]
    if not settings.META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED:activation.append('PROSPECTIVE_SEND_FLAG_DISABLED')
    if not row or not settings.META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID or settings.META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID!=row.id:activation.append('LATEST_PROSPECTIVE_AUTHORIZATION_ID_NOT_SELECTED')
    if settings.META_CONVERSIONS_ACTIVATION_ORDER_ID or settings.META_CONVERSIONS_ACTIVATION_EXPIRES_AT:activation.append('SINGLE_ORDER_SCOPE_MUST_BE_DISARMED')
    if settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED:activation.append('HISTORICAL_BACKFILL_MUST_REMAIN_DISABLED')
    return {'authorization_verified':not reasons,'rollout_enabled':not activation and not reasons,'evidence_id':row.id if row else 0,'rejection_reasons':reasons,'activation_blockers':activation,'environment_enabled':settings.META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED,'selected_authorization_id':settings.META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID,
            'timestamp_timezone':'UTC','starts_at':row.created_at.isoformat() if row else None,'order_watermark':row.data.get('order_watermark') if row else None,
            'expires_at':row.data.get('expires_at') if row else None,'website_dataset_id':row.data.get('website_dataset_id') if row else None,
            'first_event_id':row.data.get('first_event_id') if row else None,'exclusive_ownership_verified':False,'historical_backlog_authorized':False}

def allows(db,order,*,evidence_id=None):
    scope=state(db)
    if not scope['rollout_enabled'] or evidence_id is not None and scope['evidence_id']!=evidence_id:return False
    intent=db.query(Intent).filter_by(order_id=order.id).first()
    start=datetime.fromisoformat(scope['starts_at'])
    return bool(intent and order.id>scope['order_watermark'] and order.created_at>=start and intent.created_at>=start and intent.event_time>=start)

def save(db,user,p):
    import meta_capi_readiness as capi
    import meta_conversions_client as contract
    from meta_dual_reporting import ACKS
    import meta_phase2_service as phase2
    import re
    fields={'action','decision','expected_id','reference','confirmation','first_event_id','website_dataset_id','expires_at',*ACKS}
    if not user or user.role!='ADMIN' or not user.is_active:raise HTTPException(403,'Active administrator required')
    if not isinstance(p,dict) or set(p)!=fields or p.get('action')!='prospective-rollout':raise HTTPException(422,'Exact prospective rollout fields required')
    if p.get('confirmation')!='AUTHORIZE_FUTURE_PURCHASES_NOT_BACKLOG' or (not isinstance(p.get('decision'),str) or p.get('decision') not in {'APPROVE','REVOKE'}) or type(p.get('expected_id')) is not int:raise HTTPException(422,'Explicit prospective review and version required')
    capi.lock_reviews(db);current=latest(db)
    actor=db.query(User).filter_by(id=user.id).populate_existing().one_or_none()
    if not actor or actor.role!='ADMIN' or not actor.is_active:raise HTTPException(403,'Active administrator required')
    if (current.id if current else 0)!=p['expected_id']:raise HTTPException(409,'Prospective authorization changed; reload')
    ref=capi.reference(p['reference'])
    if any(type(p.get(key)) is not bool for key in ACKS):raise HTTPException(422,'Explicit boolean risk acknowledgements required')
    if not isinstance(p.get('first_event_id'),str) or not re.fullmatch('[a-f0-9]{32}',p['first_event_id']):raise HTTPException(422,'Exact original accepted event identity required')
    if not isinstance(p.get('website_dataset_id'),str) or not re.fullmatch('[0-9]{1,40}',p['website_dataset_id']):raise HTTPException(422,'Exact reviewed website dataset required')
    if p['decision']=='APPROVE':
        if not contract.reviewed_contract():raise HTTPException(409,'Official first-party contract remains unverified')
        if not capi.privacy_policy(db)['verified'] or not first_verified(db,p['first_event_id']):raise HTTPException(409,'First genuine API acceptance and administrator operational verification required')
        if not all(type(p.get(key)) is bool and p[key] for key in ACKS):raise HTTPException(422,'All dual-reporting risk acknowledgements required')
        website=p['website_dataset_id'];cfg=phase2.config(db)
        if not isinstance(website,str) or not re.fullmatch('[0-9]{1,40}',website) or website==cfg.get('dataset_id'):raise HTTPException(422,'Distinct reviewed website dataset required')
        try:
            expires=datetime.fromisoformat(p['expires_at'].replace('Z','+00:00'))
            if expires.tzinfo is None or not datetime.now(timezone.utc)<expires<=datetime.now(timezone.utc)+timedelta(days=30):raise ValueError()
        except (ValueError,TypeError,AttributeError):raise HTTPException(422,'Explicit timezone-qualified rollout expiry within 30 days required') from None
    else:expires=None
    watermark=db.query(func.max(SalesOrder.id)).scalar() or 0
    # Only new orders and new original payment events after this approval qualify.
    row=Evidence(kind=KIND,binding=binding(db),actor_id=actor.id,created_at=datetime.utcnow(),data={'decision':p['decision'],'reference':ref,'first_event_id':p['first_event_id'],
        'website_dataset_id':p['website_dataset_id'],'whatsapp_dataset_id':phase2.config(db).get('dataset_id'),'expires_at':expires.isoformat() if expires else None,
        'order_watermark':watermark,'exclusive_ownership_claimed':False,**{key:p[key] for key in ACKS}})
    db.add(row);db.flush()
    from meta_intelligence_service import audit
    audit(db,actor,'CAPI_PROSPECTIVE_ROLLOUT_REVIEWED',evidence_id=row.id,decision=p['decision'],order_watermark=watermark,historical_backlog_authorized=False)
    return row
