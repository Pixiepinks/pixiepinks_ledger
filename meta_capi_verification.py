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
    def __init__(self,code,requests=0,stages=None):super().__init__(code);self.requests=requests;self.stages=list(stages or [])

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
        return hmac.compare_digest(sign(e),artifact['signature']) and e.get('binding')==binding(config) and timedelta(0)<=age<timedelta(hours=24) and e.get('api_verified') is True and e.get('schema_version')==2 and all(e.get(k) is True for k in ['token_permissions_verified','waba_access_verified','dataset_waba_verified','phone_verified'])
    except (ValueError,TypeError,KeyError):return False

def safe_trace(value):
    token=settings.META_CONVERSIONS_ACCESS_TOKEN
    return value if isinstance(value,str) and re.fullmatch('[A-Za-z0-9_-]{1,200}',value) and not (token and token in value) else None

def verify(config,*,transport=None):
    ids=configuration(config);requests=0;stages=[]
    def fail(code):raise VerificationError(code,requests,stages)
    headers={'Authorization':'Bearer '+settings.META_CONVERSIONS_ACCESS_TOKEN}
    with private_io(),httpx.Client(transport=transport,timeout=httpx.Timeout(20,connect=5),follow_redirects=False,headers=headers) as client:
        def get(stage,path,params=None,optional=False):
            nonlocal requests
            requests+=1
            result={'stage':stage,'mandatory':not optional,'http_status':None,'success':False,'meta_error_code':None,'meta_error_subcode':None,'trace_id':None,'classification':'UNEXPECTED_RESPONSE'}
            stages.append(result)
            try:
                r=client.get('https://graph.facebook.com/'+settings.META_CONVERSIONS_GRAPH_API_VERSION+'/'+path,params=params)
                result['http_status']=r.status_code;body=r.json()
            except httpx.HTTPError:
                result['classification']='TRANSPORT_UNAVAILABLE';fail('CAPI_READ_UNAVAILABLE')
            except ValueError:fail('INVALID_READ_RESPONSE')
            if not isinstance(body,dict):fail('INVALID_READ_RESPONSE')
            error=body.get('error') or {}
            if error and not isinstance(error,dict):fail('INVALID_READ_RESPONSE')
            code=error.get('code');subcode=error.get('error_subcode')
            result.update(meta_error_code=code if type(code) is int else None,meta_error_subcode=subcode if type(subcode) is int else None,trace_id=safe_trace(error.get('fbtrace_id') or body.get('fbtrace_id')))
            if code==190:
                result['classification']='INVALID_OR_EXPIRED_CREDENTIAL';fail('DEDICATED_TOKEN_EXPIRED_OR_INVALID')
            # Only the documented production metadata failure is non-blocking.
            # Association/scopes are independently verified by the mandatory calls.
            if optional and r.status_code==400 and code==100:
                result['classification']='DIRECT_DATASET_METADATA_UNAVAILABLE';return None
            if r.status_code!=200 or error:
                result['classification']='PERMISSION_OR_ASSET_DENIED';fail('CAPI_READ_PERMISSION_OR_ASSET_DENIED')
            result.update(success=True,classification='HTTP_SUCCESS_PENDING_VALIDATION')
            return body
        permissions=get('token_permissions','me/permissions').get('data')
        if not isinstance(permissions,list) or not REQUIRED.issubset({p.get('permission') for p in permissions if isinstance(p,dict) and p.get('status')=='granted'}):
            stages[-1].update(success=False,classification='REQUIRED_PERMISSIONS_MISSING');fail('CAPI_REQUIRED_PERMISSIONS_MISSING')
        stages[-1]['classification']='VERIFIED'
        datasets=get('waba_dataset_association',ids['waba_id']+'/dataset').get('data')
        if not isinstance(datasets,list) or len(datasets)!=1 or not isinstance(datasets[0],dict) or datasets[0].get('id')!=ids['dataset_id']:
            stages[-1].update(success=False,classification='DATASET_WABA_MISMATCH');fail('DATASET_WABA_MISMATCH')
        stages[-1]['classification']='VERIFIED'
        phones=get('phone_association',ids['waba_id']+'/phone_numbers',{'fields':'id,display_phone_number'}).get('data')
        if not isinstance(phones,list) or not any(isinstance(p,dict) and p.get('id')==ids['phone_id'] for p in phones):
            stages[-1].update(success=False,classification='WABA_PHONE_MISMATCH');fail('WABA_PHONE_MISMATCH')
        if ids.get('api_number'):
            matched=next(p for p in phones if isinstance(p,dict) and p.get('id')==ids['phone_id'])
            if re.sub(r'\D','',str(matched.get('display_phone_number','')))!=re.sub(r'\D','',ids['api_number']):
                stages[-1].update(success=False,classification='WABA_API_NUMBER_MISMATCH');fail('WABA_API_NUMBER_MISMATCH')
        stages[-1]['classification']='VERIFIED'
        dataset=get('direct_dataset_metadata',ids['dataset_id'],{'fields':'id'},optional=True)
        if dataset is not None:
            if dataset.get('id')!=ids['dataset_id']:
                stages[-1].update(success=False,classification='DATASET_ACCESS_MISMATCH');fail('DATASET_ACCESS_MISMATCH')
            stages[-1]['classification']='VERIFIED'
    evidence={'schema_version':2,'api_verified':True,'binding':binding(ids),'checked_at':datetime.utcnow().isoformat(),'graph_version':settings.META_CONVERSIONS_GRAPH_API_VERSION,
        'assets':ids,'granted_permissions':sorted(REQUIRED),'token_permissions_verified':True,'waba_access_verified':True,'dataset_waba_verified':True,'phone_verified':True,
        'dataset_access_verified':dataset is not None,'direct_dataset_metadata_status':'VERIFIED' if dataset is not None else 'UNAVAILABLE',
        'purchase_submission_authorization':'UNTESTED','purchase_api_acceptance':'UNVERIFIED','stages':stages,
        'app_business_account_provenance':'CONFIGURED_OPERATOR_REFERENCE_NOT_API_VERIFIED',
        'ad_account_dataset_association':'OPERATOR_EVIDENCE_REQUIRED','credential_expiry':'UNAVAILABLE_WITH_CURRENT_VERIFIED_READ_CONTRACT','external_api_requests':requests,'database_write_count':0}
    return {'evidence':evidence,'signature':sign(evidence)}
