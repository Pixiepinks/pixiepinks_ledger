"""Read-only achievement calculations; targets never post financial records."""
from datetime import date,datetime,timedelta
from decimal import Decimal
from fastapi import HTTPException
from external_sales_models import SalesTarget as T,SalesChannelAccount as C,SalesChannelStaff as Assignment
from models import User
from settings import settings
import external_sales_access as access
import external_sales_service as s
import external_sales_reporting as reports

def gate(u,admin=False):
    access.require(u,admin=admin)
    if not settings.SALES_TARGETS_ENABLED:raise HTTPException(404,'Sales targets disabled')

def save(db,u,p,tid=None):
    gate(u,True)
    if not isinstance(p,dict) or set(p)-{'scope','scope_id','channel_code','period','start','end','metric','amount','active','version','reason'}:raise HTTPException(422,'Invalid target fields')
    why=s.bounded(p.get('reason',''),500,True);scope=p.get('scope');sid=p.get('scope_id',0)
    if scope not in {'BUSINESS','STAFF','ACCOUNT','CHANNEL'} or type(sid) is not int:raise HTTPException(422,'Choose a supported target scope')
    code=p.get('channel_code') if scope=='CHANNEL' else None
    if scope=='CHANNEL' and code not in s.CODES|{'WA_API','POS','UNKNOWN'}:raise HTTPException(422,'Invalid target channel')
    if scope in {'BUSINESS','CHANNEL'} and sid!=0:raise HTTPException(422,'Channel/business targets use no entity ID')
    if scope=='STAFF' and not db.get(User,sid) or scope=='ACCOUNT' and not db.get(C,sid):raise HTTPException(422,'Target entity not found')
    try:start=date.fromisoformat(p['start']);end=date.fromisoformat(p['end'])
    except (KeyError,ValueError,TypeError):raise HTTPException(422,'Valid target dates required') from None
    period=p.get('period');length=(end-start).days+1
    if period not in {'DAILY','WEEKLY','MONTHLY'} or length<1 or (period=='DAILY' and length!=1) or (period=='WEEKLY' and (length!=7 or start.weekday()!=0)) or (period=='MONTHLY' and (start.day!=1 or (end+timedelta(days=1)).day!=1 or start.month!=end.month or start.year!=end.year)):raise HTTPException(422,'Use a full daily, Monday–Sunday weekly or calendar-month period')
    if p.get('metric') not in {'confirmed_value','verified_collections'}:raise HTTPException(422,'Targets use confirmed order value or verified applied collections, separately')
    amount=s.pipeline.money(p.get('amount'))
    if amount is None or Decimal(amount)<=0:raise HTTPException(422,'Target amount must be positive')
    if type(p.get('active',True)) is not bool:raise HTTPException(422,'Active must be boolean')
    # Serialize overlapping scope configuration with the existing canonical administrator row.
    if db.bind.dialect.name=='postgresql':
        from sqlalchemy import text
        lock_key=int(s.digest([scope,sid,code,p['metric'],period])[:15],16)
        db.execute(text('SELECT pg_advisory_xact_lock(:key)'),{'key':lock_key})
    else:
        connection=db.connection()
        if not connection.connection.driver_connection.in_transaction:connection.exec_driver_sql('BEGIN IMMEDIATE')
    row=db.query(T).filter_by(id=tid).with_for_update().one_or_none() if tid else None
    if tid and (not row or type(p.get('version')) is not int or row.version!=p.get('version')):raise HTTPException(409,'Target changed; refresh')
    overlap=db.query(T).filter(T.scope==scope,T.scope_id==sid,T.channel_code==code,T.metric==p['metric'],T.period==period,T.active.is_(True),T.start<=end,T.end>=start)
    if row:overlap=overlap.filter(T.id!=row.id)
    if p.get('active',True) and overlap.first():raise HTTPException(409,'An active target overlaps this scope/metric period')
    before=data(row) if row else {}
    if not row:row=T();db.add(row)
    row.scope=scope;row.scope_id=sid;row.channel_code=code;row.user_id=sid if scope=='STAFF' else None;row.channel_id=sid if scope=='ACCOUNT' else None;row.period=period;row.start=start;row.end=end;row.metric=p['metric'];row.amount=Decimal(amount);row.active=p.get('active',True);row.version=(row.version or 0)+1
    db.flush();s.audit(db,u,'TARGET_CONFIGURED',row.id,before,data(row),why);return row

def data(t):return {k:(str(getattr(t,k)) if k in {'start','end','amount'} else getattr(t,k)) for k in ['id','scope','scope_id','channel_code','period','start','end','metric','amount','active','version']}

def listing(db,u,page=1):
    gate(u);q=db.query(T)
    if u.role!='ADMIN':q=q.filter(T.scope=='STAFF',T.user_id==u.id)
    count=q.count();rows=q.order_by(T.start.desc(),T.id.desc()).offset((max(1,page)-1)*25).limit(25).all();out=[]
    actuals=aggregate_actuals(db,u,rows)
    staff_ids=[t.user_id for t in rows if t.user_id];account_ids=[t.channel_id for t in rows if t.channel_id]
    staff_names={i:n for i,n in db.query(User.id,User.username).filter(User.id.in_(staff_ids))} if staff_ids else {}
    account_names={i:n for i,n in db.query(C.id,C.name).filter(C.id.in_(account_ids))} if account_ids else {}
    for t in rows:
        actual=actuals.get(t.id,Decimal(0));remaining=max(Decimal(0),t.amount-actual);today=datetime.now(reports.TZ).date();days=max(0,(t.end-max(t.start,today)).days+1)
        out.append({**data(t),'entity_name':staff_names.get(t.user_id) if t.scope=='STAFF' else account_names.get(t.channel_id) if t.scope=='ACCOUNT' else t.channel_code if t.scope=='CHANNEL' else 'Business','actual':str(actual),'remaining':str(remaining),'achievement_percent':str((actual/t.amount*100).quantize(Decimal('.01'))),'days_remaining':days,'required_daily':str((remaining/days if days else Decimal(0)).quantize(Decimal('.01')))})
    return {'rows':out,'total':count,'page':page,'page_size':25}


def aggregate_actuals(db,u,rows):
    """Two aggregate queries for up to 25 different scopes/periods, no per-target report."""
    from sqlalchemy import select,literal,union_all,and_,or_,func
    from models import SalesPayment as Payment
    if not rows:return {}
    windows=[]
    for t in rows:
        _,_,lo,hi=reports.dates({'period':'custom','start':t.start.isoformat(),'end':t.end.isoformat()})
        windows.append(select(literal(t.id).label('tid'),literal(t.scope).label('scope'),literal(t.scope_id).label('sid'),literal(t.channel_code).label('code'),literal(t.metric).label('metric'),literal(lo).label('lo'),literal(hi).label('hi')))
    w=union_all(*windows).subquery() if len(windows)>1 else windows[0].subquery()
    f=reports.facts(db,u)
    matching=and_(f.c.canonical_rank==1,or_(w.c.scope=='BUSINESS',and_(w.c.scope=='STAFF',f.c.staff_id==w.c.sid),and_(w.c.scope=='ACCOUNT',f.c.account_id==w.c.sid),and_(w.c.scope=='CHANNEL',f.c.channel==w.c.code)))
    orders=db.query(w.c.tid,func.sum(f.c.grand_total)).select_from(w).join(f,matching).filter(w.c.metric=='confirmed_value',f.c.order_status.in_(reports.CONFIRMED),f.c.confirmed_at>=w.c.lo,f.c.confirmed_at<w.c.hi).group_by(w.c.tid)
    payments=db.query(w.c.tid,func.sum(Payment.amount)).select_from(w).join(f,matching).join(Payment,Payment.sales_order_id==f.c.id).filter(w.c.metric=='verified_collections',Payment.verification_status=='VERIFIED',Payment.currency=='LKR',Payment.verified_at>=w.c.lo,Payment.verified_at<w.c.hi).group_by(w.c.tid)
    return {tid:Decimal(value or 0) for tid,value in list(orders)+list(payments)}
