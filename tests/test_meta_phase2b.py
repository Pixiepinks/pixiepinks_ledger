import os,json
from pathlib import Path
import httpx,pytest
from playwright.sync_api import expect
from test_meta_phase2 import configured,system,reminder,inbox,CONFIG
from test_meta_intelligence import post
from test_payment_reminder_frontend_browser import browser
from meta_intelligence_models import MetaIntelligencePolicy as Policy
import meta_capi_verification as verification

PAGE='125536933975209';NUMBER='+94705735777'

def meta_reads():
    def handle(r):
        assert r.method=='GET'
        if r.url.path.endswith('/permissions'):data={'data':[{'permission':k,'status':'granted'} for k in verification.REQUIRED]}
        elif r.url.path.endswith('/dataset'):data={'data':[{'id':CONFIG['dataset_id']}]}
        elif r.url.path.endswith('/phone_numbers'):data={'data':[{'id':CONFIG['phone_id'],'display_phone_number':'+94 70 573 5777'}]}
        else:data={'id':CONFIG['dataset_id']}
        return httpx.Response(200,json=data)
    return httpx.MockTransport(handle)

def capture(page,label,width):
    page.evaluate("()=>{document.documentElement.style.scrollBehavior='auto';window.scrollTo(0,0)}")
    page.evaluate("()=>{let p=document.createElement('strong');p.textContent='SYNTHETIC TEST';p.style.cssText='position:fixed;right:0;top:0;z-index:99999;background:#fff3ca';document.body.append(p)}")
    page.screenshot(path=f'docs/meta-phase2b/{label}-{width}.png',full_page=True)

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_actual_form_persistence_and_fresh_evidence(configured,width,height):
    v=configured
    with v.sessions() as db:db.add(Policy(id=1,version=1,data=CONFIG));db.commit()
    before=verification.verify(CONFIG,transport=meta_reads())
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence')
        page.locator('[data-tab=settings]').click()
        page.get_by_text('Meta asset configuration',exact=True).click()
        page.locator('[name=page_id]').fill(PAGE);page.locator('[name=api_number]').fill(NUMBER)
        with page.expect_response(lambda r:r.url.endswith('/api/meta-intelligence/settings') and r.request.method=='POST') as pending:
            page.get_by_role('button',name='Save reviewed asset identifiers',exact=True).click()
        if os.getenv('META2B_REPRODUCE_BEFORE'):
            assert pending.value.status==422;expect(page.locator('#mi-state')).to_contain_text('Only numeric');capture(page,'before',width);return
        assert pending.value.status==200
        expect(page.locator('#mi-state')).to_contain_text('Configuration saved successfully')
        page.reload();page.locator('[data-tab=settings]').click()
        page.get_by_text('Meta asset configuration',exact=True).click()
        expect(page.locator('[name=page_id]')).to_have_value(PAGE);expect(page.locator('[name=api_number]')).to_have_value(NUMBER)
        with v.sessions() as db:config=dict(db.get(Policy,1).data)
        assert all(config[k]==v for k,v in CONFIG.items())
        assert not verification.valid_artifact(before,config)
        artifact=verification.verify(config,transport=meta_reads())
        assert len(artifact['evidence']['assets'])==8
        assert artifact['evidence']['assets']['page_id']==PAGE and artifact['evidence']['assets']['api_number']==NUMBER
        page.get_by_text('Advanced diagnostics',exact=True).click()
        page.get_by_label('Signed read-only CAPI verification artifact').fill(json.dumps(artifact))
        with page.expect_response(lambda r:'/phase2/api-evidence' in r.url) as imported:page.get_by_role('button',name='Save verified artifact',exact=True).click()
        assert imported.value.status==200
        state=v.client.get('/api/meta-intelligence/settings').json()
        assert state['api_verified'] and not state['live_ready'] and not state['live_enabled']
        capture(page,'after',width);assert not errors
    assert not v.sends

@pytest.mark.parametrize('changes,message',[({'page_id':'abc'},'Page Id'),({'page_id':123},'Page Id'),({'api_number':'94705735777'},'E.164'),({'api_number':123},'E.164'),({'api_number':'+0123456789'},'E.164'),({'access_token':'secret-injection'},'Unsupported'),({'unexpected':'1'},'Unsupported')])
def test_invalid_configuration_never_persists(configured,changes,message):
    v=configured;r=post(v,'settings',{'version':0,'configuration':{**CONFIG,**changes}})
    assert r.status_code==422 and message in r.json()['detail']
    assert 'secret-injection' not in r.text
    with v.sessions() as db:assert db.get(Policy,1) is None

def test_versions_csrf_and_stale_evidence(configured):
    v=configured;config={**CONFIG,'page_id':PAGE,'api_number':NUMBER,'thresholds':{'minimum_paid_orders':40}}
    assert v.client.post('/api/meta-intelligence/settings',json={'version':0,'configuration':config}).status_code==403
    assert post(v,'settings',{'version':0,'configuration':config}).status_code==200
    artifact=verification.verify(config,transport=meta_reads())
    assert post(v,'settings',{'version':0,'configuration':config}).status_code==409
    assert post(v,'settings',{'version':1,'configuration':{'page_id':'999'}}).status_code==200
    with v.sessions() as db:
        saved=db.get(Policy,1).data
        assert saved['api_number']==NUMBER and saved['thresholds']==config['thresholds'] and saved['waba_id']==CONFIG['waba_id']
    assert post(v,'phase2/api-evidence',artifact).status_code==422
    assert not verification.valid_artifact(artifact,{**config,'api_number':'+94700000000'})

def test_unauthorized_staff_cannot_save(configured):
    v=configured;v.login('quick-staff')
    assert post(v,'settings',{'version':0,'configuration':{**CONFIG,'page_id':PAGE,'api_number':NUMBER}}).status_code==403
    with v.sessions() as db:assert db.get(Policy,1) is None

@pytest.mark.parametrize('field,value',[('page_id','999'),('api_number','+94700000000')])
def test_each_optional_field_invalidates_existing_readiness(configured,field,value):
    v=configured;config={**CONFIG,'page_id':PAGE,'api_number':NUMBER}
    assert post(v,'settings',{'version':0,'configuration':config}).status_code==200
    artifact=verification.verify(config,transport=meta_reads())
    assert post(v,'phase2/api-evidence',artifact).status_code==200
    assert v.client.get('/api/meta-intelligence/settings').json()['api_verified']
    assert post(v,'settings',{'version':1,'configuration':{field:value}}).status_code==200
    state=v.client.get('/api/meta-intelligence/settings').json()
    assert not state['api_verified'] and not state['live_ready']
    assert post(v,'phase2/api-evidence',artifact).status_code==422
