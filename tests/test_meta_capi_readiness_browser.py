from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,approve_local_reviews
from test_payment_reminder_frontend_browser import browser

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_readiness_and_genuine_preflight_remain_blocked_without_contract(ready_purchase,width,height):
    v=ready_purchase
    with v.sessions() as db:approve_local_reviews(v,db)
    out=Path('docs/meta-phase2h/screenshots');out.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=events]').click()
        expect(page.get_by_role('heading',name='CAPI final readiness',exact=True)).to_be_visible();expect(page.locator('.mi-capi-readiness')).to_contain_text('OFFICIAL_API_CONTRACT_UNVERIFIED')
        expect(page.get_by_role('button',name='Read-only preflight SYNTHETIC-REMINDER-ORDER',exact=True)).to_be_visible()
        page.evaluate("()=>{const n=document.createElement('strong');n.textContent='SYNTHETIC READINESS · NO TRANSMISSION';n.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff3ca;font-size:11px';document.body.append(n)}")
        page.screenshot(path=str(out/f'events-{width}.png'),full_page=True)
        page.get_by_role('button',name='Read-only preflight SYNTHETIC-REMINDER-ORDER',exact=True).click();dialog=page.get_by_role('dialog');expect(dialog).to_contain_text('3500.00');expect(dialog.get_by_role('button',name='Prepare one purchase — no transmission',exact=True)).to_be_disabled();assert 'private-click' not in dialog.inner_text()
        page.screenshot(path=str(out/f'preflight-{width}.png'),full_page=True);dialog.get_by_role('button',name='Close preflight',exact=True).click()
        page.locator('[data-tab=settings]').click();expect(page.get_by_role('heading',name='CAPI final readiness',exact=True)).to_be_visible();expect(page.get_by_text('Structured privacy approval and revocation',exact=True)).to_be_visible()
        page.screenshot(path=str(out/f'settings-{width}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors,errors
    assert not v.sends


def test_structured_policy_form_persists_then_revokes_without_customer_finance_changes(ready_purchase):
    from test_meta_capi_readiness import policy_payload,service
    from meta_phase2_models import MetaReadinessEvidence as Evidence
    from meta_intelligence_models import MetaConversionAttempt as Attempt
    from models import SalesPayment
    v=ready_purchase;p=policy_payload()
    with browser(v,1440) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        page.get_by_text('Structured privacy approval and revocation',exact=True).click()
        form=page.locator('.mi-capi-readiness form').filter(has=page.locator('[name=policy_version]')).last
        for key in ['notice','purpose','legal_basis','permission_requirement','opt_out_process','minimization','policy_version','expires_at','reference']:form.locator('[name='+key+']').fill(p[key])
        form.get_by_label('I reviewed the privacy notice, legal basis, required permissions, opt-outs and minimization.',exact=True).check()
        with page.expect_response(lambda response:response.url.endswith('/capi-readiness/review')) as result:form.get_by_role('button',name='Approve reviewed CAPI privacy policy',exact=True).click()
        assert result.value.status==200
        expect(page.locator('.mi-capi-readiness').first).to_contain_text('Current privacy version: synthetic-v1 · Approved: true')
        page.reload();page.locator('[data-tab=settings]').click();expect(page.locator('.mi-capi-readiness')).to_contain_text('Current privacy version: synthetic-v1 · Approved: true')
        page.get_by_text('Structured privacy approval and revocation',exact=True).click();form=page.locator('.mi-capi-readiness form').filter(has=page.locator('[name=policy_version]')).last
        form.locator('[name=reference]').fill('SYNTHETIC actual administrator revocation evidence from browser');form.get_by_label('I reviewed the privacy notice, legal basis, required permissions, opt-outs and minimization.',exact=True).check()
        with page.expect_response(lambda response:response.url.endswith('/capi-readiness/review')) as result:form.get_by_role('button',name='Revoke CAPI privacy approval',exact=True).click()
        assert result.value.status==200;expect(page.locator('.mi-capi-readiness').first).to_contain_text('Approved: false');assert not errors
    with v.sessions() as db:
        assert db.query(Evidence).filter_by(kind=service.POLICY).count()==2 and not service.privacy_policy(db)['verified']
        assert db.query(SalesPayment).count()==1 and db.query(Attempt).count()==0
    assert not v.sends
