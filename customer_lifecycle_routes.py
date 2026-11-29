from fastapi import APIRouter,Depends,Request,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError,OperationalError
from models import User,Customer,SalesOrder
from sales_pipeline_models import SalesOpportunity as O,CustomerLifecycleEvent as E,CustomerLifecyclePolicy as P
from settings import settings
import staff_access
import conversation_access as access
import customer_lifecycle as service
import customer_lifecycle_views as views
import multiple_opportunities as multi
import sales_pipeline as pipeline
from learning_routes import read_body

def build_router(get_db,require_user,csrf,token,templates):
    r=APIRouter()
    def feature():
        if not settings.CUSTOMER_LIFECYCLE_ENABLED:raise HTTPException(404,'Customer lifecycle disabled')
    def admin(u):
        feature()
        if not u.is_active or u.role!='ADMIN':raise HTTPException(403,'Administrator required')
    def response(v):return JSONResponse(v,headers={'Cache-Control':'private, no-store'})
    @r.get('/crm/customer-lifecycle')
    def page(request:Request,user=Depends(require_user)):
        feature()
        if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer permission required')
        return templates.TemplateResponse('customer_lifecycle.html',{'request':request,'user':user,'page_title':'Customer Intelligence','workspace_default':'overview' if user.role=='ADMIN' and settings.CUSTOMER_LIFECYCLE_REPORTING_ENABLED else 'customers','csrf_token':token(request)})
    @r.get('/api/customer-lifecycle/directory')
    def directory(q:str='',classification:str='',segment:str='',membership:str='',sort:str='name',page:int=1,db=Depends(get_db),user=Depends(require_user)):
        if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer permission required')
        from customer_workspace import directory as listing
        return response(listing(db,user,q,classification,segment,membership,sort,page))
    @r.get('/api/customer-lifecycle/workspace-opportunities')
    def workspace_opportunities(customer_id:int=0,staff:str='',channel:str='',status:str='',classification:str='',page:int=1,db=Depends(get_db),user=Depends(require_user)):
        feature()
        if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer permission required')
        if not settings.SALES_PIPELINE_ENABLED:raise HTTPException(404,'Sales Pipeline disabled')
        if page<1 or page>10000 or channel not in {'','CRM','ONLINE','POS','WHATSAPP'} or status not in {'','ACTIVE','HISTORY',*pipeline.LABELS} or classification not in {'','NEW','PAID','REPEAT'}:raise HTTPException(422,'Invalid opportunity filter')
        scoped=pipeline.scope(db,user)
        from opportunity_identity import customer_opportunities
        rows=customer_opportunities(db,scoped,customer_id) if customer_id else scoped.order_by(O.id.desc()).limit(1001).all()
        if len(rows)>1000:raise HTTPException(422,'Choose a customer to narrow opportunity results (1,000-row limit)')
        cards=pipeline.batch(db,rows);cache={}
        for c in cards:
            cid=c.get('customer_id')
            if cid and cid not in cache:cache[cid]=db.get(Customer,cid).name
            c['customer_name']=cache.get(cid,'Unregistered conversation')
        cards=[c for c in cards if (not staff or str(c.get('assigned_id'))==staff) and (not channel or c.get('channel')==channel) and (not classification or c.get('lifecycle',{}).get('classification')==classification) and (not status or (c['stage'] not in {'CLOSED','CONFIRMED'} if status=='ACTIVE' else c['stage'] in {'CLOSED','CONFIRMED'} if status=='HISTORY' else c['stage']==status))]
        return response({'rows':cards[(page-1)*20:page*20],'total':len(cards),'page':page,'has_next':page*20<len(cards),'staff':[{'id':u.id,'name':u.username} for u in db.query(User).order_by(User.username) if user.role=='ADMIN' or u.id==user.id]})
    @r.get('/api/customer-lifecycle/customers/{cid}')
    def customer(cid:int,db=Depends(get_db),user=Depends(require_user)):
        feature()
        if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer management required')
        value=service.projection(db,cid)
        c=db.get(Customer,cid)
        value['customer']={'id':c.id,'name':c.name,'phone':__import__('customer_registration').phone(c.phone),'registered_at':c.registered_at.isoformat() if c.registered_at else None}
        from opportunity_identity import customer_opportunities
        opportunities=customer_opportunities(db,pipeline.scope(db,user),cid) if settings.SALES_PIPELINE_ENABLED else []
        value['opportunities']=pipeline.batch(db,opportunities)
        value['opportunity_summary']={k:sum((v['stage'] not in {'CLOSED','CONFIRMED'}) if k=='active' else v.get('won',False) if k=='won' else v['stage']=='CLOSED' for v in value['opportunities']) for k in ['active','won','lost']}
        if staff_access.allowed(user,'loyalty.members.view'):
            from loyalty_models import LoyaltyMember
            member=db.query(LoyaltyMember).filter_by(customer_id=cid).one_or_none()
            value['loyalty']={'membership_id':member.membership_id,'status':member.status,'lifetime_savings':str(member.lifetime_savings),'points_available':False} if member else {'status':'NOT_ENROLLED','points_available':False}
        value['activity']=[{'at':e.created_at.isoformat(),'action':e.action,'actor_id':e.actor_id} for e in db.query(E).filter_by(customer_id=cid).order_by(E.id.desc()).limit(50)]
        from sales_pipeline_models import SalesPipelineEvent
        value['activity'] += [{'at':e.created_at.isoformat(),'action':e.current.get('action') or 'OPPORTUNITY_CHANGED','actor_id':e.actor_id} for e in db.query(SalesPipelineEvent).filter(SalesPipelineEvent.opportunity_id.in_([o.id for o in opportunities] or [-1])).order_by(SalesPipelineEvent.id.desc()).limit(50)]
        value['activity'].sort(key=lambda v:v['at'],reverse=True)
        value['purchase_history']=[{'order_id':o.id,'reference':o.internal_order_number,'date':o.created_at.isoformat(),'channel':o.sales_channel or 'CRM','net':str(o.grand_total),'payment_status':o.payment_status,'delivery_status':o.fulfillment_status,'product':'; '.join(v.product_name_snapshot+(' / '+v.variant_name_snapshot if v.variant_name_snapshot else '') for v in o.lines)} for o in db.query(SalesOrder).filter_by(customer_id=cid).order_by(SalesOrder.created_at.desc(),SalesOrder.id.desc()).limit(100)]
        # Order access follows existing sales-order permission; do not widen it.
        if not staff_access.allowed(user,'sales_orders'):
            value.pop('orders',None);value.pop('purchase_history',None)
        return response(value)
    @r.get('/crm/sales-pipeline/api/conversations/{cid}/opportunities')
    def opportunities(cid:int,db=Depends(get_db),user=Depends(require_user)):
        pipeline.authorize(user)
        if not multi.enabled():raise HTTPException(404,'Multiple opportunities disabled')
        c=access.require_visible(db,user,cid);return response(views.conversation(db,user,c))
    @r.post('/crm/sales-pipeline/api/conversations/{cid}/select/{oid}')
    async def select(cid:int,oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request)
        try:o=multi.select(db,user,cid,oid,request.headers.get('Idempotency-Key',''));db.commit();return response({'selected_id':o.id})
        except (IntegrityError,OperationalError):db.rollback();raise HTTPException(409,'Concurrent selection; refresh') from None
    @r.post('/api/customer-lifecycle/customers/{cid}/opportunities')
    async def customer_opportunity(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);payload=await read_body(request)
        try:
            o=multi.create_customer(db,user,cid,payload,request.headers.get('Idempotency-Key',''));db.commit();return response({'opportunity':pipeline.batch(db,[o])[0]})
        except (IntegrityError,OperationalError):db.rollback();raise HTTPException(409,'Concurrent opportunity request; inspect original key') from None
    @r.get('/api/customer-lifecycle/opportunities/{oid}/order/{order_id}')
    def association_evidence(oid:int,order_id:int,db=Depends(get_db),user=Depends(require_user)):
        return response(multi.customer_order_evidence(db,user,oid,order_id))
    @r.post('/api/customer-lifecycle/opportunities/{oid}/order/{order_id}')
    async def association(oid:int,order_id:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        csrf(request);payload=await read_body(request)
        try:o=multi.associate_customer_order(db,user,oid,order_id,payload,request.headers.get('Idempotency-Key',''));db.commit();return response({'opportunity_id':o.id,'order_id':o.order_id})
        except (IntegrityError,OperationalError):db.rollback();raise HTTPException(409,'Concurrent association; review evidence again') from None
    @r.get('/crm/sales-pipeline/api/opportunity-requests/{key}')
    def recover(key:str,db=Depends(get_db),user=Depends(require_user)):
        pipeline.authorize(user)
        from sales_pipeline_models import SalesPipelineEvent
        event=db.query(SalesPipelineEvent).filter_by(key=key,actor_id=user.id).one_or_none()
        o=pipeline.scope(db,user).filter(O.id==event.opportunity_id).one_or_none() if event else None
        if not o:raise HTTPException(404,'No visible completed request')
        return response({'opportunity_id':o.id})
    @r.post('/api/customer-lifecycle/customers/{cid}/review')
    async def review_customer(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);csrf(request);payload=await read_body(request)
        try:value=service.review_snapshot(db,user,cid,payload,request.headers.get('Idempotency-Key',''));db.commit();return response(value)
        except (IntegrityError,OperationalError):db.rollback();raise HTTPException(409,'Concurrent review; inspect original intent') from None
    @r.get('/api/customer-lifecycle/admin')
    def config(db=Depends(get_db),user=Depends(require_user)):
        admin(user);row=db.get(P,1)
        return response({'version':row.version if row else 0,'criteria':service.policy(db),'audit':[{'id':v.id,'action':v.action,'actor_id':v.actor_id,'at':v.created_at.isoformat(),'detail':v.detail} for v in db.query(E).order_by(E.id.desc()).limit(50)]})
    @r.post('/api/customer-lifecycle/admin')
    async def configure(request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);csrf(request);p=await read_body(request)
        try:value=service.update_policy(db,user,p,request.headers.get('Idempotency-Key',''));db.commit();return response(value)
        except (IntegrityError,OperationalError):db.rollback();raise HTTPException(409,'Concurrent configuration; refresh') from None
    @r.get('/api/customer-lifecycle/report')
    def report(db=Depends(get_db),user=Depends(require_user)):
        admin(user)
        if not settings.CUSTOMER_LIFECYCLE_REPORTING_ENABLED:raise HTTPException(404,'Lifecycle reporting disabled')
        values=[service.projection(db,cid) for cid, in db.query(Customer.id)]
        orders={v.get('key') or ('shopify:'+v['shopify_order_id'] if v.get('shopify_order_id') else 'crm:'+str(v['order_id'])):v for c in values for v in c['orders']}
        from decimal import Decimal
        net=sum((Decimal(o['net']) for o in orders.values()),Decimal(0));count=len(orders)
        rows=pipeline.scope(db,user).all();cards=pipeline.batch(db,rows);won=[v for v in cards if v.get('won')];closed=[v for v in cards if v['stage']=='CLOSED']
        staff={}
        for v in cards:
            key=str(v['assigned_id']);d=staff.setdefault(key,{'opportunities':0,'won':0});d['opportunities']+=1;d['won']+=bool(v.get('won'))
        for row in staff.values():row['conversion_rate']=row['won']/row['opportunities'] if row['opportunities'] else None
        durations=[]
        from datetime import datetime
        for v in won+closed:
            if v.get('closed_at') and v.get('created_at'):
                end=datetime.fromisoformat(v['closed_at']);start=datetime.fromisoformat(v['created_at']);
                if end.tzinfo is None:end=end.replace(tzinfo=__import__('datetime').timezone.utc)
                if start.tzinfo is None:start=start.replace(tzinfo=__import__('datetime').timezone.utc)
                durations.append(max(0,(end-start).total_seconds()))
        from customer_workspace import reporting_metadata
        metadata=reporting_metadata(db,values,cards)
        return response({**metadata,'period':'All recorded history; no inferred historical customer classifications','customers':len(values),'classifications':{k:sum(v['classification']==k for v in values) for k in ['NEW','PAID','REPEAT']},'segments':{k:sum(k in v['segments'] for v in values) for k in ['LOYAL','VIP']},'unique_orders':count,'net_sales':str(net),'average_order_value':str(net/count) if count else None,'repeat_purchase_rate':sum(v['qualifying_count']>1 for v in values)/sum(v['qualifying_count']>0 for v in values) if any(v['qualifying_count'] for v in values) else None,'historical_revenue':{k:str(sum((Decimal(o['net']) for o in orders.values() if o['historical_classification']==k),Decimal(0))) for k in ['FIRST_PURCHASE','RETURNING','UNKNOWN']},'opportunities':{'total':len(cards),'active':sum(v['stage'] not in {'CLOSED','CONFIRMED'} for v in cards),'won':len(won),'lost':len(closed),'confirmed_not_qualifying':sum(v['stage']=='CONFIRMED' and not v.get('won') for v in cards),'awaiting_payment':sum(v['stage']=='PAYMENT' for v in cards),'conversion_rate':len(won)/len(cards) if cards else None,'staff':staff,'average_closing_seconds':sum(durations)/len(durations) if durations else None,'closing_duration_known_count':len(durations),'pipeline_value_lkr':str(sum((__import__('decimal').Decimal(v.get('estimated') or 0) for v in cards if v['stage'] not in {'CLOSED','CONFIRMED'}),__import__('decimal').Decimal(0)))},'local_evidence_only':True})
    return r
