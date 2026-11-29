"""Authorized projections; no telephone association or writes."""
from datetime import datetime
from models import SalesOrder,User
from sales_pipeline_models import SalesOpportunity as O
from settings import settings
import customer_lifecycle as service
import sales_pipeline as pipeline

def enrich(db,rows,values):
    from inbox_customer_panel import confirmed_customer_id
    latest={}
    if settings.CUSTOMER_LIFECYCLE_ENABLED:
        for existing in db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.in_([o.conversation_id for o in rows] or [-1])).order_by(SalesOrder.updated_at.desc(),SalesOrder.id.desc()):latest.setdefault(existing.crm_conversation_id,existing)
    cached={};owners={v.id:v.username for v in db.query(User)}
    for o,v in zip(rows,values):
        cid=o.customer_id
        order=db.get(SalesOrder,o.order_id) if o.order_id else None
        if not cid:cid=confirmed_customer_id(db,order or latest.get(o.conversation_id))
        if cid and settings.CUSTOMER_LIFECYCLE_ENABLED:
            if cid not in cached:cached[cid]=service.projection(db,cid)
            v['lifecycle']={k:x for k,x in cached[cid].items() if k not in {'orders','exceptions'}}
        v['customer_id']=cid;v['independent']=bool(o.independent);v['channel']=o.channel or 'WHATSAPP'
        if o.independent:
            v['assigned_id']=o.assigned_user_id;v['assigned']=owners.get(o.assigned_user_id,'Unassigned');v['lead_status']=o.data.get('stage','NEW');v['source_stage']=o.data.get('stage','NEW');v['review_required']=False
            if o.data.get('stage')=='CONFIRMED':v['stage']='CONFIRMED';v['label']=pipeline.LABELS['CONFIRMED']
            v['status_label']=pipeline.LABELS.get(v['stage'],v['stage'])
        since=o.data.get('stage_since');v['stage_since']=since
        v['stage_age_days']=max(0,(datetime.utcnow()-datetime.fromisoformat(since)).days) if since else None
        data,error=service.purchase(db,order) if order else (None,'NO_ORDER')
        v['won']=bool(v['stage']=='CONFIRMED' and not error and data['net']>0)

def conversation(db,user,c):
    import conversation_access as access
    import staff_access
    import inbox_customer_panel
    rows=pipeline.scope(db,user).filter(O.conversation_id==c.id).order_by(O.id.desc()).all()
    values=pipeline.batch(db,rows)
    manageable=access.permissions(db,user,c)['can_manage']
    view_orders=settings.SALES_ORDERS_ENABLED and staff_access.allowed(user,'sales_orders')
    for o,v in zip(rows,values):
        v['can_select']=manageable
        v['can_edit']=bool(manageable and (o.active_conversation_id is not None or o.independent))
        order=db.get(SalesOrder,o.order_id) if o.order_id else None
        if order and v.get('order') and v['order']['id']==order.id:
            # Actual fulfillment is distinct from order stage and payment.
            v['order']={**v['order'],'fulfillment':order.fulfillment_status}
    customer=None
    if staff_access.allowed(user,'loyalty.members.view') or view_orders:
        from fastapi import HTTPException
        try:
            snapshot=inbox_customer_panel.snapshot(db,user,c)
            customer={k:snapshot[k] for k in ['customer_id','name','lifecycle'] if k in snapshot} if snapshot.get('lifecycle') else None
        except HTTPException:
            # Opportunity visibility is not widened when customer detail access fails.
            customer=None
    owner=db.get(User,c.assigned_to_user_id) if c.assigned_to_user_id else None
    return {'conversation_id':c.id,'viewer_id':user.id,'name':c.customer_name or 'Customer','assigned_staff':owner.username if owner else 'Unassigned','customer':customer,'can_manage':manageable,'can_view_orders':bool(view_orders),'selected_id':next((o.id for o in rows if o.active_conversation_id),None),'opportunities':values,'active_count':sum(v['stage'] not in {'CLOSED','CONFIRMED'} for v in values)}

def summaries(db,conversations):
    if not (settings.CUSTOMER_LIFECYCLE_ENABLED or settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED):return {}
    from models import Lead
    from loyalty_models import LoyaltyOrderIdentity
    from inbox_customer_panel import confirmed_customer_id
    cids=[c.id for c in conversations]
    rows=db.query(O).filter(O.conversation_id.in_(cids or [-1])).all();out={};cache={}
    grouped={cid:[] for cid in cids}
    for o in rows:grouped[o.conversation_id].append(o)
    leads={l.id:l for l in db.query(Lead).filter(Lead.id.in_([o.lead_id for o in rows] or [-1]))}
    orders=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.in_(cids or [-1])).order_by(SalesOrder.updated_at.desc(),SalesOrder.id.desc()).all() if settings.SALES_ORDERS_ENABLED else []
    latest={}
    for order in orders:latest.setdefault(order.crm_conversation_id,order)
    # Batch reviewed mappings with the same canonical precedence, avoiding per-order lookups.
    reviewed={row.order_id:row for row in db.query(LoyaltyOrderIdentity).filter(LoyaltyOrderIdentity.order_id.in_([v.id for v in latest.values()] or [-1]))}
    for cid in cids:
        opportunities=grouped[cid];selected=next((o for o in opportunities if o.active_conversation_id),None)
        value={'active_opportunities':sum(pipeline.stage(o,leads.get(o.lead_id)) not in {'CLOSED','CONFIRMED'} for o in opportunities),'selected_opportunity':selected.id if selected else None,'opportunity_stage':pipeline.stage(selected,leads.get(selected.lead_id)) if selected else None}
        customer=confirmed_customer_id(db,latest.get(cid),reviewed)
        if settings.CUSTOMER_LIFECYCLE_ENABLED and customer:
            if customer not in cache:cache[customer]=service.projection(db,customer)
            p=cache[customer];value['customer_lifecycle']={k:p[k] for k in ['customer_id','classification','segments','qualifying_count']}
        out[cid]=value
    return out

def standalone(db,rows):
    from models import Customer
    result=[]
    for o in rows:
        c=db.get(Customer,o.customer_id);owner=db.get(User,o.assigned_user_id);d=dict(o.data);stage=d.get('stage','NEW')
        value={**d,'id':o.id,'version':o.version,'conversation_id':None,'customer_id':o.customer_id,'assignment_version':0,'stage':stage,'source_stage':stage,'lead_status':stage,'label':pipeline.LABELS[stage],'name':c.name,'phone':'','assigned_id':o.assigned_user_id,'assigned':owner.username if owner else 'Unassigned','message':'','created_at':o.created_at.isoformat(),'activity_at':o.updated_at.isoformat(),'verified':None,'outstanding':d.get('agreed'),'total':d.get('agreed'),'review_required':False,'order':None,'due_label':pipeline.due_label(d.get('payment_date')),'current':False,'independent':True,'channel':o.channel,'won':False,'status_label':pipeline.LABELS[stage]}
        if settings.CUSTOMER_LIFECYCLE_ENABLED:value['lifecycle']={k:v for k,v in service.projection(db,c.id).items() if k not in {'orders','exceptions'}}
        for field in ['payment','purchase','followup']:value[field+'_due']=pipeline.date_state(d.get(field+'_date'))
        if o.order_id:
            order=db.get(SalesOrder,o.order_id)
            if order and order.customer_id==o.customer_id:
                data,error=service.purchase(db,order);value['won']=bool(stage=='CONFIRMED' and not error and data['net']>0)
                value['order']={'id':order.id,'number':order.internal_order_number,'status':order.order_status,'payment':order.payment_status,'currency':order.currency,'customer_id':order.customer_id,'confirmed':value['won']}
                value['total']=str(order.grand_total)
                if not error:value['verified']=str(data['paid']);value['outstanding']='0.00'
        result.append(value)
    return result
