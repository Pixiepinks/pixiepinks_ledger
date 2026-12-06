from pathlib import Path
import re
import pytest
from playwright.sync_api import expect
from test_meta_phase2c import operations,configured,system,reminder,inbox
from test_meta_phase2a import transport
from test_payment_reminder_frontend_browser import browser
import meta_capi_verification as verification

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_operational_verification_and_feedback(operations,monkeypatch,width,height):
    v=operations;original=verification.verify
    monkeypatch.setattr(verification,'verify',lambda config,**kwargs:original(config,transport=transport()))
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        expect(page.get_by_role('button',name='Verify API Connection',exact=True)).to_be_visible()
        with page.expect_response(lambda r:r.url.endswith('/connection-verify')) as response:page.get_by_role('button',name='Verify API Connection',exact=True).click()
        assert response.value.status==200
        expect(page.locator('.mi-readiness')).to_contain_text('API verified: Yes')
        expect(page.locator('.mi-readiness')).to_contain_text('Live enabled: No')
        page.locator('summary').filter(has_text=re.compile('^Privacy/data sharing review$')).click()
        form=page.locator('summary').filter(has_text=re.compile('^Privacy/data sharing review$')).locator('..').locator('form').first
        form.locator('input[name=reference]').fill('Synthetic actual privacy document reference for regression only')
        form.locator('input[type=checkbox]').check()
        with page.expect_response(lambda r:'/phase2/review' in r.url) as saved:form.get_by_role('button',name='Save reviewed evidence').click()
        assert saved.value.status==200
        expect(page.locator('#mi-notification')).to_contain_text('Saved successfully')
        page.reload();page.locator('[data-tab=settings]').click()
        page.get_by_text('Saved compliance evidence',exact=True).click()
        expect(page.locator('#mi-content')).to_contain_text('Synthetic actual privacy document reference')
        page.evaluate("()=>{window.scrollTo(0,0);let p=document.createElement('strong');p.textContent='SYNTHETIC TEST DATA';p.style.cssText='position:fixed;top:0;right:0;z-index:9999;background:#fff3ca';document.body.append(p)}")
        page.screenshot(path=f'docs/meta-phase2c/operations-{width}.png',full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
    assert not v.sends

def test_failed_review_preserves_input_and_announces_error(operations):
    v=operations
    with browser(v,390) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        page.locator('summary').filter(has_text=re.compile('^Privacy/data sharing review$')).click()
        form=page.locator('summary').filter(has_text=re.compile('^Privacy/data sharing review$')).locator('..').locator('form').first
        form.locator('input[name=reference]').fill('short')
        form.locator('input[type=checkbox]').check()
        with page.expect_response(lambda r:'/phase2/review' in r.url) as response:form.get_by_role('button',name='Save reviewed evidence').click()
        assert response.value.status==422
        expect(form.locator('input[name=reference]')).to_have_value('short')
        expect(form.locator('.mi-feedback')).to_contain_text('actual evidence')
        expect(form.get_by_role('button',name='Save reviewed evidence')).to_be_enabled()
        expect(page.locator('#mi-notification')).to_contain_text('actual evidence')
        assert not errors

def test_busy_verification_never_claims_evidence_saved(operations,monkeypatch):
    import meta_operations
    monkeypatch.setattr(meta_operations,'verify_and_record',lambda *a,**kw:{'status':'BUSY'})
    with browser(operations,1440) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        page.get_by_role('button',name='Verify API Connection',exact=True).click()
        expect(page.locator('#mi-notification')).to_contain_text('No evidence was recorded')
        expect(page.locator('#mi-state')).to_contain_text('Another verification is running')
        assert not errors

@pytest.mark.parametrize('width',[1440,768,390])
def test_purchase_evidence_dialog_is_independent_and_read_only(operations,width):
    v=operations;data=v.client.get('/api/meta-intelligence/operations').json();reference=data['ownership']['rows'][0]['reference']
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        page.get_by_text('Purchase ownership workspace',exact=True).click()
        page.get_by_role('button',name='Review '+reference,exact=True).click()
        dialog=page.locator('.mi-order-dialog');expect(dialog).to_be_visible()
        expect(dialog.locator('[name=order_id]')).to_have_attribute('readonly','')
        expect(dialog.locator('[name=version]')).to_have_attribute('readonly','')
        expect(dialog).to_contain_text('reporting')
        page.evaluate("()=>{let p=document.createElement('strong');p.textContent='SYNTHETIC TEST DATA';p.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff3ca';document.querySelector('dialog').append(p)}")
        page.screenshot(path=f'docs/meta-phase2c/ownership-{width}.png')
        dialog.get_by_role('button',name='Close review').click();expect(dialog).not_to_be_visible()
        assert not any(method=='POST' for method,path in calls) and not errors
