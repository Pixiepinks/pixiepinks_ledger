"""Synthetic courier slips; no Meta/Shopify provider writes or production data."""
import copy,io,json
from datetime import datetime,timedelta
from uuid import uuid4
from types import SimpleNamespace as N
from concurrent.futures import ThreadPoolExecutor
import pytest
from PIL import Image
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from models import User,Customer,SalesOrder,SalesOrderLine,SalesFulfillment,SalesDeliveryDetail,WhatsAppConversation as C,WhatsAppConversationMessage as M,SalesPayment,JournalEntry
from courier_models import CourierSlip as Slip,CourierSend as Send,CourierImage as Picture,CourierPolicy as Policy,CourierEvent as Event
from settings import settings
import courier_service as svc
import courier_meta as meta
from courier_images import normalize
from test_whatsapp_quick_messages import inbox
from test_retail_postgres import pg
BASE='/crm/courier/api'


def picture(fmt='PNG',size=(120,80),exif=None):
    out=io.BytesIO();Image.new('RGB',size,'white').save(out,fmt,**({'exif':exif} if exif else {}));return out.getvalue()


def definition():return {'id':meta.TEMPLATE_ID,'name':meta.NAME,'language':'si_LK','status':'APPROVED','category':'UTILITY','components':[{'type':'HEADER','format':'IMAGE'},{'type':'BODY','text':'ඔබගේ ඇණවුම {{1}} කුරියර් සේවයට භාර දී ඇත. Tracking: {{2}}'},{'type':'FOOTER','text':'PixiePinks Customer Care'},{'type':'BUTTONS','buttons':[{'type':'URL','text':'පාර්සලය Track කරන්න','url':meta.TRACKING_URL}]}]}

def reader(template=None,phones=None):
    def get(path,params):
        if path.endswith('/phone_numbers'):return {'data':[{'id':v} for v in (phones if phones is not None else ['123'])]}
        if path.endswith('/message_templates'):return {'data':[template or definition()]}
        return {'id':'456','name':'Synthetic account — never infer ownership from name'}
    return get


def seed(sessions,cid,uid):
    with sessions() as db:
        customer=Customer(name='Synthetic courier customer',phone='94770012301');db.add(customer);db.flush()
        c=db.get(C,cid);c.assigned_to_user_id=uid
        o=SalesOrder(internal_order_number='SO-SYNTHETIC-'+uuid4().hex[:8],idempotency_key=uuid4().hex,crm_conversation_id=cid,customer_id=customer.id,customer_name=customer.name,whatsapp_phone=c.phone_number,created_by='synthetic-staff',order_status='PROCESSING',fulfillment_status='DISPATCHED',payment_status='PAID',grand_total=100,amount_paid=100)
        db.add(o);db.flush();db.add(SalesOrderLine(sales_order_id=o.id,shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/1',product_name_snapshot='Synthetic gift pack',variant_name_snapshot='Blue',quantity=1,unit_price=100,line_total=100))
        f=SalesFulfillment(sales_order_id=o.id,fulfillment_reference='FUL-SYN-'+uuid4().hex[:8],status='DISPATCHED',created_by='synthetic-staff',dispatched_at=datetime.utcnow());db.add(f);db.flush();db.add(SalesDeliveryDetail(fulfillment_id=f.id,delivery_method='COURIER',courier_name='Prompt Xpress'))
        p=db.get(Policy,1)
        if not p:p=Policy(id=1,version=1,data={**meta.DEFAULT,'waba_id':'456','care_phone':'+94770000000'},verification={});db.add(p)
        p.verification=original_verify(p.data,get=reader());db.commit();return o.id,f.id,customer.id


@pytest.fixture
def courier(inbox,monkeypatch):
    client,sessions,ids,sends,login,csrf=inbox
    for flag in ['COURIER_DISPATCH_ENABLED','COURIER_WHATSAPP_SEND_ENABLED','SALES_ORDERS_ENABLED','SALES_FULFILLMENT_ENABLED']:monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret')
    with sessions() as db:uid=db.query(User.id).filter_by(username='quick-admin').scalar()
    oid,fid,customer=seed(sessions,ids[0],uid);outbound=[];uploads=[]
    monkeypatch.setattr(meta,'verify',lambda p:original_verify(p,get=reader()))
    monkeypatch.setattr(meta,'upload_media',lambda raw,data:uploads.append((raw,data)) or 'synthetic-upload')
    monkeypatch.setattr(meta,'send',lambda p:outbound.append(copy.deepcopy(p)) or ('SUBMITTED','wamid.courier-'+str(len(outbound)),None))
    return N(client=client,sessions=sessions,cid=ids[0],uid=uid,oid=oid,fid=fid,customer=customer,csrf=csrf,login=login,outbound=outbound,uploads=uploads)
original_verify=meta.verify


def db_review(db,oid,fid):
    from courier_fulfillments import project
    return next((f['review'] for f in project(db,db.get(SalesOrder,oid)) if f['id']==fid),None) if fid else None

def current_review(v,fid):
    with v.sessions() as db:return db_review(db,v.oid,fid)

def post(v,path,body,key=None):
    body=dict(body)
    if path.endswith('/slips') and 'fulfillment_id' in body:
        with v.sessions() as db:body.setdefault('fulfillment_review',db_review(db,int(path.split('/')[2]),body['fulfillment_id']))
    elif path.startswith('/slips/') and path.rsplit('/',1)[-1] in {'tracking','image','preview'}:
        with v.sessions() as db:row=db.get(Slip,path.split('/')[2]);fid=row.fulfillment_id if row else None
        body.setdefault('fulfillment_review',current_review(v,fid))
    return v.client.post(BASE+path,json=body,headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':key or uuid4().hex})
def save(v,image=True,fid=True,tracking='MC00000001'):
    r=post(v,f'/orders/{v.oid}/slips',{'tracking':tracking,'fulfillment_id':v.fid if fid else None});assert r.status_code==200,r.text;s=r.json()
    if image:
        r=v.client.put(BASE+f'/slips/{s["id"]}/image?version={s["version"]}',content=picture(),headers={'Content-Type':'image/png','X-Courier-Fulfillment-Review':json.dumps(current_review(v,s['fulfillment_id'])),'X-CSRF-Token':v.csrf,'Idempotency-Key':uuid4().hex});assert r.status_code==200,r.text;s=r.json()
    return s

def preview(v,s,resend=False):
    r=post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':resend,'reason':'Explicit synthetic retry' if resend else ''});assert r.status_code==200,r.text;return r.json()
def send(v,n):return post(v,f'/notifications/{n["id"]}/send',{'approved':True})

@pytest.mark.parametrize('closed',[False,True])
def test_exact_routing_payload_and_private_inbox_attachment(courier,closed):
    v=courier
    if closed:
        with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    s=save(v);n=preview(v,s);assert not v.outbound and not v.uploads
    assert n['method']==('UTILITY_TEMPLATE' if closed else 'NORMAL_IMAGE')
    r=send(v,n);assert r.status_code==200,r.text;assert r.json()['status']=='SUBMITTED' and r.json()['delivery_status'] is None
    assert send(v,n).json()['id']==n['id'] and len(v.outbound)==1
    body=v.outbound[0]
    if closed:
        assert body['template']['name']=='_order_dispatched_courier_slip_si' and body['template']['language']=={'code':'si_LK'}
        assert [c['type'] for c in body['template']['components']]==['header','body']
        assert body['template']['components'][0]['parameters']==[{'type':'image','image':{'id':'synthetic-upload'}}]
        assert [p['text'] for p in body['template']['components'][1]['parameters']]==[n['snapshot']['reference'],'MC00000001']
    else:assert body['type']=='image' and meta.TRACKING_URL in body['image']['caption']
    history=v.client.get('/crm/whatsapp/api/conversations/'+str(v.cid)).json();m=next(x for x in history['messages'] if x['source']=='courier_dispatch');assert m['status']=='submitted'
    image=v.client.get(m['attachments'][0]['url']);assert image.status_code==200 and image.headers['cache-control']=='private, no-store' and image.content[:2]==b'\xff\xd8'
    with v.sessions() as db:assert db.get(SalesFulfillment,v.fid).status=='DISPATCHED' and db.query(SalesPayment).count()==db.query(JournalEntry).count()==0

@pytest.mark.parametrize('field,value',[('name','order_dispatched_courier_slip_si'),('id','wrong'),('language','en'),('status','PENDING'),('category','MARKETING')])
def test_template_mismatch_blocks_before_sending(monkeypatch,field,value):
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret');t=definition();t[field]=value
    with pytest.raises(HTTPException):original_verify({**meta.DEFAULT,'waba_id':'456'},get=reader(t))

@pytest.mark.parametrize('change',['header','body_count','button_url','button_dynamic','footer','phone','pagination'])
def test_template_components_account_and_incomplete_directory_rejected(monkeypatch,change):
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret');t=definition();get=reader(t)
    if change=='header':t['components'][0]['format']='TEXT'
    if change=='body_count':t['components'][1]['text']='Order {{2}} {{1}} {{3}}'
    if change in {'button_url','button_dynamic'}:t['components'][3]['buttons'][0]['url']=meta.TRACKING_URL+('?tracking={{1}}' if change=='button_dynamic' else '?other=1')
    if change=='footer':t['components'][2]['text']='Other'
    if change=='phone':get=reader(t,phones=['999'])
    if change=='pagination':get=lambda path,params:{'id':'456'} if '/' not in path else {'data':[],'paging':{'next':'https://untrusted.invalid','cursors':{}}}
    with pytest.raises(HTTPException):original_verify({**meta.DEFAULT,'waba_id':'456'},get=get)


def test_window_change_requires_new_template_preview(courier):
    v=courier;s=save(v);n=preview(v,s)
    with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    assert send(v,n).status_code==409 and not v.outbound and not v.uploads
    newer=preview(v,s);assert newer['method']=='UTILITY_TEMPLATE';assert send(v,newer).json()['status']=='SUBMITTED'

@pytest.mark.parametrize('phase',['upload','send'])
def test_window_expiry_after_upload_or_confirmed_meta_window_rejection(courier,monkeypatch,phase):
    v=courier;s=save(v);n=preview(v,s)
    if phase=='upload':
        def upload(*args):
            with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
            return 'synthetic'
        monkeypatch.setattr(meta,'upload_media',upload)
    else:monkeypatch.setattr(meta,'send',lambda p:('FAILED',None,'WINDOW_EXPIRED'))
    r=send(v,n);assert r.json()['status']=='FAILED'
    assert not v.outbound
    with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    assert send(v,preview(v,s,resend=True)).status_code==200

@pytest.mark.parametrize('status,error',[('FAILED','META_REJECTED'),('UNKNOWN','OUTCOME_UNCERTAIN')])
def test_confirmed_failure_retry_and_uncertain_block(courier,monkeypatch,status,error):
    v=courier;s=save(v);n=preview(v,s);calls=[]
    monkeypatch.setattr(meta,'send',lambda p:calls.append(p) or (status,None,error))
    assert send(v,n).json()['status']==status
    assert send(v,n).json()['status']==status and len(calls)==1
    r=post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':True,'reason':'Reviewed failure'})
    assert r.status_code==(409 if status=='UNKNOWN' else 200)
    assert v.client.get(BASE+'/orders/'+str(v.oid)).json()['order']['dispatch_status']=='DISPATCHED'


def test_upload_failure_can_retry_but_sends_no_message(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    monkeypatch.setattr(meta,'upload_media',lambda *a:(_ for _ in ()).throw(RuntimeError('private upstream secret')))
    r=send(v,n);assert r.json()['error']=='UPLOAD_FAILED_NO_NOTIFICATION' and not v.outbound
    assert 'private upstream secret' not in r.text
    assert preview(v,s,True)['retry_count']==1

@pytest.mark.parametrize('fmt,rotation,size',[('PNG',0,(120,80)),('JPEG',90,(80,120)),('JPEG',-90,(80,120)),('PNG',180,(120,80))])
def test_image_normalization_rotation_strips_metadata(fmt,rotation,size):
    raw,sha,w,h=normalize(picture(fmt),rotation);assert (w,h)==size and len(sha)==64
    with Image.open(io.BytesIO(raw)) as p:assert p.format=='JPEG' and not p.getexif()


def test_exif_orientation_and_invalid_images():
    exif=Image.Exif();exif[274]=6
    _,_,w,h=normalize(picture('JPEG',exif=exif));assert (w,h)==(80,120)
    for raw in [b'',b'not an image',picture('GIF'),b'x'*12_000_001]:
        with pytest.raises(HTTPException):normalize(raw)
    with pytest.raises(HTTPException):normalize(picture(),45)


def test_missing_image_tracking_and_csrf(courier):
    v=courier;s=save(v,False)
    assert post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':False,'reason':''}).status_code==422
    assert post(v,f'/orders/{v.oid}/slips',{'tracking':'','fulfillment_id':None}).status_code==422
    assert v.client.post(BASE+f'/orders/{v.oid}/slips',json={'tracking':'MC00000001','fulfillment_id':None}).status_code==403


def test_permissions_identity_flags_and_other_courier(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    with v.sessions() as db:db.query(SalesDeliveryDetail).filter_by(fulfillment_id=v.fid).one().courier_name='Other courier';db.commit()
    assert send(v,n).status_code==409 and not v.outbound
    with v.sessions() as db:db.query(SalesDeliveryDetail).filter_by(fulfillment_id=v.fid).one().courier_name='Prompt Xpress';db.commit()
    v.csrf=v.login('quick-agent');assert v.client.get(BASE+'/orders/'+str(v.oid)).status_code==404
    assert v.client.get(BASE+'/images/'+s['image_id']).status_code==404
    with v.sessions() as db:
        from models import ConversationShare
        staff=db.query(User).filter_by(username='quick-staff').one();db.get(C,v.cid).assigned_to_user_id=staff.id;db.commit()
    v.csrf=v.login('quick-staff');assert v.client.get(BASE+'/orders/'+str(v.oid)).status_code==200
    assert post(v,f'/slips/{s["id"]}/tracking',{'version':s['version'],'tracking':'MC00000002'}).status_code==403
    assert v.client.get(BASE+'/settings').status_code==403
    v.csrf=v.login('quick-admin');monkeypatch.setattr(settings,'COURIER_WHATSAPP_SEND_ENABLED',False);assert send(v,n).status_code==404
    monkeypatch.setattr(settings,'COURIER_DISPATCH_ENABLED',False);assert v.client.get(BASE+'/orders/'+str(v.oid)).status_code==404


def test_separate_orders_shipments_and_versioned_image_corrections(courier):
    v=courier;s=save(v);n=preview(v,s);other,fid,_=seed(v.sessions,v.cid,v.uid)
    assert post(v,f'/orders/{v.oid}/slips',{'tracking':'MC00000003','fulfillment_id':fid}).status_code==422
    second=save(v,tracking='MC00000002');assert second['id']!=s['id']
    assert post(v,f'/slips/{s["id"]}/image',{'version':s['version'],'action':'right'}).status_code==200
    assert send(v,n).status_code==409
    assert post(v,f'/slips/{s["id"]}/tracking',{'version':s['version'],'tracking':'MC00000002'}).status_code==409
    with v.sessions() as db:
        assert db.query(Picture).count()==3
        with pytest.raises(DBAPIError):db.execute(text('DELETE FROM courier_events'));db.commit()
        db.rollback()


def test_webhook_progression_duplicate_and_out_of_order(courier):
    v=courier;s=save(v);n=preview(v,s);r=send(v,n).json();when=datetime.utcnow()
    with v.sessions() as db:
        svc.webhook(db,r['whatsapp_message_id'],'read',when,verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit();count=db.query(Event).count()
        svc.webhook(db,r['whatsapp_message_id'],'read',when,verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit();assert db.query(Event).count()==count
        svc.webhook(db,r['whatsapp_message_id'],'sent',when-timedelta(seconds=1),verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit()
        assert db.get(Send,n['id']).delivery_status=='read' and db.get(M,r['snapshot'].get('message_id',db.get(Send,n['id']).message_id)).send_status=='read'


def test_signed_callback_reconciles_lost_http_persistence_without_resend(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    def send_provider(p):return 'UNKNOWN',None,'OUTCOME_UNCERTAIN'
    monkeypatch.setattr(meta,'send',send_provider);assert send(v,n).json()['status']=='UNKNOWN'
    with v.sessions() as db:
        svc.webhook(db,'wamid.recovered','delivered',datetime.utcnow(),callback='courier:'+n['id'],verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit()
        row=db.get(Send,n['id']);assert row.status=='SUBMITTED' and row.delivery_status=='delivered' and row.message_id
        count=db.query(M).count();svc.webhook(db,'wamid.recovered','sent',datetime.utcnow(),callback='courier:'+n['id'],verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit();assert db.query(M).count()==count
    assert send(v,n).json()['status']=='SUBMITTED' and not v.outbound


def test_readonly_verified_settings_and_no_template_verification_blocks(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    monkeypatch.setattr(meta,'verify',lambda p:(_ for _ in ()).throw(HTTPException(409,'WABA mismatch')))
    assert send(v,n).status_code==409 and not v.outbound and not v.uploads
    assert v.client.get(BASE+'/metrics').json()['cost']=='Billing data unavailable; no costs inferred'
    assert post(v,f'/slips/{s["id"]}/shopify-prepare',{}).status_code==404

@pytest.mark.parametrize('status,outcome',[(200,'SUBMITTED'),(400,'FAILED'),(403,'FAILED'),(408,'UNKNOWN'),(429,'UNKNOWN'),(500,'UNKNOWN')])
def test_meta_transport_conservative_outcomes(monkeypatch,status,outcome):
    monkeypatch.setattr(meta,'_meta_request',lambda *a,**kw:(status,{'messages':[{'id':'wamid.synthetic'}]} if status==200 else {'error':{'code':131047}}))
    result=meta.send({});assert result[0]==outcome
    if status==400:assert result[2]=='WINDOW_EXPIRED'


def test_care_settings_version_immutability_and_template_unavailable(courier):
    v=courier;s=save(v);config=v.client.get(BASE+'/settings').json();assert config['config']['template_name']==meta.NAME
    k=uuid4().hex;values={'version':config['version'],'waba_id':'456','care_phone':'+94770000001'}
    assert post(v,'/settings',values,k).status_code==200
    assert post(v,'/settings',values,k).status_code==200
    assert post(v,'/settings',values).status_code==409
    with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    assert post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':False,'reason':''}).status_code==409
    assert post(v,'/settings/verify',{}).json()['verified'] is True
    assert preview(v,s)['method']=='UTILITY_TEMPLATE'


def test_duplicate_save_and_superseded_resend_previews(courier):
    v=courier;k=uuid4().hex;body={'tracking':'MC00000001','fulfillment_id':v.fid}
    first=post(v,f'/orders/{v.oid}/slips',body,k);second=post(v,f'/orders/{v.oid}/slips',body,k);assert first.json()['id']==second.json()['id']
    s=save(v,tracking='MC00000002');n=preview(v,s);send(v,n);a=preview(v,s,True);b=preview(v,s,True)
    assert send(v,a).json()['status']=='SUBMITTED';assert send(v,b).status_code==409 and len(v.outbound)==2


def test_private_context_and_signed_delivery_hook_route(courier,monkeypatch):
    import main,hmac,hashlib
    v=courier;s=save(v);n=preview(v,s);r=send(v,n).json()
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret')
    payload={'object':'whatsapp_business_account','entry':[{'id':'456','changes':[{'field':'messages','value':{'metadata':{'phone_number_id':'123'},'statuses':[{'id':r['whatsapp_message_id'],'recipient_id':'94770012301','status':'read','timestamp':str(int(datetime.utcnow().timestamp()))}]}}]}]}
    raw=json.dumps(payload).encode();signature='sha256='+hmac.new(b'synthetic-signature-secret',raw,hashlib.sha256).hexdigest()
    response=v.client.post('/webhook',content=raw,headers={'X-Hub-Signature-256':signature,'Content-Type':'application/json'});assert response.status_code==200
    assert v.client.get(BASE+'/notifications/'+n['id']).json()['delivery_status']=='read'
    payload['entry'][0]['changes'][0]['value']['statuses'][0]['status']='sent';raw=json.dumps(payload).encode();signature='sha256='+hmac.new(b'synthetic-signature-secret',raw,hashlib.sha256).hexdigest()
    v.client.post('/webhook',content=raw,headers={'X-Hub-Signature-256':signature,'Content-Type':'application/json'})
    with v.sessions() as db:assert db.get(M,db.get(Send,n['id']).message_id).send_status=='read'


def test_postgres_migration_readonly_and_retained_history(pg,monkeypatch):
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine,sessions,uid=pg;spec=importlib.util.spec_from_file_location('courier65','alembic/versions/20261201_65_courier.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with engine.begin() as c:
        for cls in [Event,Policy,Send,Slip,Picture]:cls.__table__.drop(c)
        with Operations.context(MigrationContext.configure(c)):m.upgrade();m.upgrade();m.downgrade();m.upgrade()
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));assert svc.configuration(db)==meta.DEFAULT
        with pytest.raises(DBAPIError):db.add(Policy(id=1,data=meta.DEFAULT));db.flush()
        db.rollback();svc.event(db,db.get(User,uid),'SYNTHETIC_TEST');db.commit()
        with pytest.raises(DBAPIError):db.execute(text('DELETE FROM courier_events'));db.commit()
        db.rollback();assert db.query(Event).count()==1
    with pytest.raises(RuntimeError):
        with engine.begin() as c:
            with Operations.context(MigrationContext.configure(c)):m.downgrade()


def test_postgres_concurrent_preview_sends_claim_one_message(pg,monkeypatch):
    engine,sessions,uid=pg
    for flag in ['COURIER_DISPATCH_ENABLED','COURIER_WHATSAPP_SEND_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret')
    with sessions() as db:
        c=C(phone_number='94770012301',customer_name='Synthetic',last_customer_message_at=datetime.utcnow(),assigned_to_user_id=uid);db.add(c);db.commit();cid=c.id
    oid,fid,_=seed(sessions,cid,uid)
    monkeypatch.setattr(meta,'verify',lambda p:original_verify(p,get=reader()));monkeypatch.setattr(meta,'upload_media',lambda *a:'synthetic-upload')
    calls=[];monkeypatch.setattr(meta,'send',lambda p:calls.append(p) or ('SUBMITTED','wamid.pg-courier',None))
    with sessions() as db:
        u=db.get(User,uid);s=svc.create(db,u,oid,{'tracking':'MC00000001','fulfillment_id':fid,'fulfillment_review':db_review(db,oid,fid)},uuid4().hex);s=svc.change(db,u,s.id,s.version,uuid4().hex,raw=picture(),review=db_review(db,oid,fid));sid=s.id
        a=svc.preview(db,u,sid,{'version':s.version,'resend':False,'reason':'','fulfillment_review':db_review(db,oid,fid)},uuid4().hex).id
        b=svc.preview(db,u,sid,{'version':s.version,'resend':False,'reason':'','fulfillment_review':db_review(db,oid,fid)},uuid4().hex).id
    def worker(nid):
        with sessions() as db:
            try:return svc.transmit(db,db.get(User,uid),nid,True).status
            except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(2) as pool:outcomes=list(pool.map(worker,[a,b]))
    assert len(calls)==1 and sorted(str(v) for v in outcomes)==['409','SUBMITTED']
    with sessions() as db:assert db.query(M).filter_by(response_kind='courier_dispatch').count()==1

@pytest.mark.parametrize('change',['order_phone','order_customer','shipment_canceled','staff_disabled'])
def test_revalidate_identity_and_permissions_after_upload(courier,monkeypatch,change):
    v=courier;s=save(v);n=preview(v,s)
    def upload(*args):
        with v.sessions() as db:
            if change=='order_phone':db.get(SalesOrder,v.oid).whatsapp_phone='94770000999'
            elif change=='order_customer':
                other=Customer(name='Other synthetic customer');db.add(other);db.flush();db.get(SalesOrder,v.oid).customer_id=other.id
            elif change=='shipment_canceled':db.get(SalesFulfillment,v.fid).status='CANCELLED'
            else:db.get(User,v.uid).is_active=False
            db.commit()
        return 'synthetic-upload'
    monkeypatch.setattr(meta,'upload_media',upload)
    response=send(v,n);assert response.status_code==200,response.text
    assert response.json()['status']=='FAILED' and not v.outbound


def test_meta_window_rejection_forces_explicit_utility_retry(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    monkeypatch.setattr(meta,'send',lambda p:('FAILED',None,'WINDOW_EXPIRED'))
    assert send(v,n).json()['error']=='WINDOW_EXPIRED'
    retry=preview(v,s,True);assert retry['method']=='UTILITY_TEMPLATE'
    captured=[];monkeypatch.setattr(meta,'send',lambda p:captured.append(p) or ('SUBMITTED','wamid.template-retry',None))
    assert send(v,retry).json()['status']=='SUBMITTED' and captured[0]['type']=='template'


def test_storage_limit_mime_missing_slip_and_unapproved_send(courier,monkeypatch):
    v=courier;s=save(v,False)
    monkeypatch.setattr(settings,'COURIER_IMAGE_STORAGE_MAX_BYTES',1)
    response=v.client.put(BASE+f'/slips/{s["id"]}/image?version=1',content=picture(),headers={'Content-Type':'image/png','X-Courier-Fulfillment-Review':json.dumps(current_review(v,s['fulfillment_id'])),'X-CSRF-Token':v.csrf,'Idempotency-Key':uuid4().hex})
    assert response.status_code==409
    response=v.client.put(BASE+f'/slips/{s["id"]}/image?version=1',content=b'<script/>',headers={'Content-Type':'text/html','X-CSRF-Token':v.csrf,'Idempotency-Key':uuid4().hex})
    assert response.status_code==422
    assert v.client.get(BASE+'/images/not-a-private-id').status_code==404
    assert post(v,'/notifications/missing/send',{'approved':True}).status_code==404

@pytest.mark.parametrize('fault',['unsigned','wrong_waba','wrong_sender','wrong_recipient'])
def test_untrusted_callback_cannot_change_courier_delivery(courier,monkeypatch,fault):
    import hmac,hashlib
    v=courier;s=save(v);n=preview(v,s);result=send(v,n).json()
    data={'object':'whatsapp_business_account','entry':[{'id':'999' if fault=='wrong_waba' else '456','changes':[{'field':'messages','value':{'metadata':{'phone_number_id':'999' if fault=='wrong_sender' else '123'},'statuses':[{'id':result['whatsapp_message_id'],'recipient_id':'94770000999' if fault=='wrong_recipient' else '94770012301','status':'read','timestamp':str(int(datetime.utcnow().timestamp()))}]}}]}]}
    raw=json.dumps(data).encode();headers={'Content-Type':'application/json'}
    if fault=='unsigned':monkeypatch.setattr(settings,'META_APP_SECRET',None)
    else:headers['X-Hub-Signature-256']='sha256='+hmac.new(b'synthetic-signature-secret',raw,hashlib.sha256).hexdigest()
    response=v.client.post('/webhook',content=raw,headers=headers);assert response.status_code==200
    with v.sessions() as db:
        row=db.get(Send,n['id']);assert row.delivery_status is None and db.get(M,row.message_id).send_status=='submitted'


def test_multiple_orders_same_customer_are_never_implicitly_selected(courier):
    v=courier;second,fid,_=seed(v.sessions,v.cid,v.uid)
    with v.sessions() as db:db.get(SalesOrder,second).customer_id=v.customer;db.commit()
    first=save(v)
    r=post(v,f'/orders/{second}/slips',{'tracking':'MC00000002','fulfillment_id':fid});assert r.status_code==200
    assert r.json()['order_id']==second and first['order_id']==v.oid
    assert v.client.get(BASE+'/orders/'+str(second)).json()['slips'][0]['id']==r.json()['id']
    assert [s['id'] for s in v.client.get(BASE+'/orders/'+str(v.oid)).json()['slips']]==[first['id']]
    assert not v.outbound


def test_approved_flag_and_actual_dispatch_are_separate(courier):
    v=courier;s=save(v);n=preview(v,s)
    assert post(v,f'/notifications/{n["id"]}/send',{'approved':False}).status_code==422
    with v.sessions() as db:db.get(SalesFulfillment,v.fid).status='READY_TO_DISPATCH';db.commit()
    assert send(v,n).status_code==409
    # Existing verified-payment control must be satisfied before actual dispatch.
    assert post(v,f'/slips/{s["id"]}/dispatch',{'version':1,'confirmation':'RECORD ACTUAL DISPATCH'}).status_code==409
    with v.sessions() as db:db.add(SalesPayment(sales_order_id=v.oid,payment_method='BANK_TRANSFER',amount=100,payment_date=datetime.utcnow().date(),verification_status='VERIFIED'));db.commit()
    key=uuid4().hex;body={'version':1,'confirmation':'RECORD ACTUAL DISPATCH'}
    first=post(v,f'/slips/{s["id"]}/dispatch',body,key);assert first.status_code==200,first.text
    assert post(v,f'/slips/{s["id"]}/dispatch',body,key).status_code==200
    assert not v.outbound
    with v.sessions() as db:assert db.get(SalesFulfillment,v.fid).status=='DISPATCHED' and db.query(JournalEntry).count()==0


def test_historical_tracking_cannot_be_used_to_bypass_original_notification(courier):
    v=courier;s=save(v);send(v,preview(v,s))
    update=post(v,f'/slips/{s["id"]}/tracking',{'version':s['version'],'tracking':'MC00000002'});assert update.status_code==200
    r=post(v,f'/orders/{v.oid}/slips',{'tracking':'MC00000001','fulfillment_id':v.fid});assert r.status_code==409
    assert len(v.outbound)==1


def test_actual_shopify_preparation_uses_existing_preflight_never_executes(courier,monkeypatch):
    import shopify_fulfillment_service as shopify
    from models import ShopifyFulfillmentOperation
    v=courier;s=save(v);monkeypatch.setattr(settings,'COURIER_SHOPIFY_TRACKING_SYNC_ENABLED',True);monkeypatch.setattr(settings,'SHOPIFY_FULFILLMENT_SYNC_ENABLED',True)
    calls=[]
    def preflight(db,fid,actor,key):
        calls.append((fid,actor,key));detail=db.query(SalesDeliveryDetail).filter_by(fulfillment_id=fid).one()
        assert (detail.courier_name,detail.tracking_number,detail.tracking_url)==('Prompt Xpress','MC00000001',meta.TRACKING_URL)
        db.commit();return N(operation_id='synthetic-preflight',status='PREFLIGHT_READY')
    monkeypatch.setattr(shopify,'create_preflight',preflight)
    monkeypatch.setattr(shopify,'execute',lambda *a,**k:pytest.fail('No Shopify mutations allowed'))
    response=post(v,f'/slips/{s["id"]}/shopify-prepare',{'version':s['version'],'fulfillment_version':1,'confirmation':'PREPARE TRACKING ONLY'})
    assert response.status_code==200,response.text
    assert len(calls)==1 and response.json()['notifyCustomer'] is False and not v.outbound
    with v.sessions() as db:db.get(SalesFulfillment,v.fid).shopify_fulfillment_id='gid://shopify/Fulfillment/123';db.commit()
    assert post(v,f'/slips/{s["id"]}/shopify-prepare',{'version':s['version'],'fulfillment_version':2,'confirmation':'PREPARE TRACKING ONLY'}).status_code==409
    assert len(calls)==1


def test_readonly_console_diagnostic_does_not_modify_database(pg,monkeypatch,capsys):
    import sys
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    import database
    import scripts.validate_courier_readonly as diagnostic
    engine,sessions,uid=pg
    command.stamp(Config(str(Path('alembic.ini').resolve())),'20261201_65')
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions);monkeypatch.setattr(sys,'argv',['validate_courier_readonly'])
    diagnostic.main();out=json.loads(capsys.readouterr().out)
    assert out['transaction_read_only'] and not out['database_mutations'] and out['messages_sent']==0 and out['live_preflight']=='NOT_REQUESTED'
    with sessions() as db:assert db.query(Policy).count()==db.query(Event).count()==0


def test_configured_media_size_limit_is_not_bypassed(courier,monkeypatch):
    v=courier;s=save(v);n=preview(v,s)
    monkeypatch.setattr(settings,'WHATSAPP_OUTBOUND_IMAGE_MAX_BYTES',100)
    assert send(v,n).status_code==409 and not v.outbound and not v.uploads
    response=v.client.put(BASE+f'/slips/{s["id"]}/image?version={s["version"]}',content=picture(),headers={'Content-Type':'image/png','X-Courier-Fulfillment-Review':json.dumps(current_review(v,s['fulfillment_id'])),'X-CSRF-Token':v.csrf,'Idempotency-Key':uuid4().hex})
    assert response.status_code==422


def test_db_failure_after_acceptance_is_held_until_signed_reconciliation(courier,monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    v=courier;s=save(v);n=preview(v,s);original=svc.submitted
    monkeypatch.setattr(svc,'submitted',lambda *a:(_ for _ in ()).throw(SQLAlchemyError('PRIVATE DATA MUST NOT APPEAR')))
    response=send(v,n);assert response.status_code==503 and 'PRIVATE DATA' not in response.text and len(v.outbound)==1
    current=v.client.get(BASE+'/notifications/'+n['id']).json();assert current['status']=='SENDING' and current['requires_review']
    assert post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':True,'reason':'Do not bypass uncertainty'}).status_code==409
    monkeypatch.setattr(svc,'submitted',original)
    with v.sessions() as db:
        svc.webhook(db,'wamid.courier-1','delivered',datetime.utcnow(),callback='courier:'+n['id'],verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit()
    assert send(v,n).json()['status']=='SUBMITTED' and len(v.outbound)==1


def test_transparent_png_is_composited_on_white_for_print_readability():
    source=Image.new('RGBA',(80,80),(0,0,0,0))
    for x in range(25,55):
        for y in range(25,55):source.putpixel((x,y),(0,0,0,255))
    stream=io.BytesIO();source.save(stream,'PNG');raw,_,_,_=normalize(stream.getvalue())
    with Image.open(io.BytesIO(raw)) as result:
        assert min(result.getpixel((5,5)))>245 and max(result.getpixel((40,40)))<15


def test_async_window_failure_offers_utility_retry_without_replaying_normal_image(courier):
    v=courier;s=save(v);n=preview(v,s);first=send(v,n).json()
    with v.sessions() as db:
        svc.webhook(db,first['whatsapp_message_id'],'failed',datetime.utcnow(),errors=[{'code':131047}],verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit()
    current=v.client.get(BASE+'/notifications/'+n['id']).json()
    assert current['status']=='SUBMITTED' and current['delivery_status']=='failed' and current['error']=='WINDOW_EXPIRED'
    retry=preview(v,s,True);assert retry['method']=='UTILITY_TEMPLATE'
    assert send(v,retry).json()['status']=='SUBMITTED' and v.outbound[-1]['type']=='template' and len(v.outbound)==2
    assert any(e['action']=='DELIVERY_STATUS' for e in v.client.get(BASE+'/orders/'+str(v.oid)).json()['audit'])


def test_postgres_http_completion_and_webhook_share_one_inbox_record(pg,monkeypatch):
    from threading import Event as Gate,current_thread
    import time
    engine,sessions,uid=pg
    for flag in ['COURIER_DISPATCH_ENABLED','COURIER_WHATSAPP_SEND_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret')
    with sessions() as db:
        c=C(phone_number='94770012301',customer_name='Synthetic HTTP/callback race',last_customer_message_at=datetime.utcnow(),assigned_to_user_id=uid);db.add(c);db.commit();cid=c.id
    oid,fid,_=seed(sessions,cid,uid)
    monkeypatch.setattr(meta,'verify',lambda p:original_verify(p,get=reader()));monkeypatch.setattr(meta,'upload_media',lambda *a:'synthetic-upload')
    with sessions() as db:
        u=db.get(User,uid);s=svc.create(db,u,oid,{'tracking':'MC00000001','fulfillment_id':fid,'fulfillment_review':db_review(db,oid,fid)},uuid4().hex);s=svc.change(db,u,s.id,s.version,uuid4().hex,raw=picture(),review=db_review(db,oid,fid));n=svc.preview(db,u,s.id,{'version':s.version,'resend':False,'reason':'','fulfillment_review':db_review(db,oid,fid)},uuid4().hex);nid=n.id
    provider_ready,return_provider,callback_claimed,finish_callback=Gate(),Gate(),Gate(),Gate()
    def provider(p):
        provider_ready.set();assert return_provider.wait(10);return 'SUBMITTED','wamid.http-hook-race',None
    original=svc.submitted
    def record(db,attempt,mid):
        if current_thread().name.startswith('courier-hook'):
            callback_claimed.set();assert finish_callback.wait(10)
        return original(db,attempt,mid)
    monkeypatch.setattr(meta,'send',provider);monkeypatch.setattr(svc,'submitted',record)
    def http():
        with sessions() as db:return svc.transmit(db,db.get(User,uid),nid,True).status
    def callback():
        with sessions() as db:
            svc.webhook(db,'wamid.http-hook-race','delivered',datetime.utcnow(),callback='courier:'+nid,verified=True,phone_id='123',waba_id='456',recipient='94770012301');db.commit()
    try:
        with ThreadPoolExecutor(1,thread_name_prefix='courier-http') as a,ThreadPoolExecutor(1,thread_name_prefix='courier-hook') as b:
            sent=a.submit(http);assert provider_ready.wait(5);hook=b.submit(callback);assert callback_claimed.wait(5)
            return_provider.set();time.sleep(.1);finish_callback.set();hook.result(timeout=10);assert sent.result(timeout=10)=='SUBMITTED'
    finally:return_provider.set();finish_callback.set()
    with sessions() as db:
        assert db.query(M).filter_by(whatsapp_message_id='wamid.http-hook-race').count()==1
        row=db.get(Send,nid);assert row.delivery_status=='delivered' and row.message_id
