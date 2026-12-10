"""Opt-in one-shipment public connectivity/structure research. No application imports.

Default execution is inert. Never follows redirects, loads frontend resources,
fetches POD, writes a database, imports app startup, or calls Meta/Shopify.
Output deliberately contains no response text, arbitrary keys, URLs or cookies.
"""
import argparse
from collections import Counter
from datetime import datetime,timezone
import getpass,hashlib,json,re,time,warnings
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import httpx

ORIGIN='https://web.promptxpress.lk'
PATH='/PublicTracking/TrackingStatus'
# Scope is fixed to the administrator-authorized shipment. The raw lookup key is
# deliberately not committed to this public research artifact or diagnostic output.
AUTHORIZED_SHA256='bd427361a888d7b07e55716c70d6ef08fdb5a92e11cc08603481e77ac38d06d9'
AGENT='PixiePinksTrackingResearch/1.0'
MAX_BYTES=262144
TAGS={'html','head','body','script','form','input','table','tr','td','th','iframe','img','a','dl','dt','dd','time','main','section','div','span'}
FIELDS={'trackingNo','trackingNumber','status','currentStatus','branch','currentBranch','events','history','trackingHistory','timestamp','eventTime','dispatchDate','acceptanceDate','deliveredAt','failureReason','podAvailable'}


def mime(value):
    token=(value or '').split(';')[0].lower().strip()
    return token if token in {'text/html','application/xhtml+xml','text/plain','application/json','application/problem+json'} else 'OTHER_OR_MISSING'


class Structure(HTMLParser):
    def __init__(self):
        super().__init__();self.tags=Counter();self.forms=Counter();self.inputs=Counter();self.scripts=Counter();self.tracking_input=False;self.legal=Counter();self.in_script=False;self.markers=set();self.challenge=False
    def handle_starttag(self,tag,attrs):
        if tag in TAGS:self.tags[tag]+=1
        attrs=dict(attrs)
        if any(re.search(r'captcha|cf-chl',str(attrs.get(k,'')),re.I) for k in ['id','class','name','src']):self.challenge=True
        if tag=='form':self.forms[(attrs.get('method') or 'GET').upper() if (attrs.get('method') or 'GET').upper() in {'GET','POST'} else 'OTHER']+=1
        if tag=='input':
            kind=(attrs.get('type') or 'text').lower();self.inputs[kind if kind in {'text','hidden','password','submit','button','search'} else 'OTHER']+=1
            self.tracking_input|=attrs.get('name')=='trackingNo'
        if tag=='script':
            self.in_script=True;src=attrs.get('src');self.scripts['external' if src else 'inline']+=1
            if src:self.scripts['same_origin' if not urlparse(src).netloc or urlparse(src).netloc=='web.promptxpress.lk' else 'other_origin']+=1
        if tag=='a':
            # Counts only. Do not retain URL paths/queries that could contain PII.
            path=urlparse(attrs.get('href','')).path.lower()
            for name in ('privacy','terms','conditions'):
                if name in path:self.legal[name]+=1
    def handle_endtag(self,tag):
        if tag=='script':self.in_script=False
    def handle_data(self,data):
        if re.search(r'captcha|verify you are human',data,re.I):self.challenge=True
        if self.in_script:
            for name,pattern in [('fetch','fetch('),('xhr','XMLHttpRequest'),('jquery_ajax','$.ajax'),('axios','axios.')]:
                if pattern in data:self.markers.add(name)
    def result(self):
        return {'tag_counts':dict(sorted(self.tags.items())),'form_method_counts':dict(self.forms),'input_type_counts':dict(self.inputs),'trackingNo_input_present':self.tracking_input,'script_counts':dict(self.scripts),'inline_network_library_markers':sorted(self.markers),'legal_link_marker_counts':dict(self.legal),'access_challenge_markers_present':self.challenge,'field_values':'NOT_COLLECTED','resource_requests':0}


def json_shape(value,depth=0):
    if depth>4:return {'type':'DEPTH_LIMIT'}
    if isinstance(value,dict):return {'type':'object','field_count':len(value),'known_field_shapes':{k:json_shape(v,depth+1) for k,v in value.items() if k in FIELDS},'other_field_count':sum(k not in FIELDS for k in value)}
    if isinstance(value,list):return {'type':'array','count':len(value),'sample_shapes':[json_shape(v,depth+1) for v in value[:2]]}
    return {'type':'null' if value is None else 'boolean' if type(value) is bool else 'number' if isinstance(value,(int,float)) else 'string','value':'REDACTED'}


def fetch(client,path,params=None):
    start=time.monotonic();raw=bytearray()
    with client.stream('GET',ORIGIN+path,params=params) as r:
        meta={'http_status':r.status_code,'content_type':mime(r.headers.get('content-type')),'set_cookie_present':'set-cookie' in r.headers,'authentication_challenge_present':'www-authenticate' in r.headers,'redirect_followed':False,'tls_certificate_verification_enabled':True}
        if r.is_redirect:
            target=urlparse(r.headers.get('location',''));meta['redirect']={'same_origin':not target.netloc or target.netloc=='web.promptxpress.lk','scheme_is_https_or_relative':target.scheme in {'','https'},'query_present':bool(target.query),'login_path_marker':bool(re.search(r'login|signin|authenticate',target.path,re.I))};return meta,None
        if r.status_code==429:meta['rate_limited']=True;return meta,None
        if not 200<=r.status_code<300:return meta,None
        if r.headers.get('content-encoding','identity').lower() not in {'','identity'}:meta['structure_status']='COMPRESSED_RESPONSE_NOT_PARSED';return meta,None
        for chunk in r.iter_raw(chunk_size=16384):
            if len(raw)+len(chunk)>MAX_BYTES or time.monotonic()-start>20:meta['structure_status']='BODY_OR_TIME_LIMIT';return meta,None
            raw.extend(chunk)
        meta['bounded_body_bytes']=len(raw)
        return meta,bytes(raw)


def probe(number=None,*,execute=False,transport=None):
    result={'mode':'READ_ONLY_RESEARCH','executed_at_utc':datetime.now(timezone.utc).isoformat(),'status':'NOT_EXECUTED','request_count':0,'database_access':False,'database_write_count':0,'meta_requests':0,'shopify_requests':0,'frontend_resource_requests':0,'pod_requests':0,'endpoint':ORIGIN+PATH,'automation_permission':'UNVERIFIED','shipment_values':'NOT_COLLECTED'}
    if not execute:return result
    candidate=number.strip().upper() if isinstance(number,str) else ''
    if not re.fullmatch(r'MC[0-9]{8}',candidate) or hashlib.sha256(candidate.encode()).hexdigest()!=AUTHORIZED_SHA256:
        result['status']='SHIPMENT_SCOPE_REJECTED';return result
    # Use supplied proxy/CA settings, TLS verification and no user credentials.
    timeout=httpx.Timeout(8,connect=5,pool=3,write=3)
    try:
        with httpx.Client(verify=True,trust_env=True,follow_redirects=False,timeout=timeout,transport=transport,headers={'User-Agent':AGENT,'Accept-Encoding':'identity','Accept':'text/html, application/json, text/plain'}) as client:
            result['request_count']+=1;robots,body=fetch(client,'/robots.txt');result['robots']=robots
            code=robots['http_status']
            if code==404:result['robots_policy']='NOT_PUBLISHED_NOT_PERMISSION'
            elif code==200 and body is not None and robots['content_type']=='text/plain':
                lines=body.decode('utf-8-sig',errors='strict').splitlines()
                directives=[line.split('#',1)[0].partition(':') for line in lines]
                if any(k.strip().lower() in {'allow','disallow'} and any(c in v for c in '*$') for k,sep,v in directives if sep):
                    result.update(status='ROBOTS_PATTERN_POLICY_REQUIRES_REVIEW',robots_policy='PATTERN_REVIEW_REQUIRED');return result
                if any(k.strip().lower() in {'crawl-delay','request-rate'} for k,sep,v in directives if sep):
                    result.update(status='ROBOTS_RATE_POLICY_REQUIRES_REVIEW',robots_policy='RATE_POLICY_PRESENT');return result
                parser=RobotFileParser();parser.parse(lines)
                if not parser.can_fetch(AGENT,str(httpx.URL(ORIGIN+PATH,params={'trackingNo':candidate}))):result.update(status='ROBOTS_DISALLOWS_TRACKING',robots_policy='DISALLOW');return result
                delay=parser.crawl_delay(AGENT);rate=parser.request_rate(AGENT)
                if delay or rate:result.update(status='ROBOTS_RATE_POLICY_REQUIRES_REVIEW',robots_policy='RATE_POLICY_PRESENT');return result
                result['robots_policy']='NO_APPLICABLE_DISALLOW_NOT_PERMISSION'
            else:result.update(status='ROBOTS_UNAVAILABLE_OR_RESTRICTED',robots_policy='UNRESOLVED');return result
            result['request_count']+=1;page,body=fetch(client,PATH,{'trackingNo':candidate});result['tracking_page']=page
            if body is not None and page['content_type'] in {'text/html','application/xhtml+xml'}:
                structure=Structure();structure.feed(body.decode('utf-8',errors='replace'));page['sanitized_structure']=structure.result()
            elif body is not None and page['content_type'] in {'application/json','application/problem+json'}:
                try:page['sanitized_structure']=json_shape(json.loads(body))
                except (ValueError,RecursionError):page['structure_status']='INVALID_OR_EXCESSIVELY_NESTED_JSON'
            result['status']='READ_ONLY_PROBE_COMPLETE' if body is not None else 'TRACKING_RESPONSE_REQUIRES_REVIEW'
    except httpx.ProxyError:result.update(status='CONNECTIVITY_BLOCKED',error_kind='PROXY_ERROR')
    except httpx.TimeoutException:result.update(status='CONNECTIVITY_UNAVAILABLE',error_kind='TIMEOUT')
    except httpx.HTTPError:result.update(status='CONNECTIVITY_UNAVAILABLE',error_kind='TLS_OR_TRANSPORT_ERROR')
    except Exception:result.update(status='PROBE_INCOMPLETE',error_kind='SANITIZED_LOCAL_ERROR')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true',help='Opt in to at most two read-only requests for the authorized shipment; prompts privately for its number')
    args=p.parse_args()
    if args.execute:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',getpass.GetPassWarning)
                number=getpass.getpass('Administrator-authorized tracking number (not echoed): ')
        except (EOFError,KeyboardInterrupt,getpass.GetPassWarning):print(json.dumps({'status':'NOT_EXECUTED','request_count':0}));return 1
    else:number=None
    result=probe(number,execute=args.execute);print(json.dumps(result,indent=2));return 0 if result['status'] in {'NOT_EXECUTED','READ_ONLY_PROBE_COMPLETE'} else 1

if __name__=='__main__':raise SystemExit(main())
