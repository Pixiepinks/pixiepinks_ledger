"""Immutable analytics review notes. Never writes capture/attribution/order/outbox rows."""
import hashlib,hmac,json
from fastapi import HTTPException
from models import WhatsAppMessageReferral as Referral,WhatsAppConversationMessage as Message
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_phase2_models import MetaReadinessEvidence as Evidence
from settings import settings
import meta_phase2_service as phase2

def snapshot(db,referral_id,opportunity_id):
    ref=db.get(Referral,referral_id);op=db.get(Opportunity,opportunity_id)
    if not ref or not op:raise HTTPException(404,'Evidence or opportunity unavailable')
    msg=db.get(Message,ref.message_id)
    from models import WhatsAppConversation,SalesOrder
    conv=db.get(WhatsAppConversation,op.conversation_id) if op.conversation_id else None
    if not msg or not conv or msg.phone_number!=conv.phone_number or msg.direction!='inbound':raise HTTPException(409,'Evidence is not an exact conversation match')
    order=db.get(SalesOrder,op.order_id) if op.order_id else None
    raw=[ref.id,msg.id,msg.whatsapp_message_id,msg.created_at.isoformat(),ref.source_id,ref.source_type,ref.ctwa_clid,op.id,op.version,op.customer_id,op.order_id,order.customer_id if order else None,order.updated_at.isoformat() if order and order.updated_at else None]
    digest=hmac.new(settings.SECRET_KEY.encode(),json.dumps(raw,sort_keys=True).encode(),hashlib.sha256).hexdigest()
    return digest

def save(db,user,p):
    if not isinstance(p,dict) or set(p)!={'referral_id','opportunity_id','expected_digest','reference','confirmation'}:raise HTTPException(422,'Exact evidence context and explicit note confirmation required')
    if type(p['referral_id']) is not int or type(p['opportunity_id']) is not int:raise HTTPException(422,'Numeric evidence references required')
    db.query(Referral).filter_by(id=p['referral_id']).with_for_update().first()
    op=db.query(Opportunity).filter_by(id=p['opportunity_id']).with_for_update().first()
    if not op:raise HTTPException(404,'Opportunity unavailable')
    digest=snapshot(db,p['referral_id'],p['opportunity_id'])
    if not isinstance(p['expected_digest'],str) or not hmac.compare_digest(digest,p['expected_digest']):raise HTTPException(409,'Evidence context changed; reopen the review')
    if p['confirmation']!='RECORD_ANALYTICS_REVIEW_ONLY':raise HTTPException(422,'Explicit analytics-only confirmation required')
    reference=phase2.reason(p['reference'],30)
    ref=db.get(Referral,p['referral_id'])
    if (ref.ctwa_clid and ref.ctwa_clid in reference) or 'ctwa_clid' in reference.lower():raise HTTPException(422,'Use a document reference; do not include private click identifiers')
    prior=db.query(Evidence).filter_by(kind='HISTORICAL_REVIEW_NOTE',binding=digest).all()
    for row in prior:
        if row.data.get('reference')==reference and row.actor_id==user.id:return row
    row=Evidence(kind='HISTORICAL_REVIEW_NOTE',binding=digest,data={'referral_id':p['referral_id'],'opportunity_id':op.id,'reference':reference,'purpose':'ANALYTICS_REVIEW_ONLY','signature_certified':False,'attribution_changed':False,'capi_authorized':False},actor_id=user.id);db.add(row);return row
