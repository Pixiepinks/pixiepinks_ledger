"""Read-only API evidence with opaque credential binding. No assets/events/database writes."""
from datetime import datetime,timedelta,timezone
import hashlib,hmac,json,re
from contextlib import contextmanager
import contextvars,logging
import httpx
from settings import settings

REQUIRED={'whatsapp_business_management','whatsapp_business_manage_events'}
IDS=('app_id','business_id','waba_id','phone_id','account_id','dataset_id')
_active=contextvars.ContextVar('private_meta_capi',default=False)
class PrivateFilter(logging.Filter):
    def filter(self,record):return not _active.get()
for name in ['httpx','httpcore.connection','httpcore.http11','httpcore.http2']:
    logging.getLogger(name).addFilter(PrivateFilter())
@contextmanager
def private_io():
    token=_active.set(True)
    try:yield
    finally:_active.reset(token)

class VerificationError(Exception):
    def __init__(self,code,requests=0):super().__init__(code);self.requests=requests

def configuration(config):
    if not isinstance(config,dict) or any(not isinstance(config.get(k),str) or not re.fullmatch('[0-9]{1,40}',config[k]) for k in IDS):raise VerificationError('INCOMPLETE_ASSET_CONFIGURATION')
    if settings.META_CONVERSIONS_GRAPH_API_VERSION!='v27.0':raise VerificationError('UNSUPPORTED_CAPI_VERSION')
    token=settings.META_CONVERSIONS_ACCESS_TOKEN
    if not token:raise VerificationError('DEDICATED_CAPI_TOKEN_MISSING')
    if any(ord(c)<33 or ord(c)>126 for c in token) or token.startswith(('\"',"'")) or token.endswith(('\"',"'")):raise VerificationError('DEDICATED_CAPI_TOKEN_FORMAT_INVALID')
    ids={k:config[k] for k in IDS}
    for key in ['page_id','api_number']:
        if config.get(key):ids[key]=config[key]
    return ids

def binding(config):
    ids={k:config.get(k) or None for k in IDS+('page_id','api_number')}
    raw=json.dumps([ids,settings.META_CONVERSIONS_GRAPH_API_VERSION,settings.META_CONVERSIONS_ACCESS_TOKEN],sort_keys=True).encode()
    return hmac.new(settings.SECRET_KEY.encode(),raw,hashlib.sha256).hexdigest()

def sign(data):return hmac.new(settings.SECRET_KEY.encode(),json.dumps(data,sort_keys=True,separators=(',',':')).encode(),hashlib.sha256).hexdigest()
def valid_artifact(artifact,config,now=None):
    if not isinstance(artifact,dict) or set(artifact)!={'evidence','signature'} or not isinstance(artifact['evidence'],dict) or not isinstance(artifact['signature'],str):return False
    e=artifact['evidence']
    try:
        age=(now or datetime.utcnow())-datetime.fromisoformat(e['checked_at'])
        return hmac.compare_digest(sign(e),artifact['signature']) and e.get('binding')==binding(config) and timedelta(0)<=age<timedelta(hours=24) and e.get('api_verified') is True
    except (ValueError,TypeError,KeyError):return False

def verify(config,*,transport=None):
    ids=configuration(config);requests=0
    headers={'Authorization':'Bearer '+settings.META_CONVERSIONS_ACCESS_TOKEN}
    with private_io(),httpx.Client(transport=transport,timeout=httpx.Timeout(20,connect=5),follow_redirects=False,headers=headers) as client:
        def get(path,params=None):
            nonlocal requests
            requests+=1
            try:r=client.get('https://graph.facebook.com/'+settings.META_CONVERSIONS_GRAPH_API_VERSION+'/'+path,params=params);body=r.json()
            except (httpx.HTTPError,ValueError):raise VerificationError('CAPI_READ_UNAVAILABLE',requests) from None
            if not isinstance(body,dict):raise VerificationError('INVALID_READ_RESPONSE',requests)
            error=body.get('error') or {};code=error.get('code') if isinstance(error,dict) else None
            if code==190:raise VerificationError('DEDICATED_TOKEN_EXPIRED_OR_INVALID',requests)
            if r.status_code!=200 or error:raise VerificationError('CAPI_READ_PERMISSION_OR_ASSET_DENIED',requests)
            return body
        permissions=get('me/permissions').get('data')
        if not isinstance(permissions,list) or not REQUIRED.issubset({p.get('permission') for p in permissions if isinstance(p,dict) and p.get('status')=='granted'}):raise VerificationError('CAPI_REQUIRED_PERMISSIONS_MISSING',requests)
        datasets=get(ids['waba_id']+'/dataset').get('data')
        if not isinstance(datasets,list) or len(datasets)!=1 or not isinstance(datasets[0],dict) or datasets[0].get('id')!=ids['dataset_id']:raise VerificationError('DATASET_WABA_MISMATCH',requests)
        phones=get(ids['waba_id']+'/phone_numbers',{'fields':'id,display_phone_number'}).get('data')
        if not isinstance(phones,list) or not any(isinstance(p,dict) and p.get('id')==ids['phone_id'] for p in phones):raise VerificationError('WABA_PHONE_MISMATCH',requests)
        if ids.get('api_number'):
            matched=next(p for p in phones if isinstance(p,dict) and p.get('id')==ids['phone_id'])
            if re.sub(r'\D','',str(matched.get('display_phone_number','')))!=re.sub(r'\D','',ids['api_number']):raise VerificationError('WABA_API_NUMBER_MISMATCH',requests)
        dataset=get(ids['dataset_id'],{'fields':'id'})
        if dataset.get('id')!=ids['dataset_id']:raise VerificationError('DATASET_ACCESS_MISMATCH',requests)
    evidence={'api_verified':True,'binding':binding(ids),'checked_at':datetime.utcnow().isoformat(),'graph_version':settings.META_CONVERSIONS_GRAPH_API_VERSION,
        'assets':ids,'granted_permissions':sorted(REQUIRED),'dataset_waba_verified':True,'phone_verified':True,'dataset_access_verified':True,'app_business_account_provenance':'CONFIGURED_OPERATOR_REFERENCE_NOT_API_VERIFIED',
        'ad_account_dataset_association':'OPERATOR_EVIDENCE_REQUIRED','credential_expiry':'UNAVAILABLE_WITH_CURRENT_VERIFIED_READ_CONTRACT','external_api_requests':requests,'database_write_count':0}
    return {'evidence':evidence,'signature':sign(evidence)}
