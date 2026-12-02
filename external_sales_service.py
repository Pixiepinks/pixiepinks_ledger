"""Prospective capture through canonical customer/order/payment/opportunity services."""
import hashlib,json,re
from datetime import datetime,date,timedelta
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import func
from external_sales_models import SalesChannelAccount as Channel,SalesChannelStaff as Assignment,SalesAttribution as Attribution,SalesTarget as Target,ExternalSalesEvent as Event
from models import Customer,User,SalesOrder
from sales_pipeline_models import SalesOpportunity as Opportunity,SalesPipelineEvent
from settings import settings
import external_sales_access as access
import sales_pipeline as pipeline

CODES={'WA_API','POS','WA_BUSINESS','WEBSITE','FACEBOOK','INSTAGRAM','PHONE','WHOLESALE','CORPORATE','MARKETPLACE','OTHER'}
PALETTE={'#b71d66','#2563eb','#7c3aed','#c2410c','#15803d','#be185d'}

def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()
def audit(db,u,action,entity,previous=None,current=None,reason=None):db.add(Event(actor_id=u.id if u else None,action=action,entity=str(entity),previous=previous or {},current=current or {},reason=reason))
def bounded(v,n=255,required=False):
    if not isinstance(v,str) or len(v)>n or (required and not v.strip()):raise HTTPException(422,'Invalid text field')
    return v.strip()
def key(v):
    if not isinstance(v,str) or not 1<=len(v)<=80:raise HTTPException(422,'Idempotency-Key required (max 80 characters)')
    return v

def channel_data(c):return {k:getattr(c,k) for k in ['id','code','name','account_identifier','contact_number','outlet','icon','colour','enabled','sequence','version']}
def configure(db,u,p,cid=None):
    access.require(u,admin=True)
    if not isinstance(p,dict) or set(p)-{'code','name','account_identifier','contact_number','outlet','icon','colour','enabled','sequence','version','reason'}:raise HTTPException(422,'Invalid channel fields')
    why=bounded(p.get('reason',''),500,True)
    c=db.query(Channel).filter_by(id=cid).with_for_update().one_or_none() if cid else None
    if cid and not c:raise HTTPException(404,'Channel not found')
    if c and (type(p.get('version')) is not int or p.get('version')!=c.version):raise HTTPException(409,'Channel changed; refresh')
    before=channel_data(c) if c else {}
    values={**before,**p};code=values.get('code')
    if code not in CODES:raise HTTPException(422,'Configure an external channel; existing API/POS integrations are independent')
    if c and (code!=c.code or values.get('account_identifier')!=c.account_identifier):raise HTTPException(409,'Channel identity is immutable; configure a separate account')
    if type(values.get('enabled',False)) is not bool:raise HTTPException(422,'Enabled must be boolean')
    if values.get('colour','#b71d66') not in PALETTE:raise HTTPException(422,'Choose an accessible palette colour')
    seq=values.get('sequence',0)
    if type(seq) is not int or not 0<=seq<=10000:raise HTTPException(422,'Invalid display sequence')
    if not c:c=Channel(code=code);db.add(c)
    for name,length in [('name',120),('account_identifier',120),('outlet',120),('icon',24)]:setattr(c,name,bounded(values.get(name,'store' if name=='icon' else ''),length,name in {'name','account_identifier'}))
    phone=values.get('contact_number')
    if phone:
        from customer_registration import phone as normalized
        phone=normalized(phone)
        if not phone:raise HTTPException(422,'Invalid channel contact number')
    c.contact_number=phone or None;c.colour=values.get('colour','#b71d66');c.sequence=seq
    c.enabled=values.get('enabled',False)
    if c.enabled and not c.activated_at:c.activated_at=datetime.utcnow()
    c.version=(c.version or 0)+1;db.flush();audit(db,u,'CHANNEL_CONFIGURED',c.id,before,channel_data(c),why);return c

def assign(db,u,cid,p):
    access.require(u,admin=True);c=db.query(Channel).filter_by(id=cid).with_for_update().one_or_none()
    if not c:raise HTTPException(404,'Channel not found')
    if not isinstance(p,dict) or set(p)!={'user_id','active','reason'} or type(p['user_id']) is not int or type(p['active']) is not bool:raise HTTPException(422,'Staff, active and reason required')
    why=bounded(p['reason'],500,True);staff=db.get(User,p['user_id'])
    if not staff or not staff.is_active:raise HTTPException(422,'Select an existing active staff account')
    row=db.get(Assignment,(cid,staff.id));before={'active':row.active} if row else {}
    if not row:row=Assignment(channel_id=cid,user_id=staff.id);db.add(row)
    row.active=p['active'];audit(db,u,'CHANNEL_STAFF_ASSIGNED',f'{cid}:{staff.id}',before,{'active':row.active},why);return row

def recovery(db,u,request_key,p):
    request_key=key(request_key);prior=db.query(Attribution).filter_by(request_key='external:'+request_key).one_or_none()
    if prior:
        if prior.creator_id!=u.id or prior.request_hash!=digest(p):raise HTTPException(409,'Action key belongs to a different submission')
        return prior

def attribution(db,u,c,request_key,p,**entity):
    a=Attribution(channel_id=c.id,creator_id=u.id,owner_id=u.id,request_key='external:'+key(request_key),request_hash=digest(p),**entity);db.add(a);db.flush();return a

def create_order(db,u,p,request_key):
    access.require(u,'create',creation=True)
    if not isinstance(p,dict) or set(p)-{'channel_id','order','opportunity_id','opportunity_version','confirm'}:raise HTTPException(422,'Channel and canonical order payload required')
    if type(p.get('confirm',False)) is not bool:raise HTTPException(422,'Confirm must be boolean')
    c=access.account(db,u,p.get('channel_id'),True)
    if c.code in {'WA_API','POS'}:raise HTTPException(409,'Use the established API Inbox or POS entry workflow for this channel type')
    prior=recovery(db,u,request_key,p)
    if prior:
        access.order(db,u,prior.order_id);return db.get(SalesOrder,prior.order_id),False
    body=p.get('order')
    if not isinstance(body,dict) or body.get('crm_conversation_id') or body.get('crm_lead_id') or body.get('sales_channel') or not body.get('customer_id'):raise HTTPException(422,'Explicit registered purchaser required; no synthetic Inbox or client attribution')
    o=None
    if p.get('opportunity_id'):
        a=db.query(Attribution).filter_by(opportunity_id=p['opportunity_id']).filter(access.visible_condition(u)).one_or_none()
        o=db.query(Opportunity).filter_by(id=p['opportunity_id']).with_for_update().one_or_none() if a else None
        if not o or a.channel_id!=c.id or o.customer_id!=body['customer_id']:raise HTTPException(409,'Exact opportunity/customer/channel identity required')
        if o.version!=p.get('opportunity_version') or o.data.get('stage') in {'CLOSED','CONFIRMED'}:raise HTTPException(409,'Opportunity changed or closed')
        if o.order_id:raise HTTPException(409,'Opportunity already has a canonical order; open that order')
    if not isinstance(body.get('lines'),list) or not body['lines']:raise HTTPException(422,'At least one valid product line is required')
    import main
    import loyalty_service
    from sales_order_service import create_draft
    if main._sales_payload_has_discount(body):main._require_sales_permission(u,'approve_discount')
    body=main._verify_sales_order_products(body);body=loyalty_service.prepare_order(db,body,actor=u.username)
    db.refresh(u);access.require(u,'create',creation=True)
    row,created=create_draft(db,body,u.username,'external:'+key(request_key),commit=False)
    if not created:raise HTTPException(409,'Canonical order exists without this reviewed attribution; administrator review required')
    row.sales_channel='EXTERNAL'
    if p.get('confirm'):
        from sales_order_service import transition_order
        transition_order(db,row,'AWAITING_CUSTOMER_CONFIRMATION',u.username,'External Sales: explicit initial confirmation',commit=False)
        transition_order(db,row,'CONFIRMED',u.username,'External Sales: explicit initial confirmation',commit=False)
    a=attribution(db,u,c,request_key,p,order_id=row.id)
    if o:
        old=dict(o.data);o.order_id=row.id;o.data={**old,'order_id':row.id};o.version+=1
        db.add(SalesPipelineEvent(opportunity_id=o.id,actor_id=u.id,previous=old,current=o.data,key='external-link:'+request_key))
    audit(db,u,'ORDER_CREATED',row.id,current={'attribution_id':a.id,'channel_id':c.id,'creator_id':u.id,'opportunity_id':o.id if o else None});db.flush();return row,True

def create_opportunity(db,u,p,request_key):
    access.require(u,'create',creation=True)
    if not settings.SALES_PIPELINE_ENABLED or not settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED:raise HTTPException(404,'Existing multiple-opportunity pipeline must be enabled')
    if not isinstance(p,dict) or set(p)-{'channel_id','customer_id','product','estimated'}:raise HTTPException(422,'Invalid opportunity fields')
    c=access.account(db,u,p.get('channel_id'),True)
    if c.code in {'WA_API','POS'}:raise HTTPException(409,'Use the existing channel opportunity workflow')
    prior=recovery(db,u,request_key,p)
    if prior:return db.get(Opportunity,prior.opportunity_id)
    customer=db.query(Customer).filter_by(id=p.get('customer_id')).with_for_update().one_or_none()
    if not customer:raise HTTPException(422,'Explicit registered customer required; inquiries need not be registered')
    product=bounded(p.get('product',''),255);estimated=pipeline.money(p.get('estimated'));now=datetime.utcnow()
    o=Opportunity(customer_id=customer.id,assigned_user_id=u.id,independent=1,channel='EXTERNAL',estimated=Decimal(estimated) if estimated else None,data={'stage':'NEW','product':product,'estimated':estimated,'priority':'MEDIUM','precision':'UNKNOWN','stage_since':now.isoformat()})
    db.add(o);db.flush();attribution(db,u,c,request_key,p,opportunity_id=o.id)
    db.add(SalesPipelineEvent(opportunity_id=o.id,actor_id=u.id,previous={},current=o.data,key='external-new:'+request_key));audit(db,u,'OPPORTUNITY_CREATED',o.id,current={'channel_id':c.id,'creator_id':u.id});return o

def opportunity_access(db,u,o,write=False):
    access.require(u,'create' if write else 'access',creation=write)
    a=db.query(Attribution).filter_by(opportunity_id=o.id).filter(access.visible_condition(u)).one_or_none()
    if not a:raise HTTPException(404,'Opportunity not found')
    if write:
        if not settings.SALES_PIPELINE_ENABLED or not settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED:raise HTTPException(404,'Existing multiple-opportunity pipeline is disabled')
        access.account(db,u,a.channel_id,True)
    return a

def reassign(db,u,aid,p):
    access.require(u,admin=True)
    if not isinstance(p,dict) or set(p)!={'owner_id','version','reason'}:raise HTTPException(422,'Owner, version and audit reason required')
    a=db.query(Attribution).filter_by(id=aid).with_for_update().one_or_none()
    if not a:raise HTTPException(404,'Attribution not found')
    if a.version!=p['version']:raise HTTPException(409,'Attribution changed')
    row=db.get(Assignment,(a.channel_id,p['owner_id']));staff=db.get(User,p['owner_id'])
    if not row or not row.active or not staff or not staff.is_active:raise HTTPException(422,'Owner must be assigned to this account')
    why=bounded(p['reason'],500,True);old=a.owner_id;a.owner_id=staff.id;a.version+=1
    if a.opportunity_id:db.get(Opportunity,a.opportunity_id).assigned_user_id=staff.id
    audit(db,u,'OWNERSHIP_CHANGED',a.id,{'owner_id':old},{'owner_id':staff.id,'original_creator_id':a.creator_id},why);return a
