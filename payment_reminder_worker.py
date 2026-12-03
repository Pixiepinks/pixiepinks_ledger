"""Durable conservative outbox. A SENDING claim is never retried after interruption."""
from datetime import datetime,timedelta
from fastapi import HTTPException
from sqlalchemy import or_
from models import User,SalesOrder,WhatsAppConversation as Conversation,WhatsAppConversationMessage as Message
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation,PaymentReminderBatch as Batch
from settings import settings
import payment_reminder_service as service
import payment_reminder_meta as meta

def persist_accepted(db,op):
    if not op.provider_id or db.query(Message.id).filter_by(whatsapp_message_id=op.provider_id,response_kind='payment_reminder').first():return
    actor=db.get(User,op.actor_id);when=op.sent_at or datetime.utcnow()
    db.add(Message(phone_number=op.snapshot['recipient'],direction='outbound',message_text=service.public_operation(op)['rendered_body'],whatsapp_message_id=op.provider_id,response_kind='payment_reminder',send_status=op.delivery_status,sent_by=actor.username,analytics_actor_id=op.actor_id,analytics_actor_kind='staff',analytics_category='payment_reminder',created_at=when))
    from models import WhatsAppConversation
    conversation=db.get(WhatsAppConversation,op.conversation_id)
    if conversation and conversation.phone_number==op.snapshot['recipient']:conversation.last_message_at=max(conversation.last_message_at or when,when)

def dispatch_one(sessions,send=None):
    if not settings.PAYMENT_REMINDER_FLOW_ENABLED:return False
    now=datetime.utcnow();send=send or meta.send
    with sessions() as db:
        pol=db.query(Policy).filter_by(id=1).with_for_update(skip_locked=True).one_or_none()
        if not pol:return False
        c=service.policy(db)
        for candidate in db.query(Operation).filter(Operation.status=='SENDING',Operation.sending_at<now-timedelta(minutes=5)).all():
            db.query(Conversation).filter_by(id=candidate.conversation_id).with_for_update().one()
            op=db.query(Operation).filter_by(id=candidate.id).populate_existing().with_for_update().one()
            if op.status!='SENDING':continue
            op.status='ACCEPTED' if op.provider_id else 'UNKNOWN';op.reason='WORKER_INTERRUPTED_ACCEPTED' if op.provider_id else 'WORKER_INTERRUPTED_UNCERTAIN'
            if op.provider_id:persist_accepted(db,op)
            service.audit(db,None,'SEND_UNCERTAIN',operation=op)
        for b in db.query(Batch).filter(Batch.status=='PREVIEW',Batch.expires_at<now).with_for_update():
            b.status='EXPIRED'
            for op in db.query(Operation).filter_by(batch_id=b.id,status='PREVIEW'):op.status='EXPIRED';op.active_obligation=None
        if not c['enabled'] or not meta.current(c,pol.verification) or pol.next_dispatch_at and pol.next_dispatch_at>now:db.commit();return False
        if db.query(Operation.id).filter_by(status='SENDING').first():db.commit();return False
        op=db.query(Operation).join(Batch,Batch.id==Operation.batch_id).filter(Operation.status=='QUEUED',Batch.status=='QUEUED').order_by(Operation.created_at,Operation.id).with_for_update(skip_locked=True,of=Operation).first()
        if not op:db.commit();return False
        from sqlalchemy import func
        previous=db.query(func.max(Operation.sending_at)).filter(Operation.snapshot['recipient'].as_string()==op.snapshot['recipient']).scalar()
        if previous and now-previous<timedelta(seconds=c['recipient_interval_seconds']):db.commit();return False
        b=db.get(Batch,op.batch_id);actor=db.get(User,op.actor_id)
        try:
            service.authorize(actor,'send',True)
            approver=db.get(User,b.approved_by_id) if b.approved_by_id else None
            service.authorize(approver,'send',True)
            if b.selection['eligible']>=c['large_batch'] and approver.role!='ADMIN':raise HTTPException(409,'LARGE_BATCH_APPROVAL_REMOVED')
            if b.selection['eligible']>1:
                service.authorize(actor,'bulk',True)
                if not settings.PAYMENT_REMINDER_BULK_SEND_ENABLED:raise HTTPException(409,'BULK_DISABLED')
            if op.snapshot.get('verification_checked_at')!=pol.verification.get('checked_at'):raise HTTPException(409,'VERIFICATION_CHANGED')
            if b.expires_at<now:raise HTTPException(409,'DISPATCH_APPROVAL_EXPIRED')
            if op.snapshot.get('contract_hash')!=meta.fingerprint(c) or b.config_hash!=meta.fingerprint(c):raise HTTPException(409,'CONFIGURATION_CHANGED')
            service.conversation_access.require_owned(db,actor,op.conversation_id)
            db.query(SalesOrder).filter_by(id=op.order_id).with_for_update().one()
            tuples=service.base(db,actor,{'opportunity':str(op.opportunity_id)}).all()
            current=service.project(db,tuples,c,u=actor)
            errors=[e for e in current[0]['reasons'] if e!='ACTIVE_REMINDER_CYCLE'] if current else ['ACCESS_REMOVED']
            if errors or not current or current[0]['fingerprint']!=op.snapshot['fingerprint']:raise HTTPException(409,errors[0] if errors else 'PREVIEW_CHANGED')
        except HTTPException as e:
            op.status='SKIPPED';op.reason=str(e.detail)[:120] if isinstance(e.detail,str) else 'ELIGIBILITY_CHANGED';op.active_obligation=None
            service.audit(db,actor,'SEND_SKIPPED',operation=op,reason=op.reason);db.commit();return True
        values={'ORDER_REFERENCE':op.snapshot['reference'],'CUSTOMER_NAME':op.snapshot['customer'],'OUTSTANDING':op.snapshot['outstanding']}
        token=service.flow_token(op);body=meta.payload(c,op.snapshot['recipient'],values,token,op.id)
        oid=op.id;op.status='SENDING';op.sending_at=now;pol.next_dispatch_at=now+timedelta(seconds=c['interval_seconds'])
        service.audit(db,actor,'SEND_CLAIMED',operation=op);db.commit()
    # No database transaction is held during provider I/O. Transport performs no retries.
    try:outcome,provider,reason=send(body)
    except Exception:outcome,provider,reason='UNKNOWN',None,'PROVIDER_OUTCOME_UNCERTAIN'
    with sessions() as db:
        db.query(Policy).filter_by(id=1).with_for_update().one()
        # Inbox inbound persistence locks the conversation before its operation.
        # Use the same order for HTTP completion to avoid a callback deadlock.
        cid=db.query(Operation.conversation_id).filter_by(id=oid).scalar()
        db.query(Conversation).filter_by(id=cid).with_for_update().one()
        op=db.query(Operation).filter_by(id=oid).with_for_update().one()
        if outcome=='SUBMITTED' and isinstance(provider,str) and 1<=len(provider)<=255:
            if op.provider_id and op.provider_id!=provider:op.status='UNKNOWN';op.reason='PROVIDER_ID_CONFLICT'
            else:
                op.provider_id=provider;op.status='ACCEPTED';op.sent_at=op.sent_at or datetime.utcnow()
                persist_accepted(db,op)
        elif op.provider_id:
            # A signed delivery callback can confirm acceptance before the HTTP result.
            op.status='ACCEPTED';op.sent_at=op.sent_at or datetime.utcnow();persist_accepted(db,op)
        elif outcome=='FAILED':op.status='FAILED';op.reason=reason or 'META_REJECTED'
        else:op.status='UNKNOWN';op.reason='PROVIDER_OUTCOME_UNCERTAIN'
        if op.status in {'FAILED','UNKNOWN'}:
            batch=db.get(Batch,op.batch_id)
            if batch.status=='QUEUED':batch.status='PAUSED';batch.reason='PROVIDER_REJECTION_REVERIFY_REQUIRED' if op.status=='FAILED' else 'UNCERTAIN_OUTCOME_REVIEW_REQUIRED'
            policy=db.get(Policy,1);policy.next_dispatch_at=datetime.utcnow()+timedelta(minutes=5)
            if op.status=='FAILED':policy.verification={'verified':False,'reason':'PROVIDER_REJECTION_REVERIFY_REQUIRED'}
        service.audit(db,None,'SEND_RESULT',operation=op,status=op.status,reason=op.reason)
        pending=db.query(Operation.id).filter(Operation.batch_id==op.batch_id,Operation.status.in_(['PREVIEW','QUEUED','SENDING'])).first()
        if not pending and db.get(Batch,op.batch_id).status=='QUEUED':db.get(Batch,op.batch_id).status='COMPLETE'
        db.commit()
    return True
