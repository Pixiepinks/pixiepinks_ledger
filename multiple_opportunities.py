"""Independent opportunities with conversation-scoped visibility and durable explicit intent."""
from datetime import datetime,date
from decimal import Decimal
from fastapi import HTTPException
from models import Lead,User,Customer,SalesOrder,WhatsAppConversation as C
from sales_pipeline_models import SalesOpportunity as O,SalesPipelineEvent as E
from settings import settings
import conversation_access as access
import sales_pipeline as s
import customer_lifecycle as lifecycle


def enabled():return settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED and settings.SALES_PIPELINE_ENABLED

def managed(o):return enabled() and bool(o.independent)

def lock(db,u,cid):
    s.authorize(u)
    if not enabled():raise HTTPException(404,'Multiple opportunities disabled')
    c=db.query(C).filter_by(id=cid).populate_existing().with_for_update().one_or_none()
    if not c:raise HTTPException(404,'Conversation not found')
    access.require_visible(db,u,cid);s.manageable(db,u,c);return c

def request_event(db,u,key,p):
    if not isinstance(key,str) or not 1<=len(key)<=80:raise HTTPException(422,'Idempotency key required')
    prior=db.query(E).filter_by(key=key).one_or_none()
    if prior and (prior.actor_id!=u.id or prior.current.get('_lifecycle_request')!=p):raise HTTPException(409,'Request key already used')
    return prior

def freeze(db,o,actor):
    if o.independent:return
    if not o.order_id and db.get(Lead,o.lead_id).status in {'PAID','ORDER_CONFIRMED','DISPATCHED','DELIVERED'}:
        raise HTTPException(409,'Review the historical order association before replacing this conversation selection')
    old=dict(o.data);o.data={**old,'stage':s.stage(o,db.get(Lead,o.lead_id)),'independent_since':datetime.utcnow().isoformat(),'stage_since':old.get('stage_since')};o.independent=1
    o.assigned_user_id=db.get(C,o.conversation_id).assigned_to_user_id;o.channel='WHATSAPP'
    if o.order_id:
        order=db.get(SalesOrder,o.order_id);o.customer_id=order.customer_id if order else None
    o.version+=1
    db.add(E(opportunity_id=o.id,actor_id=actor,previous=old,current={**o.data,'action':'INDEPENDENT_OPPORTUNITY_ADOPTED'},key='adopt:'+__import__('uuid').uuid4().hex))

def create(db,u,cid,p,key):
    c=lock(db,u,cid)
    if not isinstance(p,dict) or set(p)-{'product','estimated','customer_id','assigned_user_id','channel'}:raise HTTPException(422,'Only opportunity fields accepted')
    request={'action':'NEW','conversation_id':cid,'payload':p};prior=request_event(db,u,key,request)
    if prior:return db.get(O,prior.opportunity_id)
    customer=None
    if p.get('customer_id') is not None:
        # Explicit registered-customer selection through the existing purchaser check.
        import customer_registration as registry
        customer=registry.association(db,p['customer_id'],c.phone_number)
    if customer is None and 'customer_id' not in p:
        prior_ids={v.customer_id for v in db.query(SalesOrder).filter_by(crm_conversation_id=cid) if v.customer_id}
        if len(prior_ids)==1:
            import customer_registration as registry
            customer=registry.association(db,next(iter(prior_ids)),c.phone_number)
    owner=p.get('assigned_user_id',c.assigned_to_user_id)
    if owner!=c.assigned_to_user_id:
        if u.role!='ADMIN':raise HTTPException(403,'Administrator assignment required')
        target=db.get(User,owner)
        if not target or not access.permissions(db,target,c)['can_manage']:raise HTTPException(409,'Assignee must already manage this conversation')
    if not isinstance(p.get('product',''),str) or len(p.get('product',''))>255:raise HTTPException(422,'Product description too long')
    if p.get('channel','WHATSAPP')!='WHATSAPP':raise HTTPException(422,'Conversation opportunities use WHATSAPP; orders retain actual sales channel')
    lead=db.query(Lead).filter_by(whatsapp_conversation_id=cid).one_or_none()
    if not lead:raise HTTPException(409,'Link/classify the existing inquiry first')
    current=db.query(O).filter_by(active_conversation_id=cid).one_or_none()
    if current:freeze(db,current,u.id);current.active_conversation_id=None;db.flush()
    now=datetime.utcnow();o=O(conversation_id=cid,active_conversation_id=cid,lead_id=lead.id,customer_id=customer.id if customer else None,assigned_user_id=owner,independent=1,channel='WHATSAPP',created_at=now,updated_at=now,version=0,data={'stage':'NEW','lead_status':'NEW','product':p.get('product',''),'estimated':s.money(p.get('estimated')),'priority':'MEDIUM','precision':'UNKNOWN','stage_since':now.isoformat()})
    o.estimated=Decimal(o.data['estimated']) if o.data['estimated'] is not None else None
    db.add(o);db.flush();db.add(E(opportunity_id=o.id,actor_id=u.id,previous={},current={**o.data,'_lifecycle_request':request},key=key));return o

def select(db,u,cid,oid,key):
    c=lock(db,u,cid);request={'action':'SELECT','conversation_id':cid,'opportunity_id':oid};prior=request_event(db,u,key,request)
    if prior:return db.get(O,prior.opportunity_id)
    target=s.scope(db,u).filter(O.id==oid,O.conversation_id==cid).one_or_none()
    if not target:raise HTTPException(404,'Opportunity not found')
    current=db.query(O).filter_by(active_conversation_id=cid).one_or_none()
    if current and current.id!=oid:freeze(db,current,u.id);current.active_conversation_id=None;db.flush()
    freeze(db,target,u.id);target.active_conversation_id=cid
    db.add(E(opportunity_id=oid,actor_id=u.id,previous={},current={'selection':oid,'_lifecycle_request':request},key=key));return target

def update(db,u,o,p,key):
    if o.conversation_id is None:
        customer_access(u,o)
    else:lock(db,u,o.conversation_id)
    if not isinstance(p,dict) or set(p)-set(s.FIELDS)-{'version'}:raise HTTPException(422,'Unsupported opportunity fields')
    request={'action':'EDIT','opportunity_id':o.id,'payload':p};prior=request_event(db,u,key,request)
    if prior:return o
    db.refresh(o,with_for_update=True)
    if type(p.get('version')) is not int or p['version']!=o.version:raise HTTPException(409,'Opportunity changed; refresh')
    old=dict(o.data);d={**old,**{k:v for k,v in p.items() if k!='version'}}
    if not isinstance(d.get('stage'),str) or d.get('stage') not in s.CANONICAL:raise HTTPException(422,'Invalid stage')
    if d.get('order_id')!=old.get('order_id'):raise HTTPException(409,'Use existing reviewed order association')
    if old.get('closed_at') and d.get('stage')!=old.get('stage'):raise HTTPException(409,'Closed opportunity is historical; create a new opportunity')
    if not isinstance(d.get('priority'),str) or d.get('priority') not in {'LOW','MEDIUM','HIGH'}:raise HTTPException(422,'Invalid priority')
    for k in ['product','note','closed_reason']:
        if d.get(k) is not None and (not isinstance(d[k],str) or len(d[k])>(2000 if k=='note' else 255)):raise HTTPException(422,'Invalid opportunity text')
    for k in ['payment_date','purchase_date','followup_date','range_start','range_end']:d[k]=s.parsed_date(d.get(k))
    for k in ['estimated','agreed']:d[k]=s.money(d.get(k))
    if d.get('precision') not in {'UNKNOWN','EXACT','RANGE'}:raise HTTPException(422,'Invalid date precision')
    if d['precision']=='UNKNOWN':d['payment_date']=d['purchase_date']=None
    if d['precision']=='RANGE':
        if not d.get('range_start') or not d.get('range_end') or d['range_start']>d['range_end']:raise HTTPException(422,'Valid range required')
        d['payment_date']=d['purchase_date']=None
    if d['precision']=='EXACT' and ((d['stage']=='PAYMENT' and not d.get('payment_date')) or (d['stage']=='FUTURE' and not d.get('purchase_date'))):raise HTTPException(422,'Exact commitment date required')
    if d['stage']=='CONFIRMED':
        order=db.get(SalesOrder,o.order_id) if o.order_id else None
        verified,error=lifecycle.purchase(db,order) if order else (None,'NO_ORDER')
        if error or verified['net']<=0:raise HTTPException(409,'Won requires an associated verified qualifying paid order')
    now=datetime.utcnow()
    if d['stage']!=old.get('stage'):d['stage_since']=now.isoformat()
    if d['stage'] in {'CLOSED','CONFIRMED'}:
        d['closed_at']=old.get('closed_at') or now.isoformat();d['closed_reason']=d.get('closed_reason') or ('Verified paid order' if d['stage']=='CONFIRMED' else 'Staff closed opportunity')
    o.data=d;o.version+=1;o.updated_at=now
    for k in ['payment_date','purchase_date','followup_date']:setattr(o,k,date.fromisoformat(d[k]) if d.get(k) else None)
    for k in ['estimated','agreed']:setattr(o,k,Decimal(d[k]) if d.get(k) else None)
    db.add(E(opportunity_id=o.id,actor_id=u.id,previous=old,current={**d,'_lifecycle_request':request},key=key));db.flush();return o

def customer_access(u,o=None):
    if o is not None and o.channel=='EXTERNAL':
        from sqlalchemy.orm import object_session
        from external_sales_service import opportunity_access
        opportunity_access(object_session(o),u,o,True)
        return
    s.authorize(u)
    from staff_access import allowed
    if not enabled():raise HTTPException(404,'Multiple opportunities disabled')
    if not allowed(u,'customers') or (o and u.role!='ADMIN' and o.assigned_user_id!=u.id):raise HTTPException(403,'Assigned customer manager required')

def create_customer(db,u,cid,p,key):
    customer_access(u)
    c=db.query(Customer).filter_by(id=cid).with_for_update().one_or_none()
    if not c:raise HTTPException(404,'Registered customer not found')
    if not isinstance(p,dict) or set(p)-{'product','estimated','channel'}:raise HTTPException(422,'Only opportunity fields accepted')
    req={'action':'CUSTOMER_NEW','customer_id':cid,'payload':p};prior=request_event(db,u,key,req)
    if prior:return db.get(O,prior.opportunity_id)
    if not isinstance(p.get('product',''),str) or len(p.get('product',''))>255:raise HTTPException(422,'Product description too long')
    if p.get('channel','CRM') not in {'CRM','ONLINE','POS'}:raise HTTPException(422,'Invalid opportunity channel')
    now=datetime.utcnow();estimated=s.money(p.get('estimated'));o=O(customer_id=cid,assigned_user_id=u.id,independent=1,channel=p.get('channel','CRM'),version=0,created_at=now,updated_at=now,estimated=Decimal(estimated) if estimated else None,data={'stage':'NEW','product':p.get('product',''),'estimated':estimated,'priority':'MEDIUM','precision':'UNKNOWN','stage_since':now.isoformat()})
    db.add(o);db.flush();db.add(E(opportunity_id=o.id,actor_id=u.id,previous={},current={**o.data,'_lifecycle_request':req},key=key));return o

def customer_order_evidence(db,u,oid,order_id):
    customer_access(u)
    if u.role!='ADMIN':raise HTTPException(403,'Administrator order review required')
    o=db.get(O,oid);order=db.get(SalesOrder,order_id)
    if not o or o.conversation_id is not None or not o.independent:raise HTTPException(409,'Use existing conversation Order Reconciliation')
    if not order or order.customer_id!=o.customer_id:raise HTTPException(409,'Exact registered purchaser identity required')
    if o.data.get('stage')=='CLOSED':raise HTTPException(409,'Closed opportunity cannot be reopened by association')
    if o.order_id and o.order_id!=order_id:raise HTTPException(409,'Existing order association is immutable')
    if db.query(O).filter(O.order_id==order_id,O.id!=oid).first():raise HTTPException(409,'Order already belongs to another opportunity')
    data,error=lifecycle.purchase(db,order)
    if error or data['net']<=0:raise HTTPException(409,'Verified qualifying existing order required')
    from sales_pipeline_reconciliation import digest
    evidence={'opportunity_id':oid,'version':o.version,'customer_id':o.customer_id,'order_id':order_id,'order_updated_at':order.updated_at.isoformat(),'paid':str(data['paid']),'net':str(data['net']),'refunded':str(data['refunded']),'shopify_order_id':order.shopify_order_id,'action':'ASSOCIATE_EXISTING_ORDER_ONLY'}
    return {**evidence,'digest':digest(evidence)}

def associate_customer_order(db,u,oid,order_id,p,key):
    customer_access(u)
    if u.role!='ADMIN':raise HTTPException(403,'Administrator required')
    if not isinstance(p,dict) or set(p)!={'digest','version','reason','confirmed'} or p['confirmed'] is not True or not isinstance(p['reason'],str) or not 1<=len(p['reason'].strip())<=500:raise HTTPException(422,'Explicit evidence review and reason required')
    request={'action':'CUSTOMER_ORDER_ASSOCIATED','opportunity_id':oid,'order_id':order_id,'payload':p};prior=request_event(db,u,key,request)
    if prior:return db.get(O,oid)
    o=db.query(O).filter_by(id=oid).populate_existing().with_for_update().one_or_none()
    order=db.query(SalesOrder).filter_by(id=order_id).populate_existing().with_for_update().one_or_none()
    if not o or not order:raise HTTPException(404,'Record unavailable')
    from models import SalesPayment
    db.query(SalesPayment).filter_by(sales_order_id=order_id).populate_existing().with_for_update().all()
    evidence=customer_order_evidence(db,u,oid,order_id)
    if type(p['version']) is not int or p['version']!=o.version or p['digest']!=evidence['digest']:raise HTTPException(409,'Evidence changed; review again')
    old=dict(o.data);o.order_id=order_id;o.data={**old,'order_id':order_id,'stage':'CONFIRMED','closed_at':datetime.utcnow().isoformat(),'closed_reason':'Reviewed verified existing order','stage_since':datetime.utcnow().isoformat()};o.version+=1
    db.add(E(opportunity_id=oid,actor_id=u.id,previous=old,current={**o.data,'_lifecycle_request':request},key=key));db.flush();return o
