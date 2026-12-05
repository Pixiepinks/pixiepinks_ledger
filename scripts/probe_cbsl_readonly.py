"""Explicit fixed-host public GET probe; no database, cookies or form submissions."""
import argparse,hashlib,json,sys
from html.parser import HTMLParser
from urllib.parse import urlsplit,urljoin,parse_qsl
from datetime import datetime,timezone
import httpx

HOSTS={'www.cbsl.gov.lk','cbsl.gov.lk'}
PATHS=['/cbsl_custom/exrates/exrates_spot_mid.php','/cbsl_custom/exrates/exrates_results_spot_mid.php','/en/node/146']
URLS=['https://'+host+path for host in sorted(HOSTS) for path in PATHS]+['https://cbsl.gov.lk/']

def reference(base,value):
    u=urlsplit(urljoin(base,value))
    if u.scheme!='https' or u.hostname not in HOSTS or u.username or u.password:return None
    return {'url':u.scheme+'://'+u.hostname+u.path,'query_parameter_names':sorted({k for k,v in parse_qsl(u.query)})[:30]}

class Forms(HTMLParser):
    def __init__(self,url):super().__init__();self.url=url;self.forms=[];self.exports=[];self.form=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='form' and len(self.forms)<10:
            self.form={'method':a.get('method','GET').upper(),'action':reference(self.url,a.get('action','')),'fields':[]};self.forms.append(self.form)
        elif tag in {'input','select','button','textarea'} and self.form and len(self.form['fields'])<50:
            self.form['fields'].append({'name':str(a.get('name',''))[:80],'type':str(a.get('type',tag))[:30]})
        elif tag=='a' and len(self.exports)<20 and any(s in a.get('href','').lower() for s in ['csv','export','download']):
            r=reference(self.url,a['href'])
            if r:self.exports.append(r)
    def handle_endtag(self,tag):
        if tag=='form':self.form=None

def probe(*,transport=None,urls=None):
    results=[]
    for url in urls or URLS:
        if url not in URLS:raise ValueError('Only supplied official fixed URLs may be probed')
        row={'url':url,'method':'GET','forms':[],'export_links':[],'form_submissions':0}
        try:
            with httpx.Client(timeout=8,follow_redirects=False,transport=transport,trust_env=True) as c:
                with c.stream('GET',url,headers={'Accept':'text/html,text/csv;q=0.9'}) as r:
                    row.update(http_status=r.status_code,content_type=r.headers.get('Content-Type','')[:100]);data=b''
                    if r.is_redirect:row['redirect']=reference(url,r.headers.get('Location',''))
                    for chunk in r.iter_bytes():
                        data+=chunk
                        if len(data)>512000:raise ValueError('RESPONSE_LIMIT')
            row['response_sha256']=hashlib.sha256(data).hexdigest();row['response_bytes']=len(data)
            if row['http_status']==200:
                parser=Forms(url);parser.feed(data.decode('utf-8',errors='replace'));row['forms']=parser.forms;row['export_links']=parser.exports
                row['classification']='PUBLIC_RESPONSE_INSPECTED_NO_SEARCH_SUBMITTED'
            else:row['classification']='ACCESS_OR_CONNECTIVITY_UNAVAILABLE'
        except (httpx.HTTPError,ValueError,RecursionError):row['classification']='REQUEST_FAILED_OR_TOO_LARGE'
        results.append(row)
    return {'checked_at_utc':datetime.now(timezone.utc).isoformat(),'results':results,'database_connections':0,'database_write_count':0,'public_get_attempts':len(results),'form_submissions':0,'historical_rates_verified':False,'cookies_or_tokens_disclosed':False,'provider_activation':False,'note':'GET-only connectivity/form discovery. Search method, fields and export contract are unknown unless returned by actual public HTML. No 403 bypass or guessed POST is performed.'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.parse_args();data=probe();print(json.dumps(data,indent=2));return 0 if any(r.get('http_status')==200 for r in data['results']) else 2
if __name__=='__main__':sys.exit(main())
