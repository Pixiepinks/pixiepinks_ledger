"""Privacy-safe hostname diagnostics and bounded, exact-host asset transport."""
import copy,json,socket
from contextlib import contextmanager
from concurrent.futures import TimeoutError
from types import SimpleNamespace as N
import pytest
from fastapi import HTTPException
import payment_reminder_meta as meta
from test_payment_reminder_flow import inbox,reminder,post,reader
from test_payment_reminder_discovery import discovered,config,FLOW_ID
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation

SECRET='signed-query-must-not-appear'

def public_dns(monkeypatch,addresses=('8.8.8.8',)):
    calls=[]
    def get(host,port,**kw):
        calls.append((host,port,kw));return [(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in addresses]
    monkeypatch.setattr(meta.socket,'getaddrinfo',get);return calls

def transport(monkeypatch,body=b'{"screens":[]}',status=200,error=None):
    calls=[]
    class Client:
        def __init__(self,**kw):assert kw=={'timeout':15,'follow_redirects':False,'verify':True}
        def __enter__(self):return self
        def __exit__(self,*a):pass
        @contextmanager
        def stream(self,method,url):
            calls.append((method,url))
            if error:raise error
            class Response:
                status_code=status
                def iter_bytes(self):return iter([body])
            yield Response()
    monkeypatch.setattr(meta.httpx,'Client',Client);return calls

@pytest.mark.parametrize('host',sorted(meta.FLOW_ASSET_HOSTS))
def test_existing_exact_hosts_keep_tls_get_no_redirects_or_credentials(monkeypatch,host):
    dns=public_dns(monkeypatch);calls=transport(monkeypatch)
    url='https://'+host+'/private-path?token='+SECRET
    assert meta.download_flow(url)=={'screens':[]}
    assert dns==[(host,443,{'type':socket.SOCK_STREAM})] and calls==[('GET',url)]

@pytest.mark.parametrize('host',['unreviewed.example','lookaside.fbsbx.com.evil.example','lookaside-fbsbx.com','other.fbcdn.net','scontent.xx.fbcdn.net.evil.example','xn--lookaside-example.example'])
def test_unknown_hostname_is_the_only_url_detail_displayed(monkeypatch,host):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:pytest.fail('Unknown host DNS lookup'))
    monkeypatch.setattr(meta.httpx,'Client',lambda **kw:pytest.fail('Unknown host network request'))
    with pytest.raises(HTTPException) as e:meta.download_flow('https://'+host+'/sensitive-path?token='+SECRET)
    detail=e.value.detail
    assert 'Unrecognized Meta Flow asset host: '+host+'.' in detail and 'Sending remains blocked.' in detail
    assert SECRET not in detail and 'sensitive-path' not in detail and 'https://' not in detail

@pytest.mark.parametrize('url',[
 None,123,b'https://lookaside.fbsbx.com/a','', 'not a URL', '//lookaside.fbsbx.com/a',
 'http://lookaside.fbsbx.com/a','ftp://lookaside.fbsbx.com/a','https://lookaside.fbsbx.com:80/a',
 'https://lookaside.fbsbx.com:444/a','https://lookaside.fbsbx.com:65536/a','https://lookaside.fbsbx.com:bad/a',
 'https://lookaside.fbsbx.com:/a','https://user:'+SECRET+'@lookaside.fbsbx.com/a',
 'https://@lookaside.fbsbx.com/a','https://:'+SECRET+'@lookaside.fbsbx.com/a',
 'https://127.0.0.1/a','https://8.8.8.8/a','https://169.254.169.254/a','https://10.0.0.1/a',
 'https://[::1]/a','https://[::ffff:127.0.0.1]/a','https://[2606:4700:4700::1111]/a',
 'https://2130706433/a','https://0177.0.0.1/a','https://localhost/a','https://metadata.google.internal/a#'+SECRET,
 'https://[broken/a?token='+SECRET,'https://lookaside.fbsbx.com./a','https://lookaside%2efbsbx.com/a',
 'https://lookaside.fbsbx.com/a\n?token='+SECRET,'\thttps://lookaside.fbsbx.com/a',
 'https://lookaside.fbsbx.com/a#'+SECRET,'https://loоkaside.fbsbx.com/a',
 'https://'+('a'*64)+'.example/a','https://-bad.example/a','https://bad_.example/a',
 'https://'+('a.'*130)+'example/a','https://lookaside.fbsbx.com/'+('x'*8192),
])
def test_malformed_obfuscated_or_unsafe_authorities_never_connect_or_leak(monkeypatch,url):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:pytest.fail('Unsafe URL DNS lookup'))
    monkeypatch.setattr(meta.httpx,'Client',lambda **kw:pytest.fail('Unsafe URL network request'))
    with pytest.raises(HTTPException) as e:meta.download_flow(url)
    assert SECRET not in e.value.detail and 'https://' not in e.value.detail and 'Sending remains blocked.' in e.value.detail

@pytest.mark.parametrize('ip',['127.0.0.1','10.0.0.1','172.16.0.1','192.168.0.1','169.254.169.254','100.64.0.1','0.0.0.0','224.0.0.1','192.0.2.1','::1','fc00::1','fe80::1','::ffff:127.0.0.1'])
def test_exact_host_resolving_private_or_special_destination_is_blocked(monkeypatch,ip):
    public_dns(monkeypatch,(ip,));monkeypatch.setattr(meta.httpx,'Client',lambda **kw:pytest.fail('Private destination request'))
    with pytest.raises(HTTPException) as e:meta.download_flow('https://lookaside.fbsbx.com/a?token='+SECRET)
    assert 'public network' in e.value.detail and SECRET not in e.value.detail and ip not in e.value.detail


def test_mixed_public_private_dns_answers_are_not_trusted(monkeypatch):
    public_dns(monkeypatch,('8.8.8.8','127.0.0.1'))
    with pytest.raises(HTTPException):meta.download_flow('https://lookaside.fbsbx.com/a')


def test_dns_lookup_has_a_bounded_timeout_and_sanitized_failure(monkeypatch):
    calls=[]
    class Future:
        def result(self,timeout):calls.append(timeout);raise TimeoutError(SECRET)
        def cancel(self):calls.append('cancelled')
    monkeypatch.setattr(meta,'_ASSET_DNS',N(submit=lambda *a,**kw:Future()))
    with pytest.raises(HTTPException) as e:meta.download_flow('https://lookaside.fbsbx.com/a?token='+SECRET)
    assert calls==[5,'cancelled'] and SECRET not in e.value.detail

@pytest.mark.parametrize('status',[301,302,303,307,308])
def test_redirects_are_rejected_without_following_location(monkeypatch,status):
    public_dns(monkeypatch);calls=transport(monkeypatch,status=status)
    with pytest.raises(HTTPException):meta.download_flow('https://lookaside.fbsbx.com/a?token='+SECRET)
    assert len(calls)==1

@pytest.mark.parametrize('body',[b'x'*200001,b'not-json'])
def test_size_limit_and_invalid_json_fail_closed(monkeypatch,body):
    public_dns(monkeypatch);transport(monkeypatch,body=body)
    with pytest.raises(HTTPException) as e:meta.download_flow('https://lookaside.fbsbx.com/a?token='+SECRET)
    assert SECRET not in e.value.detail


def test_request_timeout_does_not_expose_signed_url(monkeypatch):
    public_dns(monkeypatch);transport(monkeypatch,error=meta.httpx.ReadTimeout('https://lookaside.fbsbx.com/'+SECRET))
    with pytest.raises(HTTPException) as e:meta.download_flow('https://lookaside.fbsbx.com/a?token='+SECRET)
    assert SECRET not in e.value.detail


def test_streaming_deadline_is_enforced(monkeypatch):
    public_dns(monkeypatch);transport(monkeypatch);times=iter([0,21]);monkeypatch.setattr(meta,'time',N(monotonic=lambda:next(times)))
    with pytest.raises(HTTPException):meta.download_flow('https://lookaside.fbsbx.com/a')


def test_default_and_explicit_https_port_are_allowed(monkeypatch):
    public_dns(monkeypatch);calls=transport(monkeypatch)
    assert meta.download_flow('https://LOOKASIDE.FBSBX.COM:443/a')=={'screens':[]} and len(calls)==1


def test_retrieval_failure_displays_only_hostname_and_preserves_policy(discovered,monkeypatch):
    v,c=discovered;original=reader(c)
    def get(path,params=None):
        data=original(path,params)
        if path.endswith('/assets'):data={'data':[{'name':'flow.json','download_url':'https://unreviewed.example/private-path?token='+SECRET}]}
        return data
    # Restore real downloader (the general discovered fixture mocks it).
    monkeypatch.setattr(meta,'graph_get',get);monkeypatch.setattr(meta,'download_flow',REAL_DOWNLOAD)
    with v.sessions() as db:p=db.get(Policy,1);saved=(copy.deepcopy(p.data),copy.deepcopy(p.verification),p.version)
    r=post(v,'/settings/discover',{'version':saved[2],'waba_id':c['waba_id'],'flow_id':FLOW_ID})
    assert r.status_code==409 and 'unreviewed.example' in r.json()['detail'] and SECRET not in r.text and 'private-path' not in r.text
    with v.sessions() as db:p=db.get(Policy,1);assert (p.data,p.verification,p.version)==saved and db.query(Operation).count()==0
    assert not v.sends

REAL_DOWNLOAD=meta.download_flow


def test_signed_asset_url_is_suppressed_in_transport_logs_only_during_asset_io(monkeypatch,caplog):
    import logging
    public_dns(monkeypatch)
    class Client:
        def __init__(self,**kw):pass
        def __enter__(self):return self
        def __exit__(self,*a):pass
        @contextmanager
        def stream(self,method,url):
            logging.getLogger('httpx').info('HTTP Request: %s',url)
            logging.getLogger('httpcore.http11').debug('Transport: %s',url)
            class Response:
                status_code=200
                def iter_bytes(self):return iter([b'{}'])
            yield Response()
    monkeypatch.setattr(meta.httpx,'Client',Client)
    with caplog.at_level(logging.DEBUG):
        assert meta.download_flow('https://lookaside.fbsbx.com/private-path?token='+SECRET)=={}
        logging.getLogger('httpx').info('ordinary unrelated transport diagnostic')
    assert SECRET not in caplog.text and 'private-path' not in caplog.text
    assert 'ordinary unrelated transport diagnostic' in caplog.text


def test_admin_ui_shows_hostname_only_and_can_retry_without_saved_changes(discovered,monkeypatch):
    from playwright.sync_api import expect
    from test_loyalty_browser import browser
    v,c=discovered;original=reader(c);attempt={'approved':False}
    def get(path,params=None):
        data=original(path,params)
        if path.endswith('/assets'):data={'data':[{'name':'flow.json','download_url':'https://'+('lookaside.fbsbx.com' if attempt['approved'] else 'unreviewed.example')+'/private-path?token='+SECRET}]}
        return data
    monkeypatch.setattr(meta,'graph_get',get);monkeypatch.setattr(meta,'download_flow',REAL_DOWNLOAD)
    public_dns(monkeypatch);transport(monkeypatch,body=json.dumps(c['flow_json'],ensure_ascii=False).encode())
    with v.sessions() as db:p=db.get(Policy,1);before=(copy.deepcopy(p.data),copy.deepcopy(p.verification),p.version)
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.');page.locator('[data-tab=settings]').click();expect(page.locator('#pr-verification')).to_contain_text('Cached verification')
        page.locator('#pr-waba').fill(c['waba_id']);page.locator('#pr-flow').fill(FLOW_ID);page.locator('#pr-discovery-form button').click()
        expect(page.locator('#pr-discovery-state')).to_contain_text('Unrecognized Meta Flow asset host: unreviewed.example.')
        assert SECRET not in page.locator('#payment-reminders').inner_text() and 'private-path' not in page.locator('#payment-reminders').inner_text()
        expect(page.locator('#pr-save-guided')).to_be_disabled()
        # Simulate a corrected provider URL on the existing exact allowlist, not a new trust grant.
        attempt['approved']=True;page.locator('#pr-discovery-form button').click();expect(page.locator('#pr-discovery-state')).to_contain_text('Retrieved proposal only')
        assert not errors and not v.sends
    with v.sessions() as db:p=db.get(Policy,1);assert (p.data,p.verification,p.version)==before and db.query(Operation).count()==0
