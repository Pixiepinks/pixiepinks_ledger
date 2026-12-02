"""One courier interface for order, fulfillment and Inbox entry points."""
import json,secrets
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError,IntegrityError
from fastapi import APIRouter,Request,Depends,HTTPException
from fastapi.responses import Response,JSONResponse
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from courier_models import CourierSlip as Slip,CourierImage as Image,CourierSend as Send,CourierEvent as Event,CourierPolicy as Policy
from models import SalesOrder,SalesFulfillment,SalesDeliveryDetail,ShopifyFulfillmentOperation
from settings import settings
import courier_service as svc
import courier_meta as meta
import courier_fulfillments as shipments
from learning_routes import read_body
from threading import BoundedSemaphore
SLOTS=BoundedSemaphore(2)
PRIVATE={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}

class PrivateRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def handler(request):
            try:response=await original(request)
            except HTTPException as e:response=JSONResponse({'detail':e.detail},status_code=e.status_code)
            except SQLAlchemyError:response=JSONResponse({'detail':'Database result unavailable. Refresh the original notification; do not resend an uncertain request.'},status_code=503)
            response.headers.update(PRIVATE);return response
        return handler

def local(value):return value.replace(tzinfo=ZoneInfo('UTC')).astimezone(ZoneInfo('Asia/Colombo')).isoformat() if value else None

def slip_data(row):return {k:getattr(row,k) for k in ['id','order_id','fulfillment_id','customer_id','conversation_id','recipient','courier','tracking','tracking_url','image_id','version']}|{'created_at':local(row.created_at),'actor_id':row.actor_id}

def send_data(row):return {k:getattr(row,k) for k in ['id','slip_id','status','method','error','media_id','whatsapp_message_id','delivery_status','retry_count','resend','version','actor_id','reason','snapshot']}|{'sent_at':local(row.sent_at),'created_at':local(row.created_at),'requires_review':row.status in {'UPLOADING','SENDING','UNKNOWN'},'template_name':meta.NAME if row.method=='UTILITY_TEMPLATE' else None}

def build_router(get_db,require_user,csrf,token,templates):
    r=APIRouter(route_class=PrivateRoute)
    @r.get('/crm/courier/conversations/{cid}')
    def choose_order(cid:int,request:Request,offset:int=0,db=Depends(get_db),user=Depends(require_user)):
        svc.authorize(user)
        if offset<0 or offset>100000:raise HTTPException(422,'Invalid order page')
        import conversation_access
        conversation_access.require_visible(db,user,cid)
        query=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id==cid,SalesOrder.sales_channel.is_distinct_from('POS'))
        total=query.count();orders=query.order_by(SalesOrder.created_at.desc(),SalesOrder.id.desc()).offset(offset).limit(25).all()
        return templates.TemplateResponse('courier_orders.html',{'request':request,'user':user,'page_title':'Choose Courier Dispatch Order','orders':orders,'cid':cid,'total':total,'offset':offset})
    @r.get('/crm/courier/orders/{oid}')
    def page(oid:int,request:Request,fulfillment:int|None=None,db=Depends(get_db),user=Depends(require_user)):
        order,c=svc.order_access(db,user,oid)
        if fulfillment is not None:shipments.selection(shipments.project(db,order),fulfillment)
        return templates.TemplateResponse('courier.html',{'request':request,'user':user,'page_title':'Courier Dispatch','order_id':oid,'fulfillment_id':fulfillment,'csrf_token':token(request),'admin':user.role=='ADMIN'})
    @r.get('/crm/courier/api/orders/{oid}')
    def context(oid:int,request:Request,fulfillment:int|None=None,db=Depends(get_db),user=Depends(require_user)):
        order,c=svc.order_access(db,user,oid);policy=db.get(Policy,1)
        try:
            svc.authorize(user,True)
            import conversation_access
            can_manage=conversation_access.permissions(db,user,c)['can_reply']
        except HTTPException:can_manage=False
        fulfillment_rows=shipments.project(db,order)
        slips=db.query(Slip).filter_by(order_id=oid).order_by(Slip.created_at.desc()).all()
        ids=[s.id for s in slips]
        attempts=db.query(Send).filter(Send.slip_id.in_(ids or [''])).order_by(Send.created_at.desc()).limit(200).all()
        return {'csrf_token':token(request),'can_manage':can_manage,'order':{'id':order.id,'reference':order.internal_order_number,'customer':order.customer_name,'phone':c.phone_number,'customer_id':order.customer_id,'shopify_order_id':order.shopify_order_id,'status':order.order_status,'dispatch_status':order.fulfillment_status,'products':[{'name':l.product_name_snapshot,'variant':l.variant_name_snapshot,'quantity':str(l.quantity)} for l in order.lines]},'shipments':fulfillment_rows,'selection':shipments.selection(fulfillment_rows,fulfillment),'method':svc.window(db,c),'slips':[slip_data(s) for s in slips],'notifications':[send_data(s) for s in attempts],'tracking_url':meta.TRACKING_URL,'template':meta.NAME,'verification':svc.verification_status(db),'care_phone':svc.configuration(db)['care_phone'],'sending_enabled':settings.COURIER_WHATSAPP_SEND_ENABLED,'audit':[{'id':e.id,'action':e.action,'actor':e.actor_id,'at':local(e.created_at),'detail':e.detail} for e in db.query(Event).filter(Event.slip_id.in_(ids or [''])).order_by(Event.id.desc()).limit(100)]}
    @r.post('/crm/courier/api/orders/{oid}/slips')
    async def create(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);return slip_data(svc.create(db,user,oid,await read_body(request),request.headers.get('Idempotency-Key')))
    @r.post('/crm/courier/api/slips/{sid}/tracking')
    async def tracking(sid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request)
        if not isinstance(p,dict) or not {'version','tracking'}<=set(p) or set(p)-{'version','tracking','fulfillment_review','tracking_reviewed'}:raise HTTPException(422,'Version and tracking required')
        return slip_data(svc.change(db,user,sid,p['version'],request.headers.get('Idempotency-Key'),value=p['tracking'],review=p.get('fulfillment_review'),tracking_reviewed=p.get('tracking_reviewed',False)))
    @r.put('/crm/courier/api/slips/{sid}/image')
    async def upload(sid:str,request:Request,version:int,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);svc.load(db,user,sid,True);svc.key(request.headers.get('Idempotency-Key'))
        if request.headers.get('content-type','').split(';')[0] not in {'image/jpeg','image/png'}:raise HTTPException(422,'JPEG or PNG upload required')
        from courier_images import MAX_UPLOAD
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>MAX_UPLOAD:raise HTTPException(413,'Image exceeds 12 MB source limit')
        if not SLOTS.acquire(False):raise HTTPException(429,'Image processing busy; try again')
        try:
            try:review=json.loads(request.headers['X-Courier-Fulfillment-Review']) if 'X-Courier-Fulfillment-Review' in request.headers else None
            except (ValueError,TypeError):raise HTTPException(422,'Invalid shipment review') from None
            return slip_data(await run_in_threadpool(svc.change,db,user,sid,version,request.headers.get('Idempotency-Key'),raw=bytes(raw),review=review,tracking_reviewed=request.headers.get('X-Courier-Tracking-Reviewed')=='true'))
        finally:SLOTS.release()
    @r.post('/crm/courier/api/slips/{sid}/image')
    async def image_action(sid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request)
        if not isinstance(p,dict) or (not {'version','action'}<=set(p) or set(p)-{'version','action','fulfillment_review','tracking_reviewed'}) or p['action'] not in {'left','right','remove'}:raise HTTPException(422,'Version and image action required')
        if not SLOTS.acquire(False):raise HTTPException(429,'Image processing busy; try again')
        try:return slip_data(await run_in_threadpool(svc.change,db,user,sid,p['version'],request.headers.get('Idempotency-Key'),rotation=-90 if p['action']=='left' else 90 if p['action']=='right' else None,remove=p['action']=='remove',review=p.get('fulfillment_review'),tracking_reviewed=p.get('tracking_reviewed',False)))
        finally:SLOTS.release()
    @r.get('/crm/courier/api/images/{iid}')
    def image(iid:str,db=Depends(get_db),user=Depends(require_user)):
        value=db.get(Image,iid)
        if not value:raise HTTPException(404,'Private image not found')
        svc.order_access(db,user,value.order_id)
        return Response(value.raw,media_type=value.mime,headers=PRIVATE|{'Content-Disposition':'inline; filename="courier-slip.jpg"'})
    @r.post('/crm/courier/api/slips/{sid}/preview')
    async def preview(sid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);return send_data(svc.preview(db,user,sid,await read_body(request),request.headers.get('Idempotency-Key')))
    @r.post('/crm/courier/api/notifications/{nid}/send')
    async def send(nid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);body=await read_body(request)
        if body!={'approved':True}:raise HTTPException(422,'Explicit preview approval required')
        return send_data(await run_in_threadpool(svc.transmit,db,user,nid,body['approved']))
    @r.get('/crm/courier/api/notifications/{nid}')
    def status(nid:str,db=Depends(get_db),user=Depends(require_user)):
        row=db.get(Send,nid)
        if not row:raise HTTPException(404,'Notification not found')
        svc.load(db,user,row.slip_id);return send_data(row)
    @r.post('/crm/courier/api/slips/{sid}/dispatch')
    async def dispatch(sid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);key=svc.key(request.headers.get('Idempotency-Key'));row,order,c=svc.load(db,user,sid,True,True)
        if not isinstance(p,dict) or set(p)!={'version','confirmation'} or p['confirmation']!='RECORD ACTUAL DISPATCH':raise HTTPException(422,'Explicit actual dispatch confirmation required')
        if not row.fulfillment_id:raise HTTPException(409,'Choose an existing fulfillment to record dispatch; do not infer a shipment')
        import main
        main._require_fulfillment_enabled()
        from prompt_xpress_delivery import paid
        paid(db,order)
        from sales_fulfillment_service import transition,FulfillmentError
        try:result=transition(db,row.fulfillment_id,'DISPATCHED',user.username,key,expected_version=p['version'],admin=False)
        except FulfillmentError as e:raise HTTPException(e.status_code,str(e)) from None
        return {'fulfillment_id':result.id,'status':result.status,'version':result.version}
    @r.post('/crm/courier/api/slips/{sid}/shopify-prepare')
    async def prepare_shopify(sid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);svc.authorize(user,True,True)
        if not settings.COURIER_SHOPIFY_TRACKING_SYNC_ENABLED or not settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED:raise HTTPException(404,'Separate Shopify courier preparation is disabled')
        row,order,c=svc.load(db,user,sid,True,True);f=db.get(SalesFulfillment,row.fulfillment_id) if row.fulfillment_id else None
        if not f or f.shopify_fulfillment_id:raise HTTPException(409,'Existing or missing remote fulfillment requires supervised tracking review; no new fulfillment created')
        payload=await read_body(request)
        if not isinstance(payload,dict) or set(payload)!={'version','fulfillment_version','confirmation'} or payload['confirmation']!='PREPARE TRACKING ONLY':raise HTTPException(422,'Explicit tracking preparation confirmation and reviewed versions required')
        key=svc.key(request.headers.get('Idempotency-Key'))
        prior=db.query(ShopifyFulfillmentOperation).filter_by(idempotency_key=key).one_or_none()
        if prior:
            expected={'company':row.courier,'number':row.tracking,'url':row.tracking_url}
            if prior.fulfillment_id!=f.id or json.loads(prior.preflight_json).get('request',{}).get('trackingInfo')!=expected:raise HTTPException(409,'Preparation key belongs to different fulfillment tracking')
            return {'operation_id':prior.operation_id,'status':prior.status,'notifyCustomer':False,'message':'Original preflight recovered; no mutation performed.'}
        if type(payload['version']) is not int or type(payload['fulfillment_version']) is not int or payload['version']!=row.version or payload['fulfillment_version']!=f.version:raise HTTPException(409,'Slip or fulfillment changed; review fresh tracking')
        active=db.query(ShopifyFulfillmentOperation).filter_by(active_fulfillment_id=f.id).first()
        if active:raise HTTPException(409,'Existing Shopify operation must be resolved before preparing changed tracking')
        from sales_fulfillment_service import update_delivery,FulfillmentError
        try:detail=update_delivery(db,f.id,{'delivery_method':'COURIER','courier_name':row.courier,'tracking_number':row.tracking,'tracking_url':row.tracking_url},user.username,'ct_'+svc.digest(key),commit=False)
        except FulfillmentError as e:raise HTTPException(e.status_code,str(e)) from None
        # This approved courier contract has a different pinned URL from the old
        # prepaid-dispatch helper. Only this separately gated preparation applies it.
        detail.tracking_url=meta.TRACKING_URL
        svc.event(db,user,'SHOPIFY_TRACKING_PREPARED',row,detail={'fulfillment_id':f.id,'tracking':row.tracking,'url':meta.TRACKING_URL,'notifyCustomer':False})
        from shopify_fulfillment_service import create_preflight,ShopifyFulfillmentError
        try:operation=create_preflight(db,f.id,user.username,key)
        except ShopifyFulfillmentError as e:raise HTTPException(e.status_code,str(e)) from None
        return {'operation_id':operation.operation_id,'status':operation.status,'notifyCustomer':False,'message':'Prepared only. Use existing independently approved fulfillment execution; no mutation performed.'}
    @r.get('/crm/courier/settings')
    def settings_page(request:Request,user=Depends(require_user)):
        svc.authorize(user,admin=True);return templates.TemplateResponse('courier_settings.html',{'request':request,'user':user,'page_title':'Courier Dispatch Settings','csrf_token':token(request)})
    @r.get('/crm/courier/api/settings')
    def config(request:Request,db=Depends(get_db),user=Depends(require_user)):
        svc.authorize(user,admin=True);row=db.get(Policy,1)
        return {'config':svc.configuration(db),'version':row.version if row else 0,'verification':svc.verification_status(db),'flags':{'dispatch':settings.COURIER_DISPATCH_ENABLED,'sending':settings.COURIER_WHATSAPP_SEND_ENABLED,'shopify':settings.COURIER_SHOPIFY_TRACKING_SYNC_ENABLED},'csrf_token':token(request)}
    @r.post('/crm/courier/api/settings')
    async def save_settings(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);return {'version':svc.policy_save(db,user,await read_body(request),request.headers.get('Idempotency-Key'))}
    @r.post('/crm/courier/api/settings/verify')
    def verify(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);svc.authorize(user,admin=True);row=db.query(Policy).filter_by(id=1).with_for_update().one_or_none()
        if not row:raise HTTPException(409,'Save the actual WABA and care number first')
        row.verification=meta.verify(svc.configuration(db));svc.event(db,user,'META_VERIFIED',detail=row.verification);db.commit();return row.verification
    @r.get('/crm/courier/api/customer/{customer_id}')
    def customer_slips(customer_id:int,db=Depends(get_db),user=Depends(require_user)):
        svc.authorize(user);rows=db.query(Slip).filter_by(customer_id=customer_id).order_by(Slip.created_at.desc()).limit(100).all();result=[]
        for row in rows:
            try:svc.load(db,user,row.id);result.append(slip_data(row))
            except HTTPException:continue
        return {'slips':result}
    @r.get('/crm/courier/api/metrics')
    def metrics(db=Depends(get_db),user=Depends(require_user)):
        svc.authorize(user,admin=True)
        return {'orders_dispatched':db.query(func.count(func.distinct(SalesFulfillment.sales_order_id))).filter(SalesFulfillment.dispatched_at.is_not(None)).scalar(),'courier_slips_with_images':db.query(Slip).filter(Slip.image_id.is_not(None)).count(),'actual_dispatched_fulfillments':db.query(SalesFulfillment).filter(SalesFulfillment.dispatched_at.is_not(None)).count(),'slips':db.query(Slip).count(),'uploaded_images':db.query(Image).count(),'notifications':dict(db.query(Send.status,func.count()).group_by(Send.status)),'delivery':dict(db.query(Send.delivery_status,func.count()).filter(Send.delivery_status.is_not(None)).group_by(Send.delivery_status)),'methods':dict(db.query(Send.method,func.count()).filter(Send.status=='SUBMITTED').group_by(Send.method)),'staff':dict(db.query(Send.actor_id,func.count()).filter(Send.status=='SUBMITTED').group_by(Send.actor_id)),'cost':'Billing data unavailable; no costs inferred'}
    return r
