"""Immutable invoice snapshots from authoritative orders/confirmed checkouts only."""
import base64
import copy
import hashlib
import json
from datetime import datetime,timezone
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select
from PIL import Image
from models import SalesOrder,WhatsAppConversation,CustomerQuestionRun,User
from crm_invoice_models import InvoicePolicy,InvoiceSequence,Invoice,InvoiceArtifact,InvoiceAudit,InvoiceAssociation,InvoiceSend
from settings import settings
import crm_invoice_pdf as pdf

DEFAULT={
 'legal_name':'Energy Equipment Suppliers (Pvt) Ltd','shop_name':'PixiePinks',
 'address':'213/5, Magammana, Homagama, Sri Lanka','website':'www.pixiepinks.shop','email':'info@pixiepinks.shop',
 'whatsapp':'0705755777 / 0705735777','bank_name':'Sampath Bank','bank_branch':'Homagama Branch',
 'bank_account':'106914034201','bank_beneficiary':'Energy Equipment Suppliers (Pvt) Ltd',
 'payment_instructions':'Use the invoice number as the payment reference where possible.\nSend your bank transfer receipt via WhatsApp for payment verification.',
 'delivery_instructions':'Free island-wide delivery within 3–4 working days after payment confirmation.',
 'footer':'Thank you for shopping with PixiePinks!','pi_prefix':'PI','final_prefix':'INV','logo_data':'',
 'bank_verified':False,'approved_samples':{},'replace_bank_image':False,'automation_actor_id':None}
CONTENT={k for k in DEFAULT if k not in {'bank_verified','approved_samples','replace_bank_image','automation_actor_id'}}
BANK={'bank_name','bank_branch','bank_account','bank_beneficiary'}
PERMISSIONS=('view','generate','download','send','revise','settings','bank')


def require(value,message,status=409):
    if not value:raise HTTPException(status,message)


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,default=str).encode()).hexdigest()


def can(user,action):
    import staff_access
    return bool(user and user.is_active and user.role in {'ADMIN','SALES_MANAGER','SALES_AGENT','STAFF'} and
        (user.role=='ADMIN' or (action not in {'settings','bank'} and staff_access.managed_grant(user,'invoice.'+action))))


def authorize(user,action):
    require(settings.CRM_INVOICE_ENABLED,'CRM invoices are disabled',404)
    require(can(user,action),'Invoice '+action+' permission required',403)


def policy(db,lock=False):
    row=db.execute(select(InvoicePolicy).where(InvoicePolicy.id==1).with_for_update().execution_options(populate_existing=True) if lock else select(InvoicePolicy).where(InvoicePolicy.id==1)).scalar_one_or_none()
    return row,{**copy.deepcopy(DEFAULT),**(row.data if row else {})}


def binding(data):return digest({k:data[k] for k in CONTENT})


def audit(db,user,action,invoice=None,**detail):
    db.add(InvoiceAudit(actor_id=getattr(user,'id',None),invoice_id=getattr(invoice,'id',None),action=action,detail=detail))


def source_order(db,user,oid):
    from staff_access import allowed
    authorize(user,'view');require(settings.SALES_ORDERS_ENABLED,'Sales orders are disabled',404);require(allowed(user,'sales_orders'),'Sales order access required',403)
    row=db.execute(select(SalesOrder).where(SalesOrder.id==oid).with_for_update()).scalar_one_or_none()
    require(row is not None,'Order not found',404)
    if row.crm_conversation_id:
        import conversation_access
        conversation_access.require_visible(db,user,row.crm_conversation_id)
    else:require(user.role=='ADMIN' or row.created_by==user.username,'Order is outside your scope',403)
    require(row.sales_channel!='POS','Use the existing POS receipt workflow for POS sales')
    require(row.order_status not in {'CANCELLED','RETURNED'},'Cancelled/returned orders require separate financial review')
    return row


def amount(value):
    result=Decimal(str(value or 0));require(result.is_finite() and result>=0,'Invalid authoritative financial amount')
    return str(result.quantize(Decimal('.01')))


def order_snapshot(db,order):
    from sales_payment_service import verified_total
    total=Decimal(amount(order.grand_total));paid=verified_total(db,order.id)
    require(0<=paid<=total,'Verified payment balance requires review')
    require(order.currency=='LKR' and total>0 and bool(order.lines),'A positive LKR order is required')
    status='PAID' if paid==total else 'PARTIALLY PAID' if paid>0 else 'PAYMENT PENDING'
    return dict(reference=order.internal_order_number,currency='LKR',payment_status=status,
        purchaser={'name':order.customer_name,'phone':order.whatsapp_phone},
        recipient={'name':order.delivery_contact_person or '', 'address':order.delivery_address or '', 'city':order.city or '',
                   'phone1':order.delivery_phone or '', 'phone2':order.delivery_alternative_phone or ''},
        conversation_id=order.crm_conversation_id,
        lines=[{'product_id':l.shopify_product_id,'variant_id':l.shopify_variant_id,'title':l.product_name_snapshot,'variant':l.variant_name_snapshot or '',
            'quantity':str(l.quantity),'unit_price':amount(l.unit_price),'amount':amount(l.line_total),'discount':amount(l.discount_amount),'image_url':l.product_image_url or ''} for l in order.lines],
        subtotal=amount(order.subtotal),discount=amount(order.discount_total),service=amount(order.service_total),shipping=amount(order.shipping_total),
        tax=amount(order.tax_total),total=amount(total),paid=amount(paid),outstanding=amount(total-paid))


def checkout_snapshot(db,run,step):
    from question_flow_actions import quote
    import bicycle_contact_validation as validation
    require(0<=step<len(run.definition['steps']),'Checkout step not found')
    answer=run.answers.get(run.definition['steps'][step]['key']);require(isinstance(answer,dict),'Checkout not found')
    d=answer.get('delivery_details',{});require(d.get('status')=='CONFIRMED' and d.get('confirmation_message_id'),'A validated customer confirmation is required')
    require(validation.person(d.get('name'))[0] and validation.address(d.get('address')) and validation.city(d.get('city')),'Confirmed recipient fields require correction')
    require(validation.local_delivery(d.get('phone1')) and (not d.get('phone2') or validation.local_delivery(d['phone2'])),'Local delivery contacts require correction')
    c=db.get(WhatsAppConversation,run.conversation_id);q=quote(answer)
    require(answer.get('currency')=='LKR' and q.get('currency')=='LKR','LKR checkout required')
    if answer.get('cart_lines'):
        from bicycle_shopping_orders import invoice_lines
        return dict(reference=f'CHK-{run.id}-{step}',currency='LKR',payment_status='PAYMENT PENDING',conversation_id=c.id,
            purchaser={'name':d.get('purchaser_name') or c.customer_name or 'WhatsApp purchaser','phone':c.phone_number},
            recipient={'name':d['name'],'address':d['address'],'city':d['city'],'phone1':d['phone1'],'phone2':d.get('phone2') or ''},
            lines=invoice_lines(answer),subtotal=amount(answer['price']),discount='0.00',service=amount(q['charge']),shipping='0.00',tax='0.00',total=amount(q['quoted_total']),paid='0.00',outstanding=amount(q['quoted_total']))
    # Consistency check on the authoritative quote, not a separate pricing engine.
    require(Decimal(amount(answer['price']))+Decimal(amount(q['charge']))==Decimal(amount(q['quoted_total'])),'Confirmed quote requires financial review')
    return dict(reference=f'CHK-{run.id}-{step}',currency='LKR',payment_status='PAYMENT PENDING',conversation_id=c.id,
        purchaser={'name':d.get('purchaser_name') or c.customer_name or 'WhatsApp purchaser','phone':c.phone_number},
        recipient={'name':d['name'],'address':d['address'],'city':d['city'],'phone1':d['phone1'],'phone2':d.get('phone2') or ''},
        lines=[{'product_id':answer['product_id'],'variant_id':answer['variant_id'],'title':answer['title'],'variant':answer.get('variant_title') or '',
                'quantity':'1','unit_price':amount(answer['price']),'amount':amount(answer['price']),'discount':'0.00','image_url':''}],
        subtotal=amount(answer['price']),discount='0.00',service=amount(q['charge']),shipping='0.00',tax='0.00',total=amount(q['quoted_total']),paid='0.00',outstanding=amount(q['quoted_total']))


def safe_image(raw):
    require(0<len(raw)<=5_000_000,'Product image exceeds the safe size limit')
    with Image.open(BytesIO(raw)) as image:
        require(image.format in {'PNG','JPEG','WEBP'} and 0<image.width*image.height<=20_000_000,'Unsupported or oversized image')
        image.load();output=BytesIO();image.convert('RGB').save(output,format='PNG');require(output.tell()<=5_000_000,'Decoded image exceeds safe size');return output.getvalue()


def fetch_image(url):
    import httpx
    from shopify_collection_service import safe_image as trusted
    require(trusted(url),'Untrusted product image URL')
    with httpx.stream('GET',url,timeout=8,follow_redirects=False) as response:
        require(response.status_code==200,'Product image unavailable')
        require(response.headers.get('content-type','').split(';')[0] in {'image/png','image/jpeg','image/webp'},'Unsupported product image content')
        chunks=[];size=0
        for chunk in response.iter_bytes():
            size+=len(chunk);require(size<=5_000_000,'Product image exceeds the safe size limit');chunks.append(chunk)
        return safe_image(b''.join(chunks))


def product_images(snapshot):
    """Existing catalog resolver prefers selected variant, then the main image."""
    from shopify_catalog_service import resolve_inbox_product
    images=[];evidence=[];budget=0
    require(len(snapshot['lines'])<=100,'Invoice supports at most 100 product lines')
    for line in snapshot['lines']:
        url=line.get('image_url','');raw=None
        try:
            current=resolve_inbox_product(line['product_id'],line['variant_id'])
            if current and str(current.get('id'))==str(line['product_id']) and str(current.get('variant_id'))==str(line['variant_id']):url=current.get('image') or url
        except Exception:pass  # Issued price/name remain the order snapshot, never a fresh catalog quote.
        try:raw=fetch_image(url) if url else None
        except Exception:raw=None
        if raw and budget+len(raw)>12_000_000:raw=None
        budget+=len(raw) if raw else 0
        images.append(raw);evidence.append({'state':'SNAPSHOTTED' if raw else 'UNAVAILABLE','sha256':hashlib.sha256(raw).hexdigest() if raw else None})
    return images,evidence


def issue(db,user,snapshot,source_key,kind,*,order=None,run=None,step=None,revision_reason=None):
    authorize(user,'generate');require(kind in {'PI','INV'},'Unsupported invoice kind',422)
    if kind=='INV':
        require(settings.CRM_INVOICE_FINAL_ENABLED,'Final invoices are disabled')
        require(Decimal(snapshot['outstanding'])==0 and Decimal(snapshot['paid'])==Decimal(snapshot['total']) and Decimal(snapshot['total'])>0,'Final invoice requires independently verified full payment')
        require(order and order.order_status in {'CONFIRMED','PACKED_READY','DISPATCHED','DELIVERED','COMPLETED'},'Final invoice requires an authorized confirmed order')
    # Caller locks the canonical order/run; policy and sequence locks serialize cross-worker issuance.
    row,p=policy(db,True);require(row is not None,'Administrator must review invoice settings first')
    fp=digest([snapshot,binding(p),pdf.binding()])
    latest=db.query(Invoice).filter_by(source_key=source_key,kind=kind).order_by(Invoice.revision.desc()).first()
    if latest and latest.fingerprint==fp and not revision_reason:return latest
    if latest:
        previous_send=db.get(InvoiceSend,latest.id)
        require(not previous_send or previous_send.state not in {'CLAIMED','SENDING','OUTCOME_UNCERTAIN'},'Prior transmission requires reconciliation; do not issue a revision to replay it')
        authorize(user,'revise');require(isinstance(revision_reason,str) and 5<=len(revision_reason.strip())<=500,'Changed content requires an explicit revision reason',422)
    year=datetime.now(ZoneInfo('Asia/Colombo')).year
    from crm_analytics_tracking import insert_for
    db.execute(insert_for(db.connection(),InvoiceSequence.__table__).values(kind=kind,year=year,next_value=1).on_conflict_do_nothing(index_elements=['kind','year']))
    counter=db.execute(select(InvoiceSequence).where(InvoiceSequence.kind==kind,InvoiceSequence.year==year).with_for_update()).scalar_one()
    prefix=p['pi_prefix'] if kind=='PI' else p['final_prefix'];number=f'{prefix}-{year}-{counter.next_value:06d}';counter.next_value+=1
    frozen=copy.deepcopy(snapshot);frozen.update(issued_date=datetime.now(ZoneInfo('Asia/Colombo')).strftime('%d %b %Y %H:%M'),company=copy.deepcopy(p))
    images,evidence=product_images(frozen);frozen['image_evidence']=evidence
    document=Invoice(id=uuid4().hex,number=number,kind=kind,source_key=source_key,order_id=getattr(order,'id',None),checkout_run_id=getattr(run,'id',None),checkout_step=step,
        revision=(latest.revision+1 if latest else 1),supersedes=getattr(latest,'id',None),reason=revision_reason or 'Initial issue',snapshot=frozen,fingerprint=fp,
        settings_binding=binding(p),template_binding=pdf.binding(),state='ISSUED',created_by=user.id)
    try:
        raw=pdf.render(frozen,p,number,kind,images)
        require(len(raw)<=16_000_000 and raw.startswith(b'%PDF-'),'PDF exceeds the document transport limit')
        document.sha256=hashlib.sha256(raw).hexdigest();document.size_bytes=len(raw)
    except Exception:
        raw=None;document.state='FAILED'
    db.add(document);db.flush()
    if raw:db.add(InvoiceArtifact(invoice_id=document.id,staged=raw,state='PENDING'))
    audit(db,user,'INVOICE_ISSUED' if raw else 'PDF_RENDER_FAILED',document,revision=document.revision,source_key=source_key)
    return document


def load(db,user,iid,action='view'):
    authorize(user,action)
    row=db.get(Invoice,iid);require(row is not None,'Invoice not found',404)
    order_id=row.order_id
    association=db.get(InvoiceAssociation,row.source_key)
    if association:order_id=association.order_id
    if order_id:source_order(db,user,order_id)
    else:
        import conversation_access
        run=db.get(CustomerQuestionRun,row.checkout_run_id);require(run is not None,'Checkout association requires review')
        conversation_access.require_visible(db,user,run.conversation_id)
    return row


def bytes_for(db,document):
    a=db.get(InvoiceArtifact,document.id);require(document.state=='ISSUED' and a is not None,'PDF is unavailable')
    raw=a.staged
    if raw is None:
        from crm_invoice_storage import InvoiceStore
        require(a.state=='ARCHIVED','Private invoice storage is not ready')
        raw=InvoiceStore().read(a.object_key)
    require(len(raw)==document.size_bytes and hashlib.sha256(raw).hexdigest()==document.sha256,'Invoice integrity check failed')
    return raw


def public(db,row):
    a=db.get(InvoiceArtifact,row.id);s=db.get(InvoiceSend,row.id)
    return dict(id=row.id,number=row.number,kind=row.kind,revision=row.revision,state=row.state,reason=row.reason,
        source_key=row.source_key,created_at=row.created_at.isoformat()+'Z',sha256=row.sha256,size_bytes=row.size_bytes,
        total=row.snapshot['total'],paid=row.snapshot['paid'],outstanding=row.snapshot['outstanding'],payment_status=row.snapshot['payment_status'],
        storage_state=a.state if a else 'UNAVAILABLE',sending_state=s.state if s else 'NOT_SENT')


def link_checkout(db,run,order):
    from question_payment_review import matching
    c=db.get(WhatsAppConversation,run.conversation_id)
    for step,definition in enumerate(run.definition['steps']):
        source=f'checkout:{run.id}:{step}'
        if not db.query(Invoice.id).filter_by(source_key=source).first():continue
        answer=run.answers.get(definition['key'])
        require(answer and matching(order,c,answer),'Invoice/order association requires canonical review')
        current=db.get(InvoiceAssociation,source)
        require(current is None or current.order_id==order.id,'Checkout invoice is already associated with another order')
        if current is None:db.add(InvoiceAssociation(source_key=source,order_id=order.id))
