from pathlib import Path
from datetime import timedelta
from uuid import uuid4
import pytest
from playwright.sync_api import expect
from test_meta_ad_payments import ledger,configured,system,reminder,inbox
from test_payment_reminder_frontend_browser import browser
from meta_ad_payments_models import AdDefaultRate,AdPayment,AdAllocation
from meta_intelligence_models import MetaPurchaseIntent
import meta_ad_payments as s

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_payment_default_allocation_workflow_without_any_capi_send(ledger,width,height):
    v=ledger;out=Path('docs/meta-phase2g/screenshots');out.mkdir(parents=True,exist_ok=True);reference='SYNTHETIC-'+uuid4().hex[:8]
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence')
        expect(page.locator('#meta-intelligence nav button')).to_have_count(7);page.locator('[data-tab=payments]').click();expect(page.get_by_role('heading',name='Payments & FX',exact=True)).to_be_visible()
        page.evaluate("()=>{const n=document.createElement('strong');n.textContent='SYNTHETIC TEST PAYMENTS · NOT PRODUCTION';n.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff3ca;font-size:10px;max-width:260px';document.body.append(n)}")
        page.get_by_role('button',name='Manage Default USD/LKR Exchange Rate',exact=True).click();box=page.get_by_role('dialog')
        box.get_by_label('Default LKR per USD',exact=True).fill('350.0000');box.get_by_label('Effective from',exact=True).fill(str(s.today()-timedelta(days=1)));box.get_by_label('Factual adjustment reason',exact=True).fill('SYNTHETIC reviewed management assumption')
        box.get_by_role('button',name='Preview default rate scope',exact=True).click();expect(box).to_contain_text('Preview writes: 0')
        with v.sessions() as db:assert db.query(AdDefaultRate).count()==0
        box.get_by_label('I reviewed the rate, effective dates, conflicts and affected cost preview.',exact=True).check();box.get_by_label('I explicitly approve a retrospective management reporting assumption.',exact=True).check();box.get_by_role('button',name='Approve reviewed default rate',exact=True).click()
        expect(page.locator('#mi-content')).to_contain_text('LKR 70,000.00')
        page.get_by_role('button',name='Record Meta Payment',exact=True).click();box=page.get_by_role('dialog');box.get_by_label('Meta payment reference',exact=True).fill(reference);box.get_by_label('USD amount paid to Meta',exact=True).fill('100');box.get_by_label('Actual total LKR bank deduction',exact=True).fill('32850')
        expect(box).to_contain_text('328.5000 LKR/USD');page.screenshot(path=str(out/f'payment-entry-{width}.png'),full_page=True);box.get_by_role('button',name='Save advertising payment draft',exact=True).click()
        for action in ['Submit payment for review','Approve payment']:
            box=page.get_by_role('dialog');expect(box).to_contain_text(reference);box.get_by_label('Factual review or reversal reason',exact=True).fill('SYNTHETIC actual bank deduction and reference reviewed');box.get_by_label('I reviewed these payment amounts, references, evidence and allocation impact.',exact=True).check();box.get_by_role('button',name=action,exact=True).click()
            if action.startswith('Submit'):expect(page.get_by_role('dialog')).to_contain_text('PENDING_REVIEW')
        box=page.get_by_role('dialog');expect(box).to_contain_text('APPROVED');box.get_by_role('button',name='Preview allocation',exact=True).click();allocation=page.get_by_role('dialog').last
        allocation.get_by_role('button',name='Preview oldest eligible outstanding spend',exact=True).click();expect(allocation).to_contain_text('32,850.00')
        with v.sessions() as db:assert db.query(AdAllocation).count()==0
        page.screenshot(path=str(out/f'allocation-preview-{width}.png'),full_page=True)
        allocation.get_by_label('I reviewed the selected dates, outstanding spend, actual costs and remaining payment credit.',exact=True).check();allocation.get_by_role('button',name='Confirm reviewed allocation',exact=True).click()
        expect(page.locator('#mi-content')).to_contain_text('LKR 32,850.00');expect(page.locator('#mi-content')).to_contain_text('LKR 35,000.00')
        page.screenshot(path=str(out/f'payments-workspace-{width}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors,errors
        page.locator('[data-tab=overview]').click();expect(page.locator('#mi-content')).to_contain_text('Actual reconciled LKR 32,850.00');expect(page.locator('#mi-content')).to_contain_text('LKR 67,850.00')
    with v.sessions() as db:
        assert db.query(AdPayment).count()==1 and db.query(AdAllocation).count()==1 and db.query(MetaPurchaseIntent).count()==0
    assert not v.sends


def test_noncash_credit_is_clearly_distinguished_from_a_bank_payment(ledger):
    v=ledger;reference='SYNTHETIC-CREDIT-'+uuid4().hex[:8]
    with browser(v,1440) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=payments]').click();page.get_by_role('button',name='Record reviewed Meta billing credit',exact=True).click();box=page.get_by_role('dialog')
        expect(box.get_by_label('Bank name',exact=True)).to_be_hidden();expect(page.locator('#meta-intelligence footer')).to_be_hidden();box.get_by_label('Meta credit reference',exact=True).fill(reference);box.get_by_label('Approved non-cash credit USD',exact=True).fill('25');expect(box).to_contain_text('no exchange rate is implied');box.get_by_role('button',name='Save advertising payment draft',exact=True).click()
        for action in ['Submit payment for review','Approve payment']:
            box=page.get_by_role('dialog');expect(box).to_contain_text('BILLING_CREDIT');box.get_by_label('Factual review or reversal reason',exact=True).fill('SYNTHETIC Meta credit memo not already netted out of cache');box.get_by_label('I reviewed these payment amounts, references, evidence and allocation impact.',exact=True).check();box.get_by_role('button',name=action,exact=True).click()
            if action.startswith('Submit'):expect(page.get_by_role('dialog')).to_contain_text('PENDING_REVIEW')
        expect(page.get_by_role('dialog')).to_contain_text('APPROVED');expect(page.get_by_role('dialog')).to_contain_text('Not applicable · non-cash credit');assert not errors
    with v.sessions() as db:
        row=db.query(AdPayment).one();detail=s.payment_detail(db,*s.load(db,row.id));assert detail['all_in_rate'] is None and detail['data']['credit_not_already_netted']
    assert not v.sends
