"""Dedicated WhatsApp CAPI HTTP adapter. Missing official source keeps runtime blocked."""
from dataclasses import dataclass
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
import json,re
import httpx
from settings import settings
from meta_capi_verification import private_io,configuration,VerificationError

# Official WhatsApp guide and its linked shared parameters reviewed 2026-12-06.
# First-party partner requirements remain unresolved. Optional test/identifier
# capabilities are omitted; no separate test mechanism is needed for a genuine Purchase.
# These cannot be overridden by env/UI input.
DOCUMENTATION_VERIFIED=False
SUBMISSION_WINDOW_SECONDS=7*24*60*60  # linked server-event parameters, not click attribution window
OFFICIAL_CONTRACT_SHA256='cf42d301ad5b00121008791a8cf28c25e5295f49c3cb5effe56c642b9c834dcd'
ONBOARDING_GUIDE_REVIEWED=True
@dataclass(frozen=True)
class Contract:
    source_sha256:str
    submission_window_seconds:int
    supports_event_id:bool=False
    supports_order_id:bool=False
    supports_test_code:bool=False

def reviewed_contract():
    if not DOCUMENTATION_VERIFIED or not SUBMISSION_WINDOW_SECONDS or not OFFICIAL_CONTRACT_SHA256:return None
    return Contract(OFFICIAL_CONTRACT_SHA256,SUBMISSION_WINDOW_SECONDS)

def activation_scope(now=None):
    """One reviewed existing order, at most thirty minutes; no general queue enable."""
    now=now or datetime.now(timezone.utc)
    oid=settings.META_CONVERSIONS_ACTIVATION_ORDER_ID
    raw=settings.META_CONVERSIONS_ACTIVATION_EXPIRES_AT
    reason=None;expiry=None
    try:
        expiry=datetime.fromisoformat(raw.replace('Z','+00:00'))
        if expiry.tzinfo is None:reason='ACTIVATION_EXPIRY_MUST_INCLUDE_TIMEZONE'
        elif not 0<(expiry-now).total_seconds()<=1800:reason='ACTIVATION_EXPIRED_OR_OUTSIDE_30_MINUTE_WINDOW'
    except (ValueError,TypeError,AttributeError):reason='ACTIVATION_EXPIRY_REQUIRED'
    if type(oid) is not int or oid<=0:reason='ONE_APPROVED_ORDER_REQUIRED'
    if settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED:reason='HISTORICAL_BACKFILL_MUST_REMAIN_DISABLED'
    if settings.META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED:reason='SINGLE_SCOPE_DISABLED_IN_PROSPECTIVE_MODE'
    return {'approved_order_id':oid if type(oid) is int and oid>0 else None,'expires_at':expiry.isoformat() if expiry else None,'valid':reason is None,'blocker':reason,'scope':'ONE_EXISTING_PURCHASE_NO_BACKLOG','maximum_window_seconds':1800}

def activation_allows(order_id):
    scope=activation_scope()
    return type(order_id) is int and scope['valid'] and scope['approved_order_id']==order_id

class CapiError(Exception):pass
@dataclass(frozen=True)
class Outcome:
    code:str
    http_status:int|None=None
    provider_code:int|None=None
    trace_id:str|None=None
    request_attempted:bool=False

def amount(value):
    try:n=Decimal(str(value))
    except (InvalidOperation,TypeError,ValueError):raise CapiError('INVALID_PURCHASE_VALUE') from None
    if not n.is_finite() or n<=0 or n>Decimal('999999999999.99') or n!=n.quantize(Decimal('.01')):raise CapiError('INVALID_PURCHASE_VALUE')
    return n.quantize(Decimal('.01'))

def payload(intent,snapshot,*,masked=False,contract=None,now=None,test_code=None):
    if snapshot.get('currency')!='LKR':raise CapiError('PURCHASE_CURRENCY_MUST_BE_LKR')
    if not re.fullmatch('[0-9]{1,40}',str(snapshot.get('waba_id',''))):raise CapiError('INVALID_WABA')
    click=snapshot.get('ctwa_clid')
    if not isinstance(click,str) or not re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',click):raise CapiError('MISSING_OR_INVALID_CLICK')
    when=intent.event_time.replace(tzinfo=timezone.utc) if intent.event_time.tzinfo is None else intent.event_time.astimezone(timezone.utc)
    age=((now or datetime.now(timezone.utc))-when).total_seconds()
    if age<0:raise CapiError('FUTURE_PURCHASE_EVENT')
    if contract and age>contract.submission_window_seconds:raise CapiError('EXPIRED_PURCHASE_EVENT')
    event={'event_name':'Purchase','event_time':int(when.timestamp()),'action_source':'business_messaging','messaging_channel':'whatsapp',
        'user_data':{'whatsapp_business_account_id':snapshot['waba_id'],'ctwa_clid':'[masked]' if masked else click},
        'custom_data':{'currency':'LKR','value':str(amount(snapshot.get('value'))) if masked else amount(snapshot.get('value'))}}
    if contract and contract.supports_event_id:event['event_id']=intent.id
    if contract and contract.supports_order_id:event['custom_data']['order_id']=snapshot['reference']
    result={'data':[event]}
    if test_code:
        if not contract or not contract.supports_test_code:raise CapiError('MESSAGING_TEST_CODE_NOT_VERIFIED')
        if not isinstance(test_code,str) or not re.fullmatch('[A-Za-z0-9_-]{1,100}',test_code):raise CapiError('INVALID_TEST_CODE')
        result['test_event_code']=test_code
    if not contract:result['_contract_status']='PROVISIONAL_NOT_FOR_SUBMISSION'
    return result

def encode_json(value):
    if isinstance(value,Decimal):return format(value,'f')
    if isinstance(value,dict):return '{'+','.join(json.dumps(k)+':'+encode_json(v) for k,v in value.items())+'}'
    if isinstance(value,list):return '['+','.join(encode_json(v) for v in value)+']'
    return json.dumps(value,allow_nan=False,separators=(',',':'))

class Client:
    def __init__(self,config,*,transport=None,contract=None,authorization_check=None,prospective=False):self.config=config;self.transport=transport;self.contract=contract or reviewed_contract();self.authorization_check=authorization_check;self.prospective=prospective
    def authorized(self,order_id):
        if self.prospective:
            return bool(settings.META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED and not settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED and not settings.META_CONVERSIONS_ACTIVATION_ORDER_ID and not settings.META_CONVERSIONS_ACTIVATION_EXPIRES_AT and self.authorization_check and self.authorization_check())
        return activation_allows(order_id)

    def submit(self,intent,snapshot):
        # Enforced here as well as at the worker/API boundary.
        if not all([settings.META_CONVERSIONS_LIVE_SEND_ENABLED,settings.META_CONVERSIONS_API_ENABLED,settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED,settings.META_AD_ATTRIBUTION_ENABLED]):return Outcome('LIVE_SEND_DISABLED')
        if not self.authorized(snapshot.get('order_id')):return Outcome('ACTIVATION_SCOPE_BLOCKED')
        if not self.contract:raise CapiError('OFFICIAL_WHATSAPP_CONTRACT_UNVERIFIED')
        ids=configuration(self.config)
        if snapshot.get('waba_id')!=ids['waba_id'] or snapshot.get('phone_id')!=ids['phone_id']:raise CapiError('PURCHASE_INTEGRATION_MISMATCH')
        body=encode_json(payload(intent,snapshot,contract=self.contract)).encode()
        try:
            with private_io(),httpx.Client(transport=self.transport,timeout=httpx.Timeout(20,connect=5,write=10,pool=5),follow_redirects=False) as client:
                if not all([settings.META_CONVERSIONS_LIVE_SEND_ENABLED,settings.META_CONVERSIONS_API_ENABLED,settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED,settings.META_AD_ATTRIBUTION_ENABLED]):return Outcome('LIVE_SEND_DISABLED')
                if not self.authorized(snapshot.get('order_id')):return Outcome('ACTIVATION_SCOPE_BLOCKED')
                if self.authorization_check is not None and not self.authorization_check():return Outcome('AUTHORIZATION_CHANGED')
                response=client.post('https://graph.facebook.com/'+settings.META_CONVERSIONS_GRAPH_API_VERSION+'/'+ids['dataset_id']+'/events',content=body,
                    headers={'Authorization':'Bearer '+settings.META_CONVERSIONS_ACCESS_TOKEN,'Content-Type':'application/json'})
                data=response.json()
        except (httpx.HTTPError,ValueError):return Outcome('UNCERTAIN',request_attempted=True)
        if not isinstance(data,dict):return Outcome('UNCERTAIN',response.status_code,request_attempted=True)
        trace=data.get('fbtrace_id') or (data.get('error') or {}).get('fbtrace_id') if isinstance(data.get('error') or {},dict) else None
        if not isinstance(trace,str) or not re.fullmatch('[A-Za-z0-9_-]{1,200}',trace) or any(value and value in trace for value in [settings.META_CONVERSIONS_ACCESS_TOKEN,snapshot.get('ctwa_clid')]):trace=None
        error=data.get('error');code=error.get('code') if isinstance(error,dict) and type(error.get('code')) is int else None
        if response.status_code==200 and not error and type(data.get('events_received')) is int and data.get('events_received')==1:return Outcome('ACCEPTED',200,None,trace,True)
        if code==190:return Outcome('TOKEN_EXPIRED',response.status_code,code,trace,True)
        if response.status_code in {401,403} or code in {10,200}:return Outcome('PERMISSION_DENIED',response.status_code,code,trace,True)
        if response.status_code==429 and error:return Outcome('RATE_LIMIT',429,code,trace,True)
        if response.status_code in {400,422} and error:return Outcome('INVALID_PAYLOAD',response.status_code,code,trace,True)
        return Outcome('UNCERTAIN',response.status_code,code,trace,True)

def send(intent,snapshot,*,configuration=None,authorization_check=None,prospective=False):return Client(configuration or {},authorization_check=authorization_check,prospective=prospective).submit(intent,snapshot)
