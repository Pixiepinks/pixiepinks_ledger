"""Administrator-only reviewed company/bank policy and signed sample approval."""
import copy
from datetime import datetime
import base64
import re
from itsdangerous import URLSafeTimedSerializer,BadSignature
from fastapi import HTTPException
from sqlalchemy import select
from models import User
from crm_invoice_models import InvoicePolicy
from settings import settings
import crm_invoice_service as service
import crm_invoice_pdf as pdf


def signer():return URLSafeTimedSerializer(settings.SECRET_KEY,salt='crm-invoice-preview-v1')


def sample_snapshot(kind='PI',multiple=False):
    paid='23550.00' if kind=='INV' else '0.00'
    return dict(reference='SAMPLE-ORDER',issued_date='21 Dec 2026 10:00',currency='LKR',payment_status='PAID' if kind=='INV' else 'PAYMENT PENDING',
        purchaser={'name':'Sample Purchaser','phone':'+971500000000'},
        recipient={'name':'Sample Recipient','address':'123, Sample Road, Homagama','city':'Homagama','phone1':'+94770000000','phone2':'+94710000000'},
        lines=[{'product_id':'SAMPLE','variant_id':'SAMPLE','title':'Ronson Barby Kids’ Bicycle','variant':'12-inch wheels','quantity':'1','unit_price':'22050.00','amount':'22050.00','discount':'0.00','image_url':''}],
        subtotal='22050.00',discount='0.00',service='1500.00',shipping='0.00',tax='0.00',total='23550.00',paid=paid,outstanding='0.00' if kind=='INV' else '23550.00')


def preview(db,kind):
    _,p=service.policy(db);snapshot=sample_snapshot(kind)
    raw=pdf.render(snapshot,p,kind+'-SAMPLE',kind,[None],sample=True)
    proof=signer().dumps({'binding':service.binding(p),'template':pdf.binding(),'kind':kind,'sha256':__import__('hashlib').sha256(raw).hexdigest()})
    return raw,proof


def save(db,user,data):
    service.authorize(user,'settings')
    service.require(user.role=='ADMIN','Administrator required',403)
    allowed=service.CONTENT|{'version','confirm_bank_change','replace_bank_image','automation_actor_id'}
    service.require(isinstance(data,dict) and not set(data)-allowed,'Unexpected settings fields',422)
    db.execute(select(User).where(User.id==user.id).with_for_update()).scalar_one()
    row,p=service.policy(db,True);version=row.version if row else 0
    service.require(type(data.get('version')) is int and data['version']==version,'Settings changed. Refresh before saving')
    changed={k for k in data if k in service.CONTENT and data[k]!=p[k]}
    for key in changed:
        value=data[key]
        limit=1500000 if key=='logo_data' else 1200 if key in {'payment_instructions','delivery_instructions'} else 300
        service.require(isinstance(value,str) and 0<=len(value)<=limit and (key=='logo_data' or not any(ord(c)<32 and c not in '\n\r' for c in value)),'Invalid setting: '+key,422)
        if key not in {'logo_data'}:service.require(bool(value.strip()),'Setting cannot be empty: '+key,422)
    if changed & service.BANK:
        service.authorize(user,'bank');service.require(data.get('confirm_bank_change') is True,'Explicit bank-change confirmation required',422)
    next_data={**p,**{k:data[k] for k in changed}}
    service.require(next_data['bank_name']=='Sampath Bank','Only Sampath Bank is approved',422)
    service.require(re.fullmatch(r'\d{8,34}',next_data['bank_account']) is not None,'Invalid bank account number',422)
    service.require(next_data['pi_prefix']=='PI' and next_data['final_prefix']=='INV','PI / INV namespaces are reserved to prevent POS/accounting collisions',422)
    if 'logo_data' in changed and next_data['logo_data']:
        try:raw=base64.b64decode(next_data['logo_data'],validate=True);service.require(len(raw)<=1_000_000,'Logo too large',422);raw=service.safe_image(raw)
        except Exception:raise HTTPException(422,'Upload a valid PNG/JPEG logo under 1 MB') from None
        next_data['logo_data']=base64.b64encode(raw).decode()
    if changed:
        next_data['approved_samples']={}
        if changed & service.BANK:next_data['bank_verified']=False
    if 'replace_bank_image' in data:
        service.require(type(data['replace_bank_image']) is bool,'Expected boolean',422);next_data['replace_bank_image']=data['replace_bank_image']
    if 'automation_actor_id' in data:
        actor=db.get(User,data['automation_actor_id']) if type(data['automation_actor_id']) is int else None
        service.require(actor is not None and actor.is_active and actor.role=='ADMIN','Choose an active administrator automation owner',422)
        next_data['automation_actor_id']=actor.id
    first=row is None
    if row is None:row=InvoicePolicy(id=1,version=0);db.add(row)
    before=service.binding(p);row.data=next_data;row.version=version+1
    # Bank audit contains only field names/bindings; private values remain in the versioned policy/doc snapshots.
    service.audit(db,user,'INVOICE_SETTINGS_CHANGED',changed_fields=sorted(changed),before=before,after=service.binding(next_data),version=row.version)
    if first or changed & service.BANK:service.audit(db,user,'INVOICE_BANK_CHANGED',changed_fields=sorted(changed & service.BANK),before={k:p[k] for k in service.BANK},after={k:next_data[k] for k in service.BANK})
    db.commit();return row


def approve(db,user,data,bank=False):
    service.authorize(user,'bank' if bank else 'settings');service.require(user.role=='ADMIN','Administrator required',403)
    row,p=service.policy(db,True);service.require(row is not None,'Save settings first')
    service.require(type(data.get('version')) is int and data.get('version')==row.version,'Settings changed. Refresh and preview again')
    try:proof=signer().loads(data.get('proof',''),max_age=1800)
    except (BadSignature,TypeError):raise HTTPException(409,'Preview expired or invalid; open a fresh PDF preview') from None
    service.require(proof.get('binding')==service.binding(p) and proof.get('template')==pdf.binding(),'Preview no longer matches these settings')
    service.require(data.get('reviewed_pdf') is True,'Review the actual generated PDF before approval',422)
    if bank:
        service.require(data.get('beneficiary_verified') is True and data.get('account_verified') is True and proof['kind']=='PI','Verify the bank reference, beneficiary and account on the PI preview',422)
        p['bank_verified']=True;action='INVOICE_BANK_VERIFIED'
    else:
        p['approved_samples']={**p['approved_samples'],proof['kind']:{'binding':proof['binding'],'template':proof['template'],'sha256':proof['sha256']}};action='INVOICE_SAMPLE_APPROVED'
    row.data=p;row.version+=1;service.audit(db,user,action,kind=proof['kind'],pdf_sha256=proof['sha256'],binding=proof['binding']);db.commit()
    return row
