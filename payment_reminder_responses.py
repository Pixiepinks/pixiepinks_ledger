"""Signed provider evidence, opaque correlation and conservative canonical transitions."""
import hashlib,hmac,json,re
from datetime import datetime,timedelta
from fastapi import HTTPException
from models import User,SalesOrder,WhatsAppConversation as Conversation,WhatsAppConversationMessage as Message
from sales_pipeline_models import SalesOpportunity as O
from payment_reminder_models import PaymentReminderOperation as Operation,PaymentReminderResponse as Response
from settings import settings
import payment_reminder_service as service

LABELS={'WILL_PAY':'ගෙවීම කරන්නම්','LATER':'පසුව මිලදී ගන්නම්','NOT_REQUIRED':'දැනට අවශ්‍ය නැහැ'}

def inbound(db,conversation,message,p,when):
    db.query(Conversation).filter_by(id=conversation.id).with_for_update().one()
    if db.query(Response.id).filter_by(message_id=message.whatsapp_message_id).first():return
    category='REVIEW_REQUIRED';reason=None;op=None;before={};after={}
    raw=p.get('response_json')
    try:
        if not p.get('verified') or not settings.META_APP_SECRET:raise ValueError('UNVERIFIED_WEBHOOK')
        if p.get('phone_id')!=settings.META_WHATSAPP_PHONE_NUMBER_ID:raise ValueError('WRONG_API_PHONE')
        if not isinstance(raw,str) or len(raw)>16000:raise ValueError('MALFORMED_RESPONSE')
        data=json.loads(raw)
        if not isinstance(data,dict):raise ValueError('MALFORMED_RESPONSE')
        token=data.get('flow_token');match=re.fullmatch(r'ppr:([a-f0-9]{32}):([a-f0-9]{64})',token or '')
        if not match:raise ValueError('INVALID_CORRELATION')
        candidate=db.query(Operation).filter_by(id=match[1]).with_for_update().one_or_none()
        if not candidate or not hmac.compare_digest(candidate.token_hash,hashlib.sha256(token.encode()).hexdigest()) or not hmac.compare_digest(service.flow_token(candidate),token):raise ValueError('INVALID_CORRELATION')
        if candidate.conversation_id!=conversation.id or candidate.snapshot['recipient']!=conversation.phone_number:raise ValueError('WRONG_RECIPIENT')
        config=candidate.snapshot['config']
        if p.get('waba_id')!=config['waba_id'] or p.get('phone_id')!=candidate.snapshot['phone_id']:raise ValueError('WRONG_ACCOUNT')
        op=candidate
        context=message.reply_to_whatsapp_message_id
        if context and op.provider_id and context!=op.provider_id:raise ValueError('CORRELATION_CONTEXT_CONFLICT')
        if context and not op.provider_id and re.fullmatch(r'[A-Za-z0-9_.:=+/-]{1,255}',context) and op.status in {'SENDING','UNKNOWN'}:
            op.provider_id=context;op.sent_at=op.sent_at or when
            if op.status=='UNKNOWN':op.status='ACCEPTED'
            from payment_reminder_worker import persist_accepted
            persist_accepted(db,op);service.audit(db,None,'FLOW_CONTEXT_RECONCILED',operation=op)
        if op.status not in {'ACCEPTED','SENDING','UNKNOWN'} or op.response_status!='NO_RESPONSE':raise ValueError('STALE_OR_DUPLICATE_RESPONSE')
        if not op.sending_at or when<op.sending_at-timedelta(minutes=2) or when>datetime.utcnow()+timedelta(minutes=2):raise ValueError('STALE_RESPONSE_TIMESTAMP')
        if when>op.sending_at+timedelta(hours=config['response_hours']):raise ValueError('EXPIRED_RESPONSE_WINDOW')
        if set(data)!=set(op.snapshot['response_keys']):raise ValueError('RESPONSE_SCHEMA_MISMATCH')
        value=data.get(config['response_field'])
        if not isinstance(value,str) or value not in config['response_mapping']:raise ValueError('UNKNOWN_RESPONSE_VALUE')
        category=config['response_mapping'][value]
        o=db.query(O).filter_by(id=op.opportunity_id).with_for_update().one();order=db.query(SalesOrder).filter_by(id=op.order_id).with_for_update().one();before={'stage':o.data.get('stage'),'version':o.version};after=dict(before)
        if o.order_id!=op.order_id or o.conversation_id!=conversation.id or order.crm_conversation_id!=conversation.id:raise ValueError('ASSOCIATION_CHANGED')
        identity=service.opportunity_identity.resolve_many(db,[o])[o.id]
        if identity['identity_conflicts'] or identity['customer_id']!=op.customer_id or conversation.assignment_version!=op.snapshot['invariant']['assignment_version']:raise ValueError('IDENTITY_OR_ASSIGNMENT_CHANGED')
        if o.version!=op.snapshot['invariant']['opportunity_version'] or o.data.get('closed_at'):raise ValueError('OPPORTUNITY_CHANGED')
        from sqlalchemy import func
        from models import SalesPayment
        paid=db.query(func.coalesce(func.sum(SalesPayment.amount),0)).filter_by(sales_order_id=order.id,verification_status='VERIFIED',currency='LKR').scalar()
        if paid>=order.grand_total or order.payment_status in {'PAID','REFUNDED','PARTIALLY_REFUNDED'} or order.order_status in {'CANCELLED','RETURNED','DISPATCHED','DELIVERED'} or order.fulfillment_status in {'DELIVERED','RETURNED','CANCELLED'}:raise ValueError('FINANCIAL_OR_FULFILLMENT_STATE_CHANGED')
        if op.status=='UNKNOWN':reason='SEND_OUTCOME_REQUIRES_REVIEW'
        elif category in {'LATER','NOT_REQUIRED'} and (order.order_status!='DRAFT' or paid>0):reason='EXISTING_OBLIGATION_REQUIRES_REVIEW'
        elif not settings.PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED:reason='AUTO_UPDATES_DISABLED'
        else:
            actor=db.get(User,op.actor_id)
            service.authorize(actor,'send')
            service.conversation_access.require_owned(db,actor,conversation.id)
            if not service.conversation_access.permissions(db,actor,conversation)['can_manage']:raise ValueError('OWNER_REVIEW_REQUIRED')
            if service.meta.fingerprint(service.policy(db))!=op.snapshot['contract_hash']:raise ValueError('CONFIGURATION_CHANGED')
            stage={'WILL_PAY':'PAYMENT','LATER':'FUTURE','NOT_REQUIRED':'CLOSED'}[category]
            # Only existing explicitly recorded dates are retained; no promise is fabricated.
            payload={'version':o.version,'stage':stage,'precision':'EXACT' if stage=='PAYMENT' and o.payment_date else 'UNKNOWN','note':'Customer payment Flow response: '+category+' · Reminder '+op.id}
            field=config.get('payment_date_field') if stage=='PAYMENT' else config.get('purchase_date_field') if stage=='FUTURE' else None
            if field and data.get(field) not in (None,''):
                from datetime import date
                if not isinstance(data[field],str):raise ValueError('INVALID_PROMISE_DATE')
                try:promised=date.fromisoformat(data[field]).isoformat()
                except ValueError:raise ValueError('INVALID_PROMISE_DATE') from None
                payload['precision']='EXACT';payload['payment_date' if stage=='PAYMENT' else 'purchase_date']=promised
            if stage=='CLOSED':payload['closed_reason']='Customer selected Not Required through verified payment Flow'
            import sales_pipeline
            # Existing canonical adapter selects the independent or legacy transition path.
            with db.begin_nested():
                sales_pipeline.update(db,actor,o.id,payload,'payment-flow:'+hashlib.sha256(message.whatsapp_message_id.encode()).hexdigest()[:40])
            after={'stage':o.data.get('stage'),'version':o.version}
            if stage in {'PAYMENT','FUTURE'} and not (o.payment_date if stage=='PAYMENT' else o.purchase_date):reason='MISSING_COMMITMENT_DATE_FOLLOW_UP'
    except (ValueError,KeyError,TypeError,RecursionError,json.JSONDecodeError,HTTPException) as e:
        reason=str(e)[:120] if isinstance(e,ValueError) else 'VALIDATION_OR_AUTHORIZATION_REVIEW';category='REVIEW_REQUIRED'
    if op and op.response_status=='NO_RESPONSE':op.response_status=category;op.response_review=bool(reason) or category=='REVIEW_REQUIRED'
    message.message_text=LABELS.get(category,'Payment Flow response — Review Required')
    db.add(Response(message_id=message.whatsapp_message_id,conversation_id=conversation.id,message_row_id=message.id,operation_id=op.id if op else None,category=category,requires_review=bool(reason) or category=='REVIEW_REQUIRED',reason=reason,before=before,after=after,received_at=when))
    service.audit(db,None,'FLOW_RESPONSE',operation=op,category=category,reason=reason,before=before,after=after)

def delivery(db,provider,status,when,callback,phone_id,waba_id,recipient):
    match=re.fullmatch(r'payment-reminder:([a-f0-9]{32})',callback or '')
    q=db.query(Operation).filter_by(id=match[1]) if match else db.query(Operation).filter_by(provider_id=provider)
    candidate=q.one_or_none()
    if not candidate:return False
    db.query(Conversation).filter_by(id=candidate.conversation_id).with_for_update().one()
    op=q.populate_existing().with_for_update().one_or_none()
    if not op:return False
    c=op.snapshot['config']
    if phone_id!=op.snapshot['phone_id'] or waba_id!=c['waba_id'] or recipient!=op.snapshot['recipient'] or op.provider_id and op.provider_id!=provider:return True
    if op.status not in {'SENDING','ACCEPTED','UNKNOWN'}:return True
    if not op.sending_at or when<op.sending_at-timedelta(minutes=2) or when>datetime.utcnow()+timedelta(minutes=2):return True
    op.provider_id=provider;op.sent_at=op.sent_at or when
    ranks={None:0,'failed':0,'sent':1,'delivered':2,'read':3}
    if status not in ranks:return True
    if ranks.get(status,0)<ranks.get(op.delivery_status,0) or op.delivery_at and when<op.delivery_at:return True
    if op.delivery_status==status and op.delivery_at==when:return True
    if op.status!='SENDING':op.status='ACCEPTED'
    op.delivery_status=status;op.delivery_at=when
    from payment_reminder_worker import persist_accepted
    persist_accepted(db,op)
    db.query(Message).filter_by(whatsapp_message_id=provider,response_kind='payment_reminder').update({'send_status':status})
    service.audit(db,None,'DELIVERY_STATUS',operation=op,status=status,at=when.isoformat());return True
