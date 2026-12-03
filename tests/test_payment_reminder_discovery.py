"""Exact operator-published JSON with synthetic approved template text/metadata."""
import copy,json,hmac,hashlib
from pathlib import Path
from uuid import uuid4
from datetime import datetime
import pytest
from fastapi import HTTPException
from test_payment_reminder_flow import inbox,reminder,reader,post,sent
from test_retail_postgres import pg
from models import User,SalesOrder,SalesPayment,JournalEntry,WhatsAppConversationMessage as M
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation,PaymentReminderEvent as Event
from sales_pipeline_models import SalesOpportunity as O
from settings import settings
import payment_reminder_meta as meta
import payment_reminder_discovery as discovery
BASE='/api/payment-reminders'
FLOW_ID='1128170063546298'

def supplied():return json.loads(Path('tests/fixtures/payment_reminder_operator_flow.json').read_text())

def config():
    c=copy.deepcopy(meta.DEFAULT);c.update(waba_id='3310621409140914',flow_id=FLOW_ID,components=[{'type':'HEADER','format':'TEXT','text':'Synthetic static header'},{'type':'BODY','text':'Synthetic exact whitespace\nReference {{1}} 🎁'},{'type':'FOOTER','text':'PixiePinks Customer Care'},{'type':'BUTTONS','buttons':[{'type':'FLOW','text':'Complete Flow','flow_id':FLOW_ID,'flow_action':'NAVIGATE','navigate_screen':'QUESTION_ONE'}]}],body_mapping=['ORDER_REFERENCE'],response_field='screen_0______0',response_mapping=copy.deepcopy(discovery.SUPPLIED_CHOICES),flow_json=supplied());return c

@pytest.fixture
def discovered(reminder,monkeypatch):
    c=config();monkeypatch.setattr(meta,'graph_get',reader(c));monkeypatch.setattr(meta,'download_flow',lambda url:copy.deepcopy(c['flow_json']));return reminder,c


def test_exact_supplied_nested_unicode_form_and_fingerprint_verification(discovered):
    v,c=discovered
    before=copy.deepcopy(c);d=discovery.discover(c['waba_id'],c['flow_id']);p=d['proposed_config']
    assert c==before and supplied()['screens'][0]['layout']['children'][0]['children'][1]['name']=='_____ba4b01'
    assert p['response_mapping']==discovery.SUPPLIED_CHOICES and p['response_field']=='screen_0______0'
    assert p['components']==c['components'] and p['flow_json']==supplied() and p['body_mapping']==['ORDER_REFERENCE'] and p['button_index']==0
    assert d['extracted']['starting_screen']=='QUESTION_ONE' and d['extracted']['body_variables']==['1']
    assert not d['saved'] and not d['verified'] and not d['sending_authorized']
    assert not p['enabled'] and not p['allow_draft_confirmation'] and p['payment_date_field']==p['purchase_date_field']==''
    assert {k:p[k] for k in meta.DEFAULT if k.endswith(('hours','seconds','batch'))}=={k:meta.DEFAULT[k] for k in meta.DEFAULT if k.endswith(('hours','seconds','batch'))}
    assert meta.current(p,meta.verify(p)) and 'download_url' not in json.dumps(d)

@pytest.mark.parametrize('fault',['waba','phone','id','name','language','category','status','flow','association','unpublished','validation','endpoint','asset','buttons','header','footer','variable','screen','completion','field','control','dynamic','choices','duplicate','meaning'])
def test_discovery_rejects_unverified_and_unsupported_contract(discovered,fault):
    v,c=discovered;c=copy.deepcopy(c);original=reader(c)
    if fault=='buttons':c['components'][3]['buttons'][0]['flow_id']='1'
    if fault=='header':c['components'][0]['format']='IMAGE'
    if fault=='footer':c['components'][2]['text']='{{1}}'
    if fault=='variable':c['components'][1]['text']='{{name}}'
    if fault=='screen':c['components'][3]['buttons'][0]['navigate_screen']='UNKNOWN'
    form=c['flow_json']['screens'][0]['layout']['children'][0];choice=form['children'][1];payload=form['children'][2]['on-click-action']['payload']
    if fault=='completion':form['children'][2]['on-click-action']['name']='data_exchange'
    if fault=='field':payload.clear()
    if fault=='control':choice['name']='mismatch'
    if fault=='dynamic':choice['data-source']='${data.dynamic}'
    if fault=='choices':choice['data-source'].pop()
    if fault=='duplicate':choice['data-source'][1]['id']=choice['data-source'][0]['id']
    if fault=='meaning':choice['data-source'][0]['title']='Unsupported meaning'
    original=reader(c)
    def get(path,params=None):
        data=copy.deepcopy(original(path,params))
        if path==c['waba_id'] and fault=='waba':data['id']='incorrect'
        if path.endswith('/phone_numbers') and fault=='phone':data['data']=[]
        if path.endswith('/message_templates') and fault in ['id','name','language','category','status']:
            data['data'][0][fault]={'id':'1','name':'other','language':'si','category':'MARKETING','status':'PENDING'}[fault]
        if path.endswith('/flows') and fault=='association':data['data']=[]
        if path==FLOW_ID:
            if fault=='flow':data['id']='wrong'
            if fault=='unpublished':data['status']='DRAFT'
            if fault=='validation':data['validation_errors']=[{'error':'Synthetic'}]
            if fault=='endpoint':data['endpoint_uri']='https://example.invalid'
        if path.endswith('/assets') and fault=='asset':data['data']=[]
        return data
    with pytest.raises(HTTPException):discovery.discover(c['waba_id'],FLOW_ID,get=get,asset=lambda url:c['flow_json'])


def test_discovery_does_not_save_verify_activate_or_expose_asset_urls(discovered,monkeypatch):
    v,c=discovered
    for name in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,name,False)
    with v.sessions() as db:
        p=db.get(Policy,1);saved=copy.deepcopy(p.data);verification=copy.deepcopy(p.verification);version=p.version
    r=post(v,'/settings/discover',{'version':version,'waba_id':c['waba_id'],'flow_id':FLOW_ID});assert r.status_code==200,r.text
    assert r.json()['base_version']==version and not r.json()['verified']
    encoded=r.text;assert 'download_url' not in encoded and 'lookaside' not in encoded and 'synthetic-not-a-token' not in encoded and 'synthetic-signature-secret' not in encoded
    with v.sessions() as db:
        p=db.get(Policy,1);assert p.data==saved and p.verification==verification and p.version==version
        assert db.query(Operation).count()==db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
        assert db.query(Event).filter_by(action='METADATA_DISCOVERY_COMPLETED').count()==1
    assert not v.sends


def test_separate_review_save_verify_and_no_dates_or_finances(discovered,monkeypatch):
    v,c=discovered
    with v.sessions() as db:version=db.get(Policy,1).version
    r=post(v,'/settings/discover',{'version':version,'waba_id':c['waba_id'],'flow_id':FLOW_ID});p=r.json()['proposed_config']
    assert post(v,'/settings',{'version':version,'config':p}).status_code==200
    with v.sessions() as db:row=db.get(Policy,1);assert not row.verification and not row.data['enabled'];version=row.version
    r=post(v,'/settings/verify',{'version':version});assert r.status_code==200,r.text
    b=v.client.get(BASE+'/settings').json();assert b['readiness']['complete'] and b['readiness']['verification_expires_at'] and b['current']
    # A synthetic operator may independently enable policy; test sends only through mock transport.
    with v.sessions() as db:
        row=db.get(Policy,1);row.data={**row.data,'enabled':True};row.verification=meta.verify(row.data);db.commit()
    sent(v)
    for i,(value,category) in enumerate(discovery.SUPPLIED_CHOICES.items()):
        # First response is authoritative, subsequent conflicting decisions require review.
        response=signed_response(v,c,value);assert response.status_code==200
        if i==0:
            with v.sessions() as db:assert db.query(Operation).one().response_status==category
    with v.sessions() as db:
        assert db.get(O,v.op).payment_date is None and db.get(O,v.op).purchase_date is None
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==0


def test_discovery_authorization_csrf_and_stale_configuration(discovered):
    v,c=discovered;p={'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID}
    assert v.client.post(BASE+'/settings/discover',json=p).status_code==403
    assert post(v,'/settings/discover',{**p,'version':0}).status_code==409
    v.login('quick-agent');assert post(v,'/settings/discover',p).status_code==403


def test_changed_machine_ids_require_mapping_review_not_silent_inference(discovered):
    v,c=discovered;c=copy.deepcopy(c)
    for i,choice in enumerate(c['flow_json']['screens'][0]['layout']['children'][0]['children'][1]['data-source']):choice['id']='different_'+str(i)
    d=discovery.discover(c['waba_id'],FLOW_ID,get=reader(c),asset=lambda url:c['flow_json'])
    assert all(not action for action in d['proposed_config']['response_mapping'].values())
    with pytest.raises(HTTPException):meta.validate(d['proposed_config'])


def signed_response(v,c,value):
    from models import WhatsAppConversation as C
    import payment_reminder_service as service
    with v.sessions() as db:
        op=db.query(Operation).one();token=service.flow_token(op);sender=db.get(C,v.conversation).phone_number
    raw=json.dumps({'entry':[{'id':c['waba_id'],'changes':[{'field':'messages','value':{'metadata':{'phone_number_id':settings.META_WHATSAPP_PHONE_NUMBER_ID},'messages':[{'id':'wamid.exact-'+uuid4().hex,'from':sender,'type':'interactive','timestamp':str(int(datetime.utcnow().timestamp())),'interactive':{'type':'nfm_reply','nfm_reply':{'response_json':json.dumps({c['response_field']:value,'flow_token':token},ensure_ascii=False)}}}]}}]}]},ensure_ascii=False).encode()
    sig='sha256='+hmac.new(settings.META_APP_SECRET.encode(),raw,hashlib.sha256).hexdigest()
    return v.client.post('/webhook',content=raw,headers={'Content-Type':'application/json','X-Hub-Signature-256':sig})

@pytest.mark.parametrize('value,expected',list(discovery.SUPPLIED_CHOICES.items()))
def test_exact_unicode_machine_value_end_to_end(discovered,value,expected):
    from payment_reminder_models import PaymentReminderResponse as Response
    v,c=discovered
    with v.sessions() as db:
        p=db.get(Policy,1);p.data={**c,'enabled':True};p.verification=meta.verify(p.data);db.commit()
    sent(v);assert signed_response(v,c,value).status_code==200
    with v.sessions() as db:
        assert db.query(Operation).one().response_status==expected and db.query(Response).one().category==expected
        assert db.get(O,v.op).payment_date is None and db.get(O,v.op).purchase_date is None
        assert db.query(SalesPayment).count()==0


def test_courier_settings_and_prior_evidence_survive_discovery_failure(discovered,monkeypatch):
    from courier_models import CourierPolicy
    v,c=discovered
    with v.sessions() as db:
        courier=CourierPolicy(id=1,version=3,data={'waba_id':'synthetic-retained','customer_care_phone':'synthetic'},verification={'verified':True});db.add(courier);db.commit();original=(copy.deepcopy(courier.data),copy.deepcopy(courier.verification),courier.version);before=copy.deepcopy(db.get(Policy,1).verification)
    monkeypatch.setattr(meta,'graph_get',lambda *a:(_ for _ in ()).throw(HTTPException(409,'Synthetic access unavailable')))
    r=post(v,'/settings/discover',{'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID});assert r.status_code==409
    with v.sessions() as db:
        courier=db.get(CourierPolicy,1);assert (courier.data,courier.verification,courier.version)==original
        assert db.get(Policy,1).verification==before


def test_mid_discovery_configuration_change_cannot_replace_reviewed_proposal(discovered,monkeypatch):
    v,c=discovered;original=discovery.discover
    def retrieve(*args,**kwargs):
        result=original(*args,**kwargs)
        with v.sessions() as db:p=db.get(Policy,1);p.version+=1;db.commit()
        return result
    monkeypatch.setattr(discovery,'discover',retrieve)
    r=post(v,'/settings/discover',{'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID});assert r.status_code==409
    with v.sessions() as db:assert db.get(Policy,1).data!=c and db.query(Operation).count()==0


def test_non_admin_explicit_settings_grant_still_cannot_retrieve(discovered,monkeypatch):
    v,c=discovered
    with v.sessions() as db:
        u=db.query(User).filter_by(username='quick-agent').one();u.section_access=['whatsapp','payment_reminder.view','payment_reminder.settings'];db.commit()
    v.login('quick-agent');monkeypatch.setattr(meta,'graph_get',lambda *a:pytest.fail('Unauthorised provider read'))
    assert post(v,'/settings/discover',{'version':1,'waba_id':c['waba_id'],'flow_id':FLOW_ID}).status_code==403


def test_pagination_is_bounded_and_new_machine_values_need_full_review(discovered):
    v,c=discovered;original=reader(c);calls=[]
    def get(path,params=None):
        calls.append(path)
        result=original(path,params)
        if path.endswith('/phone_numbers'):result['data']=[];result['paging']={'next':'https://example.invalid/must-never-be-fetched','cursors':{'after':'same'}}
        return result
    with pytest.raises(HTTPException):discovery.discover(c['waba_id'],FLOW_ID,get=get,asset=lambda url:c['flow_json'])
    assert len(calls)==21 and not any('https://' in path for path in calls)
    c=copy.deepcopy(c);c['flow_json']['screens'][0]['layout']['children'][0]['children'][1]['data-source'][0]['id']='new_value'
    proposed=discovery.discover(c['waba_id'],FLOW_ID,get=reader(c),asset=lambda url:c['flow_json'])['proposed_config']
    assert all(not action for action in proposed['response_mapping'].values())


def test_discovery_only_uses_existing_read_metadata_paths(discovered,monkeypatch):
    v,c=discovered;calls=[];original=reader(c)
    def get(path,params=None):calls.append((path,params));return original(path,params)
    monkeypatch.setattr(meta,'send',lambda *a:pytest.fail('Discovery attempted sending'))
    d=discovery.discover(c['waba_id'],FLOW_ID,get=get,asset=lambda url:c['flow_json'])
    assert [p for p,_ in calls]==[c['waba_id'],c['waba_id']+'/phone_numbers',c['waba_id']+'/message_templates',c['waba_id']+'/flows',FLOW_ID,FLOW_ID+'/assets']
    assert calls[-1][1]=={'fields':'name,download_url'}
    assert not d['verified']

@pytest.mark.parametrize('status,chunks',[ (302,[b'{}']), (200,[b'x'*200001]), (200,[b'not JSON']) ])
def test_asset_redirect_size_and_parsing_fail_safely(monkeypatch,status,chunks):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:[(2,1,6,'',('8.8.8.8',443))])
    from contextlib import contextmanager
    class Client:
        def __init__(self,**kw):assert kw['follow_redirects'] is False
        def __enter__(self):return self
        def __exit__(self,*a):pass
        @contextmanager
        def stream(self,method,url):
            assert method=='GET'
            class Response:
                status_code=status
                def iter_bytes(self):return iter(chunks)
            yield Response()
    monkeypatch.setattr(meta.httpx,'Client',Client)
    with pytest.raises(HTTPException) as e:meta.download_flow('https://lookaside.fbsbx.com/synthetic?secret=must-not-expose')
    assert 'must-not-expose' not in str(e.value.detail)


def test_flow_contract_modification_invalidates_final_verification(discovered):
    v,c=discovered;proposed=discovery.discover(c['waba_id'],FLOW_ID)['proposed_config'];e=meta.verify(proposed)
    mutated=copy.deepcopy(proposed);mutated['flow_json']['screens'][0]['title']='Modified locally'
    assert not meta.current(mutated,e)
    with pytest.raises(HTTPException):meta.verify(mutated)

@pytest.mark.parametrize('host',['lookaside.fbsbx.com','lookaside.facebook.com','scontent.xx.fbcdn.net'])
def test_documented_meta_asset_hosts_use_get_without_credentials_or_redirects(monkeypatch,host):
    monkeypatch.setattr(meta.socket,'getaddrinfo',lambda *a,**kw:[(2,1,6,'',('8.8.8.8',443))])
    from contextlib import contextmanager
    calls=[]
    class Client:
        def __init__(self,**kw):assert kw=={'timeout':15,'follow_redirects':False,'verify':True}
        def __enter__(self):return self
        def __exit__(self,*a):pass
        @contextmanager
        def stream(self,method,url):
            calls.append((method,url))
            class Response:
                status_code=200
                def iter_bytes(self):return iter([b'{"screens":[]}'])
            yield Response()
    monkeypatch.setattr(meta.httpx,'Client',Client)
    assert meta.download_flow('https://'+host+'/synthetic')=={'screens':[]}
    assert calls==[('GET','https://'+host+'/synthetic')]

@pytest.mark.parametrize('url',['https://scontent.xx.fbcdn.net.evil.example/a','https://evil.fbcdn.net/a','http://scontent.xx.fbcdn.net/a','https://user:secret@scontent.xx.fbcdn.net/a'])
def test_documented_cdn_does_not_create_a_wildcard_asset_allowance(url):
    with pytest.raises(HTTPException):meta.download_flow(url)


def test_first_configuration_discovery_does_not_create_policy(discovered):
    v,c=discovered
    with v.sessions() as db:db.delete(db.get(Policy,1));db.commit()
    initial=v.client.get(BASE+'/settings').json();assert initial['version']==0 and not initial['readiness']['complete']
    r=post(v,'/settings/discover',{'version':0,'waba_id':c['waba_id'],'flow_id':FLOW_ID});assert r.status_code==200,r.text
    with v.sessions() as db:assert db.get(Policy,1) is None and db.query(Operation).count()==0
    assert post(v,'/settings',{'version':0,'config':r.json()['proposed_config']}).status_code==200
    with v.sessions() as db:assert db.get(Policy,1).version==1 and not db.get(Policy,1).verification and not db.get(Policy,1).data['enabled']


def test_postgres_readonly_diagnostic_reports_exact_contract_without_discovery(pg,monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from scripts.validate_payment_reminder_flow_readonly import inspect_readiness
    from test_payment_reminder_postgres import migration
    from alembic.operations import Operations
    from alembic.migration import MigrationContext
    engine,sessions,uid=pg;c=config()
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001')
    for flag in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,flag,False)
    evidence=meta.verify(c,get=reader(c),asset=lambda url:c['flow_json'])
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):migration().upgrade()
        conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'));conn.execute(text("INSERT INTO alembic_version VALUES ('20261203_67')"))
    with sessions() as db:db.add(Policy(id=1,version=1,data=c,verification=evidence));db.commit()
    monkeypatch.setattr(meta,'graph_get',lambda *a:pytest.fail('Read-only diagnostic contacted Meta'))
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));out=inspect_readiness(db)
        assert out['configuration_readiness']['complete'] and out['configuration_readiness']['verification_expires_at']
        assert not out['metadata_discovery_saves_or_verifies'] and not out['fresh_meta_verification']
        assert out['audit_protection'] and out['snapshot_protection']
        assert out['database_write_count']==out['external_api_request_count']==out['whatsapp_sends']==0
        assert all(not out['flags'][f] for f in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED'])
        with pytest.raises(DBAPIError):db.execute(text('UPDATE payment_reminder_policy SET version=2'))
        db.rollback()
