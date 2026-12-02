"""Bounded read-only verification and existing Meta transport reuse. No token logging."""
import re,time,json
import httpx
from fastapi import HTTPException
from settings import settings
from outbound_media_service import _meta_request,upload_media
NAME='_order_dispatched_courier_slip_si'
TEMPLATE_ID='2235536914067313'
LANGUAGE='si_LK'
TRACKING_URL='https://web.promptxpress.lk/PublicTracking/TrackingStatus'
DEFAULT={'waba_id':'','care_phone':'','template_name':NAME,'template_id':TEMPLATE_ID,'language':LANGUAGE,'courier':'Prompt Xpress','tracking_url':TRACKING_URL}


def effective_config(saved=None):
    # Persisted pre-hotfix policies may contain si. The courier contract is pinned;
    # preserve operator configuration without a database rewrite or locale fallback.
    return {**DEFAULT,**(saved or {}),'language':LANGUAGE}


def config_hash(config):
    import hashlib
    return hashlib.sha256(json.dumps([effective_config(config),settings.META_WHATSAPP_PHONE_NUMBER_ID,settings.META_GRAPH_API_VERSION],sort_keys=True).encode()).hexdigest()


def current_verification(config,evidence):
    if not isinstance(evidence,dict) or evidence.get('verified') is not True:return False
    expected={'config_hash':config_hash(config),'language':LANGUAGE,'template_id':TEMPLATE_ID,'template_name':NAME,'status':'APPROVED','category':'UTILITY','waba_id':config.get('waba_id'),'phone_number_id':settings.META_WHATSAPP_PHONE_NUMBER_ID}
    return all(evidence.get(k)==v for k,v in expected.items())


def graph_get(path,params=None):
    if not settings.META_WHATSAPP_ACCESS_TOKEN or not re.fullmatch(r'v\d+\.\d+',settings.META_GRAPH_API_VERSION):raise HTTPException(409,'Meta credentials/API version unavailable; sending blocked')
    try:
        with httpx.Client(timeout=httpx.Timeout(15,connect=5),follow_redirects=False) as client:
            with client.stream('GET',f'https://graph.facebook.com/{settings.META_GRAPH_API_VERSION}/{path}',params=params,headers={'Authorization':'Bearer '+settings.META_WHATSAPP_ACCESS_TOKEN}) as response:
                if response.status_code!=200:raise ValueError()
                raw=bytearray();deadline=time.monotonic()+20
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>200_000 or time.monotonic()>deadline:raise ValueError()
                value=json.loads(raw)
                if not isinstance(value,dict) or value.get('error'):raise ValueError()
                return value
    except Exception:raise HTTPException(409,'Meta read-only verification unavailable; sending blocked') from None


def verify(config,get=None):
    get=get or graph_get
    waba=config.get('waba_id','');phone=settings.META_WHATSAPP_PHONE_NUMBER_ID or ''
    if not re.fullmatch(r'\d{1,40}',waba) or not re.fullmatch(r'\d{1,40}',phone):raise HTTPException(409,'Configure and verify the actual WABA and API phone-number ID')
    account=get(waba,{'fields':'id,name'})
    if not isinstance(account,dict) or str(account.get('id'))!=waba:raise HTTPException(409,'WABA identity mismatch')
    def directory(kind,params):
        rows=[];after=None
        for _ in range(20):
            data=get(waba+'/'+kind,{**params,**({'after':after} if after else {})})
            if not isinstance(data,dict) or not isinstance(data.get('data'),list) or any(not isinstance(r,dict) for r in data['data']):raise HTTPException(409,'Meta account directory is invalid; sending blocked')
            rows.extend(data['data'])
            paging=data.get('paging') or {}
            if not paging.get('next'):return rows
            after=(paging.get('cursors') or {}).get('after')
            if not isinstance(after,str) or len(after)>1000:break
        raise HTTPException(409,'Meta account directory is incomplete; sending blocked')
    phones=directory('phone_numbers',{'fields':'id','limit':100})
    if not any(str(row.get('id'))==phone for row in phones):raise HTTPException(409,'Configured API phone does not belong to the template WABA')
    templates=directory('message_templates',{'name':NAME,'fields':'id,name,language,status,category,components','limit':100})
    matches=[r for r in templates if r.get('id')==TEMPLATE_ID and r.get('name')==NAME and r.get('language')==LANGUAGE]
    if len(matches)!=1:raise HTTPException(409,'Exact approved Sinhala courier template not found in this WABA')
    row=matches[0];components=row.get('components') or []
    headers=[c for c in components if c.get('type')=='HEADER'];bodies=[c for c in components if c.get('type')=='BODY'];buttons=[c for c in components if c.get('type')=='BUTTONS'];footers=[c for c in components if c.get('type')=='FOOTER']
    valid=row.get('status')=='APPROVED' and row.get('category')=='UTILITY' and len(headers)==1 and headers[0].get('format')=='IMAGE' and len(bodies)==1 and re.findall(r'\{\{\s*(\d+)\s*\}\}',bodies[0].get('text',''))==['1','2']
    links=buttons[0].get('buttons',[]) if len(buttons)==1 else []
    valid=valid and len(links)==1 and links[0].get('type')=='URL' and links[0].get('url')==TRACKING_URL and links[0].get('text')=='පාර්සලය Track කරන්න' and len(footers)==1 and footers[0].get('text')=='PixiePinks Customer Care'
    if not valid:raise HTTPException(409,'Approved template definition does not match the pinned courier contract')
    return {'verified':True,'config_hash':config_hash(config),'waba_id':waba,'phone_number_id':phone,'account_name':str(account.get('name') or '')[:120],'template_id':TEMPLATE_ID,'template_name':NAME,'language':LANGUAGE,'status':'APPROVED','category':'UTILITY','body':bodies[0]['text'],'checked_at':__import__('datetime').datetime.utcnow().isoformat()}


def payload(phone,media,reference,tracking,method,caption,send_id):
    body={'messaging_product':'whatsapp','recipient_type':'individual','to':phone,'biz_opaque_callback_data':'courier:'+send_id}
    if method=='NORMAL_IMAGE':return {**body,'type':'image','image':{'id':media,'caption':caption}}
    return {**body,'type':'template','template':{'name':NAME,'language':{'code':LANGUAGE},'components':[{'type':'header','parameters':[{'type':'image','image':{'id':media}}]},{'type':'body','parameters':[{'type':'text','text':reference},{'type':'text','text':tracking}]}]}}


def send(body):
    status,result=_meta_request('messages',json=body);messages=result.get('messages') if isinstance(result,dict) else None
    message_id=messages[0].get('id') if isinstance(messages,list) and messages and isinstance(messages[0],dict) else None
    if status and 200<=status<300 and isinstance(message_id,str) and re.fullmatch(r'[A-Za-z0-9_.:=+/-]{1,255}',message_id):return 'SUBMITTED',message_id,None
    code=((result or {}).get('error') or {}).get('code') if isinstance(result,dict) else None
    if status and 400<=status<500 and status not in {408,429}:return 'FAILED',None,'WINDOW_EXPIRED' if code==131047 else 'META_REJECTED'
    return 'UNKNOWN',None,'OUTCOME_UNCERTAIN'
