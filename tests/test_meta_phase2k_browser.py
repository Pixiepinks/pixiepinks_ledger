"""Existing readiness UI; all records/transports synthetic."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox
from test_payment_reminder_frontend_browser import browser
from test_meta_phase2k import setup
from meta_phase2_models import MetaReadinessEvidence as Evidence
import meta_dual_reporting as dual

@pytest.mark.parametrize('width,height',[(1440,1000),(390,844)])
def test_existing_preflight_records_separate_risk_and_remains_contract_blocked(ready_purchase,width,height):
    v=ready_purchase
    with v.sessions() as db:setup(v,db)
    out=Path('docs/meta-phase2k/screenshots');out.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=events]').click()
        page.get_by_role('button',name='Read-only preflight SYNTHETIC-REMINDER-ORDER',exact=True).click()
        dialog=page.get_by_role('dialog')
        dialog.get_by_label('Exact purchase data-sharing / ownership evidence reference',exact=True).fill('SYNTHETIC actual administrator duplicate reporting risk review')
        dialog.get_by_label('I reviewed this exact customer, purchase, permissions, opt-outs and prior reporting evidence.',exact=True).check()
        dialog.get_by_text('Separate administrator dual-reporting risk authorization',exact=True).click()
        dialog.get_by_label('Reviewed Shopify website dataset ID',exact=True).fill('901')
        dialog.get_by_label('Risk authorization expiry (UTC ISO; maximum 30 minutes)',exact=True).fill((datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat())
        for label in ['Shopify may independently report the same economic purchase.','Cross-dataset deduplication is not established.','Meta attribution and ROAS may be overstated.','I accept this commercial reporting risk as administrator; this is not exclusive CRM ownership.']:dialog.get_by_label(label,exact=True).check()
        dialog.get_by_role('button',name='Record dual-reporting risk acceptance — not send',exact=True).click()
        dialog=page.get_by_role('dialog');expect(dialog).to_contain_text('ADMIN_ACCEPTED_DUAL_REPORTING_RISK')
        expect(dialog).to_contain_text('FIRST_PARTY_WHATSAPP_CONTRACT_UNVERIFIED')
        expect(dialog.get_by_role('button',name='Prepare one purchase — no transmission',exact=True)).to_be_disabled()
        page.evaluate("()=>{const x=document.createElement('strong');x.textContent='SYNTHETIC / NO TRANSMISSION';x.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff4c2;font-size:11px';document.body.append(x)}")
        dialog.get_by_text('dual reporting risk authorized',exact=True).scroll_into_view_if_needed();page.screenshot(path=str(out/f'commercial-risk-{width}.png'))
        with v.sessions() as db:assert db.query(Evidence).filter_by(kind=dual.KIND).count()==1
        assert not errors and page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not any('submit' in path for method,path in calls if method=='POST')
    assert not v.sends
