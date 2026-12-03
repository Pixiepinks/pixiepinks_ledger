"""Exact production-observed CDN compatibility; every provider/DNS/asset call mocked."""
import copy,json,ssl,logging
from contextlib import contextmanager
import pytest
from fastapi import HTTPException
from test_payment_reminder_flow import inbox,reminder,post,reader
from test_payment_reminder_discovery import discovered,FLOW_ID
from test_payment_reminder_asset_hosts import public_dns,transport,REAL_DOWNLOAD,SECRET
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation
from settings import settings
import payment_reminder_meta as meta

HOST='mmg.whatsapp.net'


def test_only_the_four_reviewed_exact_hosts_are_trusted():
    assert meta.FLOW_ASSET_HOSTS==frozenset({'lookaside.fbsbx.com','lookaside.facebook.com','scontent.xx.fbcdn.net',HOST})

@pytest.mark.parametrize('host',['other.whatsapp.net','media.whatsapp.net','sub.mmg.whatsapp.net','mmg.whatsapp.net.evil.example','mmg-whatsapp.net','whatsapp.net','mmg.whatsapp.com'])
def test_no_sibling_subdomain_or_suffix_spoof_is_trusted(monkeypatch,host):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:pytest.fail('Untrusted DNS lookup'))
    with pytest.raises(HTTPException) as e:REAL_DOWNLOAD('https://'+host+'/private?token='+SECRET)
    assert host in e.value.detail and SECRET not in e.value.detail

@pytest.mark.parametrize('url',[
 'http://mmg.whatsapp.net/private','https://user:password@mmg.whatsapp.net/private',
 'https://@mmg.whatsapp.net/private','https://mmg.whatsapp.net:80/private',
 'https://mmg.whatsapp.net:444/private','https://mmg.whatsapp.net:bad/private',
 'https://mmg.whatsapp.net./private','https://mmg%2ewhatsapp.net/private',
 'https://mmg.whatsapp.net/private#fragment',
])
def test_new_host_does_not_bypass_authority_guards(monkeypatch,url):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:pytest.fail('Unsafe URL DNS lookup'))
    with pytest.raises(HTTPException):REAL_DOWNLOAD(url)

@pytest.mark.parametrize('addresses',[('127.0.0.1',),('169.254.169.254',),('10.0.0.1',),('8.8.8.8','192.168.1.1')])
def test_mmg_private_and_mixed_dns_are_rejected(monkeypatch,addresses):
    public_dns(monkeypatch,addresses);monkeypatch.setattr(meta.httpx,'Client',lambda **kw:pytest.fail('Private asset destination'))
    with pytest.raises(HTTPException) as e:REAL_DOWNLOAD('https://'+HOST+'/private?token='+SECRET)
    assert SECRET not in e.value.detail

@pytest.mark.parametrize('fault',['redirect','tls','size','json','timeout'])
def test_mmg_transport_failures_remain_blocked_and_private(monkeypatch,fault,caplog):
    public_dns(monkeypatch)
    options={'status':302} if fault=='redirect' else {'body':b'x'*200001} if fault=='size' else {'body':b'not JSON'} if fault=='json' else {'error':meta.httpx.ReadTimeout(SECRET)} if fault=='timeout' else {'error':meta.httpx.ConnectError(str(ssl.SSLCertVerificationError(SECRET)))}
    calls=transport(monkeypatch,**options)
    with caplog.at_level(logging.DEBUG),pytest.raises(HTTPException) as e:REAL_DOWNLOAD('https://'+HOST+'/private?token='+SECRET)
    assert len(calls)==1 and SECRET not in e.value.detail and SECRET not in caplog.text


def provider(v,c,monkeypatch,body=None):
    original=reader(c);calls=[]
    def get(path,params=None):
        calls.append(path);data=original(path,params)
        if path.endswith('/assets'):data={'data':[{'name':'flow.json','download_url':'https://'+HOST+'/flow-private?token='+SECRET}]}
        return data
    monkeypatch.setattr(meta,'graph_get',get);monkeypatch.setattr(meta,'download_flow',REAL_DOWNLOAD);public_dns(monkeypatch)
    downloaded=transport(monkeypatch,body=json.dumps(c['flow_json'],ensure_ascii=False).encode() if body is None else body)
    return calls,downloaded


def test_authenticated_provider_asset_discovery_save_and_independent_verification(discovered,monkeypatch,caplog):
    v,c=discovered
    for flag in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,flag,False)
    with v.sessions() as db:p=db.get(Policy,1);before=(copy.deepcopy(p.data),copy.deepcopy(p.verification),p.version)
    calls,downloads=provider(v,c,monkeypatch)
    with caplog.at_level(logging.DEBUG):r=post(v,'/settings/discover',{'version':before[2],'waba_id':c['waba_id'],'flow_id':FLOW_ID})
    assert r.status_code==200,r.text;p=r.json()['proposed_config']
    assert p['flow_json']==c['flow_json'] and p['response_field']=='screen_0______0'
    assert p['response_mapping']=={'0_ගෙවීම_කරන්නම්':'WILL_PAY','1_පසුව_මිලදී_ගන්නම්':'LATER','2_දැනට_අවශ්‍ය_නැහැ':'NOT_REQUIRED'}
    assert not r.json()['verified'] and not p['enabled'] and not p['allow_draft_confirmation']
    assert SECRET not in r.text and SECRET not in caplog.text and 'flow-private' not in r.text
    with v.sessions() as db:saved=db.get(Policy,1);assert (saved.data,saved.verification,saved.version)==before
    assert len(downloads)==1 and calls[-1]==FLOW_ID+'/assets'
    assert post(v,'/settings',{'version':before[2],'config':p}).status_code==200
    with v.sessions() as db:saved=db.get(Policy,1);assert not saved.verification and not saved.data['enabled'];version=saved.version
    assert post(v,'/settings/verify',{'version':version}).status_code==200
    assert len(downloads)==2 and calls.count(FLOW_ID+'/assets')==2
    with v.sessions() as db:
        saved=db.get(Policy,1);assert meta.current(saved.data,saved.verification) and not saved.data['enabled']
        assert db.query(Operation).count()==0
    assert not v.sends


def test_second_download_must_equal_saved_published_json(discovered,monkeypatch):
    v,c=discovered;provider(v,c,monkeypatch)
    r=post(v,'/settings/discover',{'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID});p=r.json()['proposed_config']
    assert post(v,'/settings',{'version':1,'config':p}).status_code==200
    altered=copy.deepcopy(c['flow_json']);altered['screens'][0]['title']='Different published JSON'
    transport(monkeypatch,body=json.dumps(altered,ensure_ascii=False).encode())
    assert post(v,'/settings/verify',{'version':2}).status_code==409
    with v.sessions() as db:assert not meta.current(db.get(Policy,1).data,db.get(Policy,1).verification)


def test_failed_asset_discovery_retains_existing_configuration(discovered,monkeypatch):
    v,c=discovered;provider(v,c,monkeypatch,body=b'not JSON')
    with v.sessions() as db:p=db.get(Policy,1);before=(copy.deepcopy(p.data),copy.deepcopy(p.verification),p.version)
    r=post(v,'/settings/discover',{'version':before[2],'waba_id':c['waba_id'],'flow_id':FLOW_ID})
    assert r.status_code==409 and SECRET not in r.text
    with v.sessions() as db:p=db.get(Policy,1);assert (p.data,p.verification,p.version)==before


def test_api_does_not_accept_an_arbitrary_asset_url(discovered,monkeypatch):
    v,c=discovered;monkeypatch.setattr(meta,'graph_get',lambda *a:pytest.fail('Arbitrary URL caused provider read'))
    r=post(v,'/settings/discover',{'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID,'asset_url':'https://'+HOST+'/user-supplied'})
    assert r.status_code==422


def test_mmg_signed_url_is_not_written_to_transport_logs(monkeypatch,caplog):
    public_dns(monkeypatch)
    class Client:
        def __init__(self,**kw):assert kw=={'timeout':15,'follow_redirects':False,'verify':True}
        def __enter__(self):return self
        def __exit__(self,*a):pass
        @contextmanager
        def stream(self,method,url):
            logging.getLogger('httpx').info('HTTP Request: %s',url)
            logging.getLogger('httpcore.http11').debug('Headers: %s',url)
            class Response:
                status_code=200
                def iter_bytes(self):return iter([b'{}'])
            yield Response()
    monkeypatch.setattr(meta.httpx,'Client',Client)
    with caplog.at_level(logging.DEBUG):assert REAL_DOWNLOAD('https://'+HOST+'/private?token='+SECRET)=={}
    assert SECRET not in caplog.text and '/private' not in caplog.text
