"""Strict read-only contract verification. No inferred Sinhala matching or template fallback."""
import hashlib,json,re,time,ipaddress,socket,logging,threading
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException
from settings import settings
from courier_meta import graph_get,send
NAME='payment_status_confirmation_si'
TEMPLATE_ID='1156605697129696'
LANGUAGE='si_LK'
DEFAULT={'waba_id':'','flow_id':'','components':[],'body_mapping':[],'reference_kind':'CRM','button_index':0,'response_field':'','payment_date_field':'','purchase_date_field':'','response_mapping':{},'flow_json':{},'flow_action_data':{},'allow_draft_confirmation':False,'enabled':False,'max_batch':50,'large_batch':20,'cooldown_hours':72,'verification_hours':24,'response_hours':168,'interval_seconds':2,'recipient_interval_seconds':10}
ACTIONS={'WILL_PAY','LATER','NOT_REQUIRED'}
CHOICE_TITLES={'WILL_PAY':'ගෙවීම කරන්නම්','LATER':'පසුව මිලදී ගන්නම්','NOT_REQUIRED':'දැනට අවශ්‍ය නැහැ'}

def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,default=str).encode()).hexdigest()
def fingerprint(c):return digest([c,settings.META_WHATSAPP_PHONE_NUMBER_ID,settings.META_GRAPH_API_VERSION])
def fail(message):raise HTTPException(409,message)
def _validate(c):
    if not isinstance(c,dict) or set(c)!=set(DEFAULT):raise HTTPException(422,'Provide the complete reviewed payment reminder contract; unknown fields are not accepted')
    if any(not isinstance(c[k],str) or not re.fullmatch(r'\d{1,40}',c[k]) for k in ['waba_id','flow_id']):fail('Exact WABA and Flow IDs required')
    if type(c['enabled']) is not bool or type(c['allow_draft_confirmation']) is not bool:fail('Explicit enablement and draft purpose required')
    for key,low,high in [('max_batch',1,1000),('large_batch',1,1000),('cooldown_hours',1,8760),('verification_hours',1,24),('response_hours',1,720),('interval_seconds',1,3600),('recipient_interval_seconds',6,3600),('button_index',0,9)]:
        if type(c[key]) is not int or not low<=c[key]<=high:fail('Invalid dispatch/verification policy limits')
    if c['allow_draft_confirmation'] and ('OUTSTANDING' in c['body_mapping'] or 'OUTSTANDING' in c['flow_action_data'].values()):fail('Draft confirmation must not represent draft value as a confirmed debt')
    if c['large_batch']>c['max_batch']:fail('Large batch threshold exceeds dispatch limit')
    if c['reference_kind'] not in {'CRM','SHOPIFY_DRAFT','SHOPIFY_ORDER'}:fail('Choose one exact reference kind')
    if not isinstance(c['body_mapping'],list) or not 1<=len(c['body_mapping'])<=10 or any(k not in {'ORDER_REFERENCE','CUSTOMER_NAME','OUTSTANDING'} for k in c['body_mapping']) or c['body_mapping'].count('ORDER_REFERENCE')!=1:fail('Explicit ordered body mapping must contain one order reference')
    mapping=c['response_mapping'];field=c['response_field']
    if not isinstance(field,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}',field) or not isinstance(mapping,dict) or len(mapping)!=3 or set(mapping.values())!=ACTIONS or any(not isinstance(k,str) or not 1<=len(k)<=100 for k in mapping):fail('Map three exact machine values to WILL_PAY, LATER and NOT_REQUIRED')
    if not isinstance(c['components'],list) or not isinstance(c['flow_json'],dict) or len(json.dumps(c))>150000:fail('Reviewed template components and published Flow JSON required')
    if not isinstance(c['flow_action_data'],dict) or len(c['flow_action_data'])>20 or any(v not in {'ORDER_REFERENCE','CUSTOMER_NAME','OUTSTANDING'} for v in c['flow_action_data'].values()):fail('Flow data mapping supports explicit order reference fields only')
    inspect_contract(c)
    return c

def validate(c):
    try:return _validate(c)
    except HTTPException:raise
    except (TypeError,ValueError,KeyError,AttributeError,RecursionError):raise HTTPException(422,'Malformed or unsupported reviewed Flow contract') from None

def inspect_contract(c):
    components=c['components']
    if any(not isinstance(v,dict) for v in components):fail('Malformed template components')
    bodies=[v for v in components if v.get('type')=='BODY'];buttons=[v for v in components if v.get('type')=='BUTTONS']
    if len(bodies)!=1 or len(buttons)!=1:fail('Exactly one reviewed body and button collection required')
    if any(v.get('type') not in {'BODY','BUTTONS','FOOTER','HEADER'} or v.get('type')=='HEADER' and (v.get('format')!='TEXT' or '{{' in v.get('text','')) for v in components):fail('Unsupported media/dynamic header; contract requires separate implementation review')
    variables=list(dict.fromkeys(re.findall(r'\{\{\s*(\d+)\s*\}\}',bodies[0].get('text',''))))
    if variables!=[str(i+1) for i in range(len(c['body_mapping']))]:fail('Body variables do not match the ordered mapping')
    items=buttons[0].get('buttons',[]);index=c['button_index']
    if not isinstance(items,list) or any(not isinstance(v,dict) for v in items):fail('Malformed button collection')
    if not 0<=index<len(items) or sum(v.get('type')=='FLOW' for v in items)!=1 or items[index].get('type')!='FLOW' or str(items[index].get('flow_id'))!=c['flow_id'] or items[index].get('flow_action') not in {None,'NAVIGATE','navigate'}:fail('Exact reviewed navigate Flow button index required; other contracts need review')
    if any(v.get('type') not in {'FLOW','URL','PHONE_NUMBER'} or v.get('type')=='URL' and '{{' in v.get('url','') for v in items):fail('Unsupported dynamic or reply buttons require review')
    screens=c['flow_json'].get('screens')
    if not isinstance(screens,list) or not screens or any(not isinstance(v,dict) for v in screens):fail('Published Flow screens are missing')
    # Supported contract is a statically inspectable complete action with a radio/dropdown value.
    def walk(v,depth=0):
        if depth>25:fail('Contract nesting requires review')
        if isinstance(v,dict):
            yield v
            for x in v.values():yield from walk(x,depth+1)
        elif isinstance(v,list):
            for x in v:yield from walk(x,depth+1)
    complete=[v for v in walk(screens) if v.get('name')=='complete' and isinstance(v.get('payload'),dict)]
    if len(complete)!=1:fail('Exactly one static Flow completion required; data exchange/multiple completion needs review')
    reference=complete[0]['payload'].get(c['response_field'])
    match=re.fullmatch(r'\$\{form\.([A-Za-z_][A-Za-z0-9_]*)\}',reference or '')
    if not match:fail('Response field must resolve an exact form choice')
    choices=[v for v in walk(screens) if v.get('name')==match[1] and v.get('type') in {'RadioButtonsGroup','Dropdown'}]
    if len(choices)!=1 or not isinstance(choices[0].get('data-source'),list):fail('Static response choices required for verification')
    options=choices[0]['data-source']
    if any(not isinstance(v,dict) for v in options) or {v.get('id') for v in options}!=set(c['response_mapping']):fail('Response mapping disagrees with published choice IDs')
    for key in ['payment_date_field','purchase_date_field']:
        field=c[key]
        if not isinstance(field,str) or field and (not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}',field) or field in {'flow_token',c['response_field']}):fail('Invalid explicit date response field')
        if field:
            expr=complete[0]['payload'].get(field);part=re.fullmatch(r'\$\{form\.([A-Za-z_][A-Za-z0-9_]*)\}',expr or '')
            if not part or not any(v.get('name')==part[1] and v.get('type')=='DatePicker' for v in walk(screens)):fail('Date field does not match a published DatePicker completion value')
    if any(v.get('title')!=CHOICE_TITLES[c['response_mapping'][v['id']]] for v in options):fail('Choice meaning differs from the reviewed Sinhala response mapping')
    start=items[index].get('navigate_screen')
    first_screen=next((s for s in screens if s.get('id')==start),None) if start else screens[0]
    if first_screen is None:fail('Flow button starting screen is absent from published Flow JSON')
    schema=first_screen.get('data',{})
    if not isinstance(schema,dict):fail('Invalid Flow entry schema')
    if any(k not in schema or schema[k].get('type')!='string' for k in c['flow_action_data']):fail('Flow action data fields do not match the published entry screen schema')
    if any(v.get('name')=='data_exchange' for v in walk(screens)):fail('Flow data-exchange contract requires separate endpoint review')
    return bodies[0]['text']

def current(c,e,now=None):
    if not isinstance(e,dict) or e.get('verified') is not True:return False
    try:age=(now or datetime.utcnow())-datetime.fromisoformat(e['checked_at'])
    except (ValueError,KeyError,TypeError):return False
    return timedelta(0)<=age<timedelta(hours=c.get('verification_hours',24)) and all(e.get(k)==v for k,v in {'config_hash':fingerprint(c),'phone_id':settings.META_WHATSAPP_PHONE_NUMBER_ID,'template_id':TEMPLATE_ID,'name':NAME,'language':LANGUAGE,'waba_id':c.get('waba_id'),'flow_id':c.get('flow_id'),'category':'UTILITY','status':'APPROVED','flow_status':'PUBLISHED'}.items())

# Exact reviewed hosts only. New entries require an evidence-backed reviewed PR;
# provider-returned URLs and administrator-entered strings cannot extend this set.
# Exact MMG provenance and security review: docs/payment-reminder-whatsapp-asset-host.md
FLOW_ASSET_HOSTS=frozenset({'lookaside.fbsbx.com','lookaside.facebook.com','scontent.xx.fbcdn.net','mmg.whatsapp.net'})
_ASSET_DNS=ThreadPoolExecutor(max_workers=2,thread_name_prefix='flow-asset-dns')
_ASSET_LOG_CONTEXT=threading.local()
class _AssetTransportPrivacy(logging.Filter):
    def filter(self,record):return not getattr(_ASSET_LOG_CONTEXT,'active',False)
# HTTPX INFO includes the full signed URL. Suppress only this thread's asset I/O;
# leave ordinary Inbox/courier HTTP diagnostics on other requests unchanged.
for _name in ('httpx','httpcore','httpcore.connection','httpcore.http11','httpcore.http2','httpcore.proxy','httpcore.socks'):
    logging.getLogger(_name).addFilter(_AssetTransportPrivacy())

@contextmanager
def _private_asset_transport():
    previous=getattr(_ASSET_LOG_CONTEXT,'active',False);_ASSET_LOG_CONTEXT.active=True
    try:yield
    finally:_ASSET_LOG_CONTEXT.active=previous


def asset_hostname(url):
    """Return a validated hostname, never a path, query, credential or parse error."""
    invalid='Invalid Meta Flow asset URL. HTTPS, a DNS hostname and port 443 without credentials are required. Sending remains blocked.'
    if not isinstance(url,str) or not 1<=len(url)<=8192 or any(ord(c)<33 or ord(c)==127 for c in url):fail(invalid)
    try:
        parsed=urlsplit(url);host=parsed.hostname;port=parsed.port
        if parsed.scheme!='https' or not host or parsed.username is not None or parsed.password is not None or port not in {None,443} or '#' in url or parsed.netloc.endswith(':'):fail(invalid)
        if len(host)>253 or not host.isascii() or len(host.split('.'))<2 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in host.split('.')):fail(invalid)
        try:ipaddress.ip_address(host)
        except ValueError:pass
        else:fail(invalid)
        if re.fullmatch(r'[0-9.]+',host):fail(invalid)
    except (ValueError,TypeError,UnicodeError):fail(invalid)
    if host not in FLOW_ASSET_HOSTS:
        fail('Unrecognized Meta Flow asset host: '+host+'. Sending remains blocked. Ask an administrator to review this exact hostname before retrying; do not share the signed URL.')
    return host

def _public_asset_destination(host):
    # Bounded preflight; never trust an allowlisted name resolving to private/local IPs.
    # The actual TLS request still verifies the original exact Meta hostname.
    future=_ASSET_DNS.submit(socket.getaddrinfo,host,443,type=socket.SOCK_STREAM)
    try:
        answers=future.result(timeout=5)
        addresses=[ipaddress.ip_address(a[4][0]) for a in answers]
        if not addresses or any(not a.is_global or a.is_multicast or a.is_reserved for a in addresses):raise ValueError()
    except Exception:
        future.cancel()
        fail('Meta Flow asset host could not be confirmed on a public network: '+host+'. Sending remains blocked.')

def download_flow(url):
    host=asset_hostname(url);_public_asset_destination(host)
    try:
        with _private_asset_transport(),httpx.Client(timeout=15,follow_redirects=False,verify=True) as client:
            with client.stream('GET',url) as r:
                if r.status_code!=200:raise ValueError()
                raw=bytearray();deadline=time.monotonic()+20
                for chunk in r.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>200000 or time.monotonic()>deadline:raise ValueError()
                return json.loads(raw)
    except Exception:fail('Published Flow asset unavailable; no credentials or asset URL retained. Sending remains blocked.')

def retrieve(waba,flow_id,get=None,asset=None):
    # Shared, read-only metadata retrieval for discovery and final verification.
    if any(not isinstance(v,str) or not re.fullmatch(r'\d{1,40}',v) for v in [waba,flow_id]):fail('Exact numeric WABA and Flow IDs required')
    get=get or graph_get;asset=asset or download_flow;phone=settings.META_WHATSAPP_PHONE_NUMBER_ID
    if not phone or not settings.META_APP_SECRET:fail('Configured API phone and webhook signature secret required')
    account=get(waba,{'fields':'id,name'})
    if str(account.get('id'))!=waba:fail('WABA mismatch')
    def directory(kind,params):
        rows=[];after=None
        for _ in range(20):
            data=get(waba+'/'+kind,{**params,**({'after':after} if after else {})})
            if not isinstance(data.get('data'),list) or any(not isinstance(r,dict) for r in data['data']):fail('Incomplete Meta directory')
            rows.extend(data['data']);paging=data.get('paging') or {}
            if not paging.get('next'):return rows
            after=(paging.get('cursors') or {}).get('after')
            if not isinstance(after,str) or len(after)>1000:break
        fail('Bounded Meta directory exhausted; verification incomplete')
    if not any(str(v.get('id'))==phone for v in directory('phone_numbers',{'fields':'id,display_phone_number','limit':100})):fail('API phone does not belong to this WABA')
    rows=directory('message_templates',{'name':NAME,'fields':'id,name,language,status,category,components','limit':100})
    matches=[v for v in rows if v.get('id')==TEMPLATE_ID and v.get('name')==NAME and v.get('language')==LANGUAGE]
    if len(matches)!=1:fail('Exact payment template ID/name/si_LK not found')
    template=matches[0]
    if template.get('status')!='APPROVED' or template.get('category')!='UTILITY':fail('Approval/category/components differ from the reviewed contract')
    if not any(str(v.get('id'))==flow_id for v in directory('flows',{'fields':'id','limit':100})):fail('Flow is not associated with this WABA')
    flow=get(flow_id,{'fields':'id,name,status,validation_errors,endpoint_uri'})
    if str(flow.get('id'))!=flow_id or flow.get('status')!='PUBLISHED' or flow.get('validation_errors') or flow.get('endpoint_uri'):fail('Published static Flow required; validation errors/data exchange require review')
    assets=get(flow_id+'/assets',{'fields':'name,download_url'})
    urls=[v.get('download_url') for v in assets.get('data',[]) if isinstance(v,dict) and v.get('name')=='flow.json']
    if len(urls)!=1 or not isinstance(urls[0],str):fail('Exactly one published Flow JSON asset required')
    return {'account_name':str(account.get('name',''))[:120],'template':template,'flow':flow,'flow_json':asset(urls[0])}

def _verify(c,get=None,asset=None):
    validate(c);waba=c['waba_id'];phone=settings.META_WHATSAPP_PHONE_NUMBER_ID
    found=retrieve(waba,c['flow_id'],get,asset)
    if digest(found['template'].get('components'))!=digest(c['components']):fail('Approval/category/components differ from the reviewed contract')
    if digest(found['flow_json'])!=digest(c['flow_json']):fail('Published Flow JSON differs from reviewed response contract')
    return {'verified':True,'config_hash':fingerprint(c),'checked_at':datetime.utcnow().isoformat(),'phone_id':phone,'waba_id':waba,'account_name':found['account_name'],'template_id':TEMPLATE_ID,'name':NAME,'language':LANGUAGE,'status':'APPROVED','category':'UTILITY','flow_id':c['flow_id'],'flow_status':'PUBLISHED','body':inspect_contract(c)}

def verify(c,get=None,asset=None):
    try:return _verify(c,get,asset)
    except HTTPException:raise
    except (TypeError,ValueError,KeyError,AttributeError,RecursionError):raise HTTPException(409,'Malformed Meta metadata; sending remains blocked') from None

def completion_keys(flow):
    def walk(value):
        if isinstance(value,dict):
            if value.get('name')=='complete' and isinstance(value.get('payload'),dict):yield from value['payload'].keys()
            for v in value.values():yield from walk(v)
        elif isinstance(value,list):
            for v in value:yield from walk(v)
    return sorted(set(walk(flow))|{'flow_token'})

def payload(c,recipient,values,token,operation_id):
    return {'messaging_product':'whatsapp','to':recipient,'type':'template','biz_opaque_callback_data':'payment-reminder:'+operation_id,'template':{'name':NAME,'language':{'code':LANGUAGE},'components':[{'type':'body','parameters':[{'type':'text','text':values[k]} for k in c['body_mapping']]},{'type':'button','sub_type':'flow','index':str(c['button_index']),'parameters':[{'type':'action','action':{'flow_token':token,'flow_action_data':{k:values[v] for k,v in c['flow_action_data'].items()}}}]}]}}
