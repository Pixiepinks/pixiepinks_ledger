"""Actual authenticated Chromium UI against TestClient; no live sends."""
from pathlib import Path
from types import SimpleNamespace
import pytest
from playwright.sync_api import expect
from test_crm_invoices import invoices,inbox,issue,BASE
from test_loyalty_browser import browser

ARTIFACTS=Path(__file__).resolve().parents[1]/'docs/crm-invoices/phase2/screenshots'

@pytest.mark.parametrize('width',[1440,390])
def test_workspace_settings_and_inbox_access(invoices,width):
    f=invoices;doc=issue(f).json();v=SimpleNamespace(client=f[0]);ARTIFACTS.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.goto(f'https://loyalty.test/crm/invoices?order_id={f[4]}')
        expect(page.locator('#invoice-history')).to_contain_text(doc['number'])
        expect(page.locator('#invoice-history')).to_contain_text('Storage: PENDING')
        expect(page.locator('#invoice-history')).to_contain_text('Verified paid 0.00')
        expect(page.locator('#invoice-history')).to_contain_text('Delivery: NOT_RECORDED')
        page.get_by_role('button',name='Generate Proforma Invoice',exact=True).click()
        expect(page.locator('#invoice-feedback')).to_contain_text(doc['number'])
        expect(page.locator('#invoice-history article')).to_have_count(1)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(ARTIFACTS/f'workspace-{width}.png'),full_page=True)
        page.locator('#invoice-settings summary').click()
        expect(page.locator('[name=legal_name]')).to_have_value('Energy Equipment Suppliers (Pvt) Ltd')
        page.locator('#invoice-settings-form button[type=submit]').click()
        expect(page.locator('#invoice-feedback')).to_contain_text('saved')
        page.reload();page.locator('#invoice-settings summary').click()
        expect(page.locator('[name=legal_name]')).to_have_value('Energy Equipment Suppliers (Pvt) Ltd')
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(ARTIFACTS/f'settings-{width}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.goto(f'https://loyalty.test/crm/whatsapp?conversation={f[2][0]}')
        expect(page.locator('#chat-phone')).to_have_text('94770012301')
        if width<600:page.get_by_role('button',name='Chat options').click()
        invoice=page.locator('#chat-header-actions a').filter(has_text='Invoices')
        expect(invoice).to_be_visible();expect(invoice).to_have_attribute('href',__import__('re').compile('conversation_id='+str(f[2][0])))
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(ARTIFACTS/f'inbox-{width}.png'),full_page=True)
        assert not errors,errors
        assert not any(path.endswith('/send') for method,path in calls)

from test_crm_invoice_phase2 import paying,collecting,greasing,voices,configure_checkout

@pytest.mark.parametrize('width',[1440,390])
def test_reviewed_recovery_keeps_checkout_paused(paying,monkeypatch,width):
    v,f=configure_checkout(paying,monkeypatch,owner_ready=False)
    with browser(v,width) as (page,errors,calls):
        page.goto(f'https://loyalty.test/crm/invoices?conversation_id={v.ids[0]}')
        expect(page.locator('#invoice-jobs')).to_contain_text('AUTOMATION_OWNER_REQUIRES_REVIEW')
        page.screenshot(path=str(ARTIFACTS/f'recovery-{width}.png'),full_page=True)
        page.on('dialog',lambda d:d.accept('Owner unavailable; release reviewed checkout to staff'))
        page.get_by_role('button',name='Release paused checkout to staff').click()
        expect(page.locator('#invoice-jobs')).to_contain_text('RELEASED_TO_STAFF')
        from models import CustomerQuestionRun
        with v.sessions() as db:assert db.query(CustomerQuestionRun).one().status=='PAUSED'
        assert not errors,errors
