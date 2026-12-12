"""Commercial risk acknowledgement, distinct from exclusive ownership or Meta permission."""
from datetime import datetime,timedelta,timezone
import re
from fastapi import HTTPException
from models import SalesOrder,User
from meta_intelligence_models import MetaPurchaseIntent as Intent
from meta_phase2_models import MetaReadinessEvidence as Evidence
import meta_capi_verification as verification

KIND='CAPI_DUAL_REPORTING_RISK'
ACKS=('shopify_may_report_same_purchase','cross_dataset_dedup_not_established','meta_attribution_roas_may_be_overstated','administrator_accepts_reporting_risk')

def latest(db,order_id):return db.query(Evidence).filter(Evidence.kind==KIND,Evidence.data['order_id'].as_integer()==order_id).order_by(Evidence.id.desc()).first()

def binding(db,order):
    import meta_customer_permission as manual
    import meta_capi_readiness as capi
    intent=db.query(Intent).filter_by(order_id=order.id).first()
    scope={'consent_scope':manual.permission_binding(db,order),'sharing_evidence_id':capi.sharing_status(db,order)['evidence_id'],
           'integration':capi.asset_binding(db),'intent_id':intent.id if intent else None,'event_time':intent.event_time.isoformat() if intent else None,
           'financial_snapshot':{key:(intent.snapshot or {}).get(key) for key in ('order_id','reference','currency','value')} if intent else None}
    return verification.sign(['DUAL_REPORTING_RISK_V1',scope])

def state(db,order):
    row=latest(db,order.id);reasons=[]
    if not row:
        import meta_prospective_authorization as prospective
        if prospective.allows(db,order):
            rollout=prospective.state(db)
            return {'classification':'ADMIN_ACCEPTED_PROSPECTIVE_DUAL_RISK','commercial_acceptance_verified':True,'exclusive_ownership_verified':False,'evidence_id':rollout['evidence_id'],'expires_at':rollout['expires_at'],'website_dataset_id':rollout['website_dataset_id'],'rejection_reasons':[],'context':binding(db,order),'platform_permission_established_by_acknowledgement':False}
        reasons.append('NO_DUAL_REPORTING_AUTHORIZATION')
    else:
        import meta_capi_readiness as capi
        if not capi.sharing_status(db,order)['verified']:reasons.append('CURRENT_CUSTOMER_PERMISSION_OR_PRIVACY_NOT_VERIFIED')
        if row.data.get('decision')!='APPROVE':reasons.append('DUAL_REPORTING_AUTHORIZATION_REVOKED')
        actor=db.get(User,row.actor_id)
        if not actor or actor.role!='ADMIN' or not actor.is_active:reasons.append('AUTHORIZING_ADMINISTRATOR_NOT_CURRENT')
        if row.binding!=binding(db,order):reasons.append('PURCHASE_PERMISSION_POLICY_OR_INTEGRATION_CHANGED')
        if not all(row.data.get(key) is True for key in ACKS):reasons.append('EXPLICIT_DUPLICATE_RISK_ACKNOWLEDGEMENTS_REQUIRED')
        try:
            expires=datetime.fromisoformat(row.data['expires_at'])
            if expires.tzinfo is None or datetime.now(timezone.utc)>=expires:reasons.append('DUAL_REPORTING_AUTHORIZATION_EXPIRED')
        except (KeyError,ValueError,TypeError):reasons.append('DUAL_REPORTING_AUTHORIZATION_EXPIRY_INVALID')
    return {'classification':'ADMIN_ACCEPTED_DUAL_REPORTING_RISK' if not reasons else 'DUAL_REPORTING_NOT_AUTHORIZED',
            'commercial_acceptance_verified':not reasons,'exclusive_ownership_verified':False,'evidence_id':row.id if row else 0,
            'expires_at':row.data.get('expires_at') if row else None,'website_dataset_id':row.data.get('website_dataset_id') if row else None,
            'whatsapp_dataset_id':row.data.get('whatsapp_dataset_id') if row else None,'rejection_reasons':reasons,
            'context':binding(db,order),'platform_permission_established_by_acknowledgement':False}

def save(db,user,p):
    import meta_capi_readiness as capi
    import meta_customer_permission as manual
    import meta_phase2_service as phase2
    from customer_lifecycle import purchase
    if not user or user.role!='ADMIN' or not user.is_active:raise HTTPException(403,'Active administrator required')
    allowed={'action','order_id','decision','expected_id','expected_binding','reference','confirmation','expires_at','website_dataset_id',*ACKS}
    if not isinstance(p,dict) or set(p)!=allowed or p.get('action')!='dual-reporting-risk':raise HTTPException(422,'Exact dual-reporting risk fields required')
    if p.get('confirmation')!='RECORD_DUAL_REPORTING_RISK_NOT_SEND' or (not isinstance(p.get('decision'),str) or p.get('decision') not in {'APPROVE','REVOKE'}):raise HTTPException(422,'Explicit commercial risk review required; this does not authorize transmission')
    if type(p.get('order_id')) is not int or type(p.get('expected_id')) is not int:raise HTTPException(422,'Exact order and evidence version required')
    capi.lock_reviews(db)
    actor=db.query(User).filter_by(id=user.id).populate_existing().one_or_none()
    if not actor or actor.role!='ADMIN' or not actor.is_active:raise HTTPException(403,'Active administrator required')
    order=db.query(SalesOrder).filter_by(id=p['order_id']).populate_existing().with_for_update().one_or_none()
    if not order:raise HTTPException(404,'Order not found')
    current=latest(db,order.id)
    if (current.id if current else 0)!=p['expected_id'] or p['expected_binding']!=binding(db,order):raise HTTPException(409,'Purchase/risk review changed; reopen exact preflight')
    reference=capi.reference(p['reference'])
    if any(type(p.get(key)) is not bool for key in ACKS):raise HTTPException(422,'Explicit boolean risk decisions required')
    if p['decision']=='APPROVE' and not all(p[key] for key in ACKS):raise HTTPException(422,'All four commercial risk acknowledgements required')
    website=p.get('website_dataset_id');whatsapp=phase2.config(db).get('dataset_id')
    if not isinstance(website,str) or not re.fullmatch('[0-9]{1,40}',website) or not isinstance(whatsapp,str) or not re.fullmatch('[0-9]{1,40}',whatsapp) or website==whatsapp:raise HTTPException(422,'Distinct reviewed website and WhatsApp datasets required')
    expires=None
    if p['decision']=='APPROVE':
        try:
            expires=datetime.fromisoformat(p['expires_at'].replace('Z','+00:00'))
            if expires.tzinfo is None or not datetime.now(timezone.utc)<expires<=datetime.now(timezone.utc)+timedelta(minutes=30):raise ValueError()
        except (ValueError,TypeError,AttributeError):raise HTTPException(422,'Risk review expiry must include timezone and be within 30 minutes') from None
        identity=manual.canonical_context(db,order,strict=True);intent=db.query(Intent).filter_by(order_id=order.id).first()
        financial,error=purchase(db,order)
        agreement=capi.scope_review(db,capi.SHARING,order)
        if not identity or order.sales_channel in {'POS','EXTERNAL'} or not order.crm_conversation_id:raise HTTPException(409,'Exact canonical WhatsApp purchase required')
        if error or not financial or financial['refunded'] or order.payment_status!='PAID' or order.currency!='LKR':raise HTTPException(409,'Confirmed genuine fully verified LKR purchase required')
        if not capi.sharing_status(db,order)['verified'] or not agreement or agreement.data.get('consent_scope_version')!=manual.SCOPE_VERSION:raise HTTPException(409,'Current V2 customer permission and privacy approval required')
        if not intent or intent.attempts or intent.status in {'PROCESSING','ACCEPTED_BY_API','REQUIRES_RECONCILIATION','FAILED_PERMANENT','SUPPRESSED','EXPIRED'}:raise HTTPException(409,'Original unattempted nonterminal purchase intent required')
    data={'order_id':order.id,'decision':p['decision'],'reference':reference,'expires_at':expires.isoformat() if expires else None,
          'website_dataset_id':website,'whatsapp_dataset_id':whatsapp,'exclusive_ownership_claimed':False,
          **{key:p[key] for key in ACKS}}
    row=Evidence(kind=KIND,binding=binding(db,order),actor_id=actor.id,data=data);db.add(row);db.flush()
    from meta_intelligence_service import audit
    audit(db,actor,'CAPI_DUAL_REPORTING_RISK_RECORDED',order_id=order.id,evidence_id=row.id,decision=p['decision'],exclusive_ownership_claimed=False)
    return row
