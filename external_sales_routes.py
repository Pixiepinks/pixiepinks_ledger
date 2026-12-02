"""Authenticated external capture adapters; canonical services retain commercial controls."""
from datetime import datetime
from decimal import Decimal
import hashlib
from fastapi import APIRouter,Depends,Request,HTTPException,Query
from fastapi.responses import JSONResponse,Response
from sqlalchemy import or_,func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer
from models import SalesOrder,SalesPayment,Customer,User
from sales_pipeline_models import SalesOpportunity as O
from external_sales_models import SalesChannelAccount as Channel,SalesChannelStaff as Assignment,SalesAttribution as A,SalesEvidence as Evidence,ExternalSalesEvent as Event
from settings import settings
from learning_routes import read_body
import external_sales_access as access
import external_sales_service as s
import external_sales_reporting as reports
import external_sales_targets as targets
PRIVATE={'Cache-Control':'private, no-store'}

def build_router(get_db,require_user,csrf,token,templates):
    r=APIRouter()
    def response(v):return JSONResponse(v,headers=PRIVATE)
    def tx(db,fn):
        try:v=fn();db.commit();return v
        except IntegrityError:db.rollback();raise HTTPException(409,'Concurrent or duplicate action; recover the original request or refresh') from None
    @r.get('/crm/external-sales')
    def page(request:Request,tab:str='overview',db=Depends(get_db),user=Depends(require_user)):
        access.require(user)
        if not settings.EXTERNAL_SALES_ENABLED and tab in {'overview','create','future'}:raise HTTPException(404,'External Sales capture disabled; use existing order processing for outstanding obligations')
        if tab=='targets' and not settings.SALES_TARGETS_ENABLED:raise HTTPException(404,'Sales targets disabled')
        if tab in {'reports','performance'} and not settings.MULTI_CHANNEL_REPORTING_ENABLED:raise HTTPException(404,'Multi-channel reporting disabled')
        if tab=='settings':access.require(user,admin=True)
        if tab=='all':access.require(user,'view_all')
        if tab not in {'overview','create','mine','payment','future','all','performance','settings','targets','reports'}:raise HTTPException(404,'Workspace not found')
        return templates.TemplateResponse('external_sales.html',{'request':request,'user':user,'page_title':'External Sales','csrf_token':token(request),'tab':tab},headers=PRIVATE)
    @r.get('/api/external-sales/bootstrap')
    def bootstrap(request:Request,db=Depends(get_db),user=Depends(require_user)):
        access.require(user)
        accounts=access.channels(db,user).order_by(Channel.sequence,Channel.id).limit(101).all()
        if len(accounts)>100:raise HTTPException(422,'Narrow channel configuration; more than 100 assigned accounts')
        return response({'csrf_token':token(request),'user':{'id':user.id,'name':user.username},'channels':[s.channel_data(c) for c in accounts],'can_create':__import__('staff_access').allowed(user,'external.create'),'can_manage':user.role=='ADMIN','can_view_all':__import__('staff_access').allowed(user,'external.view_all'),'can_export':__import__('staff_access').allowed(user,'external.export'),'flags':{'external':settings.EXTERNAL_SALES_ENABLED,'reporting':settings.MULTI_CHANNEL_REPORTING_ENABLED,'targets':settings.SALES_TARGETS_ENABLED},'initial_configuration_guidance':{'code':'WA_BUSINESS','account_identifier':'0705755777','staff_names':['Amanda'],'automatic_configuration':False}})
    @r.get('/api/external-sales/channels')
    def channel_list(db=Depends(get_db),user=Depends(require_user)):
        access.require(user,admin=True)
        rows=db.query(Channel).order_by(Channel.sequence,Channel.id).limit(200).all()
        staff=db.query(User).filter(User.is_active.is_(True)).order_by(User.username).limit(500).all()
        assignments=db.query(Assignment).filter(Assignment.channel_id.in_([c.id for c in rows] or [-1])).all()
        return response({'rows':[s.channel_data(c) for c in rows],'staff':[{'id':u.id,'name':u.username,'external_permission':__import__('staff_access').allowed(u,'external.access')} for u in staff],'assignments':[{'channel_id':a.channel_id,'user_id':a.user_id,'active':a.active} for a in assignments],'audit':[{'actor_id':e.actor_id,'action':e.action,'entity':e.entity,'reason':e.reason,'at':e.created_at.isoformat()+'Z'} for e in db.query(Event).order_by(Event.id.desc()).limit(50)]})
    @r.post('/api/external-sales/channels')
    async def channel_create(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);return response(tx(db,lambda:s.channel_data(s.configure(db,user,p))))
    @r.put('/api/external-sales/channels/{cid}')
    async def channel_update(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);return response(tx(db,lambda:s.channel_data(s.configure(db,user,p,cid))))
    @r.post('/api/external-sales/channels/{cid}/staff')
    async def channel_staff(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);tx(db,lambda:s.assign(db,user,cid,p));return response({'saved':True})
    @r.post('/api/external-sales/attribution/{aid}')
    async def reassign(aid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);tx(db,lambda:s.reassign(db,user,aid,p));return response({'saved':True})
    @r.get('/api/external-sales/customers')
    def customers(q:str=Query(...,min_length=1,max_length=100),db=Depends(get_db),user=Depends(require_user)):
        access.capture(db,user)
        import customer_registration as registry
        return response(registry.search(db,q))
    @r.post('/api/external-sales/customers')
    async def register(request:Request,db=Depends(get_db),user=Depends(require_user)):
        access.capture(db,user);csrf(request);p=await read_body(request)
        if not isinstance(p,dict) or set(p)-{'name','phone','email','channel'}:raise HTTPException(422,'Registration fields only')
        import customer_registration as registry
        try:c,created=registry.register(db,user,p.get('name'),p.get('phone'),'CRM',request.headers.get('Idempotency-Key'),p.get('email'))
        except HTTPException as exc:
            if exc.status_code==409:db.commit()  # Preserve the canonical identity-conflict audit.
            raise
        db.commit()
        return response({'customer':registry.describe(db,c),'created':created,'marketing_consent_granted':False})
    @r.get('/api/external-sales/customers/{cid}')
    def customer(cid:int,db=Depends(get_db),user=Depends(require_user)):
        access.capture(db,user)
        import customer_registration as registry
        import loyalty_service,customer_lifecycle
        c=db.get(Customer,cid)
        if not c:raise HTTPException(404,'Customer not found')
        rows=access.orders(db.query(SalesOrder),user).filter(SalesOrder.customer_id==cid).order_by(SalesOrder.id.desc()).limit(20).all()
        return response({'customer':registry.describe(db,c),'loyalty':{k:v for k,v in loyalty_service.member_summary(db,cid).items() if k in {'membership_id','status','qualifying_count'}},'lifecycle':{k:v for k,v in customer_lifecycle.projection(db,cid).items() if k in {'classification','qualifying_count'} } if settings.CUSTOMER_LIFECYCLE_ENABLED else None,'orders':[{'id':o.id,'reference':o.internal_order_number,'status':o.order_status,'payment_status':o.payment_status,'total':str(o.grand_total)} for o in rows]})
    @r.get('/api/external-sales/catalog')
    def catalog(q:str=Query('',max_length=200),mode:str='search',db=Depends(get_db),user=Depends(require_user)):
        access.capture(db,user)
        import main
        if mode=='barcode':
            if not settings.RETAIL_ENABLED:raise HTTPException(404,'Existing retail barcode catalogue is disabled')
            import retail_service
            from retail_models import RetailVariant
            if not retail_service.code_valid(q):raise HTTPException(422,'Scan a supported exact barcode')
            matches=db.query(RetailVariant).filter(RetailVariant.shop==retail_service.shop(),or_(RetailVariant.barcode==q,RetailVariant.local_barcode==q)).limit(2).all()
            if len(matches)!=1:raise HTTPException(409 if matches else 404,'Barcode is duplicated or missing; search by SKU and choose the exact variant')
            row=matches[0]
            try:product=main.resolve_inbox_product(row.product_id,row.variant_id)
            except main.ShopifyCatalogError:raise HTTPException(503,'Current Shopify barcode product verification unavailable') from None
            if not product:raise HTTPException(409,'Product inactive, missing or unavailable; review the existing catalogue')
            return response({'products':[{'id':product['id'],'title':product['title'],'image':product.get('image'),'variants':[{'id':product['variant_id'],'title':product.get('variant_title'),'price':str(product['price']),'sku':product.get('sku'),'available':True}]}]})
        if mode!='search':raise HTTPException(422,'Choose product search or exact barcode')
        try:return response(main.search_products_for_inbox(q))
        except main.ShopifyCatalogError:raise HTTPException(503,'Shopify catalogue unavailable') from None
    @r.post('/api/external-sales/orders/quote')
    async def quote(request:Request,db=Depends(get_db),user=Depends(require_user)):
        access.capture(db,user);csrf(request);p=await read_body(request)
        import main,loyalty_service
        from sales_order_service import calculate_order
        if not isinstance(p,dict) or not isinstance(p.get('lines'),list) or not p['lines']:raise HTTPException(422,'At least one valid product line is required')
        if main._sales_payload_has_discount(p):main._require_sales_permission(user,'approve_discount')
        try:
            p=loyalty_service.prepare_order(db,main._verify_sales_order_products(p),actor=user.username)
            t=calculate_order(p['lines'],p.get('order_discount',0),p.get('shipping_total',0),p.get('tax_total',0),p.get('service_total',0))
        except main.SalesOrderValidationError as e:raise HTTPException(422,str(e)) from None
        return response({'subtotal':str(t.subtotal),'discount_total':str(t.discount_total),'shipping_total':str(t.shipping_total),'tax_total':str(t.tax_total),'grand_total':str(t.grand_total),'lines':[{'unit_price':str(l.unit_price),'line_total':str(l.line_total)} for l in t.lines]})
    @r.post('/api/external-sales/orders')
    async def create_order(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request)
        import main
        main._require_sales_orders_enabled()
        try:row,created=tx(db,lambda:s.create_order(db,user,p,request.headers.get('Idempotency-Key')))
        except main.SalesOrderValidationError as e:raise HTTPException(422,str(e)) from None
        return response({'order':main._sales_order_payload(row),'created':created})
    @r.put('/api/external-sales/orders/{oid}')
    async def edit_order(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);access.capture(db,user);a=access.order(db,user,oid)
        if not a:raise HTTPException(404,'External order not found')
        access.account(db,user,a.channel_id,True);p=await read_body(request)
        import main,loyalty_service,sales_order_service
        o=db.query(SalesOrder).filter_by(id=oid).with_for_update().one()
        if not isinstance(p,dict):raise HTTPException(422,'Canonical draft fields required')
        if p.pop('expected_updated_at',None)!=o.updated_at.isoformat():raise HTTPException(409,'Order changed; reload the latest draft before editing')
        if p.get('customer_id')!=o.customer_id:raise HTTPException(409,'Preserve the registered purchaser; use administrator identity review')
        if not isinstance(p,dict) or not isinstance(p.get('lines'),list) or not p['lines']:raise HTTPException(422,'At least one valid product line is required')
        if main._sales_payload_has_discount(p):main._require_sales_permission(user,'approve_discount')
        def reviewed_order(row):return {'total':str(row.grand_total),'shipping':str(row.shipping_total),'discount':str(row.discount_total),'customer_id':row.customer_id,'delivery_method':row.delivery_method,'lines':[{'variant_id':l.shopify_variant_id,'quantity':str(l.quantity),'unit_price':str(l.unit_price),'discount':str(l.discount_amount)} for l in row.lines]}
        previous=reviewed_order(o)
        try:
            p=loyalty_service.prepare_order(db,main._verify_sales_order_products(p),o,user.username)
            o=sales_order_service.update_draft(db,o,p,user.username,commit=False)
        except main.SalesOrderValidationError as e:raise HTTPException(422,str(e)) from None
        s.audit(db,user,'ORDER_MODIFIED',o.id,previous,{**reviewed_order(o),'channel_id':a.channel_id});db.commit();return response({'order':main._sales_order_payload(o)})
    @r.post('/api/external-sales/orders/{oid}/confirm')
    async def confirm_order(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);access.capture(db,user);a=access.order(db,user,oid)
        if not a:raise HTTPException(404,'External order not found')
        access.account(db,user,a.channel_id,True);p=await read_body(request)
        import main,sales_order_service
        main._require_sales_orders_enabled()
        o=db.query(SalesOrder).filter_by(id=oid).with_for_update().one()
        if not isinstance(p,dict) or p.get('expected_updated_at')!=o.updated_at.isoformat():raise HTTPException(409,'Order changed; reload before explicit confirmation')
        if o.order_status!='DRAFT' or o.shopify_draft_order_id:raise HTTPException(409,'Only an unlinked local draft can be confirmed here')
        if p.get('confirmation')!='CONFIRM ORDER':raise HTTPException(422,'Explicit confirmation required')
        try:
            sales_order_service.transition_order(db,o,'AWAITING_CUSTOMER_CONFIRMATION',user.username,'External Sales: explicit saved draft confirmation',commit=False)
            sales_order_service.transition_order(db,o,'CONFIRMED',user.username,'External Sales: explicit saved draft confirmation',commit=False)
        except main.SalesOrderValidationError as e:raise HTTPException(422,str(e)) from None
        s.audit(db,user,'ORDER_CONFIRMED',o.id,{'status':'DRAFT'},{'status':o.order_status});db.commit()
        return response({'order':main._sales_order_payload(o)})
    @r.get('/api/external-sales/orders')
    def orders(view:str='mine',q:str=Query('',max_length=100),channel_id:int|None=None,channel:str='',start:str='',end:str='',status:str='',payment_status:str='',fulfillment_status:str='',sort:str='newest',page:int=Query(1,ge=1,le=10000),db=Depends(get_db),user=Depends(require_user)):
        access.require(user)
        if view not in {'mine','all','payment'}:raise HTTPException(422,'Invalid order view')
        if view=='all':access.require(user,'view_all')
        query=db.query(SalesOrder,A,Channel.name,User.username).join(A,A.order_id==SalesOrder.id).join(Channel,Channel.id==A.channel_id).join(User,User.id==A.creator_id).filter(access.visible_condition(user))
        if view=='mine':query=query.filter(A.owner_id==user.id)
        if channel_id is not None:query=query.filter(A.channel_id==channel_id)
        if channel:query=query.filter(Channel.code==channel)
        if q:query=query.filter(or_(SalesOrder.internal_order_number.ilike('%'+q+'%'),SalesOrder.customer_name.ilike('%'+q+'%'),SalesOrder.whatsapp_phone.ilike('%'+q+'%')))
        if view=='payment':query=query.filter(SalesOrder.payment_status.in_(['UNPAID','PARTIALLY_PAID','PAYMENT_VERIFICATION']),SalesOrder.order_status.in_(reports.CONFIRMED))
        if start or end:
            from datetime import date,datetime,time,timedelta,timezone
            try:
                first=date.fromisoformat(start or '2000-01-01');last=date.fromisoformat(end or '2099-12-31')
            except ValueError:raise HTTPException(422,'Use valid business dates') from None
            if last<first or last.year>=9999:raise HTTPException(422,'Use an ordered business date range before year 9999')
            lower=datetime.combine(first,time.min,reports.TZ).astimezone(timezone.utc).replace(tzinfo=None)
            upper=datetime.combine(last+timedelta(days=1),time.min,reports.TZ).astimezone(timezone.utc).replace(tzinfo=None)
            query=query.filter(SalesOrder.created_at>=lower,SalesOrder.created_at<upper)
        for field,value in [(SalesOrder.order_status,status),(SalesOrder.payment_status,payment_status),(SalesOrder.fulfillment_status,fulfillment_status)]:
            if value:query=query.filter(field==value)
        sorts={'newest':SalesOrder.created_at.desc(),'oldest':SalesOrder.created_at.asc(),'value_high':SalesOrder.grand_total.desc(),'value_low':SalesOrder.grand_total.asc()}
        if sort not in sorts:raise HTTPException(422,'Invalid order sort')
        total=query.count();rows=query.order_by(sorts[sort],SalesOrder.id.desc()).offset((page-1)*25).limit(25).all()
        writable={c.id for c in access.channels(db,user,enabled=True).all()} if settings.EXTERNAL_SALES_ENABLED and __import__('staff_access').allowed(user,'external.create') else set()
        due={oid:day for oid,day in db.query(O.order_id,O.payment_date).filter(O.order_id.in_([o.id for o,a,c,n in rows] or [-1]))}
        ids=[o.id for o,a,c,n in rows];paid={i:Decimal(v) for i,v in db.query(SalesPayment.sales_order_id,func.sum(SalesPayment.amount)).filter(SalesPayment.sales_order_id.in_(ids or [-1]),SalesPayment.verification_status=='VERIFIED').group_by(SalesPayment.sales_order_id)}
        return response({'rows':[{'id':o.id,'reference':o.internal_order_number,'customer':o.customer_name,'status':o.order_status,'payment_status':o.payment_status,'fulfillment_status':o.fulfillment_status,'expected_payment_date':due[o.id].isoformat() if due.get(o.id) else None,'overdue':bool(due.get(o.id) and due[o.id]<__import__('sales_pipeline').today()),'can_submit_evidence':__import__('staff_access').allowed(user,'external.create') and settings.SALES_PAYMENT_TRACKING_ENABLED,'editable':a.channel_id in writable and o.order_status=='DRAFT' and not o.shopify_draft_order_id,'confirmed_receivable':o.order_status in reports.CONFIRMED,'channel':c,'creator':n,'creator_id':a.creator_id,'owner_id':a.owner_id,'attribution_id':a.id,'attribution_version':a.version,'total':str(o.grand_total),'verified':str(paid.get(o.id,0)),'outstanding':str(max(Decimal(0),o.grand_total-paid.get(o.id,0))),'created_at':o.created_at.isoformat()+'Z'} for o,a,c,n in rows],'total':total,'page':page,'page_size':25})
    @r.post('/api/external-sales/opportunities')
    async def opportunity(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);o=tx(db,lambda:s.create_opportunity(db,user,p,request.headers.get('Idempotency-Key')));return response({'id':o.id,'version':o.version,'data':o.data})
    @r.get('/api/external-sales/opportunities')
    def opportunities(stage:str='',channel_id:int|None=None,page:int=Query(1,ge=1,le=10000),db=Depends(get_db),user=Depends(require_user)):
        access.require(user);query=db.query(O,A,Channel.name,Customer.name).join(A,A.opportunity_id==O.id).join(Channel,Channel.id==A.channel_id).outerjoin(Customer,Customer.id==O.customer_id).filter(access.visible_condition(user))
        if stage:query=query.filter(O.data['stage'].as_string()==stage)
        if channel_id:query=query.filter(A.channel_id==channel_id)
        total=query.count();rows=query.order_by(O.id.desc()).offset((page-1)*25).limit(25).all()
        writable={c.id for c in access.channels(db,user,enabled=True).all()} if settings.EXTERNAL_SALES_ENABLED and settings.SALES_PIPELINE_ENABLED and settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED and __import__('staff_access').allowed(user,'external.create') else set()
        owners=dict(db.query(User.id,User.username).filter(User.id.in_({a.owner_id for o,a,c,name in rows} or {-1})).all())
        return response({'rows':[{'id':o.id,'can_edit':a.channel_id in writable,'owner_name':owners.get(a.owner_id),'customer_id':o.customer_id,'customer_name':name,'version':o.version,'data':o.data,'channel':c,'order_id':o.order_id,'owner_id':a.owner_id} for o,a,c,name in rows],'total':total,'page':page,'page_size':25})
    @r.post('/api/external-sales/opportunities/{oid}')
    async def opportunity_edit(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);o=db.get(O,oid)
        if not o:raise HTTPException(404,'Opportunity not found')
        s.opportunity_access(db,user,o,True)
        import multiple_opportunities
        row=tx(db,lambda:multiple_opportunities.update(db,user,o,p,request.headers.get('Idempotency-Key')));return response({'id':row.id,'version':row.version,'data':row.data})
    @r.post('/api/external-sales/orders/{oid}/payments')
    async def payment(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);access.require(user,'create');a=access.order(db,user,oid)
        if not a:raise HTTPException(404,'External order not found')
        # Existing obligations may receive evidence even when new capture is disabled.
        if not settings.SALES_PAYMENT_TRACKING_ENABLED:raise HTTPException(404,'Canonical payment tracking disabled')
        p=await read_body(request)
        import sales_payment_service as pay
        try:row,created=pay.record_payment_claim(db,oid,p,user.username,'external-payment:'+s.key(request.headers.get('Idempotency-Key')),commit=False)
        except pay.PaymentValidationError as e:raise HTTPException(e.status_code,str(e)) from None
        if created:s.audit(db,user,'PAYMENT_EVIDENCE_SUBMITTED',row.id,current={'order_id':oid,'verification_status':row.verification_status})
        db.commit();return response({'id':row.id,'status':row.verification_status,'created':created})
    @r.put('/api/external-sales/payments/{pid}/image')
    async def evidence(pid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);access.require(user,'create');payment=db.get(SalesPayment,pid)
        if not payment or not access.order(db,user,payment.sales_order_id):raise HTTPException(404,'External payment not found')
        if payment.verification_status!='PENDING':raise HTTPException(409,'Evidence may only be appended to pending claims; retain verified evidence')
        if request.headers.get('content-type','').split(';')[0] not in {'image/png','image/jpeg'}:raise HTTPException(422,'Upload JPEG or PNG payment evidence')
        raw=bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw)>12*1024*1024:raise HTTPException(413,'Payment image source exceeds 12 MB')
        from courier_images import normalize
        from starlette.concurrency import run_in_threadpool
        raw,sha,w,h=await run_in_threadpool(normalize,bytes(raw))
        db.refresh(user);access.require(user,'create');access.order(db,user,payment.sales_order_id)
        db.refresh(payment,with_for_update=True)
        if payment.verification_status!='PENDING':raise HTTPException(409,'Payment review already completed')
        old=db.query(Evidence.id).filter_by(payment_id=pid,sha256=sha).scalar()
        if old:return response({'id':old,'created':False})
        if db.query(Evidence).filter_by(payment_id=pid).count()>=5:raise HTTPException(409,'Five evidence images already stored; ask finance to review')
        image=Evidence(payment_id=pid,actor_id=user.id,mime='image/jpeg',sha256=sha,raw=raw);db.add(image);db.flush();s.audit(db,user,'PAYMENT_IMAGE_SUBMITTED',pid,current={'evidence_id':image.id});db.commit();return response({'id':image.id,'created':True})
    @r.get('/api/external-sales/evidence/{eid}')
    def image(eid:int,db=Depends(get_db),user=Depends(require_user)):
        access.require(user);image=db.get(Evidence,eid)
        if not image:raise HTTPException(404,'Evidence not found')
        payment=db.get(SalesPayment,image.payment_id);access.order(db,user,payment.sales_order_id)
        return Response(image.raw,media_type=image.mime,headers={**PRIVATE,'Content-Disposition':'inline; filename="payment-evidence.jpg"','X-Content-Type-Options':'nosniff'})
    @r.get('/api/external-sales/orders/{oid}/attribution')
    def metadata(oid:int,db=Depends(get_db),user=Depends(require_user)):
        access.require(user);a=access.order(db,user,oid)
        if not a:raise HTTPException(404,'External order not found')
        c=db.get(Channel,a.channel_id);creator=db.get(User,a.creator_id);owner=db.get(User,a.owner_id)
        return response({'id':a.id,'version':a.version,'channel_id':c.id,'channel_code':c.code,'channel_name':c.name,'account_identifier':c.account_identifier,'creator_id':a.creator_id,'creator':creator.username,'owner_id':a.owner_id,'owner':owner.username})
    @r.get('/api/external-sales/orders/{oid}/evidence')
    def evidence_list(oid:int,db=Depends(get_db),user=Depends(require_user)):
        access.require(user)
        if not access.order(db,user,oid):raise HTTPException(404,'External order not found')
        rows=db.query(Evidence.id,Evidence.payment_id,Evidence.created_at).join(SalesPayment,SalesPayment.id==Evidence.payment_id).filter(SalesPayment.sales_order_id==oid).order_by(Evidence.id.desc()).limit(100).all()
        return response({'rows':[{'id':e.id,'payment_id':e.payment_id,'url':f'/api/external-sales/evidence/{e.id}','created_at':e.created_at.isoformat()+'Z'} for e in rows]})
    @r.get('/api/external-sales/report')
    def report(request:Request,db=Depends(get_db),user=Depends(require_user)):
        result=reports.report(db,user,dict(request.query_params))
        if settings.SALES_TARGETS_ENABLED:result['targets']=targets.listing(db,user)['rows']
        return response(result)
    @r.get('/api/external-sales/export')
    def export(request:Request,db=Depends(get_db),user=Depends(require_user)):
        access.require(user,'export');value=reports.report(db,user,dict(request.query_params))
        import csv,io
        out=io.StringIO();writer=csv.writer(out);writer.writerow(['scope','name','confirmed_orders','confirmed_value_lkr','verified_collections_lkr','outstanding_lkr'])
        def safe(value):
            value=str(value)
            return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value
        for kind in ['channels','accounts','staff']:
            for row in value[kind]:writer.writerow([kind,safe(row.get('name') or row['group']),row['confirmed_orders'],row['confirmed_value'],row['verified_collections'],row['outstanding']])
        return Response(out.getvalue(),media_type='text/csv; charset=utf-8',headers={**PRIVATE,'Content-Disposition':'attachment; filename="pixiepinks-sales-report.csv"','X-Content-Type-Options':'nosniff'})
    @r.get('/api/external-sales/overview')
    def overview(db=Depends(get_db),user=Depends(require_user)):
        access.require(user);result=reports.report(db,user,{'period':'today'},internal=True)
        q=db.query(O).join(A,A.opportunity_id==O.id).filter(access.visible_condition(user));today=__import__('sales_pipeline').today()
        if settings.SALES_TARGETS_ENABLED:result['targets']=targets.listing(db,user)['rows']
        paid=db.query(SalesPayment.sales_order_id.label('oid'),func.sum(SalesPayment.amount).label('applied')).filter(SalesPayment.verification_status=='VERIFIED',SalesPayment.currency=='LKR').group_by(SalesPayment.sales_order_id).subquery()
        obligations=db.query(SalesOrder).join(A,A.order_id==SalesOrder.id).filter(access.visible_condition(user),SalesOrder.order_status.in_(reports.CONFIRMED))
        outstanding=__import__('sqlalchemy').case((SalesOrder.grand_total>func.coalesce(paid.c.applied,0),SalesOrder.grand_total-func.coalesce(paid.c.applied,0)),else_=0)
        ob=obligations.outerjoin(paid,paid.c.oid==SalesOrder.id).with_entities(func.sum(__import__('sqlalchemy').case((outstanding>0,1),else_=0)),func.sum(outstanding),func.sum(__import__('sqlalchemy').case((SalesOrder.order_status=='CONFIRMED',1),else_=0))).one()
        result['draft_orders']=db.query(SalesOrder).join(A,A.order_id==SalesOrder.id).filter(access.visible_condition(user),SalesOrder.order_status=='DRAFT').count()
        result['obligations']={'payment_pending_orders':int(ob[0] or 0),'current_outstanding':str(ob[1] or 0),'awaiting_processing':int(ob[2] or 0)}
        result['commitments']={'future_buyers':q.filter(O.data['stage'].as_string()=='FUTURE').count(),'future_estimated':str(q.with_entities(func.coalesce(func.sum(O.estimated),0)).filter(O.data['stage'].as_string()=='FUTURE').scalar()),'overdue':q.filter(O.payment_date<today,O.data['stage'].as_string()=='PAYMENT').count()}
        return response(result)
    @r.get('/api/external-sales/targets')
    def target_list(page:int=Query(1,ge=1,le=10000),db=Depends(get_db),user=Depends(require_user)):return response(targets.listing(db,user,page))
    @r.post('/api/external-sales/targets')
    async def target_create(request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);return response(tx(db,lambda:targets.data(targets.save(db,user,p))))
    @r.put('/api/external-sales/targets/{tid}')
    async def target_edit(tid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);p=await read_body(request);return response(tx(db,lambda:targets.data(targets.save(db,user,p,tid))))
    return r
