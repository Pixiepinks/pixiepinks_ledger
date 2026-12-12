"""Synthetic readiness screenshots; no event submission or real customer data."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,approve_local_reviews
from test_payment_reminder_frontend_browser import browser

@pytest.mark.parametrize('width,height',[(1440,1000),(390,844)])
def test_phase2i_checklist_and_explanations(ready_purchase,width,height):
    v=ready_purchase
    with v.sessions() as db:approve_local_reviews(v,db)
    out=Path('docs/meta-phase2i/screenshots');out.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=events]').click()
        expect(page.get_by_text('Purchase eligibility groups — read-only',exact=True)).to_be_visible()
        page.evaluate("()=>{const x=document.createElement('strong');x.textContent='SYNTHETIC READINESS / NO TRANSMISSION';x.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff4c2;font-size:11px';document.body.append(x);}")
        page.get_by_text('Purchase eligibility groups — read-only',exact=True).scroll_into_view_if_needed()
        page.screenshot(path=str(out/f'candidate-groups-{width}.png'))
        page.get_by_role('button',name='Read-only preflight SYNTHETIC-REMINDER-ORDER',exact=True).click();dialog=page.get_by_role('dialog')
        expect(dialog.get_by_text('Per-purchase eligibility checklist',exact=True)).to_be_visible();expect(dialog).to_contain_text('original signed referral')
        expect(dialog.get_by_role('button',name='Prepare one purchase — no transmission',exact=True)).to_be_disabled()
        dialog.get_by_text('Per-purchase eligibility checklist',exact=True).scroll_into_view_if_needed()
        page.screenshot(path=str(out/f'purchase-checklist-{width}.png'))
        dialog.get_by_text('Read-only attribution, permission and ownership explanation',exact=True).click()
        expect(dialog).to_contain_text('historical_repair_permitted');assert 'private-click' not in dialog.inner_text()
        dialog.get_by_text('Read-only attribution, permission and ownership explanation',exact=True).scroll_into_view_if_needed()
        page.screenshot(path=str(out/f'blocker-explanation-{width}.png'))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors,errors
        assert not any('submit' in path for method,path in calls if method=='POST')
    assert not v.sends
