"""Network fixtures are synthetic; real shipment identifier/body never recorded."""
import ast,hashlib,json,subprocess,sys
from pathlib import Path
import httpx,pytest
from scripts import probe_prompt_xpress_public_tracking as probe

def response(code,**kwargs):
    headers=kwargs.pop('headers',{})
    if 'json' in kwargs:raw=json.dumps(kwargs.pop('json')).encode();headers={'Content-Type':'application/json',**headers}
    elif 'text' in kwargs:raw=kwargs.pop('text').encode()
    else:raw=kwargs.pop('content',b'')
    return httpx.Response(code,headers=headers,stream=httpx.ByteStream(raw),**kwargs)


@pytest.fixture(autouse=True)
def scope(monkeypatch):monkeypatch.setattr(probe,'AUTHORIZED_SHA256',hashlib.sha256(b'MC00000001').hexdigest())


def run(handler):return probe.probe('MC00000001',execute=True,transport=httpx.MockTransport(handler))


def test_default_inert_and_wrong_scope_make_no_requests():
    def fail(r):raise AssertionError('No network allowed')
    assert probe.probe(transport=httpx.MockTransport(fail))['request_count']==0
    for value in [None,'MC00000002','../anything','https://other.invalid','MC00000001?other=1']:
        assert probe.probe(value,execute=True,transport=httpx.MockTransport(fail))['status']=='SHIPMENT_SCOPE_REJECTED'
    output=subprocess.run([sys.executable,'-m','scripts.probe_prompt_xpress_public_tracking'],capture_output=True,text=True,timeout=15)
    result=json.loads(output.stdout);assert output.returncode==0 and result['status']=='NOT_EXECUTED' and result['request_count']==0


def test_sanitized_html_does_not_load_images_scripts_or_keep_pii():
    calls=[]
    def handler(r):
        calls.append(r)
        assert r.method=='GET' and r.url.host=='web.promptxpress.lk' and r.url.scheme=='https'
        assert 'authorization' not in r.headers
        if r.url.path=='/robots.txt':return response(200,headers={'Content-Type':'text/plain','Set-Cookie':'private-session=private-cookie'},text='User-agent: *\nAllow: /')
        assert dict(r.url.params)=={'trackingNo':'MC00000001'}
        return response(200,headers={'Content-Type':'text/html'},text='<html><form method="GET"><input name="trackingNo" value="MC00000001"><input name="recipientName" value="PRIVATE PERSON"><input type="hidden" value="secret-token"></form><table><tr><td>PRIVATE ADDRESS</td></tr></table><img src="/pod/private-signature.png"><script src="/js/tracking.js?token=private-token"></script><script>fetch("/private/not-called");</script><a href="/terms?secret=private-value">Terms</a></html>')
    out=run(handler);rendered=json.dumps(out)
    assert out['status']=='READ_ONLY_PROBE_COMPLETE' and len(calls)==2
    assert out['tracking_page']['sanitized_structure']['tag_counts']['img']==1
    assert out['tracking_page']['sanitized_structure']['trackingNo_input_present']
    for value in ['PRIVATE PERSON','PRIVATE ADDRESS','secret-token','private-signature','private-token','private-value','private-cookie','MC00000001','/private/not-called']:assert value not in rendered
    assert out['pod_requests']==out['frontend_resource_requests']==out['database_write_count']==out['meta_requests']==out['shopify_requests']==0


@pytest.mark.parametrize('robots',[
    'User-agent: *\nDisallow: /PublicTracking/',
    'User-agent: *\nDisallow: /PublicTracking/TrackingStatus?trackingNo=',
    'User-agent: PixiePinksTrackingResearch\nDisallow: /',
])
def test_robots_restriction_stops_before_tracking(robots):
    calls=[]
    def handler(r):calls.append(r);return response(200,headers={'Content-Type':'text/plain'},text=robots)
    out=run(handler);assert out['status']=='ROBOTS_DISALLOWS_TRACKING' and len(calls)==1


@pytest.mark.parametrize('code',[301,401,403,429,503])
def test_robots_access_error_no_follow_or_retry(code):
    calls=[]
    def handler(r):calls.append(r);return response(code,headers={'Location':'http://127.0.0.1/private?secret=hide','Retry-After':'120'})
    out=run(handler);assert out['status']=='ROBOTS_UNAVAILABLE_OR_RESTRICTED' and len(calls)==1 and 'secret' not in json.dumps(out)


def test_robots_rate_policy_is_not_bypassed():
    out=run(lambda r:response(200,headers={'Content-Type':'text/plain'},text='User-agent: *\nAllow: /\nCrawl-delay: 60'))
    assert out['status']=='ROBOTS_RATE_POLICY_REQUIRES_REVIEW' and out['request_count']==1


def test_tracking_redirect_never_leaves_origin_or_logs_location():
    calls=[]
    def handler(r):
        calls.append(r)
        return response(404) if r.url.path=='/robots.txt' else response(302,headers={'Location':'https://private.invalid/recipient-name?token=hidden'})
    out=run(handler);assert len(calls)==2 and out['tracking_page']['redirect']['same_origin'] is False
    assert 'private.invalid' not in json.dumps(out) and 'recipient-name' not in json.dumps(out)


def test_json_only_known_schema_names_never_values():
    def handler(r):
        return response(404) if r.url.path=='/robots.txt' else response(200,json={'trackingNo':'MC00000001','currentStatus':'SYNTHETIC STATE','recipientPrivateName':'Sensitive name','history':[{'timestamp':'private-time','status':'private-status','address':'private-location'}]*8,'podAvailable':False})
    out=run(handler);shape=out['tracking_page']['sanitized_structure']
    assert shape['known_field_shapes']['history']['count']==8
    assert shape['known_field_shapes']['podAvailable']['type']=='boolean'
    for value in ['Sensitive name','recipientPrivateName','SYNTHETIC STATE','private-time','private-location','MC00000001']:assert value not in json.dumps(out)


@pytest.mark.parametrize('failure',[httpx.ProxyError,httpx.ConnectError,httpx.ReadTimeout])
def test_errors_never_print_exception_details(failure):
    out=run(lambda r:(_ for _ in ()).throw(failure('credentials-or-private-shipment-detail')))
    assert out['status'] in {'CONNECTIVITY_BLOCKED','CONNECTIVITY_UNAVAILABLE'}
    assert 'credentials-or-private' not in json.dumps(out) and out['request_count']==1


def test_body_limit_and_unexpected_compression_fail_closed():
    def handler(r):return response(404) if r.url.path=='/robots.txt' else response(200,headers={'Content-Type':'text/html'},content=b'x'*(probe.MAX_BYTES+1))
    out=run(handler);assert out['tracking_page']['structure_status']=='BODY_OR_TIME_LIMIT' and 'sanitized_structure' not in out['tracking_page']
    def compressed(r):return response(404) if r.url.path=='/robots.txt' else response(200,headers={'Content-Type':'text/html','Content-Encoding':'gzip'},content=b'not-decompressed')
    out=run(compressed);assert out['tracking_page']['structure_status']=='COMPRESSED_RESPONSE_NOT_PARSED'


def test_challenge_markers_only_reported_never_solved():
    out=run(lambda r:response(404) if r.url.path=='/robots.txt' else response(200,headers={'Content-Type':'text/html'},text='<div class="g-recaptcha">Verify you are human</div><script src="https://captcha.invalid/solve"></script>'))
    assert out['tracking_page']['sanitized_structure']['access_challenge_markers_present']
    assert out['request_count']==2 and out['automation_permission']=='UNVERIFIED'


def test_no_application_database_or_scheduler_imports():
    tree=ast.parse(Path(probe.__file__).read_text());imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.extend(x.name for x in node.names)
        elif isinstance(node,ast.ImportFrom):imports.append(node.module)
    assert not set(imports)&{'database','models','settings','main','courier_service','sqlalchemy','requests','threading','subprocess'}


def test_noninteractive_input_does_not_fall_back_to_echoing_tracking():
    completed=subprocess.run([sys.executable,'-m','scripts.probe_prompt_xpress_public_tracking','--execute'],input='private-tracking-value\n',capture_output=True,text=True,timeout=15)
    assert completed.returncode==1 and json.loads(completed.stdout)['request_count']==0
    assert 'private-tracking-value' not in completed.stdout+completed.stderr


def test_client_keeps_tls_proxy_policy_and_bounded_timeouts(monkeypatch):
    original=httpx.Client;seen={}
    def client(**kwargs):seen.update(kwargs);return original(**kwargs)
    monkeypatch.setattr(httpx,'Client',client)
    run(lambda r:response(403))
    assert seen['verify'] is True and seen['trust_env'] is True and seen['follow_redirects'] is False
    assert seen['timeout'].connect==5 and seen['timeout'].read==8
    assert seen['headers']['Accept-Encoding']=='identity'


@pytest.mark.parametrize('body,expected',[
    ('User-agent: *\nDisallow: /*TrackingStatus*','ROBOTS_PATTERN_POLICY_REQUIRES_REVIEW'),
    ('User-agent: *\nCrawl-delay: 0.5','ROBOTS_RATE_POLICY_REQUIRES_REVIEW'),
    ('\ufeffUser-agent: *\nDisallow: /PublicTracking/','ROBOTS_DISALLOWS_TRACKING'),
])
def test_robots_patterns_fractional_delays_and_bom_never_silently_bypassed(body,expected):
    out=run(lambda r:response(200,headers={'Content-Type':'text/plain'},text=body))
    assert out['status']==expected and out['request_count']==1
