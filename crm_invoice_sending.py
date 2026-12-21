"""Single durable invoice send, delegating upload/transport/history to existing media service."""
from datetime import datetime,timedelta
from sqlalchemy import select
from fastapi import HTTPException
from models import WhatsAppConversation,User,WhatsAppMediaSend
from crm_invoice_models import InvoiceSend,InvoiceAssociation
from settings import settings
import crm_invoice_service as service
import crm_invoice_pdf as pdf

CAPTION_SI='ඔබගේ ඇණවුමට අදාළ ඉන්වොයිස් පත මෙහි ඇත. බැංකු ගිණුම් විස්තරද එහි සඳහන් කර ඇත. මුදල් තැන්පත් කළ පසු රිසිට්පත මෙම WhatsApp සංවාදයට එවන්න.'
CAPTION_EN='Your invoice is attached. For payment requests, bank details are included. After paying, send the receipt to this WhatsApp conversation for staff verification.'


def current_snapshot(db,doc):
    if doc.checkout_run_id is not None:
        from models import CustomerQuestionRun,SalesOrder
        from sales_payment_service import verified_total
        run=db.get(CustomerQuestionRun,doc.checkout_run_id,populate_existing=True)
        snapshot=service.checkout_snapshot(db,run,doc.checkout_step)
        association=db.get(InvoiceAssociation,doc.source_key)
        if association:
            order=db.get(SalesOrder,association.order_id,populate_existing=True);paid=verified_total(db,order.id)
            total=__import__('decimal').Decimal(snapshot['total'])
            service.require(0<=paid<=total and order.crm_conversation_id==run.conversation_id,'Linked order/payment requires review')
            snapshot.update(paid=service.amount(paid),outstanding=service.amount(total-paid),payment_status='PAID' if paid==total else 'PARTIALLY PAID' if paid else 'PAYMENT PENDING')
        return snapshot
    from models import SalesOrder
    return service.order_snapshot(db,db.get(SalesOrder,doc.order_id,populate_existing=True))


def send(db,user,document,*,reviewed=False,conversation_id=None,language='si',automatic_guard=None):
    import outbound_media_service as media
    from marketing_identity import phone
    from conversation_access import require_owned
    service.authorize(user,'send');service.require(reviewed is True,'Review the PDF and purchaser before sending',422)
    # Serialize invoice-level authorization/claims across Railway workers.
    db.execute(select(User).where(User.id==user.id).with_for_update()).scalar_one()
    _,p=service.policy(db,True)
    service.require(p['bank_verified'],'Administrator bank verification is required before sending')
    approved=p['approved_samples'].get(document.kind,{})
    service.require(approved.get('binding')==service.binding(p) and approved.get('template')==pdf.binding(),'Owner approval of the current generated PDF sample is required')
    service.require(document.settings_binding==service.binding(p) and document.template_binding==pdf.binding(),'Settings/design changed. Issue a reviewed revision before sending')
    snapshot=current_snapshot(db,document)
    service.require(service.digest([snapshot,service.binding(p),pdf.binding()])==document.fingerprint,'Order or verified payment changed. Issue a revision before sending')
    cid=conversation_id or snapshot.get('conversation_id')
    service.require(type(cid) is int,'Select the purchaser’s existing WhatsApp conversation',422)
    c=require_owned(db,user,cid)
    service.require(phone(c.phone_number)==phone(snapshot['purchaser']['phone']) and phone(c.phone_number) is not None,'The selected conversation is not the purchaser WhatsApp identity')
    service.require(c.last_customer_message_at and datetime.utcnow()-c.last_customer_message_at<timedelta(hours=24),
        'WhatsApp reply window is closed. No approved document-header template is configured; ask the purchaser to message again.')
    prior=db.get(InvoiceSend,document.id)
    if prior:
        service.require(prior.actor_id==user.id or user.role=='ADMIN','Existing send belongs to another staff member',403)
        return prior
    service.require(language in {'en','si'},'Choose English or Sinhala caption',422)
    raw=service.bytes_for(db,document)
    attempt=InvoiceSend(invoice_id=document.id,actor_id=user.id,state='CLAIMED',attempt_key='crm-invoice-'+document.id)
    db.add(attempt);service.audit(db,user,'INVOICE_SEND_APPROVED',document,conversation_id=cid,automatic=automatic_guard is not None);db.commit()
    def guard():
        if automatic_guard:automatic_guard(db)
        service.authorize(db.get(User,user.id),'send')
        _,now=service.policy(db,True)
        service.require(now['bank_verified'] and document.settings_binding==service.binding(now),'Bank/company configuration changed; sending blocked')
        service.require(now['approved_samples'].get(document.kind,{}).get('template')==pdf.binding() and now['approved_samples'].get(document.kind,{}).get('binding')==service.binding(now),'PDF approval changed; sending blocked')
        service.require(service.digest([current_snapshot(db,document),service.binding(now),pdf.binding()])==document.fingerprint,'Invoice source changed; sending blocked')
    data={'filename':f'PixiePinks-{document.number}.pdf','media_type':'document','mime_type':'application/pdf',
          'caption':('Your invoice is attached. Payment is fully verified. No further payment is due.' if language=='en' else 'ඔබගේ ඉන්වොයිස් පත අමුණා ඇත. ගෙවීම සම්පූර්ණයෙන් තහවුරු කර ඇත. නැවත ගෙවීමක් අවශ්‍ය නොවේ.') if snapshot['payment_status']=='PAID' else CAPTION_EN if language=='en' else CAPTION_SI,'file_size_bytes':len(raw)}
    try:
        result=media.perform_send(db,c,user,attempt.attempt_key,raw,data,pre_send_guard=guard)
        attempt=db.get(InvoiceSend,document.id);attempt.state=result['status']
    except Exception:
        db.rollback();attempt=db.get(InvoiceSend,document.id)
        outgoing=db.query(WhatsAppMediaSend).filter_by(idempotency_key=attempt.attempt_key).one_or_none()
        attempt.state='OUTCOME_UNCERTAIN' if outgoing and outgoing.status in {'SENDING','OUTCOME_UNCERTAIN'} else 'BLOCKED'
        attempt.failure='SEND_REQUIRES_STAFF_REVIEW'
    service.audit(db,user,'INVOICE_SEND_RESULT',document,state=attempt.state);db.commit()
    return attempt
