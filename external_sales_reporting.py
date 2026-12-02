"""SQL aggregation over canonical orders and verified payments; no backfill."""
from datetime import datetime,date,time,timedelta,timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from sqlalchemy import select,func,case,and_,or_,literal
from fastapi import HTTPException
from models import SalesOrder as Order,SalesPayment as Payment,SalesOrderStatusHistory as History,User
from external_sales_models import SalesAttribution as A,SalesChannelAccount as Channel,SalesChannelStaff as Assignment,SalesTarget as Target
from sales_pipeline_models import SalesOpportunity as Opportunity
from settings import settings
import external_sales_access as access
TZ=ZoneInfo('Asia/Colombo')
CONFIRMED={'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'}

def dates(p):
    today=datetime.now(TZ).date();period=p.get('period','month')
    start=today.replace(day=1);end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    if period=='today':start=today;end=today+timedelta(days=1)
    elif period=='yesterday':start=today-timedelta(days=1);end=today
    elif period in {'week','previous_week'}:
        start=today-timedelta(days=today.weekday())-(timedelta(days=7) if period=='previous_week' else timedelta());end=start+timedelta(days=7)
    elif period=='previous_month':end=start;start=(start-timedelta(days=1)).replace(day=1)
    elif period=='year':start=today.replace(month=1,day=1);end=start.replace(year=start.year+1)
    elif period=='custom':
        try:start=date.fromisoformat(p['start']);end=date.fromisoformat(p['end'])+timedelta(days=1)
        except (ValueError,TypeError,KeyError,OverflowError):raise HTTPException(422,'Valid custom start/end dates required') from None
    elif period!='month':raise HTTPException(422,'Invalid reporting period')
    if end<=start or (end-start).days>3660:raise HTTPException(422,'Report range must be positive and at most ten years')
    utc=lambda d:datetime.combine(d,time.min,TZ).astimezone(timezone.utc).replace(tzinfo=None)
    try:return start,end,utc(start),utc(end)
    except (ValueError,OverflowError):raise HTTPException(422,'Valid supported business dates required') from None

def facts(db,u):
    # Stable canonical identity: a duplicated Shopify association cannot inflate totals.
    confirmations=db.query(History.sales_order_id.label('oid'),func.min(History.created_at).label('at')).filter(History.new_status=='CONFIRMED').group_by(History.sales_order_id).subquery()
    source=case((A.id.is_not(None),Channel.code),(Order.sales_channel=='POS','POS'),(Order.crm_conversation_id.is_not(None),'WA_API'),else_='UNKNOWN')
    staff=case((A.id.is_not(None),A.creator_id),else_=User.id)
    # Canonical Shopify order association is already database-unique.
    rank=literal(1)
    base=db.query(Order.id.label('id'),Order.customer_id,Order.grand_total,Order.order_status,Order.payment_status,Order.fulfillment_status,Order.created_at,func.coalesce(confirmations.c.at,Order.created_at).label('confirmed_at'),source.label('channel'),A.channel_id.label('account_id'),staff.label('staff_id'),Order.shopify_order_id,rank.label('canonical_rank')).outerjoin(A,A.order_id==Order.id).outerjoin(Channel,Channel.id==A.channel_id).outerjoin(User,User.username==Order.created_by).outerjoin(confirmations,confirmations.c.oid==Order.id).filter(Order.currency=='LKR')
    if u.role!='ADMIN':
        # Reporting scope is explicit. Legacy business-wide rows require management permission.
        if not __import__('staff_access').allowed(u,'external.view_all'):base=base.filter(or_(A.creator_id==u.id,and_(A.id.is_(None),User.id==u.id)))
        else:base=base.filter(or_(and_(A.id.is_(None),User.id==u.id),A.creator_id==u.id,A.channel_id.in_(db.query(Assignment.channel_id).filter_by(user_id=u.id,active=True))))
    return base.subquery()

def filters(f,p):
    from sales_order_service import ORDER_STATUSES
    from sales_fulfillment_service import STATUSES
    supported={'order_status':ORDER_STATUSES,'payment_status':{'UNPAID','PARTIALLY_PAID','PAID','PAYMENT_VERIFICATION','REFUNDED','PARTIALLY_REFUNDED'},'fulfillment_status':STATUSES}
    for key,values in supported.items():
        if p.get(key) not in (None,'') and p[key] not in values:raise HTTPException(422,'Unsupported '+key.replace('_',' '))
    out=[f.c.canonical_rank==1]
    for key,col in [('channel',f.c.channel),('account_id',f.c.account_id),('staff_id',f.c.staff_id),('order_status',f.c.order_status),('payment_status',f.c.payment_status),('fulfillment_status',f.c.fulfillment_status)]:
        if p.get(key) not in (None,''):
            v=p[key]
            if key.endswith('_id'):
                try:v=int(v)
                except (ValueError,TypeError):raise HTTPException(422,'Invalid report ID') from None
            if isinstance(v,str) and len(v)>40:raise HTTPException(422,'Invalid report filter')
            out.append(col==v)
    return out

def report(db,u,p,internal=False):
    access.require(u)
    if not internal and not settings.MULTI_CHANNEL_REPORTING_ENABLED:raise HTTPException(404,'Multi-channel reporting disabled')
    if p.get('staff_id') and u.role!='ADMIN' and not __import__('staff_access').allowed(u,'external.view_all') and str(p['staff_id'])!=str(u.id):raise HTTPException(403,'Other staff performance is restricted')
    start,end,lo,hi=dates(p);f=facts(db,u);where=filters(f,p)
    pay=db.query(Payment.sales_order_id.label('id'),func.sum(Payment.amount).label('applied'),func.sum(func.coalesce(Payment.received_amount,Payment.amount)).label('received')).filter(Payment.verification_status=='VERIFIED',Payment.currency=='LKR').group_by(Payment.sales_order_id).subquery()
    pending=db.query(Payment.sales_order_id.label('id'),func.sum(Payment.amount).label('submitted')).filter(Payment.verification_status=='PENDING',Payment.currency=='LKR').group_by(Payment.sales_order_id).subquery()
    outstanding=case((f.c.grand_total>func.coalesce(pay.c.applied,0),f.c.grand_total-func.coalesce(pay.c.applied,0)),else_=0)
    def group(kind):
        col={'channel':f.c.channel,'account':f.c.account_id,'staff':f.c.staff_id}[kind]
        confirmed=f.c.order_status.in_(CONFIRMED)
        rows=db.query(col.label('group'),func.sum(case((confirmed,1),else_=0)).label('orders'),func.sum(case((confirmed,f.c.grand_total),else_=0)).label('order_value'),func.sum(case((confirmed,outstanding),else_=0)).label('outstanding'),func.sum(case((confirmed,func.coalesce(pending.c.submitted,0)),else_=0)).label('submitted'),func.sum(case((f.c.order_status=='CANCELLED',1),else_=0)).label('cancelled'),func.sum(case((f.c.order_status=='DELIVERED',1),else_=0)).label('delivered'),func.sum(case((and_(confirmed,f.c.order_status!='DELIVERED'),1),else_=0)).label('pending_fulfillment')).outerjoin(pay,pay.c.id==f.c.id).outerjoin(pending,pending.c.id==f.c.id).filter(*where,f.c.confirmed_at>=lo,f.c.confirmed_at<hi).group_by(col).limit(1001).all()
        # Collections use verification date, independent of order confirmation date.
        collection_rows=db.query(col,func.sum(Payment.amount),func.sum(func.coalesce(Payment.received_amount,Payment.amount))).join(Payment,Payment.sales_order_id==f.c.id).filter(*where,Payment.verification_status=='VERIFIED',Payment.currency=='LKR',Payment.verified_at>=lo,Payment.verified_at<hi).group_by(col).limit(1001).all()
        if len(rows)>1000 or len(collection_rows)>1000:raise HTTPException(422,'Narrow report filters: more than 1,000 aggregate groups')
        collections={str(k):{'applied':v or 0,'received':r or 0} for k,v,r in collection_rows}
        out={}
        for r in rows:
            n=int(r.orders or 0);value=Decimal(r.order_value or 0);out[str(r.group)]={'group':r.group,'confirmed_orders':n,'confirmed_value':str(value),'outstanding':str(r.outstanding or 0),'submitted':str(r.submitted or 0),'cancelled':int(r.cancelled or 0),'delivered':int(r.delivered or 0),'pending_fulfillment':int(r.pending_fulfillment or 0),'average_order_value':str((value/n if n else Decimal(0)).quantize(Decimal('.01')))}
        for k,v in collections.items():
            out.setdefault(k,{'group':None if k=='None' else k,'confirmed_orders':0,'confirmed_value':'0','outstanding':'0','submitted':'0','cancelled':0,'delivered':0,'pending_fulfillment':0,'average_order_value':'0'})
        for k,row in out.items():row.update(verified_collections=str(collections.get(k,{}).get('applied',0)),actual_received=str(collections.get(k,{}).get('received',0)),gross_profit=None,gross_profit_reason='Reliable canonical costs unavailable; never estimated from selling prices')
        return list(out.values())
    by_channel=group('channel');by_account=group('account');by_staff=group('staff')
    totals={key:sum(int(r[key]) for r in by_channel) for key in ['confirmed_orders','cancelled','delivered','pending_fulfillment']}
    totals.update({key:str(sum(Decimal(r[key]) for r in by_channel)) for key in ['confirmed_value','outstanding','submitted','verified_collections','actual_received']})
    totals['average_order_value']=str((Decimal(totals['confirmed_value'])/totals['confirmed_orders'] if totals['confirmed_orders'] else Decimal(0)).quantize(Decimal('.01')))
    # Distinct customers, not line/payment joins. New = first recorded qualifying confirmation in this scoped fact set.
    from types import SimpleNamespace
    global_f=facts(db,SimpleNamespace(role='ADMIN',id=-1))
    first=db.query(global_f.c.customer_id.label('cid'),func.min(global_f.c.confirmed_at).label('first_at')).filter(global_f.c.canonical_rank==1,global_f.c.customer_id.is_not(None),global_f.c.order_status.in_(CONFIRMED)).group_by(global_f.c.customer_id).subquery()
    totals['new_customers']=db.query(func.count(func.distinct(f.c.customer_id))).join(first,first.c.cid==f.c.customer_id).filter(*where,f.c.order_status.in_(CONFIRMED),f.c.confirmed_at>=lo,f.c.confirmed_at<hi,first.c.first_at>=lo,first.c.first_at<hi).scalar()
    totals['returning_customers']=db.query(func.count(func.distinct(f.c.customer_id))).join(first,first.c.cid==f.c.customer_id).filter(*where,f.c.order_status.in_(CONFIRMED),f.c.confirmed_at>=lo,f.c.confirmed_at<hi,first.c.first_at<lo).scalar()
    totals['gross_profit']=None;totals['recognized_revenue']=None
    future=db.query(A.creator_id,func.count(Opportunity.id),func.coalesce(func.sum(Opportunity.estimated),0),func.sum(case((Opportunity.estimated.is_(None),1),else_=0))).join(Opportunity,Opportunity.id==A.opportunity_id).join(Channel,Channel.id==A.channel_id).filter(Opportunity.data['stage'].as_string()=='FUTURE',Opportunity.purchase_date>=start,Opportunity.purchase_date<end)
    if u.role!='ADMIN':
        if __import__('staff_access').allowed(u,'external.view_all'):future=future.filter(or_(A.creator_id==u.id,A.channel_id.in_(db.query(Assignment.channel_id).filter_by(user_id=u.id,active=True))))
        else:future=future.filter(A.creator_id==u.id)
    for k,col in [('channel',Channel.code),('account_id',A.channel_id),('staff_id',A.creator_id)]:
        if p.get(k) not in (None,''):future=future.filter(col==p[k])
    future_rows=future.group_by(A.creator_id).limit(1001).all()
    if len(future_rows)>1000:raise HTTPException(422,'Narrow the report to at most 1,000 representative groups')
    commitments={str(uid):{'future_buyers':count,'future_estimated':str(value),'unknown_future_values':int(unknown or 0)} for uid,count,value,unknown in future_rows}
    known={str(r['group']) for r in by_staff}
    for uid in commitments:
        if uid not in known:by_staff.append({'group':int(uid),'confirmed_orders':0,'confirmed_value':'0','verified_collections':'0','actual_received':'0','outstanding':'0','submitted':'0','cancelled':0,'delivered':0,'pending_fulfillment':0,'average_order_value':'0','gross_profit':None})
    for row in by_staff:row.update(commitments.get(str(row['group']),{'future_buyers':0,'future_estimated':'0','unknown_future_values':0}))
    totals['future_estimated']=str(sum(Decimal(v['future_estimated']) for v in commitments.values()));totals['future_buyers']=sum(v['future_buyers'] for v in commitments.values())

    # Bounded contextual labels only; financial aggregation above is unchanged.
    sources=db.query(f.c.staff_id,f.c.channel,f.c.account_id).filter(*where,or_(and_(f.c.confirmed_at>=lo,f.c.confirmed_at<hi),f.c.id.in_(db.query(Payment.sales_order_id).filter(Payment.verification_status=='VERIFIED',Payment.currency=='LKR',Payment.verified_at>=lo,Payment.verified_at<hi)))).union(future.with_entities(A.creator_id,Channel.code,A.channel_id)).limit(1001).all()
    if len(sources)>1000:raise HTTPException(422,'Narrow report filters: more than 1,000 source groups')
    names={str(uid):name for uid,name in db.query(User.id,User.username).filter(User.id.in_([r['group'] for r in by_staff if r['group'] is not None] or [-1]))}
    accounts={str(c.id):c for c in db.query(Channel).filter(Channel.id.in_({r['group'] for r in by_account if r['group'] is not None}|{account for _,_,account in sources if account is not None} or {-1}))}
    for r in by_staff:
        r['name']=names.get(str(r['group']),'Unattributed')
        r['sources']=[{'channel':channel,'account_name':accounts[str(account)].name if str(account) in accounts else None} for staff,channel,account in sources if str(staff)==str(r['group'])]
    for r in by_account:
        account=accounts.get(str(r['group']));r['name']=account.name if account else 'Existing source / no configured account association';r['channel_code']=account.code if account else None
    return {'start':start.isoformat(),'end':(end-timedelta(days=1)).isoformat(),'timezone':'Asia/Colombo','totals':totals,'channels':by_channel,'accounts':by_account,'staff':by_staff,'metric_basis':'Order value: first recorded confirmation (created_at fallback). Collections: verified_at. Outstanding: current verified applied payments against orders confirmed in range. Opportunity estimates are not revenue. Refunds are not inferred from order status.','source_policy':'Stored external attribution; stored POS marker; stored API conversation association; otherwise UNKNOWN. No retrospective attribution writes.'}
