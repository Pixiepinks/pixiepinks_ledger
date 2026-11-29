"""Read-only financial classification. Never registers customers or posts loyalty/commerce."""
from decimal import Decimal
from datetime import datetime
from sqlalchemy import func
from fastapi import HTTPException
from models import Customer,SalesOrder,SalesPayment
from sales_pipeline_models import CustomerLifecyclePolicy as Policy,CustomerLifecycleEvent as Event,SalesOpportunity as Opportunity
from loyalty_models import LoyaltyOrderIdentity
from settings import settings
import loyalty_service as loyalty

DEFAULT={'loyal_orders':5,'loyal_net':'25000.00','vip_orders':10,'vip_net':'100000.00'}

def policy(db):
    row=db.get(Policy,1)
    return {**DEFAULT,**(row.data if row else {})}

def purchase(db,o):
    # Payment qualification intentionally does not require delivery for CRM orders.
    # Reuse all existing test/refund guards, with a detached delivered snapshot only
    # for payment assessment, never modifying the persisted order or fulfillment.
    from models import ShopifySyncEvent,ShopifyPaymentSyncOperation,ShopifyFulfillmentOperation
    from sales_pipeline_reconciliation import TERMINAL
    if any(db.query(model).filter(model.sales_order_id==o.id,__import__('sqlalchemy').or_(model.status.notin_(TERMINAL),model.status.is_(None))).first() for model in [ShopifySyncEvent,ShopifyPaymentSyncOperation,ShopifyFulfillmentOperation]):return None,'UNCERTAIN_OPERATION'
    if o.shopify_payment_reconciliation_status in {'RECONCILIATION_REQUIRED','REVIEW','UNCERTAIN'}:return None,'PAYMENT_RECONCILIATION_REQUIRED'
    if o.shopify_sync_status not in {None,'NOT_SYNCED','SYNCED'} or o.shopify_lifecycle_status=='RECONCILIATION_REQUIRED':return None,'UNCERTAIN_ORDER'
    if o.order_status not in {'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'}:return None,'ORDER_NOT_VALID'
    if o.sales_channel=='POS':
        data,error=loyalty.financial(db,o)
        if not error and ((o.payment_status=='REFUNDED' and data['net']!=0) or (o.payment_status=='PARTIALLY_REFUNDED' and not 0<data['refunded']<data['paid'])):return None,'REFUND_EVIDENCE_UNAVAILABLE'
        return data,error
    if o.payment_status in {'REFUNDED','PARTIALLY_REFUNDED'} and o.shopify_total_refunded is None:return None,'REFUND_EVIDENCE_UNAVAILABLE'
    # financial() reads only these order attributes and canonical payment/refund evidence.
    from types import SimpleNamespace
    fields={c.name:getattr(o,c.name) for c in SalesOrder.__table__.columns}
    fields['order_status']='DELIVERED'
    data,error=loyalty.financial(db,SimpleNamespace(**fields))
    if not error and ((o.payment_status=='REFUNDED' and data['net']!=0) or (o.payment_status=='PARTIALLY_REFUNDED' and not 0<data['refunded']<data['paid'])):return None,'REFUND_EVIDENCE_UNAVAILABLE'
    return data,error

def projection(db,cid):
    c=db.get(Customer,cid)
    if not c:raise HTTPException(404,'Customer not found')
    mappings={v.order_id:v.customer_id for v in db.query(LoyaltyOrderIdentity)}
    rows=db.query(SalesOrder).filter((SalesOrder.customer_id==cid)|(SalesOrder.id.in_([oid for oid,owner in mappings.items() if owner==cid] or [-1]))).order_by(SalesOrder.created_at,SalesOrder.id)
    accepted=[];exceptions=[];seen=set()
    for o in rows:
        owner=mappings.get(o.id,o.customer_id)
        if o.customer_id and owner!=o.customer_id:
            exceptions.append({'order_id':o.id,'reason':'CUSTOMER_ASSOCIATION_CONFLICT'});continue
        if owner!=cid:continue
        data,error=purchase(db,o)
        if error or data['net']<=0:
            exceptions.append({'order_id':o.id,'reason':error or 'FULLY_REFUNDED'});continue
        key='shopify:'+o.shopify_order_id if o.shopify_order_id else 'crm:'+str(o.id)
        if key in seen:exceptions.append({'order_id':o.id,'reason':'DUPLICATE_ORDER'});continue
        seen.add(key)
        payments=db.query(SalesPayment).filter_by(sales_order_id=o.id,verification_status='VERIFIED',currency=o.currency).order_by(SalesPayment.verified_at,SalesPayment.id).all()
        cumulative=Decimal(0);qualified=None
        for p in payments:
            cumulative+=p.amount
            if cumulative>=o.grand_total:qualified=p.verified_at;break
        if o.sales_channel=='POS':
            from pos_models import POSCheckout
            qualified=db.query(POSCheckout.completed_at).filter_by(sales_order_id=o.id).scalar()
        # Remote refresh time is observation, not historical purchase time.
        accepted.append({'order_id':o.id,'reference':o.internal_order_number,'shopify_order_id':o.shopify_order_id,'net':str(data['net']),'paid':str(data['paid']),'refunded':str(data['refunded']),'date':qualified.isoformat() if qualified else None,'channel':o.sales_channel or 'CRM','payment_status':o.payment_status,'delivery_status':o.fulfillment_status,'product':'; '.join(v.product_name_snapshot+(' / '+v.variant_name_snapshot if v.variant_name_snapshot else '') for v in o.lines),'historical_classification':'RETURNING' if accepted else 'FIRST_PURCHASE' if qualified else 'UNKNOWN'})
    # Imported online history uses the existing reviewed identity/deduplication evidence.
    from loyalty_recovery import remote_financial
    from loyalty_models import LoyaltyHistoricalOrder
    for remote in db.query(LoyaltyHistoricalOrder).filter_by(shop=(settings.SHOPIFY_SHOP or '').lower(),customer_id=cid):
        key='shopify:'+remote.order_gid
        if remote.approved_fingerprint!=remote.fingerprint or key in seen:continue
        data,error=remote_financial(db,remote)
        if error or data['net']<=0:
            exceptions.append({'historical_order_id':remote.id,'reason':error or 'FULLY_REFUNDED'});continue
        seen.add(key)
        accepted.append({'order_id':None,'key':key,'reference':remote.evidence.get('name',remote.order_gid),'net':str(data['net']),'paid':str(data['paid']),'refunded':str(data['refunded']),'date':None,'historical_classification':'UNKNOWN','channel':'SHOPIFY_HISTORY','payment_status':'VERIFIED_IMPORTED','delivery_status':'IMPORTED','product':'Imported verified purchase'})
    # Never use a customer's current classification to label historical revenue.
    # Missing payment dates prevent reliable purchase ordering; report unknown explicitly.
    if not exceptions and all(v.get('date') for v in accepted):
        accepted.sort(key=lambda v:(v['date'],v['order_id'] or 0))
        for n,v in enumerate(accepted):v['historical_classification']='FIRST_PURCHASE' if n==0 else 'RETURNING'
    else:
        for v in accepted:v['historical_classification']='UNKNOWN'
    count=len(accepted);net=sum((Decimal(v['net']) for v in accepted),Decimal(0));conf=policy(db)
    segments=[]
    for name,prefix in [('LOYAL','loyal'),('VIP','vip')]:
        if count>=conf[prefix+'_orders'] and net>=Decimal(conf[prefix+'_net']):segments.append(name)
    dates=[v['date'] for v in accepted if v.get('date')]
    return {'customer_id':cid,'classification':'NEW' if count==0 else 'PAID' if count==1 else 'REPEAT','segments':segments,'qualifying_count':count,'lifetime_net':str(net.quantize(Decimal('.01'))),'average_order_value':str((net/count if count else Decimal(0)).quantize(Decimal('.01'))),'first_purchase_at':min(dates) if dates else None,'last_purchase_at':max(dates) if dates else None,'unknown_purchase_dates':sum(not v.get('date') for v in accepted),'orders':accepted,'exceptions':exceptions,'financial_mutations':False}

def update_policy(db,user,p,key):
    if user.role!='ADMIN' or not user.is_active:raise HTTPException(403,'Administrator required')
    if not isinstance(p,dict) or set(p)!={'version','criteria'} or not isinstance(p['criteria'],dict) or set(p['criteria'])!=set(DEFAULT):raise HTTPException(422,'Reviewed criteria and version required')
    criteria=dict(p['criteria'])
    for prefix in ['loyal','vip']:
        n=criteria[prefix+'_orders']
        if type(n) is not int or not 1<=n<=100000:raise HTTPException(422,'Positive purchase threshold required')
        criteria[prefix+'_net']=loyalty.money(criteria[prefix+'_net'])
        if criteria[prefix+'_net']<0:raise HTTPException(422,'Nonnegative threshold required')
        criteria[prefix+'_net']=str(criteria[prefix+'_net'])
    if not isinstance(key,str) or not 1<=len(key)<=80:raise HTTPException(422,'Idempotency key required')
    prior=db.query(Event).filter_by(key=key).one_or_none()
    if prior:
        if prior.actor_id!=user.id or prior.detail.get('request')!=p:raise HTTPException(409,'Key belongs to another request')
        return prior.detail
    # Serialize first policy insertion and all subsequent changes using existing user row.
    from models import User
    db.query(User).filter(User.role=='ADMIN').order_by(User.id).with_for_update().all()
    row=db.query(Policy).filter_by(id=1).populate_existing().with_for_update().one_or_none()
    if type(p['version']) is not int or p['version']!=(row.version if row else 0):raise HTTPException(409,'Policy changed; refresh')
    before=policy(db)
    if not row:row=Policy(id=1,version=0,data={});db.add(row)
    row.data=criteria;row.version+=1
    detail={'request':p,'previous':before,'current':criteria,'version':row.version}
    db.add(Event(actor_id=user.id,action='SEGMENT_POLICY_CHANGED',detail=detail,key=key));db.flush();return detail

def diagnostics(db,*,details=False,projections=None):
    values=projections if projections is not None else [projection(db,cid) for cid, in db.query(Customer.id).order_by(Customer.id)]
    counts={k:sum(v['classification']==k for v in values) for k in ['NEW','PAID','REPEAT']}
    from sales_pipeline_models import SalesOpportunity
    from opportunity_identity import resolve_many,active_groups
    identities=resolve_many(db,db.query(SalesOpportunity).order_by(SalesOpportunity.id).all())
    active=active_groups(identities)
    exceptions=[item for v in values for item in v['exceptions']]
    from sales_pipeline_diagnostics import order_reconciliation
    reconciliation=order_reconciliation(db,details=False)
    return {'registered_customers':len(values),'classifications':counts,'proposed':[{'customer_id':v['customer_id'],'classification':v['classification'],'qualifying_count':v['qualifying_count'],'exceptions':v['exceptions']} for v in values],'unassociated_orders':db.query(SalesOrder).filter(SalesOrder.customer_id.is_(None)).count(),'multiple_active_opportunity_groups':sum(len(ids)>1 for ids in active.values()),'opportunity_identity_conflicts':sum(bool(v['identity_conflicts']) for v in identities.values()),'opportunity_stage_exceptions':sum(v['stage_issue'] is not None for v in identities.values()),'opportunity_identity_details':list(identities.values()) if details else None,'historical_paid_opportunities':sum(o.data.get('lead_status')=='PAID' for o in db.query(SalesOpportunity)),'duplicate_or_conflicting_associations':sum(v['reason'] in {'DUPLICATE_ORDER','CUSTOMER_ASSOCIATION_CONFLICT'} for v in exceptions),'ambiguous_payment_statuses':sum(v['reason'] in {'PAYMENT_NOT_VERIFIED','UNCERTAIN_ORDER','UNCERTAIN_OPERATION','PAYMENT_RECONCILIATION_REQUIRED'} for v in exceptions),'refund_exceptions':sum('REFUND' in v['reason'] for v in exceptions),'unresolved_reconciliation':reconciliation,'database_write_count':0,'shopify_request_count':0,'historical_mutation':False}

def review_snapshot(db,user,cid,p,key):
    """Explicit administrator observation audit, not a cached financial classification."""
    if not user.is_active or user.role!='ADMIN':raise HTTPException(403,'Administrator required')
    if not settings.CUSTOMER_LIFECYCLE_ENABLED:raise HTTPException(404,'Lifecycle disabled')
    if not isinstance(p,dict) or set(p)!={'reason'} or not isinstance(p['reason'],str) or not 1<=len(p['reason'].strip())<=500:raise HTTPException(422,'Review reason required')
    if not isinstance(key,str) or not 1<=len(key)<=80:raise HTTPException(422,'Idempotency key required')
    row=db.query(Customer).filter_by(id=cid).with_for_update().one_or_none()
    if not row:raise HTTPException(404,'Customer not found')
    prior=db.query(Event).filter_by(key=key).one_or_none()
    if prior:
        if prior.customer_id!=cid or prior.actor_id!=user.id or prior.detail.get('reason')!=p['reason']:raise HTTPException(409,'Review key belongs to another request')
        return prior.detail
    value=projection(db,cid);detail={k:value[k] for k in ['classification','segments','qualifying_count','lifetime_net']};detail.update(reason=p['reason'],policy=policy(db),order_evidence=[{'order_id':o.get('order_id'),'key':o.get('key') or o.get('shopify_order_id'),'net':o['net'],'date':o['date']} for o in value['orders']],observation_only=True)
    db.add(Event(actor_id=user.id,customer_id=cid,action='CLASSIFICATION_REVIEWED',detail=detail,key=key));db.flush();return detail
