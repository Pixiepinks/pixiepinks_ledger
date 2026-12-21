"""Phase 2 fixtures: no live Meta, Shopify or storage requests."""
from copy import deepcopy
from datetime import datetime,timedelta
from io import BytesIO
from decimal import Decimal
import json
import pytest
from pypdf import PdfReader
from sqlalchemy import text
from models import SalesOrder,SalesPayment,User,CustomerQuestionRun,CustomerQuestionEvent
from crm_invoice_models import Invoice,InvoiceArtifact,InvoiceSend,InvoiceCheckoutJob,InvoicePolicy
import crm_invoice_service as service
import crm_invoice_pdf as pdf
import crm_invoice_storage as storage
from settings import settings
from test_crm_invoices import invoices,inbox,issue,approve,photo,BASE
from test_railway_media_archive import env,wire


def read(raw):return '\n'.join(p.extract_text() for p in PdfReader(BytesIO(raw)).pages)


def test_quantity_labels_and_paid_wording():
    from crm_invoice_settings import sample_snapshot
    for raw,expected in [('1.000','1'),('1.250','1.25'),('0.010','0.01'),('10.000','10')]:assert pdf.quantity(raw)==expected
    s=sample_snapshot('INV');s['reference']='SO-20261221-VERY-LONG-REFERENCE-WITH-MORE-THAN-FORTY-CHARACTERS'
    s['lines'][0].update(variant='Default Title',quantity='1.000')
    raw=pdf.render(s,deepcopy(service.DEFAULT),'INV-SAMPLE','INV',[photo()],sample=True)
    t=read(raw);assert 'Default Title' not in t and '1.000' not in t and 'TOTAL PAYABLE' not in t
    assert 'TOTAL AMOUNT' in t and 'Verified Payment' in t and 'Balance Due' in t and 'No further payment is due' in t
    assert 'BANK TRANSFER DETAILS' not in t and 'FORTY-CHARACTERS' in t


def configure_store(monkeypatch,env):
    for k,v in env.items():
        if hasattr(settings,k):monkeypatch.setattr(settings,k,v)
    monkeypatch.setenv('CRM_INVOICE_STORAGE_WRITE_ACCESS_KEY_ID','PRIVATE_WRITER')
    monkeypatch.setenv('CRM_INVOICE_STORAGE_WRITE_SECRET_ACCESS_KEY','PRIVATE_WRITER_SECRET')
    monkeypatch.setattr(settings,'CRM_INVOICE_ARCHIVE_ENABLED',True)


def test_encrypted_archive_authenticated_download_restart_and_no_duplicate(invoices,monkeypatch,env,wire):
    f=invoices;configure_store(monkeypatch,env);doc=issue(f).json();raw=f[0].get(BASE+'/'+doc['id']+'/pdf').content
    assert storage.process_one(f[1]) and not storage.process_one(f[1])
    with f[1]() as db:
        a=db.get(InvoiceArtifact,doc['id']);key=a.object_key;assert a.state=='ARCHIVED' and a.staged is None
    assert key.startswith('invoice/v1/') and raw not in wire[0][key]
    assert f[0].get(BASE+'/'+doc['id']+'/pdf').content==raw
    assert len([x for x in wire[1] if x[0]=='PUT'])==1
    # Simulate crash after verified upload but before completion; restart reads back.
    with f[1]() as db:
        a=db.get(InvoiceArtifact,doc['id']);a.state='PROCESSING';a.staged=raw;a.updated_at=datetime.utcnow()-timedelta(hours=1);db.commit()
    assert storage.process_one(f[1])
    assert len([x for x in wire[1] if x[0]=='PUT'])==1
    f[5]('quick-denied');assert f[0].get(BASE+'/'+doc['id']+'/pdf').status_code==403


def test_failed_archive_retained_and_explicit_recovery(invoices,monkeypatch,env,wire):
    f=invoices;configure_store(monkeypatch,env);doc=issue(f).json();wire[2]['readonly']=True
    assert storage.process_one(f[1]) and not storage.process_one(f[1])
    with f[1]() as db:
        a=db.get(InvoiceArtifact,doc['id']);assert a.state=='FAILED' and a.staged;firstkey=a.object_key
    response=f[0].post(BASE+'/'+doc['id']+'/archive-retry',json={'reviewed':True},headers={'X-CSRF-Token':f[3]});assert response.status_code==200
    wire[2]['readonly']=False;assert storage.process_one(f[1])
    with f[1]() as db:assert db.get(InvoiceArtifact,doc['id']).state=='ARCHIVED' and db.get(InvoiceArtifact,doc['id']).object_key!=firstkey


def test_final_preview_requires_verified_full_payment_and_stays_associated(invoices):
    f=invoices;pi=issue(f).json()
    assert f[0].get(f'{BASE}/orders/{f[4]}/preview.pdf?kind=INV').status_code==409
    with f[1]() as db:
        db.add(SalesPayment(sales_order_id=f[4],payment_method='BANK_TRANSFER',amount=1120,payment_date=datetime.utcnow().date(),verification_status='VERIFIED',verified_by='quick-admin'));db.commit()
    preview=f[0].get(f'{BASE}/orders/{f[4]}/preview.pdf?kind=INV');assert preview.status_code==200 and 'No further payment is due' in read(preview.content)
    inv=issue(f,'INV').json();assert issue(f,'INV').json()['id']==inv['id'] and inv['number'].startswith('INV-')
    with f[1]() as db:assert db.get(Invoice,pi['id']).order_id==db.get(Invoice,inv['id']).order_id==f[4]
    assert f[0].get(BASE+'/'+pi['id']+'/pdf').content # Original unpaid immutable PI remains available.

from test_question_payment_followup import paying,collecting,greasing,voices,begin,complete_fields,reply
import customer_questions as questions


def configure_checkout(paying,monkeypatch,replacement=False,owner_ready=True):
    c,_,images,uploads=paying;v=c[0][0]
    for key in ['CRM_INVOICE_ENABLED','CRM_INVOICE_AUTO_GENERATE_ENABLED','CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED','CRM_INVOICE_ARCHIVE_ENABLED']:monkeypatch.setattr(settings,key,True)
    monkeypatch.setattr(service,'product_images',lambda s:([photo()],[{'state':'SNAPSHOTTED'}]))
    with v.sessions() as db:actor=db.query(User).filter_by(username='quick-admin').one().id
    result=v.client.post(BASE+'/settings',json={'version':0,'automation_actor_id':actor,'replace_bank_image':replacement},headers={'X-CSRF-Token':v.csrf});assert result.status_code==200,result.text
    f=(v.client,v.sessions,v.ids,v.csrf,None,v.login);approve(f)
    if not owner_ready:
        with v.sessions() as db:
            row=db.get(InvoicePolicy,1);row.data={**row.data,'automation_actor_id':None};db.commit()
    begin(c);complete_fields(c,phone2='skip');assert reply(c[0][3],index=0).status_code==200
    with v.sessions() as db:
        run=questions.latest(db,v.ids[0]);assert run.status=='PAUSED' and run.answers['recommendations']['delivery_details']['status']=='CONFIRMED'
        assert not db.query(SalesOrder).count()
    return v,f


@pytest.mark.parametrize('replacement',[False,True])
def test_complete_checkout_pdf_archive_voice_bank_order(paying,monkeypatch,env,wire,replacement):
    import question_greasing_service as voice_service
    import outbound_media_service as media
    v,f=configure_checkout(paying,monkeypatch,replacement);configure_store(monkeypatch,env);events=[]
    monkeypatch.setattr(media,'send_media',lambda phone,mid,data:events.append(data['media_type']) or ('SENT','wamid.invoice.'+str(len(events))))
    monkeypatch.setattr(voice_service,'send_whatsapp_audio',lambda *a,**kw:events.append('voice') or ('SENT','wamid.payment.voice'))
    assert questions.dispatch_one(v.sessions) and not events
    with v.sessions() as db:assert db.query(InvoiceCheckoutJob).one().state=='WAITING_STORAGE'
    assert storage.process_one(v.sessions)
    assert questions.dispatch_one(v.sessions) and events==['document']
    assert questions.dispatch_one(v.sessions) and events==['document','voice']
    assert questions.dispatch_one(v.sessions)
    assert events==(['document','voice'] if replacement else ['document','voice','image'])
    assert not questions.dispatch_one(v.sessions)
    with v.sessions() as db:
        run=questions.latest(db,v.ids[0]);assert run.status=='WAITING' and run.answers['recommendations']['payment']['status']=='AWAITING_SLIP'
        assert db.query(Invoice).count()==1 and db.query(InvoiceSend).one().state=='SENT' and not db.query(SalesOrder).count()
        assert run.answers['recommendations']['delivery_details']['phone1']=='+94771234567'
        assert db.query(Invoice).one().snapshot['purchaser']['phone']!=db.query(Invoice).one().snapshot['recipient']['phone1']


def test_uncertain_checkout_send_release_to_staff_never_replays(paying,monkeypatch,env,wire):
    import outbound_media_service as media
    v,f=configure_checkout(paying,monkeypatch);configure_store(monkeypatch,env);calls=[]
    monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a) or ('OUTCOME_UNCERTAIN',None))
    assert questions.dispatch_one(v.sessions) and storage.process_one(v.sessions) and questions.dispatch_one(v.sessions)
    assert not questions.dispatch_one(v.sessions) and len(calls)==1
    with v.sessions() as db:
        job=db.query(InvoiceCheckoutJob).one();source=job.source_key;assert job.state=='FAILED'
    data={'source_key':source,'reason':'Staff reviewed uncertain provider outcome','action':'retry'}
    assert v.client.post(BASE+'/jobs/recover',json=data,headers={'X-CSRF-Token':v.csrf}).status_code==409
    data['action']='release_to_staff';response=v.client.post(BASE+'/jobs/recover',json=data,headers={'X-CSRF-Token':v.csrf});assert response.status_code==200,response.text
    assert not questions.dispatch_one(v.sessions) and len(calls)==1
    with v.sessions() as db:
        run=questions.latest(db,v.ids[0]);assert run.status=='PAUSED' and not run.answers['recommendations']['delivery_details']['invoice_waiting']
        assert db.query(InvoiceSend).one().state=='OUTCOME_UNCERTAIN'
        assert run.answers['recommendations']['payment']['status']=='VOICE_QUEUED'
        admin=db.query(User).filter_by(username='quick-admin').one()
        questions.change(db,db.get(__import__('models').WhatsAppConversation,v.ids[0]),admin,'resume',run.version);db.commit()
    assert questions.dispatch_one(v.sessions) and len(calls)==1


def test_checkout_render_failure_retry_and_takeover(paying,monkeypatch):
    v,f=configure_checkout(paying,monkeypatch);original=pdf.render
    monkeypatch.setattr(pdf,'render',lambda *a,**kw:(_ for _ in ()).throw(ValueError('controlled failure')))
    assert questions.dispatch_one(v.sessions)
    with v.sessions() as db:source=db.query(InvoiceCheckoutJob).one().source_key;assert db.query(InvoiceCheckoutJob).one().state=='FAILED'
    monkeypatch.setattr(pdf,'render',original)
    response=v.client.post(BASE+'/jobs/recover',json={'source_key':source,'action':'retry','reason':'Rendering dependency restored and reviewed'},headers={'X-CSRF-Token':v.csrf});assert response.status_code==200,response.text
    with v.sessions() as db:
        run=questions.latest(db,v.ids[0]);db.add(CustomerQuestionEvent(run_id=run.id,action='BICYCLE_STAFF_TAKEOVER',actor='quick-admin',detail={}));db.commit()
    assert questions.dispatch_one(v.sessions)
    with v.sessions() as db:
        assert db.query(InvoiceCheckoutJob).one().state=='FAILED' and not db.query(InvoiceSend).count()
        assert questions.latest(db,v.ids[0]).answers['recommendations']['delivery_details']['status']=='CONFIRMED'


@pytest.mark.parametrize('variant_image',[True,False])
def test_actual_catalog_resolver_selected_variant_or_main(monkeypatch,variant_image):
    import shopify_catalog_service as catalog
    product='gid://shopify/Product/11';variant='gid://shopify/ProductVariant/22'
    node={'id':product,'title':'Controlled bicycle','status':'ACTIVE','publishedAt':'2026-01-01','handle':'controlled-bicycle','featuredImage':{'url':'https://cdn.shopify.com/main.png'},
          'variants':{'nodes':[{'id':variant,'title':'Pink','price':'1000','availableForSale':True,'image':{'url':'https://cdn.shopify.com/variant.png'} if variant_image else None}]}}
    monkeypatch.setattr(catalog.ShopifyCatalogClient,'graphql',lambda *a:{'products':{'nodes':[node]}})
    seen=[];monkeypatch.setattr(service,'fetch_image',lambda url:seen.append(url) or photo('pink'))
    images,evidence=service.product_images({'lines':[{'product_id':product,'variant_id':variant,'image_url':''}]})
    assert seen==['https://cdn.shopify.com/'+('variant' if variant_image else 'main')+'.png'] and evidence[0]['state']=='SNAPSHOTTED'
    assert images[0]==photo('pink')


@pytest.mark.parametrize('failing',['media','invoice'])
def test_shared_worker_isolation_no_starvation(monkeypatch,failing):
    import media_archive
    calls=[]
    def operation(name):
        def run(*a):
            calls.append(name)
            if name==failing:raise ValueError('controlled failure')
            return True
        return run
    monkeypatch.setattr(media_archive,'process_one',operation('media'));monkeypatch.setattr(storage,'process_one',operation('invoice'))
    assert media_archive.process_queues(object()) and calls==['media','invoice']


def test_order_edit_during_upload_blocks_send(invoices,monkeypatch):
    import outbound_media_service as media
    f=invoices;doc=issue(f).json();approve(f);calls=[]
    def upload(*a):
        with f[1]() as db:db.get(SalesOrder,f[4]).customer_name='Changed purchaser';db.commit()
        return 'media.synthetic'
    monkeypatch.setattr(media,'upload_media',upload);monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a))
    result=f[0].post(BASE+'/'+doc['id']+'/send',json={'reviewed':True},headers={'X-CSRF-Token':f[3]})
    assert result.status_code==200 and not calls


def test_manual_paid_final_send_uses_no_payment_request(invoices,monkeypatch):
    import outbound_media_service as media
    f=invoices
    with f[1]() as db:
        db.add(SalesPayment(sales_order_id=f[4],payment_method='BANK_TRANSFER',amount=1120,payment_date=datetime.utcnow().date(),verification_status='VERIFIED',verified_by='quick-admin'));db.commit()
    approve(f);approve(f,'INV',False);doc=issue(f,'INV').json();calls=[]
    monkeypatch.setattr(media,'upload_media',lambda *a:'media.final')
    monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a) or ('SENT','wamid.paid.final'))
    response=f[0].post(BASE+'/'+doc['id']+'/send',json={'reviewed':True,'language':'en'},headers={'X-CSRF-Token':f[3]})
    assert response.status_code==200 and response.json()['state']=='SENT'
    assert 'No further payment is due' in calls[0][2]['caption'] and 'bank details' not in calls[0][2]['caption']


def test_restart_after_accepted_pdf_continues_without_second_send(paying,monkeypatch,env,wire):
    import outbound_media_service as media
    import question_payment_followup as payment
    v,f=configure_checkout(paying,monkeypatch);configure_store(monkeypatch,env);calls=[]
    monkeypatch.setattr(media,'send_media',lambda *a:calls.append(a) or ('SENT','wamid.crash.accepted'))
    assert questions.dispatch_one(v.sessions) and storage.process_one(v.sessions)
    original=payment.begin
    def crash(*a):raise KeyboardInterrupt()
    monkeypatch.setattr(payment,'begin',crash)
    with pytest.raises(KeyboardInterrupt):questions.dispatch_one(v.sessions)
    with v.sessions() as db:
        job=db.query(InvoiceCheckoutJob).one();assert job.state=='GENERATED' and db.query(InvoiceSend).one().state=='SENT'
        job.lease_until=datetime.utcnow()-timedelta(minutes=1);db.commit()
    monkeypatch.setattr(payment,'begin',original)
    assert questions.dispatch_one(v.sessions) and len(calls)==1
    with v.sessions() as db:assert db.query(InvoiceCheckoutJob).one().state=='COMPLETE' and questions.latest(db,v.ids[0]).status=='QUEUED'


def test_failed_generation_retries_as_reviewed_revision(paying,monkeypatch,env,wire):
    v,f=configure_checkout(paying,monkeypatch);configure_store(monkeypatch,env);original=pdf.render
    monkeypatch.setattr(pdf,'render',lambda *a,**kw:(_ for _ in ()).throw(ValueError('controlled render failure')))
    assert questions.dispatch_one(v.sessions)
    monkeypatch.setattr(pdf,'render',original)
    with v.sessions() as db:source=db.query(InvoiceCheckoutJob).one().source_key
    response=v.client.post(BASE+'/jobs/recover',json={'source_key':source,'action':'retry','reason':'Reviewed render dependency recovery'},headers={'X-CSRF-Token':v.csrf});assert response.status_code==200
    assert questions.dispatch_one(v.sessions) and storage.process_one(v.sessions)
    with v.sessions() as db:
        assert db.query(Invoice).count()==2 and {d.state for d in db.query(Invoice)}=={'FAILED','ISSUED'}
        assert db.query(InvoiceCheckoutJob).one().state=='WAITING_STORAGE'


def test_missing_automation_owner_retains_confirmation_for_staff(paying,monkeypatch):
    v,f=configure_checkout(paying,monkeypatch,owner_ready=False)
    assert not questions.dispatch_one(v.sessions)
    with v.sessions() as db:
        job=db.query(InvoiceCheckoutJob).one();assert job.state=='FAILED' and job.failure=='AUTOMATION_OWNER_REQUIRES_REVIEW'
        run=questions.latest(db,v.ids[0]);assert run.answers['recommendations']['delivery_details']['status']=='CONFIRMED'
        assert not db.query(InvoiceSend).count()


def test_shared_reply_permission_does_not_grant_checkout_recovery(paying,monkeypatch):
    from models import ConversationShare
    v,f=configure_checkout(paying,monkeypatch,owner_ready=False)
    with v.sessions() as db:
        user=db.query(User).filter_by(username='quick-agent').one();user.section_access=['whatsapp','invoice.view','invoice.generate']
        db.add(ConversationShare(conversation_id=v.ids[0],user_id=user.id,can_reply=True,granted_by=db.query(User.id).filter_by(username='quick-admin').scalar()))
        source=db.query(InvoiceCheckoutJob).one().source_key;db.commit()
    v.login('quick-agent');csrf=v.client.get(BASE+'/state').json()['csrf_token']
    response=v.client.post(BASE+'/jobs/recover',json={'source_key':source,'action':'release_to_staff','reason':'Shared staff cannot manage flow'},headers={'X-CSRF-Token':csrf})
    assert response.status_code==403


def test_web_read_credentials_writer_prefix_and_corrupt_staging(invoices,monkeypatch,env,wire):
    f=invoices;configure_store(monkeypatch,env)
    web=storage.InvoiceStore();writer=storage.InvoiceStore(write=True)
    assert web.client._request_signer._credentials.access_key=='PRIVATE_ACCESS'
    assert writer.client._request_signer._credentials.access_key=='PRIVATE_WRITER'
    with pytest.raises(ValueError):writer._params('wa/v1/'+'a'*32)
    doc=issue(f).json()
    with f[1]() as db:a=db.get(InvoiceArtifact,doc['id']);a.staged=b'%PDF-corrupt';db.commit()
    assert storage.process_one(f[1]) and not wire[1]
    with f[1]() as db:assert db.get(InvoiceArtifact,doc['id']).state=='FAILED' and db.get(InvoiceArtifact,doc['id']).staged==b'%PDF-corrupt'
