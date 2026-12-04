"""Manual, scoped reminder preparation. No commercial state is inferred or written here."""
import hashlib,hmac,json,re,secrets
from datetime import datetime,timedelta,date
from decimal import Decimal
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import func,or_,and_,case,literal
from models import User,Customer,Lead,SalesOrder,SalesPayment,WhatsAppConversation as C,WhatsAppConversationMessage as M,MarketingConsent
from sales_pipeline_models import SalesOpportunity as O
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderPermission as Permission,PaymentReminderBatch as Batch,PaymentReminderOperation as Operation,PaymentReminderResponse as Response,PaymentReminderEvent as Event
from settings import settings
import staff_access,conversation_access,opportunity_identity
import payment_reminder_meta as meta
from marketing_identity import phone

CONFIRMED={'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'}
FINAL={'FAILED','SKIPPED','CANCELLED','EXPIRED'}
def authorize(user,cap='view',write=False,admin=False):
    if not user or not user.is_active or not staff_access.allowed(user,'payment_reminder.'+cap) or not staff_access.allowed(user,'whatsapp') or admin and user.role!='ADMIN':raise HTTPException(403,'Explicit Payment Reminder permission and Inbox access required')
    if write and (not settings.PAYMENT_REMINDER_FLOW_ENABLED or not settings.SALES_PIPELINE_ENABLED or not settings.SALES_ORDERS_ENABLED):raise HTTPException(404,'Payment Reminder sending/preparation is disabled; history is retained')
def replyable_ids(db,u,ids):
    from models import ConversationShare
    q=db.query(C.id).filter(C.id.in_(ids or [-1]))
    if u.role!='ADMIN':q=q.filter(or_(C.assigned_to_user_id==u.id,db.query(ConversationShare.id).filter(ConversationShare.conversation_id==C.id,ConversationShare.user_id==u.id,ConversationShare.can_reply.is_(True)).exists()))
    return {cid for cid, in q}
def operation_scope(db,u):
    authorize(u,'history')
    q=db.query(Operation).join(C,C.id==Operation.conversation_id)
    ids=conversation_access.scope(db.query(C.id),u).subquery();q=q.filter(C.id.in_(__import__('sqlalchemy').select(ids.c.id)))
    if u.role!='ADMIN' and not staff_access.allowed(u,'payment_reminder.team'):q=q.filter(C.assigned_to_user_id==u.id)
    return q
def policy(db):
    row=db.get(Policy,1);return {**meta.DEFAULT,**(row.data if row else {})}
def audit(db,actor,action,batch=None,operation=None,**detail):
    db.add(Event(actor_id=actor.id if actor else None,action=action,batch_id=batch.id if batch else operation.batch_id if operation else None,operation_id=operation.id if operation else None,detail=detail))
def save_policy(db,u,p):
    authorize(u,'settings',admin=True)
    if not isinstance(p,dict) or set(p)!={'version','config'}:raise HTTPException(422,'Version and complete configuration required')
    meta.validate(p['config']);row=db.query(Policy).filter_by(id=1).with_for_update().one_or_none()
    if type(p['version']) is not int or p['version']!=(row.version if row else 0):raise HTTPException(409,'Configuration changed; reload')
    if not row:row=Policy(id=1,version=0);db.add(row)
    row.data=p['config'];row.version+=1;row.verification={};audit(db,u,'CONFIGURATION_SAVED',version=row.version,hash=meta.fingerprint(row.data));db.commit();return row

def base(db,u,p=None):
    authorize(u);p=p or {}
    paid=db.query(SalesPayment.sales_order_id.label('oid'),func.sum(SalesPayment.amount).label('paid'),func.sum(case((SalesPayment.verification_status=='PENDING',SalesPayment.amount),else_=0)).label('claims')).filter(SalesPayment.currency=='LKR',SalesPayment.verification_status=='VERIFIED').group_by(SalesPayment.sales_order_id).subquery()
    last=db.query(Operation.opportunity_id.label('oid'),func.max(Operation.created_at).label('reminded')).filter(Operation.sent_at.is_not(None)).group_by(Operation.opportunity_id).subquery()
    incoming=db.query(M.phone_number.label('phone'),func.max(M.created_at).label('received')).filter(M.direction=='inbound').group_by(M.phone_number).subquery()
    balance=case((SalesOrder.grand_total>func.coalesce(paid.c.paid,0),SalesOrder.grand_total-func.coalesce(paid.c.paid,0)),else_=0)
    latest=func.coalesce(C.last_customer_message_at,incoming.c.received)
    q=db.query(O,C,SalesOrder,balance.label('balance'),last.c.reminded,latest.label('received')).join(C,C.id==O.conversation_id).outerjoin(Lead,Lead.id==O.lead_id).outerjoin(SalesOrder,SalesOrder.id==O.order_id).outerjoin(paid,paid.c.oid==SalesOrder.id).outerjoin(last,last.c.oid==O.id).outerjoin(incoming,incoming.c.phone==C.phone_number)
    ids=conversation_access.scope(db.query(C.id),u).subquery();q=q.filter(O.conversation_id.in_(__import__('sqlalchemy').select(ids.c.id)))
    if u.role!='ADMIN' and not staff_access.allowed(u,'payment_reminder.team'):q=q.filter(C.assigned_to_user_id==u.id)
    # Include exclusions for operator review; never select standalone external opportunities.
    if not p.get('include_other_stages'):q=q.filter(or_(and_(O.independent==1,O.data['stage'].as_string()=='PAYMENT'),and_(O.independent==0,O.active_conversation_id.is_not(None),Lead.status.in_(['PAYMENT_PENDING','PAID']))))
    if p.get('q'):q=q.filter(or_(C.customer_name.ilike('%'+str(p['q'])[:100]+'%'),O.data['product'].as_string().ilike('%'+str(p['q'])[:100]+'%'),SalesOrder.internal_order_number.ilike('%'+str(p['q'])[:100]+'%')))
    for k,col in [('staff',C.assigned_to_user_id),('opportunity',O.id),('conversation',C.id),('order',O.order_id)]:
        if p.get(k):
            try:value=int(p[k]);assert value>0
            except (ValueError,TypeError,AssertionError):raise HTTPException(422,'Invalid record filter') from None
            q=q.filter(col==value)
    now=datetime.utcnow();cutoff=now-timedelta(hours=24)
    if p.get('window')=='open':q=q.filter(latest>cutoff,latest<=now)
    elif p.get('window')=='closed':q=q.filter(latest<=cutoff)
    elif p.get('window')=='unknown':q=q.filter(latest.is_(None))
    if p.get('reference')=='missing':q=q.filter(O.order_id.is_(None))
    elif p.get('reference')=='existing':q=q.filter(O.order_id.is_not(None))
    if p.get('reminded')=='never':q=q.filter(last.c.reminded.is_(None))
    elif p.get('reminded')=='yes':q=q.filter(last.c.reminded.is_not(None))
    if p.get('response') in {'awaiting','responded'}:
        exists=db.query(Operation.id).filter(Operation.opportunity_id==O.id,Operation.sent_at.is_not(None),Operation.response_status!='NO_RESPONSE').exists()
        q=q.filter(~exists if p['response']=='awaiting' else exists)
    today=__import__('sales_pipeline').today()
    if p.get('overdue')=='true':q=q.filter(O.payment_date<today)
    if p.get('missing_date')=='true':q=q.filter(O.payment_date.is_(None))
    for k,op in [('min',lambda x:balance>=x),('max',lambda x:balance<=x)]:
        if p.get(k):
            try:value=Decimal(p[k]);assert value.is_finite() and value>=0
            except Exception:raise HTTPException(422,'Invalid amount filter') from None
            q=q.filter(op(value))
    for k,col in [('start',O.payment_date),('end',O.payment_date)]:
        if p.get(k):
            try:value=date.fromisoformat(p[k])
            except (ValueError,TypeError):raise HTTPException(422,'Valid business dates required') from None
            q=q.filter(col>=value if k=='start' else col<=value)
    sorts={'highest':balance.desc(),'lowest':balance.asc(),'overdue':O.payment_date.asc().nullslast(),'expected':O.payment_date.asc().nullslast(),'activity':latest.desc().nullslast(),'oldest_reminder':last.c.reminded.asc().nullsfirst(),'newest_reminder':last.c.reminded.desc().nullslast(),'first':O.id.asc()}
    if p.get('sort','highest') not in sorts:raise HTTPException(422,'Invalid reminder sort')
    return q.order_by(sorts[p.get('sort','highest')],O.id.asc())

def project(db,tuples,c=None,u=None):
    if not tuples:return []
    c=c or policy(db);ops=[t[0] for t in tuples];identities=opportunity_identity.resolve_many(db,ops)
    oids=[o.order_id for o in ops if o.order_id];cids=[t[1].id for t in tuples];ids=[o.id for o in ops]
    permissions={p.opportunity_id:p for p in db.query(Permission).filter(Permission.opportunity_id.in_(ids or [-1]))}
    sums={oid:(Decimal(verified or 0),Decimal(claims or 0)) for oid,verified,claims in db.query(SalesPayment.sales_order_id,func.sum(case((SalesPayment.verification_status=='VERIFIED',SalesPayment.amount),else_=0)),func.sum(case((SalesPayment.verification_status=='PENDING',SalesPayment.amount),else_=0))).filter(SalesPayment.sales_order_id.in_(oids or [-1]),SalesPayment.currency=='LKR').group_by(SalesPayment.sales_order_id)}
    customers={v.id:v for v in db.query(Customer).filter(Customer.id.in_({v['customer_id'] for v in identities.values() if v['customer_id']} or {-1}))}
    contacts=list(db.query(MarketingConsent).filter(or_(MarketingConsent.conversation_id.in_(cids or [-1]),MarketingConsent.phone_e164.in_([phone(t[1].phone_number) for t in tuples] or ['none']))))
    recent=db.query(Operation.opportunity_id.label('oid'),func.max(Operation.created_at).label('latest')).filter(Operation.opportunity_id.in_(ids or [-1])).group_by(Operation.opportunity_id).subquery()
    histories=list(db.query(Operation).join(recent,recent.c.oid==Operation.opportunity_id).filter(or_(Operation.created_at==recent.c.latest,Operation.active_obligation.is_not(None))).order_by(Operation.created_at.desc(),Operation.id.desc()))
    last_sent=dict(db.query(Operation.opportunity_id,func.max(Operation.sent_at)).filter(Operation.opportunity_id.in_(ids or [-1])).group_by(Operation.opportunity_id).all())
    latest={};active={}
    for h in histories:
        latest.setdefault(h.opportunity_id,h)
        if h.active_obligation:active[h.opportunity_id]=h
    staff=dict(db.query(User.id,User.username).filter(User.id.in_({t[1].assigned_to_user_id for t in tuples if t[1].assigned_to_user_id} or {-1})))
    reply_shared=set()
    if u and u.role!='ADMIN':
        from models import ConversationShare
        reply_shared={cid for cid, in db.query(ConversationShare.conversation_id).filter(ConversationShare.user_id==u.id,ConversationShare.can_reply.is_(True),ConversationShare.conversation_id.in_(cids or [-1]))}
    rows=[];now=datetime.utcnow()
    for o,conv,order,balance,last,received in tuples:
        identity=identities[o.id];errors=[];customer=customers.get(identity['customer_id']);permission=permissions.get(o.id);previous=latest.get(o.id);claim=active.get(o.id)
        if u and u.role!='ADMIN' and conv.assigned_to_user_id!=u.id and conv.id not in reply_shared:errors.append('READ_ONLY_CONVERSATION')
        if o.independent and not settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED:errors.append('OPPORTUNITY_WORKFLOW_DISABLED')
        if identity['stage']!='PAYMENT':errors.append('NOT_PAYMENT_PENDING')
        if identity['identity_conflicts'] or identity['stage_issue']:errors.append('IDENTITY_OR_STAGE_CONFLICT')
        recipient=phone(conv.phone_number)
        if not recipient or not re.fullmatch(r'[1-9]\d{7,14}',conv.phone_number):errors.append('INVALID_API_RECIPIENT')
        if o.channel=='EXTERNAL':errors.append('EXTERNAL_ONLY')
        if not customer or phone(customer.phone)!=recipient:errors.append('REGISTERED_PURCHASER_REVIEW')
        if not order:errors.append('MISSING_ORDER_REFERENCE')
        elif order.crm_conversation_id!=conv.id or phone(order.whatsapp_phone)!=recipient or order.sales_channel in {'POS','EXTERNAL'}:errors.append('ORDER_ASSOCIATION_CONFLICT')
        if order and order.currency!='LKR':errors.append('UNSUPPORTED_CURRENCY')
        if order and (order.order_status in {'CANCELLED','RETURNED','DELIVERED','DISPATCHED'} or order.fulfillment_status in {'DELIVERED','RETURNED','CANCELLED'}):errors.append('CLOSED_OR_FULFILLED_ORDER')
        verified,claims=sums.get(o.order_id,(Decimal(0),Decimal(0)))
        if order and (order.payment_status in {'PAID','REFUNDED','PARTIALLY_REFUNDED'} or verified>=order.grand_total):errors.append('FULLY_PAID_OR_REFUNDED')
        if claims>0:errors.append('UNVERIFIED_CLAIM_REQUIRES_REVIEW')
        if order and order.order_status not in {'CONFIRMED','PROCESSING'} and not (order.order_status=='DRAFT' and c.get('allow_draft_confirmation') and permission and permission.commitment):errors.append('NOT_CONFIRMED_OBLIGATION')
        if order and (order.shopify_sync_status in {'SYNCING','RECONCILIATION_REQUIRED'} or order.shopify_lifecycle_status=='RECONCILIATION_REQUIRED'):errors.append('ORDER_RECONCILIATION_REQUIRED')
        matches=[v for v in contacts if v.conversation_id==conv.id or v.phone_e164==recipient]
        if len({v.id for v in matches})>1 or any(v.identity_conflict or v.needs_review or v.status=='OPTED_OUT' for v in matches) or conv.ad_flow_opted_out:errors.append('OPT_OUT_OR_CONSENT_REVIEW')
        if not permission or not permission.allowed or not permission.evidence or not permission.commitment:errors.append('UTILITY_PERMISSION_AND_COMMITMENT_REQUIRED')
        reference=order.internal_order_number if order and c['reference_kind']=='CRM' else (order.shopify_draft_order_name if c['reference_kind']=='SHOPIFY_DRAFT' else order.shopify_order_name) if order else None
        if not reference:errors.append('MISSING_ORDER_REFERENCE')
        if c['reference_kind']!='CRM' and order and order.shopify_sync_status!='SYNCED':errors.append('REFERENCE_NOT_VERIFIED')
        if claim and claim.status not in FINAL:errors.append('ACTIVE_REMINDER_CYCLE')
        if last_sent.get(o.id) and now-last_sent[o.id]<timedelta(hours=c['cooldown_hours']):errors.append('COOLDOWN')
        window='Unknown' if not received or received>now else 'Open' if now-received<timedelta(hours=24) else 'Closed'
        money_balance=max(Decimal(0),Decimal(order.grand_total)-verified) if order else Decimal(0)
        invariant={'opportunity_version':o.version,'order_id':o.order_id,'order_updated':order.updated_at.isoformat() if order else None,'status':order.order_status if order else None,'paid':str(verified),'claims':str(claims),'recipient':conv.phone_number,'customer_id':identity['customer_id'],'assignment_version':conv.assignment_version,'owner_id':conv.assigned_to_user_id,'permission_version':permission.version if permission else None,'permission_hash':meta.digest([permission.allowed,permission.evidence,permission.commitment]) if permission else None,'consent_versions':[(v.id,v.version) for v in matches],'reference':reference,'reference_kind':c['reference_kind']}
        rows.append({'id':o.id,'version':o.version,'conversation_id':conv.id,'customer_id':identity['customer_id'],'customer':customer.name if customer else conv.customer_name or 'Review required','recipient':conv.phone_number,'product':o.data.get('product',''),'stage':identity['stage'],'order_id':o.order_id,'reference':reference,'order_status':order.order_status if order else None,'confirmed_value':str(order.grand_total) if order and order.order_status in CONFIRMED else '0','verified':str(verified),'claims':str(claims),'outstanding':str(money_balance) if order and order.order_status in CONFIRMED else '0','estimate':str(o.estimated) if o.estimated is not None else None,'payment_date':o.payment_date.isoformat() if o.payment_date else None,'overdue_days':max(0,(__import__('sales_pipeline').today()-o.payment_date).days) if o.payment_date else 0,'window':window,'last_reminder':previous.sent_at.isoformat()+'Z' if previous and previous.sent_at else None,'response':previous.response_status if previous else 'NO_RESPONSE','owner':staff.get(conv.assigned_to_user_id,'Unassigned'),'eligible':not errors,'reasons':list(dict.fromkeys(errors)),'permission_version':permission.version if permission else 0,'permission_evidence':permission.evidence if permission else None,'fingerprint':meta.digest(invariant),'invariant':invariant})
    return rows

def access_context(db,u,p):
    """Read-only exact selection for review; sending retains all separate gates."""
    authorize(u)
    if not isinstance(p,dict) or not p or set(p)-{'conversation','opportunity','order'}:raise HTTPException(422,'Provide an exact conversation, opportunity or order context')
    filters={'include_other_stages':True}
    for key,value in p.items():
        try:parsed=int(value);assert parsed>0 and str(parsed)==str(value)
        except (TypeError,ValueError,AssertionError):raise HTTPException(422,'Context IDs must be positive integers') from None
        filters[key]=str(parsed)
    if 'conversation' in filters and 'opportunity' not in filters and 'order' not in filters:
        matches=base(db,u,filters).filter(O.active_conversation_id==int(filters['conversation'])).limit(2).all()
    else:matches=base(db,u,filters).limit(2).all()
    if len(matches)!=1:return {'eligible':False,'review_available':False,'reason':'SELECT_EXACT_OPPORTUNITY'}
    row=project(db,matches,u=u)[0]
    if {'IDENTITY_OR_STAGE_CONFLICT','ORDER_ASSOCIATION_CONFLICT'} & set(row['reasons']):return {'eligible':False,'review_available':False,'reason':'IDENTITY_REVIEW_REQUIRED'}
    c=policy(db);pol=db.get(Policy,1)
    send_ready=bool(row['eligible'] and settings.PAYMENT_REMINDER_FLOW_ENABLED and settings.SALES_PIPELINE_ENABLED and settings.SALES_ORDERS_ENABLED and staff_access.allowed(u,'payment_reminder.prepare') and staff_access.allowed(u,'payment_reminder.send') and c['enabled'] and pol and meta.current(c,pol.verification))
    return {'eligible':send_ready,'review_available':True,'opportunity_id':row['id'],'conversation_id':row['conversation_id'],'customer_id':row['customer_id'],'order_id':row['order_id'],'reasons':row['reasons'],'url':'/crm/payment-reminders?opportunity='+str(row['id'])}

def listing(db,u,p):
    try:page=int(p.get('page',1));assert 1<=page<=10000
    except Exception:raise HTTPException(422,'Invalid page') from None
    if p.get('opportunity'):p={**p,'include_other_stages':True}
    q=base(db,u,p);total=q.order_by(None).count();rows=project(db,q.offset((page-1)*25).limit(25).all(),u=u)
    return {'rows':[{k:v for k,v in row.items() if k!='invariant'} for row in rows],'total':total,'page':page,'page_size':25,'candidate_count_is_not_eligible_count':True}

def selected(db,u,p):
    if not isinstance(p,dict) or set(p)-{'ids','filters','all_filtered','exclude','mode'}:raise HTTPException(422,'Invalid selection')
    filters=p.get('filters',{})
    if not isinstance(filters,dict):raise HTTPException(422,'Filters must be an object')
    mode=p.get('mode','individual');filters={**filters}
    if mode not in {'individual','all','first20','highest20','lowest20','overdue','closed'} or ('all_filtered' in p and type(p['all_filtered']) is not bool):raise HTTPException(422,'Explicit selection mode and boolean filtered-selection intent required')
    if mode in {'highest20','lowest20','first20'}:filters['sort']={'highest20':'highest','lowest20':'lowest','first20':'first'}[mode]
    if mode=='overdue':filters['overdue']='true'
    if mode=='closed':filters['window']='closed'
    ids=p.get('ids',[]);exclude=p.get('exclude',[])
    if not isinstance(ids,list) or not isinstance(exclude,list) or len(ids)>50000 or len(exclude)>50000 or any(type(v) is not int or v<=0 for v in ids+exclude):raise HTTPException(422,'Explicit valid opportunity IDs/exclusions required')
    q=base(db,u,filters)
    if not p.get('all_filtered') and mode=='individual':q=q.filter(O.id.in_(ids or [-1]))
    if exclude:q=q.filter(O.id.notin_(exclude))
    rows=[]
    for offset in range(0,50000,250):
        tuples=q.offset(offset).limit(250).all()
        rows.extend(project(db,tuples,u=u))
        if mode.endswith('20'):
            rows=[r for r in rows if r['eligible']][:20]
            if len(rows)>=20:break
        if len(tuples)<250:break
    else:raise HTTPException(422,'Selection exceeds 50,000 candidates; narrow filters')
    return rows

def permission(db,u,oid,p):
    authorize(u,'prepare',True);o=db.query(O).filter_by(id=oid).with_for_update().one_or_none()
    if not o or not o.conversation_id:raise HTTPException(404,'API opportunity required')
    conversation_access.require_owned(db,u,o.conversation_id)
    if not isinstance(p,dict) or set(p)!={'version','allowed','evidence','commitment'} or type(p['allowed']) is not bool or any(not isinstance(p[k],str) or not 5<=len(p[k].strip())<=n for k,n in [('evidence',500),('commitment',1000)]):raise HTTPException(422,'Record actual utility messaging permission evidence and genuine purchase commitment')
    row=db.get(Permission,oid)
    if type(p['version']) is not int or p['version']!=(row.version if row else 0):raise HTTPException(409,'Permission evidence changed')
    if not row:row=Permission(opportunity_id=oid,version=0,actor_id=u.id);db.add(row)
    row.version+=1;row.actor_id=u.id;row.allowed=p['allowed'];row.evidence=p['evidence'].strip();row.commitment=p['commitment'].strip()
    audit(db,u,'UTILITY_PERMISSION_REVIEWED',opportunity_id=oid,version=row.version,allowed=row.allowed);db.commit();return row.version

def flow_token(op):
    if not settings.META_APP_SECRET:raise HTTPException(409,'Signature secret unavailable')
    sig=hmac.new(settings.META_APP_SECRET.encode(),('payment-reminder:'+op.id+':'+op.snapshot['nonce']).encode(),hashlib.sha256).hexdigest()
    return 'ppr:'+op.id+':'+sig

def batch_access(db,u,bid,cap='history',lock=False):
    authorize(u,cap);q=db.query(Batch).filter_by(id=bid);b=q.with_for_update().one_or_none() if lock else q.one_or_none()
    if not b or b.actor_id!=u.id and u.role!='ADMIN' and not staff_access.allowed(u,'payment_reminder.team'):raise HTTPException(404,'Batch not found')
    operations=db.query(Operation).filter_by(batch_id=bid).all()
    needed={op.conversation_id for op in operations}
    visible={cid for cid, in conversation_access.scope(db.query(C.id),u).filter(C.id.in_(needed or {-1}))}
    if needed-visible:raise HTTPException(404,'Batch conversation access removed')
    return b,operations

def preview(db,u,p,key):
    authorize(u,'prepare',True);c=policy(db);pol=db.get(Policy,1)
    if not pol or not meta.current(c,pol.verification):raise HTTPException(409,'Fresh approved template/Flow verification required')
    if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',key):raise HTTPException(422,'Stable preview idempotency key required')
    prior=db.query(Batch).filter_by(request_key=key).one_or_none()
    if prior:
        if prior.actor_id!=u.id or prior.request_hash!=meta.digest(p):raise HTTPException(409,'Preview key belongs to another request')
        return prior
    rows=selected(db,u,p);missing=[v for v in p.get('ids',[]) if v not in {r['id'] for r in rows}];eligible=[r for r in rows if r['eligible']]
    if len(eligible)>c['max_batch']:raise HTTPException(422,f"Selection contains {len(eligible)} eligible reminders; dispatch limit is {c['max_batch']}. Narrow the batch; selection is not limited to 20.")
    excluded=[{'id':v,'reasons':['SCOPE_OR_STATE_CHANGED']} for v in missing]+[{'id':r['id'],'reasons':r['reasons']} for r in rows if not r['eligible']]
    reserved=[];seen=set()
    needed={r['conversation_id'] for r in eligible}
    if needed-replyable_ids(db,u,needed):raise HTTPException(403,'Conversation reply access removed')
    order_ids={r['order_id'] for r in eligible}
    db.query(SalesOrder).filter(SalesOrder.id.in_(order_ids or {-1})).order_by(SalesOrder.id).with_for_update().all()
    active_keys={key for key, in db.query(Operation.active_obligation).filter(Operation.active_obligation.in_(['order:'+str(v) for v in order_ids] or ['none']))}
    for row in sorted(eligible,key=lambda r:r['order_id']):
        obligation='order:'+str(row['order_id'])
        if obligation in seen or obligation in active_keys:excluded.append({'id':row['id'],'reasons':['DUPLICATE_OBLIGATION']});continue
        seen.add(obligation);reserved.append((row,obligation))
    b=Batch(id=uuid4().hex,actor_id=u.id,request_key=key,request_hash=meta.digest(p),config_hash=meta.fingerprint(c),selection={'filters':p.get('filters',{}),'selected':len(rows)+len(missing),'excluded':excluded,'eligible':len(reserved),'unique_customers':len({row['customer_id'] for row,_ in reserved}),'unique_recipients':len({row['recipient'] for row,_ in reserved}),'duplicate_obligations':sum('DUPLICATE_OBLIGATION' in item['reasons'] for item in excluded)},expires_at=datetime.utcnow()+timedelta(minutes=20));db.add(b);db.flush()
    response_keys=meta.completion_keys(c['flow_json'])
    for row,obligation in reserved:
        op=Operation(id=uuid4().hex,batch_id=b.id,actor_id=u.id,opportunity_id=row['id'],conversation_id=row['conversation_id'],customer_id=row['customer_id'],order_id=row['order_id'],active_obligation=obligation,snapshot={**row,'response_keys':response_keys,'nonce':secrets.token_hex(24),'config':{k:v for k,v in c.items() if k!='flow_json'},'contract_hash':meta.fingerprint(c),'verification_checked_at':pol.verification['checked_at'],'phone_id':settings.META_WHATSAPP_PHONE_NUMBER_ID,'template_body':pol.verification['body']},token_hash='')
        op.token_hash=hashlib.sha256(flow_token(op).encode()).hexdigest();db.add(op)
    audit(db,u,'PREVIEW_CREATED',batch=b,selected=len(rows),reserved=len(seen),config_hash=b.config_hash);db.commit();return b

def approve(db,u,bid,p):
    authorize(u,'send',True);b,ops=batch_access(db,u,bid,'prepare',True);c=policy(db)
    if not ops:raise HTTPException(409,'No eligible reminder operations in this preview')
    if len(ops)>1:
        authorize(u,'bulk',True)
        if not settings.PAYMENT_REMINDER_BULK_SEND_ENABLED:raise HTTPException(404,'Bulk sending disabled')
    if len(ops)>=c['large_batch'] and u.role!='ADMIN':raise HTTPException(403,'Administrator approval required for this batch size')
    if not isinstance(p,dict) or p.get('confirmation')!='SEND APPROVED REMINDERS' or p.get('version')!=b.version:raise HTTPException(409,'Explicit confirmation and current preview version required')
    if b.status=='QUEUED':return b
    if b.status!='PREVIEW' or b.expires_at<datetime.utcnow() or b.config_hash!=meta.fingerprint(c):raise HTTPException(409,'Preview expired or changed; prepare a fresh preview')
    if not c['enabled'] or not meta.current(c,db.get(Policy,1).verification):raise HTTPException(409,'Sending policy or verification unavailable')
    needed={op.conversation_id for op in ops}
    if needed-replyable_ids(db,u,needed):raise HTTPException(403,'Conversation reply access removed')
    for op in ops:
        if op.snapshot.get('verification_checked_at')!=db.get(Policy,1).verification.get('checked_at'):raise HTTPException(409,'Verification changed; prepare a fresh preview')
        op.status='QUEUED'
    b.status='QUEUED';b.approved_by_id=u.id;b.approved_at=datetime.utcnow();b.expires_at=datetime.utcnow()+min(timedelta(hours=6),timedelta(minutes=20,seconds=len(ops)*c['interval_seconds']));b.version+=1;audit(db,u,'DISPATCH_APPROVED',batch=b,version=b.version,count=len(ops));db.commit();return b

def control(db,u,bid,p):
    b,ops=batch_access(db,u,bid,'send',True)
    if not isinstance(p,dict) or p.get('action') not in {'pause','resume','cancel'}:raise HTTPException(422,'Choose pause, resume or cancel remaining')
    action=p['action']
    if action=='resume':
        authorize(u,'send',True)
        if b.status!='PAUSED':raise HTTPException(409,'Only paused batches can resume')
        if b.expires_at<datetime.utcnow():raise HTTPException(409,'Dispatch approval expired; cancel remaining and prepare a fresh reviewed preview')
        if len(ops)>1:authorize(u,'bulk',True)
        if len(ops)>1 and not settings.PAYMENT_REMINDER_BULK_SEND_ENABLED:raise HTTPException(404,'Bulk disabled')
        c=policy(db)
        if not c['enabled'] or not meta.current(c,db.get(Policy,1).verification):raise HTTPException(409,'Fresh verification required before resuming unsent reminders')
        b.status='QUEUED';b.reason=None
    elif action=='pause':b.status='PAUSED';b.reason='PAUSED_BY_OPERATOR'
    else:
        b.status='CANCELLED';b.reason='CANCELLED_REMAINING'
        for op in ops:
            if op.status in {'PREVIEW','QUEUED'}:op.status='CANCELLED';op.active_obligation=None
    b.version+=1;audit(db,u,'BATCH_'+action.upper(),batch=b,version=b.version);db.commit();return b

def new_cycle(db,u,oid,p):
    authorize(u,'retry',True);op=operation_scope(db,u).filter(Operation.id==oid).with_for_update(of=Operation).one_or_none()
    if not op:raise HTTPException(404,'Reminder not found')
    conversation_access.require_owned(db,u,op.conversation_id)
    if not isinstance(p,dict) or not isinstance(p.get('reason'),str) or not 10<=len(p['reason'])<=500:raise HTTPException(422,'Reviewed follow-up reason required')
    if op.status in {'SENDING','UNKNOWN','QUEUED','PREVIEW'} or op.response_status in {'LATER','NOT_REQUIRED','REVIEW_REQUIRED'}:raise HTTPException(409,'Uncertain, pending, stopped or review cycles cannot be replayed')
    if op.sent_at and datetime.utcnow()-op.sent_at<timedelta(hours=policy(db)['cooldown_hours']):raise HTTPException(409,'Cooldown still active')
    op.active_obligation=None;audit(db,u,'NEW_CYCLE_AUTHORIZED',operation=op,reason=p['reason']);db.commit()

def prepare_drafts(db,u,p):
    authorize(u,'drafts',True)
    import main,loyalty_service,customer_registration
    from sales_order_service import create_draft
    from sales_pipeline_models import SalesPipelineEvent
    main._require_sales_orders_enabled();main._require_sales_permission(u,'create')
    if not isinstance(p,dict) or not isinstance(p.get('items'),list) or not 1<=len(p['items'])<=50 or p.get('confirmation')!='PREPARE REVIEWED DRAFTS':raise HTTPException(422,'Review 1–50 complete order payloads separately from sending')
    results=[]
    for item in p['items']:
        try:
            with db.begin_nested():
                if not isinstance(item,dict) or type(item.get('opportunity_id')) is not int:raise HTTPException(422,'Explicit opportunity required')
                o=db.query(O).filter_by(id=item['opportunity_id']).with_for_update().one_or_none()
                if not o or not o.conversation_id or o.channel=='EXTERNAL':raise HTTPException(404,'API opportunity required')
                conv=conversation_access.require_owned(db,u,o.conversation_id)
                if o.order_id:
                    existing=db.get(SalesOrder,o.order_id)
                    if not existing or existing.crm_conversation_id!=conv.id:raise HTTPException(409,'Existing order association requires review')
                    results.append({'id':o.id,'order_id':o.order_id,'reused':True});continue
                if o.version!=item.get('version') or o.data.get('stage')!='PAYMENT':raise HTTPException(409,'Opportunity changed or not a genuine payment commitment')
                used=db.query(O.order_id).filter(O.order_id.is_not(None))
                if db.query(SalesOrder.id).filter(SalesOrder.crm_conversation_id==conv.id,SalesOrder.id.notin_(used)).first():raise HTTPException(409,'Unlinked existing order requires canonical reconciliation before another draft')
                first=db.query(SalesPipelineEvent).filter_by(opportunity_id=o.id).order_by(SalesPipelineEvent.id).first()
                creator=db.get(User,first.actor_id) if first and first.actor_id else None
                if not creator or not creator.is_active:raise HTTPException(409,'Original staff attribution evidence requires review')
                payload=item.get('order')
                if not isinstance(payload,dict) or payload.get('crm_conversation_id')!=conv.id or not payload.get('customer_id') or not payload.get('lines'):raise HTTPException(422,'Complete purchaser, exact conversation and verified product lines required')
                customer_registration.association(db,payload['customer_id'],conv.phone_number)
                resolved=opportunity_identity.resolve_many(db,[o])[o.id]
                if resolved['stage']!='PAYMENT' or resolved['identity_conflicts'] or resolved['customer_id'] not in (None,payload['customer_id']):raise HTTPException(409,'Opportunity/customer identity differs')
                if main._sales_payload_has_discount(payload):main._require_sales_permission(u,'approve_discount')
                payload=loyalty_service.prepare_order(db,main._verify_sales_order_products(payload),actor=u.username)
                db.refresh(u);authorize(u,'drafts',True);main._require_sales_permission(u,'create');conversation_access.require_owned(db,u,conv.id)
                from sales_order_service import calculate_order
                total=calculate_order(payload['lines'],payload.get('order_discount',0),payload.get('shipping_total',0),payload.get('tax_total',0),payload.get('service_total',0))
                if str(item.get('expected_total'))!=str(total.grand_total):raise HTTPException(409,'Current price or totals changed; review the server quote again')
                row,_=create_draft(db,payload,creator.username,'payment-reminder-draft:'+str(o.id),commit=False)
                if row.crm_conversation_id!=conv.id or row.customer_id!=payload['customer_id']:raise HTTPException(409,'Existing draft key conflicts with reviewed identity')
                before=dict(o.data);o.order_id=row.id;o.data={**before,'order_id':row.id};o.version+=1
                db.add(SalesPipelineEvent(opportunity_id=o.id,actor_id=u.id,previous=before,current=o.data,key='reminder-draft:'+str(o.id)))
                audit(db,u,'DRAFT_PREPARED',opportunity_id=o.id,order_id=row.id,original_creator=creator.id)
                results.append({'id':o.id,'order_id':row.id,'reference':row.internal_order_number,'reused':False})
        except (HTTPException,main.SalesOrderValidationError) as e:results.append({'id':item.get('opportunity_id') if isinstance(item,dict) else None,'review_required':str(e.detail) if isinstance(e,HTTPException) else str(e)})
    db.commit();return {'results':results,'shopify_mutations':0,'messages_sent':0}

def public_operation(op):
    values={'ORDER_REFERENCE':op.snapshot['reference'],'CUSTOMER_NAME':op.snapshot['customer'],'OUTSTANDING':op.snapshot['outstanding']}
    rendered=op.snapshot['template_body']
    for i,k in enumerate(op.snapshot['config']['body_mapping'],1):rendered=re.sub(r'\{\{\s*'+str(i)+r'\s*\}\}',lambda _:values[k],rendered)
    return {'id':op.id,'operator_id':op.actor_id,'batch_id':op.batch_id,'opportunity_id':op.opportunity_id,'conversation_id':op.conversation_id,'order_id':op.order_id,'customer':op.snapshot['customer'],'recipient':op.snapshot['recipient'],'reference':op.snapshot['reference'],'window':op.snapshot['window'],'last_reminder':op.snapshot['last_reminder'],'status':op.status,'reason':op.reason,'provider_id':op.provider_id,'delivery':op.delivery_status,'response':op.response_status,'response_review':op.response_review,'created_at':op.created_at.isoformat()+'Z','sent_at':op.sent_at.isoformat()+'Z' if op.sent_at else None,'variables':{k:values[k] for k in op.snapshot['config']['body_mapping']},'flow_data':{k:values[v] for k,v in op.snapshot['config']['flow_action_data'].items()},'template_body':op.snapshot['template_body'],'rendered_body':rendered,'header':[v.get('text','') for v in op.snapshot['config']['components'] if v.get('type')=='HEADER'],'footer':[v.get('text','') for v in op.snapshot['config']['components'] if v.get('type')=='FOOTER'],'flow_button':next(v['buttons'][op.snapshot['config']['button_index']].get('text','Open Flow') for v in op.snapshot['config']['components'] if v.get('type')=='BUTTONS'),'template_name':meta.NAME,'language':meta.LANGUAGE,'waba_id':op.snapshot['config']['waba_id'],'phone_id':op.snapshot['phone_id']}

def batch_public(db,u,bid,cap='history'):
    b,ops=batch_access(db,u,bid,cap)
    counts={}
    for op in ops:counts[op.status]=counts.get(op.status,0)+1
    response_counts={k:sum(op.response_status==k for op in ops) for k in ['NO_RESPONSE','WILL_PAY','LATER','NOT_REQUIRED','REVIEW_REQUIRED']}
    accepted=sum(op.sent_at is not None for op in ops);responded=sum(op.sent_at is not None and op.response_status!='NO_RESPONSE' for op in ops)
    first=db.query(Operation.order_id.label('oid'),func.min(Operation.sent_at).label('sent')).filter(Operation.batch_id==bid,Operation.sent_at.is_not(None)).group_by(Operation.order_id).subquery()
    after=db.query(SalesPayment.sales_order_id.label('oid'),func.sum(SalesPayment.amount).label('amount')).join(first,first.c.oid==SalesPayment.sales_order_id).filter(SalesPayment.verification_status=='VERIFIED',SalesPayment.currency=='LKR',SalesPayment.verified_at>=first.c.sent).group_by(SalesPayment.sales_order_id).subquery()
    all_paid=db.query(SalesPayment.sales_order_id.label('oid'),func.sum(SalesPayment.amount).label('amount')).filter(SalesPayment.verification_status=='VERIFIED',SalesPayment.currency=='LKR').group_by(SalesPayment.sales_order_id).subquery()
    outcomes=db.query(func.coalesce(func.sum(after.c.amount),0),func.sum(case((all_paid.c.amount>=SalesOrder.grand_total,1),else_=0)),func.sum(case((and_(all_paid.c.amount>0,all_paid.c.amount<SalesOrder.grand_total),1),else_=0))).select_from(SalesOrder).join(after,after.c.oid==SalesOrder.id).join(all_paid,all_paid.c.oid==SalesOrder.id).one()
    observation={'verified_collections_after':str(outcomes[0]),'fully_paid_after':int(outcomes[1] or 0),'partially_paid_after':int(outcomes[2] or 0),'basis':'Verified payments recorded after the earliest accepted reminder in this batch for exact linked orders. Temporal association does not establish causation or transfer sales credit.'}
    return {'id':b.id,'operator_id':b.actor_id,'approved_by_id':b.approved_by_id,'approved_at':b.approved_at.isoformat()+'Z' if b.approved_at else None,'status':b.status,'reason':b.reason,'version':b.version,'payment_observation':observation,'selection':b.selection,'operations':[public_operation(op) for op in ops],'counts':counts,'response_counts':response_counts,'response_rate':{'unique_responding_obligations':responded,'provider_accepted_obligations':accepted,'percent':round(responded/accepted*100,1) if accepted else None},'charge_information':'Charges may apply — verify applicable WhatsApp messaging rates.','expires_at':b.expires_at.isoformat()+'Z'}

def overview(db,u,p=None):
    rows=selected(db,u,{'all_filtered':True,'filters':p or {}});eligible=[r for r in rows if r['eligible']]
    ids=conversation_access.scope(db.query(C.id),u).subquery();visible=Operation.conversation_id.in_(__import__('sqlalchemy').select(ids.c.id))
    history=db.query(Operation).filter(visible)
    stats={'payment_pending_candidates':len(rows),'eligible_opportunities':len(eligible),'customers_ready':len({r['customer_id'] for r in eligible}),'missing_references':sum('MISSING_ORDER_REFERENCE' in r['reasons'] for r in rows),'open_windows':sum(r['window']=='Open' for r in rows),'closed_windows':sum(r['window']=='Closed' for r in rows),'reminders_accepted':history.filter(Operation.sent_at.is_not(None)).count(),'awaiting_response':history.filter(Operation.sent_at.is_not(None),Operation.response_status=='NO_RESPONSE').count(),'responded':history.filter(Operation.response_status!='NO_RESPONSE').count(),'failed':history.filter(or_(Operation.status=='FAILED',Operation.delivery_status=='failed')).count(),'review_required':history.filter(or_(Operation.status=='UNKNOWN',Operation.response_review.is_(True))).count()}
    if u.role=='ADMIN':stats['review_required']+=db.query(Response).filter(Response.operation_id.is_(None),Response.requires_review.is_(True)).count()
    future=base(db,u,{'include_other_stages':True}).order_by(None).filter(O.data['stage'].as_string()=='FUTURE').with_entities(func.coalesce(func.sum(O.estimated),0)).scalar()
    reasons={}
    for row in rows:
        for reason in row['reasons']:reasons[reason]=reasons.get(reason,0)+1
    return {'counts':stats,'financial':{'confirmed_outstanding':str(sum(Decimal(r['outstanding']) for r in rows)),'unverified_claims':str(sum(Decimal(r['claims']) for r in rows)),'future_estimated':str(future)},'exclusion_reasons':reasons,'definitions':'Candidate counts are not eligible counts. Provider acceptance is not delivery. Claims and opportunity estimates are not collections or confirmed receivables.'}


def inbox_template_previews(db, conversation, messages):
    """Display-only projection of exact sent snapshots, never current policy or tokens."""
    provider_ids = [m.whatsapp_message_id for m in messages
                    if m.direction == 'outbound' and m.response_kind == 'payment_reminder'
                    and m.whatsapp_message_id]
    if not provider_ids:
        return {}
    result = {}
    for op in db.query(Operation).filter(
            Operation.conversation_id == conversation.id,
            Operation.provider_id.in_(provider_ids)).all():
        snapshot = op.snapshot or {}
        if snapshot.get('recipient') != conversation.phone_number:
            continue
        config = snapshot.get('config') or {}
        components = config.get('components') or []
        header = [c['text'] for c in components if c.get('type') == 'HEADER'
                  and isinstance(c.get('text'), str)]
        footer = [c['text'] for c in components if c.get('type') == 'FOOTER'
                  and isinstance(c.get('text'), str)]
        buttons = []
        index = config.get('button_index')
        for component in components:
            options = component.get('buttons') or []
            if (component.get('type') == 'BUTTONS' and type(index) is int
                    and 0 <= index < len(options)):
                button = options[index]
                if button.get('type') == 'FLOW' and isinstance(button.get('text'), str):
                    buttons.append(button['text'])
        result[op.provider_id] = {'header': header, 'footer': footer, 'buttons': buttons}
    return result
