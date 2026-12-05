"""Reviewed community FX snapshots; never pretend these are CBSL publications.

Fixed public origin, exact dated JSON, immutable existing FX/audit/evidence storage.
No carry-forward: no authoritative non-publication calendar has been verified.
"""
from datetime import date,datetime,timedelta,time,timezone
from decimal import Decimal,InvalidOperation
from zoneinfo import ZoneInfo
import hashlib,json,threading,time as clock
import httpx
from fastapi import HTTPException
from sqlalchemy import text
from meta_phase2_models import MetaFxRate as Fx,MetaReadinessEvidence as Evidence
from meta_intelligence_models import MetaIntelligencePolicy as Policy
from meta_ads_models import MetaAdsDaily
from meta_ads_client import account_id
from settings import settings
import meta_phase2_service as phase2
import meta_intelligence_service as service

SOURCE='COMMUNITY_CURRENCY_API'
ORIGIN='https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@'
DESCRIPTION='Community Currency API daily snapshot (not CBSL); CC0 repository; indicative reporting only'
BINDING=hashlib.sha256((SOURCE+'|'+ORIGIN+'|EXACT_USD_LKR_V1').encode()).hexdigest()
LOCK=714206274
_cache={};_lock=threading.Lock();_fetch_lock=threading.Lock();_last_tick=0

def today():return datetime.now(ZoneInfo('Asia/Colombo')).date()
def iso(day):return ORIGIN+str(day)+'/v1/currencies/usd.json'
def quote(day,*,transport=None,refresh=False):
    with _fetch_lock:return _quote(day,transport=transport,refresh=refresh)

def _quote(day,*,transport=None,refresh=False):
    key=str(day)
    with _lock:
        if transport is None and key in _cache and _cache[key][0]>clock.monotonic() and (not refresh or _cache[key][1].get('retry_after_seconds')):return dict(_cache[key][1])
    result={'date':key,'published_date':None,'rate':None,'source':iso(day),'classification':'MISSING_UNKNOWN','error':None,'non_publication_verified':False}
    try:
        with httpx.Client(transport=transport,timeout=httpx.Timeout(8),follow_redirects=False,trust_env=True) as client:
            with client.stream('GET',iso(day),headers={'Accept':'application/json'}) as r:
                result['http_status']=r.status_code
                retry=r.headers.get('Retry-After','')
                if retry.isdigit():result['retry_after_seconds']=min(86400,int(retry))
                if r.status_code!=200:raise ValueError('HTTP_'+str(r.status_code))
                chunks=[];size=0
                for chunk in r.iter_bytes():
                    size+=len(chunk)
                    if size>64000:raise ValueError('RESPONSE_TOO_LARGE')
                    chunks.append(chunk)
        raw=b''.join(chunks);data=json.loads(raw,parse_float=Decimal,parse_int=Decimal)
        rate=data.get('usd',{}).get('lkr') if isinstance(data,dict) else None
        if not isinstance(data,dict) or data.get('date')!=key or isinstance(rate,bool):raise ValueError('DATE_OR_RATE_MISMATCH')
        value=Decimal(str(rate))
        if not value.is_finite() or not 0<value<=100000 or value!=value.quantize(Decimal('.0000000001')):raise ValueError('INVALID_RATE')
        result.update(published_date=key,rate=str(value),classification='PUBLISHED_DAILY_SNAPSHOT',response_sha256=hashlib.sha256(raw).hexdigest())
    except (httpx.HTTPError,ValueError,InvalidOperation,TypeError,AttributeError,RecursionError):result['error']='SOURCE_RESPONSE_UNAVAILABLE_OR_INVALID'
    with _lock:
        if transport is None:
            if len(_cache)>128:_cache.clear()
            _cache[key]=(clock.monotonic()+(3600 if result['rate'] else max(300,result.get('retry_after_seconds',0))),dict(result))
    return result

def days(start,end):
    try:
        a=date.fromisoformat(start);b=date.fromisoformat(end)
        if b<a or (b-a).days>30 or b>today():raise ValueError()
    except (ValueError,TypeError):raise HTTPException(422,'Choose up to 31 past or current ISO reporting dates') from None
    return [a+timedelta(days=n) for n in range((b-a).days+1)]

def configuration(db):
    p=db.get(Policy,1);c=(p.data or {}).get('fx_sync',{}) if p else {}
    return {'enabled':bool(c.get('enabled',False)),'automatic_recording':bool(c.get('automatic_recording',False)),'time':c.get('time','08:00'),'source':SOURCE,'approved':bool(c.get('approved',False) and c.get('source_binding')==BINDING),'policy':c.get('policy','EXACT'),'actor_id':c.get('actor_id'),'version':p.version if p else 0}

def history(db):return db.query(Evidence).filter(Evidence.kind.in_(['FX_SOURCE_CHECK','FX_SYNC_RESULT']),Evidence.binding==BINDING).order_by(Evidence.created_at.desc(),Evidence.id.desc()).limit(30).all()
def verified(db):
    row=db.query(Evidence).filter_by(kind='FX_SOURCE_CHECK',binding=BINDING).order_by(Evidence.id.desc()).first()
    return bool(row and row.data.get('success'))

def required(db,start,end):
    return sorted({d for d, in db.query(MetaAdsDaily.report_date).filter(MetaAdsDaily.account_id==account_id(),MetaAdsDaily.level=='ad',MetaAdsDaily.currency=='USD',MetaAdsDaily.spend>0,MetaAdsDaily.report_date.between(start,end)).distinct().limit(32)})

def preview(db,start,end,*,transport=None):
    selected=days(start,end);current=phase2.rate_map(db,selected[0],selected[-1]);cfg=configuration(db)
    required_dates=required(db,selected[0],selected[-1]);rows=[];deadline=clock.monotonic()+45
    for day in required_dates:
        existing=current.get(day)
        if clock.monotonic()>deadline:pub={'date':str(day),'published_date':None,'rate':None,'source':iso(day),'classification':'MISSING_UNKNOWN','error':'BATCH_TIME_LIMIT','non_publication_verified':False}
        else:pub=quote(day,transport=transport)
        rows.append({**pub,'existing_rate':str(existing.rate) if existing else None,'version':existing.version if existing else 0,'existing_source':existing.source if existing else None,'action':'PRESERVE_EXISTING_CONFLICT' if existing and pub['rate'] and existing.rate!=Decimal(pub['rate']) else 'PRESERVE_EXISTING' if existing else 'RECORD_EXACT_SNAPSHOT' if pub['rate'] else 'MISSING'})
    result={'from':start,'to':end,'source_code':SOURCE,'source_description':DESCRIPTION,'policy':cfg['policy'],'policy_version':cfg['version'],'rows':rows,'required_dates':[str(d) for d in required_dates],'missing_dates':[r['date'] for r in rows if not r['rate'] and not r['existing_rate']],'non_publication_dates':[],'derived_rates':[],'existing_approved_dates':[r['date'] for r in rows if r['existing_rate']],'conflicts':[r['date'] for r in rows if r['action']=='PRESERVE_EXISTING_CONFLICT'],'errors':[{'date':r['date'],'error':r['error']} for r in rows if r['error']],'database_write_count':0,'non_publication_policy_note':'Daily community snapshots; no authoritative calendar. Missing dates never trigger carry-forward.'}
    result['digest']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest();return result

def save_configuration(db,user,p):
    expected={'version','enabled','automatic_recording','time','source','approved','policy','confirmation'}
    if not isinstance(p,dict) or set(p)!=expected or any(type(p[k]) is not bool for k in ['enabled','automatic_recording','approved']) or type(p['version']) is not int or p['source']!=SOURCE or p['policy'] not in {'EXACT','PREVIOUS_PUBLISHED_BUSINESS_DAY'}:raise HTTPException(422,'Explicit source, exact policy, schedule, booleans and current version required')
    try:
        t=time.fromisoformat(p['time'])
        if len(p['time'])!=5 or t.tzinfo:raise ValueError()
    except (ValueError,TypeError):raise HTTPException(422,'Daily time must be HH:MM in Asia/Colombo') from None
    if p['confirmation']!='APPROVE_COMMUNITY_INDICATIVE_SOURCE':raise HTTPException(422,'Explicit review of the non-CBSL indicative source required')
    if (p['approved'] or p['enabled']) and not verified(db):raise HTTPException(409,'Verify the actual source connection before approval')
    if p['enabled'] and (not p['approved'] or not p['automatic_recording']):raise HTTPException(422,'Automation requires reviewed source and automatic-recording approval')
    if p['policy']!='EXACT':raise HTTPException(409,'Business-day publication calendar is unverified; carry-forward remains unavailable')
    row=db.query(Policy).filter_by(id=1).with_for_update().first()
    if (row.version if row else 0)!=p['version']:raise HTTPException(409,'Configuration changed; reload')
    if not row:row=Policy(id=1,version=0,data={});db.add(row)
    row.data={**row.data,'fx_sync':{k:p[k] for k in ['enabled','automatic_recording','time','source','approved','policy']}|{'actor_id':user.id,'source_binding':BINDING}};row.version+=1
    service.audit(db,user,'FX_SYNC_CONFIGURATION_REVIEWED',source=SOURCE,policy=p['policy'],enabled=p['enabled']);return {'saved':True,'version':row.version}

def record(db,user,review,digest,*,scheduled=False):
    if review['digest']!=digest:raise HTTPException(409,'FX preview changed; review again')
    cfg=configuration(db)
    if not cfg['approved'] or not verified(db):raise HTTPException(409,'Source approval and actual connection verification required')
    if cfg['version']!=review['policy_version']:raise HTTPException(409,'FX settings changed; re-preview')
    saved=0
    for row in review['rows']:
        current=db.query(Fx).filter_by(currency='USD',effective_date=date.fromisoformat(row['date'])).order_by(Fx.version.desc()).with_for_update().first()
        if (current.version if current else 0)!=row['version']:raise HTTPException(409,'FX versions changed; re-preview')
        if current or not row['rate']:continue
        phase2.save_fx(db,user,{'date':row['date'],'rate':row['rate'],'version':0,'source':row['source'],'reason':'EXACT published '+row['published_date']+'; community indicative; policy EXACT; source SHA256 '+row['response_sha256']})
        saved+=1
    success=not review['missing_dates'] and not review['errors']
    data={'success':success,'saved':saved,'missing_dates':review['missing_dates'],'conflicts':review['conflicts'],'source':SOURCE,'scheduled':scheduled,'retry_after_seconds':max((r.get('retry_after_seconds',0) for r in review['rows']),default=0),'from':review['from'],'to':review['to'],'policy':'EXACT'}
    db.add(Evidence(kind='FX_SYNC_RESULT',binding=BINDING,data=data,actor_id=user.id));service.audit(db,user,'FX_SYNC_RECORDED',**data);return data

def status(db):
    cfg=configuration(db);rows=history(db);runs=[r for r in rows if r.kind=='FX_SYNC_RESULT'];base=db.query(Evidence).filter_by(kind='FX_SYNC_RESULT',binding=BINDING);last=base.filter(Evidence.data['success'].as_boolean()==True).order_by(Evidence.id.desc()).first();failure=base.filter(Evidence.data['success'].as_boolean()==False).order_by(Evidence.id.desc()).first()
    now=datetime.now(ZoneInfo('Asia/Colombo'));at=datetime.combine(now.date(),time.fromisoformat(cfg['time']),tzinfo=now.tzinfo)
    if at<=now and last and last.created_at.replace(tzinfo=timezone.utc).astimezone(now.tzinfo).date()==now.date():at+=timedelta(days=1)
    failures=0
    for r in runs:
        if r.data.get('success'):break
        failures+=1
    retry=(failure.created_at+timedelta(seconds=max(failure.data.get('retry_after_seconds',0),min(21600,900*2**min(max(failures-1,0),5))))) if failure and (not last or failure.id>last.id) else None
    effective=bool(not settings.META_AD_PAYMENTS_ENABLED and settings.META_FX_AUTO_SYNC_ENABLED and cfg['enabled'] and cfg['approved'] and cfg['automatic_recording'] and verified(db))
    return {'configuration':cfg,'deployment_enabled':settings.META_FX_AUTO_SYNC_ENABLED,'effective_enabled':effective,'source_verified':verified(db),'last_success':last.created_at.isoformat()+'Z' if last else None,'next_scheduled':max(at.astimezone(timezone.utc).replace(tzinfo=None),retry or datetime.min).isoformat()+'Z' if effective else None,'retry_after':retry.isoformat()+'Z' if retry else None,'alert':'FX_SYNC_FAILED' if retry else None,'history':[{'kind':r.kind,'at':r.created_at.isoformat()+'Z',**r.data} for r in rows],'source':DESCRIPTION,'carry_forward_available':False}

def check(db,user,*,transport=None):
    previous=db.query(Evidence).filter_by(kind='FX_SOURCE_CHECK',binding=BINDING).order_by(Evidence.id.desc()).first()
    if previous and previous.created_at>datetime.utcnow()-timedelta(minutes=1):raise HTTPException(429,'Source connection recently checked; wait one minute')
    result=quote(today()-timedelta(days=1),transport=transport,refresh=True);data={'success':bool(result['rate']),'source':SOURCE,'checked_date':result['date'],'http_status':result.get('http_status'),'response_sha256':result.get('response_sha256'),'error':result['error'],'contract':'Exact date and USD/LKR Decimal; daily community snapshots; not CBSL'}
    db.add(Evidence(kind='FX_SOURCE_CHECK',binding=BINDING,data=data,actor_id=user.id));service.audit(db,user,'FX_SOURCE_CONNECTION_CHECKED',success=data['success']);return data

def scheduled_tick(sessions):
    global _last_tick
    if settings.META_AD_PAYMENTS_ENABLED:return 'DISABLED_PAYMENT_BASED_FX_MODE'
    if not settings.META_FX_AUTO_SYNC_ENABLED:return 'DISABLED'
    if clock.monotonic()-_last_tick<60:return 'THROTTLED'
    _last_tick=clock.monotonic()
    with sessions() as db:
        if db.bind.dialect.name!='postgresql':return 'POSTGRESQL_REQUIRED'
        if not db.execute(text('SELECT pg_try_advisory_xact_lock(:key)'),{'key':LOCK}).scalar():return 'BUSY'
        h=status(db);cfg=h['configuration'];now=datetime.now(ZoneInfo('Asia/Colombo'))
        if not h['effective_enabled']:return 'DISABLED'
        if now.time().replace(tzinfo=None)<time.fromisoformat(cfg['time']):return 'NOT_DUE'
        if h['retry_after'] and datetime.fromisoformat(h['retry_after'].replace('Z','+00:00'))>now:return 'BACKOFF'
        if h['last_success'] and datetime.fromisoformat(h['last_success'].replace('Z','+00:00')).astimezone(now.tzinfo).date()==now.date():return 'NOT_DUE'
        from models import User
        user=db.get(User,cfg['actor_id'])
        if not user or not user.is_active or user.role!='ADMIN':return 'APPROVING_ADMIN_UNAVAILABLE'
        # Initial historical recovery is reviewed manually, not silently queued here.
        review=preview(db,str(now.date()-timedelta(days=6)),str(now.date()))
        try:result=record(db,user,review,review['digest'],scheduled=True);db.commit();return 'SUCCESS' if result['success'] else 'FAILED'
        except Exception:db.rollback();raise
