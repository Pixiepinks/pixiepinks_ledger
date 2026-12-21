"""Invoice documents are synthetic; all catalog, media and storage calls mocked."""
from copy import deepcopy
from datetime import date,datetime,timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import base64
import pytest
from PIL import Image
from pypdf import PdfReader
from fastapi import HTTPException
from sqlalchemy import text,event
from settings import settings
from models import SalesOrder,SalesOrderLine,SalesPayment,User,WhatsAppConversation as C,WhatsAppMediaSend,JournalEntry
from crm_invoice_models import Invoice,InvoicePolicy,InvoiceAudit,InvoiceArtifact,InvoiceSend
import crm_invoice_service as service
import crm_invoice_settings as policy_service
import crm_invoice_pdf as pdf
from test_whatsapp_quick_messages import inbox

BASE='/api/crm-invoices'


def photo(color='pink',size=(300,180)):
    out=BytesIO();Image.new('RGB',size,color).save(out,format='PNG');return out.getvalue()


@pytest.fixture
def invoices(inbox,monkeypatch):
    client,sessions,ids,sends,login,csrf=inbox
    for key in ['CRM_INVOICE_ENABLED','CRM_INVOICE_FINAL_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,key,True)
    monkeypatch.setattr(settings,'CRM_INVOICE_AUTO_GENERATE_ENABLED',False)
    monkeypatch.setattr(service,'product_images',lambda snap:([photo() for _ in snap['lines']],[{'state':'SNAPSHOTTED','sha256':sha256(photo()).hexdigest()} for _ in snap['lines']]))
    saved=client.post(BASE+'/settings',json={'version':0},headers={'X-CSRF-Token':csrf});assert saved.status_code==200,saved.text
    with sessions() as db:
        order=SalesOrder(internal_order_number='PP-900001',idempotency_key='invoice-synthetic-order',crm_conversation_id=ids[0],customer_name='Synthetic Overseas Purchaser',whatsapp_phone='94770012301',
            delivery_contact_person='කමල් පෙරේරා',delivery_phone='+94771234567',delivery_alternative_phone='+94712345678',delivery_address='123 Synthetic Road\nHomagama',city='Homagama',
            order_status='CONFIRMED',payment_status='UNPAID',subtotal=1000,discount_total=100,service_total=150,shipping_total=50,tax_total=20,grand_total=1120,created_by='quick-admin')
        order.lines.append(SalesOrderLine(shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/101',product_name_snapshot='Synthetic Bicycle',variant_name_snapshot='16-inch · Pink',product_image_url='https://cdn.shopify.com/synthetic.png',quantity=1,unit_price=1000,discount_amount=100,tax_amount=20,line_total=920))
        db.add(order);db.commit();oid=order.id
    return client,sessions,ids,csrf,oid,login


def issue(f,kind='PI',**changes):return f[0].post(f'{BASE}/orders/{f[4]}/issue',json={'kind':kind,**changes},headers={'X-CSRF-Token':f[3]})


def approve(f,kind='PI',bank=True):
    client,sessions,ids,csrf,oid,_=f
    response=client.get(BASE+'/settings/preview.pdf',params={'kind':kind});assert response.status_code==200
    proof=response.headers['x-invoice-preview-proof']
    state=client.get(BASE+'/settings').json()
    data={'version':state['version'],'proof':proof,'reviewed_pdf':True,'bank':bank,'beneficiary_verified':True,'account_verified':True}
    result=client.post(BASE+'/settings/approve',json=data,headers={'X-CSRF-Token':csrf});assert result.status_code==200,result.text
    if bank:approve(f,kind,False)


def test_proforma_idempotency_private_pdf_and_financial_truth(invoices):
    f=invoices;client,sessions,ids,csrf,oid,_=f
    first=issue(f);assert first.status_code==200,first.text
    doc=first.json();second=issue(f).json();assert second['id']==doc['id']
    response=client.get(BASE+'/'+doc['id']+'/pdf');assert response.status_code==200 and response.content.startswith(b'%PDF-')
    assert response.headers['cache-control']=='private, no-store' and doc['number'].startswith('PI-')
    read='\n'.join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
    assert 'PROFORMA INVOICE' in read and '1,120.00' in read and 'Sampath' in read.title() and 'Seylan' not in read
    with sessions() as db:
        order=db.get(SalesOrder,oid);assert order.payment_status=='UNPAID' and order.grand_total==Decimal('1120.00')
        assert not db.query(SalesPayment).count() and not db.query(JournalEntry).count() and db.query(Invoice).count()==1
        assert db.get(Invoice,doc['id']).snapshot['image_evidence'][0]['state']=='SNAPSHOTTED'
    assert client.get(BASE+'/state',params={'order_id':oid}).json()['invoices'][0]['id']==doc['id']


def test_partial_and_verified_full_payments_use_ledger_evidence(invoices):
    f=invoices
    with f[1]() as db:
        db.add(SalesPayment(sales_order_id=f[4],payment_method='BANK_TRANSFER',amount=400,payment_date=date.today(),verification_status='VERIFIED',verified_by='quick-admin'));db.commit()
    partial=issue(f,'INV').json();assert partial['paid']=='400.00' and partial['outstanding']=='720.00' and partial['payment_status']=='PARTIALLY PAID'
    with f[1]() as db:
        db.add(SalesPayment(sales_order_id=f[4],payment_method='BANK_TRANSFER',amount=720,payment_date=date.today(),verification_status='PENDING'));db.commit()
    assert issue(f,'INV').json()['id']==partial['id'] # Pending claims are not paid.
    with f[1]() as db:
        db.query(SalesPayment).filter_by(verification_status='PENDING').one().verification_status='VERIFIED';db.commit()
    assert issue(f,'INV').status_code==422
    full=issue(f,'INV',revision_reason='Verified full payment now received').json()
    assert full['payment_status']=='PAID' and full['paid']=='1120.00' and full['outstanding']=='0.00' and full['revision']==2
    old=f[0].get(BASE+'/'+partial['id']+'/pdf').content;assert sha256(old).hexdigest()==partial['sha256']


def test_final_requires_authorized_order_and_feature(invoices,monkeypatch):
    f=invoices
    with f[1]() as db:db.get(SalesOrder,f[4]).order_status='DRAFT';db.commit()
    assert issue(f,'INV').status_code==409
    monkeypatch.setattr(settings,'CRM_INVOICE_FINAL_ENABLED',False);assert issue(f,'INV').status_code==409
    monkeypatch.setattr(settings,'CRM_INVOICE_ENABLED',False);assert issue(f).status_code==404


def test_revisions_are_immutable_and_bank_history_is_frozen(invoices):
    f=invoices;old=issue(f).json();old_bytes=f[0].get(BASE+'/'+old['id']+'/pdf').content
    state=f[0].get(BASE+'/settings').json()
    response=f[0].post(BASE+'/settings',json={'version':state['version'],'bank_account':'123456789012','confirm_bank_change':True},headers={'X-CSRF-Token':f[3]})
    assert response.status_code==200
    assert issue(f).status_code==422
    revised=issue(f,revision_reason='Administrator corrected bank reference').json();assert revised['revision']==2 and revised['number']!=old['number']
    assert f[0].get(BASE+'/'+old['id']+'/pdf').content==old_bytes
    with f[1]() as db:
        assert db.get(Invoice,old['id']).snapshot['company']['bank_account']==service.DEFAULT['bank_account']
        assert db.query(InvoiceAudit).filter_by(action='INVOICE_BANK_CHANGED').count()==2
        with pytest.raises(ValueError):db.get(Invoice,old['id']).reason='Overwrite original';db.commit()
        db.rollback()
        with pytest.raises(Exception):db.execute(text("UPDATE crm_invoices SET reason='Overwrite' WHERE id=:id"),{'id':old['id']});db.commit()
        db.rollback()


def test_bank_admin_confirmation_stale_versions_and_approval_binding(invoices):
    f=invoices;client,sessions,ids,csrf,oid,login=f
    state=client.get(BASE+'/settings').json()
    assert client.post(BASE+'/settings',json={'version':state['version'],'bank_account':'123456789012'},headers={'X-CSRF-Token':csrf}).status_code==422
    assert client.post(BASE+'/settings',json={'version':0,'footer':'New footer'},headers={'X-CSRF-Token':csrf}).status_code==409
    assert client.post(BASE+'/settings',json={'version':state['version'],'bank_name':'Seylan Bank','confirm_bank_change':True},headers={'X-CSRF-Token':csrf}).status_code==422
    assert client.post(BASE+'/settings',json={'version':state['version'],'secret_token':'not-permitted'},headers={'X-CSRF-Token':csrf}).status_code==422
    assert client.post(BASE+'/settings',json={'version':state['version']}).status_code==403
    approve(f)
    assert client.get(BASE+'/settings').json()['settings']['bank_verified'] is True
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-staff').one();u.section_access=['invoice.view','invoice.bank','invoice.settings','sales_orders','whatsapp'];db.commit()
    login('quick-staff');staff_csrf=client.get(BASE+'/state').json()['csrf_token']
    assert client.get(BASE+'/settings').status_code==403
    assert client.post(BASE+'/settings',json={'version':state['version']},headers={'X-CSRF-Token':staff_csrf}).status_code==403


def test_send_requires_approval_target_window_and_prevents_duplicate_attempts(invoices,monkeypatch):
    import outbound_media_service as media
    f=invoices;doc=issue(f).json();path=BASE+'/'+doc['id']+'/send';calls=[]
    monkeypatch.setattr(media,'upload_media',lambda raw,data:'media.synthetic.pdf')
    monkeypatch.setattr(media,'send_media',lambda phone,mid,data:calls.append((phone,mid,data)) or ('SENT','wamid.synthetic.invoice'))
    post=lambda **kw:f[0].post(path,json={'reviewed':True,**kw},headers={'X-CSRF-Token':f[3]})
    assert post().status_code==409 # Bank/sample not approved.
    approve(f)
    assert post(conversation_id=f[2][1]).status_code==409 # A different purchaser, even though admin can see it.
    with f[1]() as db:db.get(C,f[2][0]).last_customer_message_at=datetime.utcnow()-timedelta(hours=25);db.commit()
    assert post().status_code==409 and not calls
    with f[1]() as db:db.get(C,f[2][0]).last_customer_message_at=datetime.utcnow();db.commit()
    result=post();assert result.status_code==200,result.text
    assert result.json()['state']=='SENT';assert post().json()['state']=='SENT' and len(calls)==1
    assert calls[0][0]=='94770012301' and calls[0][2]['filename'].endswith('.pdf') and calls[0][2]['mime_type']=='application/pdf'


def test_uncertain_send_is_not_replayed_or_revised(invoices,monkeypatch):
    import outbound_media_service as media
    f=invoices;doc=issue(f).json();approve(f);calls=[]
    monkeypatch.setattr(media,'upload_media',lambda *a:'media.synthetic')
    monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a) or ('OUTCOME_UNCERTAIN',None))
    for _ in range(2):
        response=f[0].post(BASE+'/'+doc['id']+'/send',json={'reviewed':True},headers={'X-CSRF-Token':f[3]})
        assert response.status_code==200 and response.json()['state']=='OUTCOME_UNCERTAIN'
    assert len(calls)==1
    assert issue(f,revision_reason='Attempt to replay an uncertain document').status_code==409


def test_changed_bank_after_upload_blocks_irreversible_send(invoices,monkeypatch):
    import outbound_media_service as media
    f=invoices;doc=issue(f).json();approve(f);calls=[]
    def upload(*a):
        with f[1]() as db:
            row=db.get(InvoicePolicy,1);row.data={**row.data,'bank_verified':False};db.commit()
        return 'media.synthetic'
    monkeypatch.setattr(media,'upload_media',upload);monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a))
    response=f[0].post(BASE+'/'+doc['id']+'/send',json={'reviewed':True},headers={'X-CSRF-Token':f[3]})
    assert response.status_code==200 and not calls


def test_view_download_generate_send_permission_and_conversation_isolation(invoices):
    f=invoices;doc=issue(f).json()
    with f[1]() as db:
        user=db.query(User).filter_by(username='quick-staff').one();user.section_access=['invoice.view','sales_orders','whatsapp'];db.commit()
    f[5]('quick-staff');token=f[0].get(BASE+'/state').json()['csrf_token']
    assert f[0].get(BASE+'/state',params={'order_id':f[4]}).status_code==200
    assert f[0].get(BASE+'/'+doc['id']+'/pdf').status_code==403
    assert f[0].post(f'{BASE}/orders/{f[4]}/issue',json={'kind':'PI'},headers={'X-CSRF-Token':token}).status_code==403
    f[5]('quick-agent');assert f[0].get(BASE+'/state',params={'order_id':f[4]}).status_code==403


def test_render_failure_does_not_write_financial_or_issued_artifact(invoices,monkeypatch):
    f=invoices
    monkeypatch.setattr(pdf,'render',lambda *a,**kw:(_ for _ in ()).throw(ValueError('synthetic rendering failure')))
    response=issue(f);assert response.status_code==200 and response.json()['state']=='FAILED'
    with f[1]() as db:assert not db.query(InvoiceArtifact).count() and not db.query(SalesPayment).count() and db.get(SalesOrder,f[4]).payment_status=='UNPAID'


def test_product_image_sources_size_and_variant_precedence(monkeypatch):
    from shopify_catalog_service import resolve_inbox_product
    images=[]
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a:{'id':'p','variant_id':'v','image':'https://cdn.shopify.com/variant.png'})
    monkeypatch.setattr(service,'fetch_image',lambda url:images.append(url) or photo('red'))
    result,evidence=service.product_images({'lines':[{'product_id':'p','variant_id':'v','image_url':'https://cdn.shopify.com/main.png'}]})
    assert images==['https://cdn.shopify.com/variant.png'] and evidence[0]['sha256']==sha256(result[0]).hexdigest()
    with pytest.raises(HTTPException):service.safe_image(b'not an image'*600000)


def test_approved_design_layout_unicode_multiline_multipage_and_samples(tmp_path):
    p=deepcopy(service.DEFAULT);s=policy_service.sample_snapshot()
    raw=pdf.render(s,p,'PI-SAMPLE','PI',[None],sample=True);read=PdfReader(BytesIO(raw))
    assert len(read.pages)==1 and abs(float(read.pages[0].mediabox.width)-595.28)<1 and abs(float(read.pages[0].mediabox.height)-841.89)<1
    text_all=read.pages[0].extract_text();assert p['legal_name'] in text_all and p['bank_beneficiary'] in text_all and 'Image' in text_all and 'unavailable' in text_all
    s['recipient']['name']='அருண் குமார்';s['recipient']['address']='123 පන්සල පාර\nගම්පහ\n'+'Long synthetic address line\n'*45
    s['lines']=s['lines']*12
    long=pdf.render(s,p,'PI-LONG','PI',[photo(size=(600,120))]*12,sample=True)
    reader=PdfReader(BytesIO(long));assert len(reader.pages)>=3
    all_text='\n'.join(page.extract_text() for page in reader.pages)
    assert 'Long synthetic address' in all_text and '23,550.00' in all_text
    assert sum('PRODUCT / DESCRIPTION' in page.extract_text() for page in reader.pages)>=2


def test_administrator_corrected_legal_name_in_both_invoice_kinds():
    expected = "Energy Equipment Suppliers (Pvt) Ltd"
    assert service.DEFAULT["legal_name"] == expected
    for kind in ("PI", "INV"):
        raw = pdf.render(policy_service.sample_snapshot(kind), deepcopy(service.DEFAULT), kind+"-SAMPLE", kind, [None], sample=True)
        text_all = "\n".join(page.extract_text() for page in PdfReader(BytesIO(raw)).pages)
        assert text_all.count(expected) >= 2
        assert "Energy Equipments Suppliers" not in text_all
