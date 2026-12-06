"""Administrator-reviewed advertising cash flows and versioned allocation decisions."""
from datetime import datetime,date,timedelta
from decimal import Decimal,InvalidOperation
from uuid import uuid4
from collections import defaultdict,Counter
from types import SimpleNamespace
import hashlib,json,re
from fastapi import HTTPException
from sqlalchemy import text,func,and_
from meta_ad_payments_models import AdPayment as Payment,AdPaymentVersion as Version,AdAllocation as Allocation,AdDefaultRate as Default,AdPaymentEvidence as Evidence
from meta_ads_models import MetaAdsDaily as Fact
from meta_ads_client import account_id
from models import User
from settings import settings
import meta_intelligence_service as audit
import meta_ad_costs as costs
Z=Decimal(0)

def today():return __import__('meta_fx_sync').today()
def money(v,places='.01',zero=False):
    try:
        if isinstance(v,(bool,float)):raise ValueError()
        d=Decimal(str(v))
        if not d.is_finite() or d<0 or not zero and d==0 or d>Decimal('1000000000000') or d!=d.quantize(Decimal(places)):raise ValueError()
        return d
    except (ValueError,InvalidOperation,TypeError):raise HTTPException(422,'Use positive exact decimal amounts with supported precision') from None

def label(v,maximum=160,empty=False):
    if not isinstance(v,str) or len(v)>maximum or not empty and not v.strip():raise HTTPException(422,'A bounded factual reference/reason is required')
    if re.search(r'\b(cvv|pin|password|card number|access.token|secret)\b',v,re.I):raise HTTPException(422,'Do not store card credentials or passwords')
    return v.strip()
def day(v,optional=False):
    if optional and not v:return None
    try:return date.fromisoformat(v)
    except (ValueError,TypeError):raise HTTPException(422,'Use exact ISO dates') from None

def scope(value=None):
    current=account_id()
    if not current or value is not None and value!=current:raise HTTPException(404,'Advertising account unavailable')
    return current

def lock(db,account):
    if db.bind.dialect.name=='postgresql':db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:account,270))'),{'account':account})

def facts(db,account,start,end):
    if end<start or (end-start).days>365:raise HTTPException(422,'Choose a period of at most 366 days')
    rows=db.query(Fact).filter(Fact.account_id==account,Fact.level=='ad',Fact.report_date.between(start,end)).order_by(Fact.report_date,Fact.ad_id,Fact.id).limit(10001).all()
    if len(rows)>10000:raise HTTPException(422,'Narrow the advertising facts scope')
    return rows

def load(db,pid,expected=None,locked=False):
    account=scope();q=db.query(Payment).filter_by(id=pid,account_id=account)
    if locked:lock(db,account);q=q.with_for_update()
    p=q.populate_existing().first()
    if not p:raise HTTPException(404,'Advertising payment not found')
    if expected is not None and (type(expected) is not int or p.revision!=expected):raise HTTPException(409,'Payment changed; reload its current revision')
    v=db.query(Version).filter_by(payment_id=p.id,version=p.current_version).one();return p,v

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()
def amounts(p):
    allowed={'account_id','reference','payment_date','usd','lkr','fees','taxes','bank','method','last_four','bank_reference','posting_date','billing_from','billing_to','notes','kind','non_ad_usd'}
    if not isinstance(p,dict) or set(p)-allowed:raise HTTPException(422,'Unexpected payment field; never submit full card credentials')
    required={'payment_date','usd','lkr'}
    if not required<=set(p):raise HTTPException(422,'Payment date, USD and LKR deduction required')
    kind=p.get('kind','PAYMENT')
    if kind not in {'PAYMENT','BILLING_CREDIT'}:raise HTTPException(422,'Select bank payment or separately reviewed non-cash billing credit')
    usd=money(p['usd'],'.0001');lkr=money(p['lkr'],zero=kind=='BILLING_CREDIT');non_ad=money(p.get('non_ad_usd','0'),'.0001',True);fees=money(p.get('fees','0'),zero=True);taxes=money(p.get('taxes','0'),zero=True)
    if non_ad>=usd or kind=='BILLING_CREDIT' and (lkr or fees or taxes or non_ad):raise HTTPException(422,'Non-cash credits have no bank deduction/FX; identified non-ad USD must leave a positive advertising balance')
    if fees+taxes>lkr:raise HTTPException(422,'Included fees and taxes cannot exceed the bank deduction')
    pd=day(p['payment_date'])
    if pd>today():raise HTTPException(422,'Payment date cannot be in the future')
    data={k:label(p.get(k,''),500 if k=='notes' else 160,True) for k in ['bank','method','last_four','bank_reference','notes']}
    if data['last_four'] and not re.fullmatch('[0-9]{4}',data['last_four']):raise HTTPException(422,'Store only four card digits')
    for k in ['posting_date','billing_from','billing_to']:data[k]=str(day(p.get(k),True)) if p.get(k) else None
    if data['billing_from'] and data['billing_to'] and data['billing_from']>data['billing_to']:raise HTTPException(422,'Billing dates are reversed')
    data['evidence_ids']=[]
    return {'kind':kind,'non_ad_usd':non_ad,'payment_date':pd,'usd':usd,'lkr':lkr,'fees':fees,'taxes':taxes,'data':data}

def calculated(p):
    a=amounts(p)
    if a['kind']=='BILLING_CREDIT':return {'all_in_rate':None,'fx_only_rate':None,'classification':'NON_CASH_BILLING_CREDIT_NOT_FX'}
    return {'all_in_rate':str(costs.rounded(a['lkr']/a['usd'],'.0001')),'fx_only_rate':str(costs.rounded((a['lkr']-a['fees']-a['taxes'])/a['usd'],'.0001')),'classification':'ALL_IN_ACTUAL_BANK_COST','fees_and_taxes_included_not_added':True}

def append(db,user,p,values,status,reason):
    p.current_version+=1;p.revision+=1
    v=Version(payment_id=p.id,version=p.current_version,previous_version=p.current_version-1 or None,status=status,reason=label(reason,500),actor_id=user.id,**values);db.add(v);db.flush();audit.audit(db,user,'AD_PAYMENT_'+status,payment_id=p.id,version=v.version);return v

def create(db,user,p):
    account=scope(p.get('account_id'));reference=label(p.get('reference'));values=amounts(p);lock(db,account)
    old=db.query(Payment).filter_by(account_id=account,reference=reference).first()
    if old:
        v=db.query(Version).filter_by(payment_id=old.id,version=old.current_version).one()
        if v.status=='DRAFT' and v.kind==values['kind'] and v.non_ad_usd==values['non_ad_usd'] and v.usd==values['usd'] and v.lkr==values['lkr'] and v.fees==values['fees'] and v.taxes==values['taxes'] and v.payment_date==values['payment_date'] and v.data==values['data']:return old
        raise HTTPException(409,'This account/payment reference already exists; review the original record')
    row=Payment(id=uuid4().hex,account_id=account,reference=reference,current_version=0,revision=0,creator_id=user.id);db.add(row);db.flush();append(db,user,row,values,'DRAFT','Administrator recorded non-cash Meta billing credit draft' if values['kind']=='BILLING_CREDIT' else 'Administrator recorded advertising payment draft');return row

def transition(db,user,pid,p):
    if not isinstance(p,dict) or set(p)-{'revision','action','reason','confirmation','replacement','impact_digest','credit_reviewed'}:raise HTTPException(422,'Unexpected payment action')
    if type(p.get('revision')) is not int:raise HTTPException(422,'Current payment revision required')
    row,v=load(db,pid,p.get('revision'),True);action=p.get('action');reason=label(p.get('reason'),500)
    values={k:getattr(v,k) for k in ['kind','non_ad_usd','payment_date','usd','lkr','fees','taxes']};values['data']=dict(v.data)
    if action=='submit' and v.status=='DRAFT':
        values['data']['evidence_ids']=[e.id for e in db.query(Evidence).filter_by(payment_id=row.id,payment_version=v.version)];status='PENDING_REVIEW'
    elif action=='approve' and v.status=='PENDING_REVIEW' and p.get('confirmation')=='APPROVE_AD_PAYMENT':
        if v.kind=='BILLING_CREDIT' and p.get('credit_reviewed') is not True:raise HTTPException(422,'Explicitly confirm this credit is not already netted out of cached advertising spend')
        if v.kind=='BILLING_CREDIT':values['data']['credit_not_already_netted']=True
        status='APPROVED'
    elif action=='correct' or action=='reverse' and v.status!='REVERSED':
        impact=payment_detail(db,row,v)['impact_digest']
        if p.get('confirmation')!='CONFIRM_RESTATE_AD_PAYMENT' or p.get('impact_digest')!=impact:raise HTTPException(409,'Review current allocation impact before correction/reversal')
        status='REVERSED' if action=='reverse' else 'DRAFT'
        if action=='correct':values=amounts(p.get('replacement',{}))
        values['data']['correction_of_version' if action=='correct' else 'reversal_of_version']=v.version
    else:raise HTTPException(409,'Invalid lifecycle transition or explicit approval missing')
    append(db,user,row,values,status,reason);return row

def payment_detail(db,p,v,known_allocations=None,totals=None,allocation_offset=0):
    allocations=[];used=Z;lkr=Z;total=0
    if v.status=='APPROVED':
        if totals is None:
            q=db.query(Allocation).filter_by(payment_id=p.id,payment_version=v.version)
            used,lkr,total=db.query(func.coalesce(func.sum(Allocation.usd),0),func.coalesce(func.sum(Allocation.lkr),0),func.count(Allocation.id)).filter_by(payment_id=p.id,payment_version=v.version).one()
            allocations=q.order_by(Allocation.spend_date,Allocation.id).offset(allocation_offset).limit(100).all() if known_allocations is None else known_allocations
        else:used,lkr,total=totals;allocations=known_allocations or []
        used=Decimal(used);lkr=Decimal(lkr)
    d={'id':p.id,'account_id':p.account_id,'reference':p.reference,'revision':p.revision,'version':v.version,'status':v.status,'kind':v.kind,'eligible_advertising_usd':str(v.usd-v.non_ad_usd),'non_ad_usd':str(v.non_ad_usd),'reconciliation_status':'FULLY_RECONCILED' if used==v.usd-v.non_ad_usd else 'PARTIALLY_RECONCILED' if used else 'UNALLOCATED','payment_date':str(v.payment_date),'usd':str(v.usd),'lkr':str(v.lkr),'fees':str(v.fees),'taxes':str(v.taxes),'all_in_rate':str(costs.rounded(v.lkr/v.usd,'.0001')) if v.kind=='PAYMENT' else None,'fx_only_rate':str(costs.rounded((v.lkr-v.fees-v.taxes)/v.usd,'.0001')) if v.kind=='PAYMENT' else None,'allocated_usd':str(used),'allocated_lkr':str(lkr),'unallocated_usd':str(v.usd-v.non_ad_usd-used) if v.status=='APPROVED' else '0','unallocated_lkr':str(v.lkr-lkr) if v.status=='APPROVED' else '0','creator_id':p.creator_id,'actor_id':v.actor_id,'recorded_at':v.created_at.isoformat()+'Z','bank':v.data.get('bank',''),'data':v.data,'allocation_total':total,'allocation_offset':allocation_offset,'allocations':[{'id':a.id,'date':str(a.spend_date),'usd':str(a.usd),'lkr':str(a.lkr)} for a in allocations]}
    d['impact_digest']=digest([p.id,p.revision,v.version,str(used),str(lkr),total]);return d

def allocation_preview(db,pid,p):
    row,v=load(db,pid)
    if v.status!='APPROVED':raise HTTPException(409,'Approve the payment before allocation')
    start=day(p.get('from'));end=day(p.get('to'))
    if end>today() or v.data.get('billing_from') and start<day(v.data['billing_from']) or v.data.get('billing_to') and end>day(v.data['billing_to']):raise HTTPException(422,'Allocate only incurred expenditure inside the reviewed payment billing period')
    requested=money(p.get('usd'),'.0001');fs=facts(db,row.account_id,start,end)
    existing=costs.active(db,row.account_id,start,end);spent=defaultdict(lambda:Z);used=defaultdict(lambda:Z);unknown=set()
    for f in fs:
        if f.currency!='USD':continue
        if f.spend is None or f.spend<0:unknown.add(f.report_date)
        else:spent[f.report_date]+=f.spend
    for a in existing:used[a.spend_date]+=a.usd
    paid_usd,paid_lkr=db.query(func.coalesce(func.sum(Allocation.usd),0),func.coalesce(func.sum(Allocation.lkr),0)).filter_by(payment_id=row.id,payment_version=v.version).one();paid_usd=Decimal(paid_usd);paid_lkr=Decimal(paid_lkr)
    if requested>v.usd-v.non_ad_usd-paid_usd:raise HTTPException(409,'Allocation exceeds the unallocated payment balance')
    selected=p.get('dates')
    if selected is not None and (not isinstance(selected,list) or len(selected)>366 or any(not isinstance(d,str) for d in selected)):raise HTTPException(422,'Choose explicit spend dates inside the billing range')
    eligible=[d for d in sorted(spent) if d not in unknown and (selected is None or str(d) in selected)]
    if selected and any(day(d)<start or day(d)>end for d in selected):raise HTTPException(422,'Selected dates are outside the reviewed period')
    remaining=requested;lines=[];cumulative=paid_usd;previous_lkr=paid_lkr
    resolved=costs.resolve(db,fs);before=sum((r['total'] for r in resolved.values()),Z) if all(r['total'] is not None for r in resolved.values()) else None
    for d in eligible:
        available=max(Z,spent[d]-used[d]);take=min(available,remaining)
        if not take:continue
        cumulative+=take;target=costs.rounded(v.lkr*cumulative/(v.usd-v.non_ad_usd));cost=target-previous_lkr;previous_lkr=target
        lines.append({'date':str(d),'usd':str(take),'lkr':str(cost),'outstanding_before':str(available),'outstanding_after':str(available-take)});remaining-=take
        if not remaining:break
    if remaining:raise HTTPException(409,'Selected cached expenditure does not cover the proposed allocation; keep excess as unallocated credit')
    extras=[SimpleNamespace(kind=v.kind,spend_date=day(l['date']),usd=Decimal(l['usd']),lkr=Decimal(l['lkr'])) for l in lines]
    after_projection=costs.resolve(db,fs,extra_allocations=extras)
    affected=[{'date':str(f.report_date),'advertisement_id':f.ad_id,'campaign_id':f.campaign_id,'before_lkr':str(resolved[f.id]['total']) if resolved[f.id]['total'] is not None else None,'after_lkr':str(after_projection[f.id]['total']) if after_projection[f.id]['total'] is not None else None} for f in fs]
    snapshot={'affected_costs':affected,'payment_id':row.id,'payment_revision':row.revision,'payment_version':v.version,'from':str(start),'to':str(end),'lines':lines,'remaining_payment_usd':str(v.usd-v.non_ad_usd-cumulative),'remaining_payment_lkr':str(v.lkr-previous_lkr),'existing_allocations':[a.id for a in existing],'facts':[(f.id,str(f.spend),str(f.synced_at)) for f in fs],'estimated_scope_before':str(before) if before is not None else None,'unavailable_dates':[str(d) for d in sorted(unknown)],'source':'Approved non-cash billing credit; no FX' if v.kind=='BILLING_CREDIT' else 'Actual all-in bank deduction; not market FX'}
    snapshot['digest']=digest(snapshot);return snapshot

def allocate(db,user,pid,p):
    if not isinstance(p,dict) or set(p)-{'from','to','usd','dates','digest','confirmation','request_key'}:raise HTTPException(422,'Unexpected allocation field')
    key=label(p.get('request_key'),64);account=scope();lock(db,account)
    old=db.query(Allocation).filter_by(account_id=account,request_key=key).all()
    if old:
        current,version=load(db,pid)
        if version.status!='APPROVED' or any(a.payment_version!=version.version for a in old):raise HTTPException(409,'This allocation request belongs to a superseded/reversed payment version; generate a new preview')
        if any(a.payment_id!=pid or a.request_hash!=digest({k:p.get(k) for k in ['from','to','usd','dates']}) for a in old):raise HTTPException(409,'Request key belongs to a different payment')
        return {'saved':False,'idempotent':True}
    row,v=load(db,pid,locked=True);review=allocation_preview(db,pid,p)
    if p.get('confirmation')!='ALLOCATE_REVIEWED_AD_PAYMENT' or p.get('digest')!=review['digest']:raise HTTPException(409,'Allocation preview is stale or confirmation missing')
    for line in review['lines']:db.add(Allocation(account_id=account,payment_id=row.id,payment_version=v.version,kind=v.kind,spend_date=day(line['date']),usd=Decimal(line['usd']),lkr=Decimal(line['lkr']),request_key=key,request_hash=digest({k:p.get(k) for k in ['from','to','usd','dates']}),actor_id=user.id))
    row.revision+=1;db.flush();audit.audit(db,user,'AD_PAYMENT_ALLOCATED',payment_id=row.id,account_id=account,dates=[r['date'] for r in review['lines']],preview_digest=review['digest'],cache_facts=review['facts'],affected_costs=review['affected_costs']);return {'saved':True,'lines':review['lines']}

def default_preview(db,p):
    account=scope(p.get('account_id'));a=day(p.get('effective_from'));b=day(p.get('effective_to'),True);rate=money(p.get('rate'),'.0000000001')
    if rate>100000 or b and b<a or type(p.get('enabled')) is not bool:raise HTTPException(422,'Valid effective dates, exact rate and fallback boolean required')
    label(p.get('reason'),500);ds=costs.defaults(db,account);version=ds[-1].version if ds else 0
    end=b or max(a,min(today()+timedelta(days=30),a+timedelta(days=365)));fs=facts(db,account,a,end)
    proposed=SimpleNamespace(effective_from=a,effective_to=b,rate=rate,enabled=p['enabled'])
    before=costs.resolve(db,fs);after=costs.resolve(db,fs,preview_default=proposed)
    dated=__import__('meta_phase2_service').rate_map(db,a,end)
    result={'account_id':account,'version':version,'rate':str(rate),'effective_from':str(a),'effective_to':str(b) if b else None,'enabled':p['enabled'],'reason':p['reason'],'retrospective':a<today(),'affected_dates':sorted({str(f.report_date) for f in fs}),'preserved_dated_rates':sorted(str(d) for d in dated),'before_lkr':str(sum((v['total'] for v in before.values()),Z)) if all(v['total'] is not None for v in before.values()) else None,'after_lkr':str(sum((v['total'] for v in after.values()),Z)) if all(v['total'] is not None for v in after.values()) else None,'unknown_before':sum(v['total'] is None for v in before.values()),'unknown_after':sum(v['total'] is None for v in after.values()),'facts':[(f.id,str(f.spend),str(f.synced_at)) for f in fs],'database_write_count':0,'classification':'ESTIMATED_MANAGEMENT_ASSUMPTION_NOT_ACTUAL_FX'}
    result['digest']=digest(result);return result

def save_default(db,user,p):
    if not isinstance(p,dict) or set(p)-{'account_id','effective_from','effective_to','rate','enabled','reason','digest','confirmation','retrospective_confirmation'}:raise HTTPException(422,'Unexpected default-rate field')
    account=scope();lock(db,account);review=default_preview(db,p)
    if p.get('digest')!=review['digest'] or p.get('confirmation')!='SAVE_REVIEWED_DEFAULT_FX':raise HTTPException(409,'Default-rate preview changed or approval missing')
    if review['retrospective'] and p.get('retrospective_confirmation')!='APPROVE_RETROSPECTIVE_MANAGEMENT_RATE':raise HTTPException(422,'Explicit retrospective reporting approval required')
    row=Default(account_id=account,version=review['version']+1,effective_from=day(review['effective_from']),effective_to=day(review['effective_to'],True),rate=Decimal(review['rate']),enabled=review['enabled'],reason=label(review['reason'],500),actor_id=user.id);db.add(row);audit.audit(db,user,'AD_DEFAULT_FX_APPROVED',account_id=account,version=row.version,effective_from=review['effective_from'],effective_to=review['effective_to']);return row

def workspace(db,start='',end='',q='',bank='',status='',offset=0,sort='date'):
    if not 0<=offset<=10000:raise HTTPException(422,'Invalid payment page')
    account=scope();a=day(start) if start else today()-timedelta(days=30);b=day(end) if end else today();fs=facts(db,account,a,b)
    query=db.query(Payment,Version).join(Version,and_(Version.payment_id==Payment.id,Version.version==Payment.current_version)).filter(Payment.account_id==account)
    cash=query.filter(Version.payment_date.between(a,b)).order_by(Version.payment_date.desc(),Payment.id).limit(1001).all()
    if len(cash)>1000:raise HTTPException(422,'Narrow payment cash-flow dates')
    aggregates=db.query(Allocation.payment_id,func.sum(Allocation.usd),func.sum(Allocation.lkr),func.count(Allocation.id)).join(Payment,Payment.id==Allocation.payment_id).filter(Payment.account_id==account,Payment.id.in_([p.id for p,v in cash] or ['']),Allocation.payment_version==Payment.current_version).group_by(Allocation.payment_id).all()
    allocation_map={pid:(usd,lkr,n) for pid,usd,lkr,n in aggregates}
    rows=[payment_detail(db,p,v,[],allocation_map.get(p.id,(Z,Z,0))) for p,v in cash];approved=[r for r in rows if r['status']=='APPROVED'];usd=sum((Decimal(r['usd']) for r in approved),Z);lkr=sum((Decimal(r['lkr']) for r in approved),Z)
    selected=[r for r in rows if (not q or q.casefold() in (r['reference']+' '+r['data']['bank']).casefold()) and (not bank or r['data']['bank']==bank) and (not status or status in {r['status'],r['reconciliation_status']})]
    eligible_approved=[r for r in selected if r['status']=='APPROVED'];approved=[r for r in eligible_approved if r['kind']=='PAYMENT'];usd=sum((Decimal(r['usd']) for r in approved),Z);lkr=sum((Decimal(r['lkr']) for r in approved),Z);balances=eligible_approved
    keys={'date':'payment_date','usd':'usd','lkr':'lkr','rate':'all_in_rate','bank':'bank','status':'status'}
    if sort not in keys:raise HTTPException(422,'Unsupported payment sort')
    selected.sort(key=lambda r:Decimal(r[keys[sort]] or 0) if sort in {'usd','lkr','rate'} else r[keys[sort]],reverse=sort not in {'bank','status'})
    projection=costs.resolve(db,fs);actual=sum((v['actual'] for v in projection.values()),Z);estimated=sum((v['estimated'] or Z for v in projection.values()),Z);coverage=sum((v['actual_usd'] for v in projection.values()),Z);total_usd=sum((f.spend for f in fs if f.currency=='USD' and f.spend is not None),Z)
    active_period=costs.active(db,account,a,b);actual=sum((r.lkr for r in active_period),Z);missing_settled_dates={r.spend_date for r in active_period}-{f.report_date for f in fs if f.currency=='USD'}
    spend_complete=bool(fs) and not missing_settled_dates and not any(r['basis']=='CACHE_ALLOCATION_CONFLICT' for r in projection.values()) and all(f.spend is not None and f.spend>=0 for f in fs if f.currency=='USD')
    ds=costs.defaults(db,account);current=costs.default_for(ds,today());latest=max(approved,key=lambda r:(r['payment_date'],r['recorded_at'])) if approved else None
    daily=[]
    for d in sorted({f.report_date for f in fs}|{r.spend_date for r in active_period}):
        values=[projection[f.id] for f in fs if f.report_date==d];daily.append({'date':str(d),'actual':str(sum((r.lkr for r in active_period if r.spend_date==d),Z)),'variance':str(sum((v['variance'] or Z for v in values),Z)) if values and all(v['variance'] is not None for v in values) else None,'coverage':str(costs.rounded(sum((v['actual_usd'] for v in values),Z)/sum((f.spend for f in fs if f.report_date==d and f.currency=='USD' and f.spend is not None),Z)*100)) if all(f.spend is not None and f.spend>=0 for f in fs if f.report_date==d and f.currency=='USD') and not any(v['basis']=='CACHE_ALLOCATION_CONFLICT' for v in values) and sum((f.spend for f in fs if f.report_date==d and f.currency=='USD' and f.spend is not None),Z) else None,'estimated':str(sum((v['estimated'] or Z for v in values),Z)) if values and all(v['total'] is not None for v in values) else None})
    history=[{'version':r.version,'rate':str(r.rate),'from':str(r.effective_from),'to':str(r.effective_to) if r.effective_to else None,'enabled':r.enabled,'reason':r.reason,'actor_id':r.actor_id,'at':r.created_at.isoformat()+'Z'} for r in ds]
    return {'filters':{'q':q,'bank':bank,'status':status,'sort':sort},'today':str(today()),'account_id':account,'from':str(a),'to':str(b),'rows':selected[offset:offset+25],'offset':offset,'total':len(selected),'default_history':history,'default_enabled':settings.META_DEFAULT_FX_FALLBACK_ENABLED,'default_rate':str(costs.rounded(current.rate,'.0001')) if current and current.enabled else None,'cash_flow_basis':'Payment dates; approved current versions only','spend_basis':'Cached advertising expenditure dates; account-scoped allocation','kpis':{'approved_credit_usd':str(sum((Decimal(r['usd']) for r in eligible_approved if r['kind']=='BILLING_CREDIT'),Z)),'identified_non_ad_usd':str(sum((Decimal(r['non_ad_usd']) for r in approved),Z)),'usd_paid':str(usd),'lkr_deducted':str(lkr),'weighted_all_in_rate':str(costs.rounded(lkr/usd,'.0001')) if usd else None,'latest_payment_rate':latest['all_in_rate'] if latest else None,'actual_lkr':str(actual),'estimated_lkr':str(estimated) if projection and not missing_settled_dates and all(v['total'] is not None for v in projection.values()) else None,'unallocated_usd':str(sum((Decimal(r['unallocated_usd']) for r in balances),Z)),'unallocated_lkr':str(sum((Decimal(r['unallocated_lkr']) for r in balances),Z)),'outstanding_usd':str(total_usd-coverage) if spend_complete else None,'actual_coverage_percent':str(costs.rounded(coverage/total_usd*100)) if total_usd and spend_complete else None,'estimated_coverage_percent':str(costs.rounded(sum((v['unreconciled_usd'] or Z for v in projection.values() if v['estimated'] is not None),Z)/total_usd*100)) if total_usd and spend_complete else None,'fees':str(sum((Decimal(r['fees']) for r in approved),Z)),'taxes':str(sum((Decimal(r['taxes']) for r in approved),Z)),'variance_lkr':str(sum((v['variance'] or Z for v in projection.values()),Z)) if all(v['variance'] is not None for v in projection.values()) else None,'unknown_cost_facts':sum(v['total'] is None for v in projection.values())+len(missing_settled_dates)},'daily':daily,'payment_trend':[{'date':r['payment_date'],'rate':r['all_in_rate'],'usd':r['usd'],'lkr':r['lkr']} for r in sorted(approved,key=lambda r:(r['payment_date'],r['recorded_at']))],'monthly_cash_flow':[{'date':month+'-01','usd':str(sum((Decimal(r['usd']) for r in approved if r['payment_date'].startswith(month)),Z)),'lkr':str(sum((Decimal(r['lkr']) for r in approved if r['payment_date'].startswith(month)),Z))} for month in sorted({r['payment_date'][:7] for r in approved})],'external_sync_enabled':settings.META_FX_AUTO_SYNC_ENABLED}
