"""Feature-gated checkout bridge. Invoice generation never creates an order/payment."""
from datetime import datetime,timedelta
from uuid import uuid4
from sqlalchemy import select,and_,or_
from models import CustomerQuestionRun,WhatsAppConversation,User
from crm_invoice_models import InvoiceCheckoutJob,InvoiceSend,Invoice,InvoiceArtifact
from settings import settings
import crm_invoice_service as service


def waiting(run):
    if run is None:return False
    return any(isinstance(a,dict) and a.get('delivery_details',{}).get('invoice_waiting') for a in run.answers.values())


def enqueue(db,run):
    if not settings.CRM_INVOICE_ENABLED or not settings.CRM_INVOICE_AUTO_GENERATE_ENABLED:return False
    _,p=service.policy(db);actor=db.get(User,p.get('automation_actor_id')) if p.get('automation_actor_id') else None
    # Enabling flags alone never grants automation ownership.
    owner_ready=bool(actor and actor.role=='ADMIN' and actor.is_active)
    if not owner_ready:actor=db.query(User).filter_by(username=run.created_by).first()
    service.require(actor is not None,'Invoice owner requires staff review')
    key=run.definition['steps'][run.step]['key'];answer=run.answers[key];d={**answer['delivery_details'],'invoice_waiting':True}
    source=f'checkout:{run.id}:{run.step}'
    if db.get(InvoiceCheckoutJob,source) is None:db.add(InvoiceCheckoutJob(source_key=source,run_id=run.id,step=run.step,actor_id=actor.id,state='PENDING' if owner_ready else 'FAILED',failure=None if owner_ready else 'AUTOMATION_OWNER_REQUIRES_REVIEW'))
    run.answers={**run.answers,key:{**answer,'delivery_details':d}};run.status='PAUSED';run.provider_id=None
    return True


def guard(db,job,lease=None):
    import customer_questions as questions
    import ad_flow_service
    control=questions.config(db,True);db.refresh(control)
    db.refresh(job)
    if lease:service.require(job.lease==lease,'Invoice processing lease changed')
    run=db.execute(select(CustomerQuestionRun).where(CustomerQuestionRun.id==job.run_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
    c=db.get(WhatsAppConversation,run.conversation_id)
    _,p=service.policy(db,True)
    actor=db.get(User,job.actor_id,populate_existing=True)
    service.require(actor and actor.is_active and actor.role=='ADMIN' and p.get('automation_actor_id')==actor.id,'Invoice automation owner changed or is unavailable')
    service.require(settings.CRM_INVOICE_ENABLED and settings.CRM_INVOICE_AUTO_GENERATE_ENABLED and control.enabled,'Invoice/question automation is disabled')
    service.require(run.status=='PAUSED' and waiting(run),'Checkout was taken over, stopped or already advanced')
    stopped=db.query(__import__('models').CustomerQuestionEvent.id).filter_by(run_id=run.id,action='BICYCLE_STAFF_TAKEOVER').filter(__import__('models').CustomerQuestionEvent.created_at>=job.created_at).first()
    service.require(not stopped,'Staff takeover blocks automatic invoice processing')
    service.require(ad_flow_service.guard_run(db,run,c),'Existing ad-flow guard blocks this checkout')
    service.require(questions.latest(db,c.id).id==run.id,'Another flow owns this conversation')
    return run


def process_one(sessions):
    if not settings.CRM_INVOICE_ENABLED or not settings.CRM_INVOICE_AUTO_GENERATE_ENABLED:return False
    with sessions() as db:
        import customer_questions as questions
        questions.write_transaction(db)
        questions.config(db,True)  # Same config-before-run lock order as existing flow controls.
        ready=select(InvoiceArtifact.invoice_id).where(InvoiceArtifact.state=='ARCHIVED')
        due=or_(InvoiceCheckoutJob.state=='PENDING',and_(InvoiceCheckoutJob.state=='WAITING_STORAGE',InvoiceCheckoutJob.invoice_id.in_(ready)),and_(InvoiceCheckoutJob.state=='GENERATED',InvoiceCheckoutJob.lease_until<datetime.utcnow()))
        job=db.execute(select(InvoiceCheckoutJob).where(due).order_by(InvoiceCheckoutJob.created_at).with_for_update(skip_locked=True)).scalars().first()
        if not job:return False
        source=job.source_key;lease=uuid4().hex
        job.lease=lease;job.lease_until=datetime.utcnow()+timedelta(minutes=30);db.flush()
        try:
            run=guard(db,job,lease);user=db.get(User,job.actor_id)
            snapshot=service.checkout_snapshot(db,run,job.step)
            prior=db.get(Invoice,job.invoice_id) if job.invoice_id else None
            doc=prior if prior and prior.state=='ISSUED' else service.issue(db,user,snapshot,source,'PI',run=run,step=job.step,revision_reason=job.review_reason)
            job.invoice_id=doc.id;job.state='GENERATED' if doc.state=='ISSUED' else 'FAILED'
            if doc.state=='ISSUED' and settings.CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED:
                service.require(settings.CRM_INVOICE_ARCHIVE_ENABLED,'Reviewed private invoice archive is required for automatic sending')
                artifact=db.get(InvoiceArtifact,doc.id)
                if artifact is None or artifact.state!='ARCHIVED':job.state='WAITING_STORAGE'
            db.commit()
        except Exception:
            db.rollback();job=db.get(InvoiceCheckoutJob,source);job.state='FAILED';job.failure='INVOICE_GENERATION_REQUIRES_REVIEW';db.commit();return True
    with sessions() as db:
        job=db.get(InvoiceCheckoutJob,source);doc=db.get(Invoice,job.invoice_id);user=db.get(User,job.actor_id)
        if job.state!='GENERATED':return True
        try:
            guard(db,job,lease)
            if settings.CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED:
                from crm_invoice_sending import send
                outgoing=send(db,user,doc,reviewed=True,automatic_guard=lambda active:guard(active,active.get(InvoiceCheckoutJob,source),lease))
                service.require(outgoing.state=='SENT','Invoice transmission was not accepted; automatic replay prohibited')
            run=guard(db,db.get(InvoiceCheckoutJob,source),lease);key=run.definition['steps'][job.step]['key'];answer=run.answers[key]
            run.answers={**run.answers,key:{**answer,'delivery_details':{**answer['delivery_details'],'invoice_waiting':False,'invoice_id':doc.id}}}
            from question_flow_actions import checkout_config
            if checkout_config(run.definition['steps'][job.step]).get('payment'):
                from question_payment_followup import begin
                begin(run)
            else:run.step=len(run.definition['steps']);run.status='COMPLETE'
            run.version+=1;run.updated_at=datetime.utcnow();job=db.get(InvoiceCheckoutJob,source);job.state='COMPLETE'
            service.audit(db,user,'CHECKOUT_INVOICE_COMPLETE',doc,run_id=run.id);db.commit()
        except Exception:
            db.rollback();job=db.get(InvoiceCheckoutJob,source)
            if job.lease==lease:job.state='FAILED';job.failure='INVOICE_SEND_REQUIRES_REVIEW';db.commit()
    return True


def replacement(db,run):
    if not settings.CRM_INVOICE_ENABLED:return None
    _,p=service.policy(db)
    if not p['replace_bank_image']:return None
    job=db.get(InvoiceCheckoutJob,f'checkout:{run.id}:{run.step}')
    sent=db.get(InvoiceSend,job.invoice_id) if job and job.state=='COMPLETE' and job.invoice_id else None
    if not sent or sent.state!='SENT':return None
    from models import WhatsAppMediaSend,WhatsAppConversationMessage
    attempt=db.query(WhatsAppMediaSend).filter_by(idempotency_key=sent.attempt_key).one_or_none()
    msg=db.get(WhatsAppConversationMessage,attempt.message_id) if attempt and attempt.message_id else None
    return msg.whatsapp_message_id if msg and msg.send_status!='failed' else None


def recover(db,user,source,action,reason):
    """Reviewed recovery never clears a send claim or repeats an uncertain request."""
    import customer_questions as questions
    from conversation_access import require_owned,permissions
    service.authorize(user,'generate')
    service.require(isinstance(source,str) and 1<=len(source)<=120,'Invalid checkout reference',422)
    service.require(isinstance(action,str) and action in {'retry','release_to_staff'},'Choose a supported recovery action',422)
    service.require(isinstance(reason,str) and 5<=len(reason.strip())<=500,'Record the factual recovery reason',422)
    questions.write_transaction(db)
    questions.config(db,True)
    job=db.execute(select(InvoiceCheckoutJob).where(InvoiceCheckoutJob.source_key==source).with_for_update()).scalar_one_or_none()
    service.require(job is not None,'Invoice checkout not found',404)
    run=db.execute(select(CustomerQuestionRun).where(CustomerQuestionRun.id==job.run_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
    conversation=require_owned(db,user,run.conversation_id)
    service.require(permissions(db,user,conversation)['can_manage'],'Only the conversation owner or administrator can recover checkout automation',403)
    service.require(waiting(run) and run.status=='PAUSED','Checkout was stopped, completed or taken over')
    service.require(job.state in {'FAILED','WAITING_STORAGE'} or job.state=='GENERATED' and job.lease_until and job.lease_until<datetime.utcnow(),'Checkout processing is still active or already complete')
    sent=db.get(InvoiceSend,job.invoice_id) if job.invoice_id else None
    if action=='retry':
        service.require(sent is None or sent.state=='SENT','A prior send requires reconciliation. Retry cannot replay it; release to staff instead')
        # Retry is also blocked by existing staff-takeover/master-switch guards.
        guard(db,job)
        job.state='PENDING';job.failure=None;job.lease=None;job.lease_until=None;job.review_reason=reason
    else:
        key=run.definition['steps'][job.step]['key'];answer=run.answers[key]
        run.answers={**run.answers,key:{**answer,'delivery_details':{**answer['delivery_details'],'invoice_waiting':False}}}
        from question_flow_actions import checkout_config
        if checkout_config(run.definition['steps'][job.step]).get('payment') and not answer.get('payment'):
            from question_payment_followup import begin
            begin(run)
        run.status='PAUSED'
        run.version+=1;run.updated_at=datetime.utcnow();job.state='RELEASED_TO_STAFF';job.lease=None;job.lease_until=None
        # Remain PAUSED. Existing authorized flow resume performs its own guards.
    service.audit(db,user,'CHECKOUT_INVOICE_RECOVERY',db.get(Invoice,job.invoice_id) if job.invoice_id else None,source_key=source,action_selected=action,reason=reason)
    questions.audit(db,run,'INVOICE_RECOVERY',user.username,action_selected=action,reason=reason)
    db.commit();return job
