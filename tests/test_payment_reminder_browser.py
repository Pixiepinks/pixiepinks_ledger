"""Real Chromium responsive operator workflows; synthetic database and blocked transport."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_payment_reminder_flow import inbox,reminder,add_obligations,sent,webhook
from test_loyalty_browser import browser
from payment_reminder_models import PaymentReminderOperation as Operation
from models import SalesOrder
from sales_pipeline_models import SalesOpportunity as O
from settings import settings
OUT=Path('docs/screenshots/payment-reminders')

def capture(page,name,width):
    OUT.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=True)

def ready(page):expect(page.locator('#pr-state')).not_to_have_text('Working…')

@pytest.mark.parametrize('width',[412,768,1366])
def test_responsive_selection_preview_approval_refresh(reminder,width):
    v=reminder;add_obligations(v,30)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.');capture(page,'overview',width)
        page.locator('[data-tab=pending]').click();expect(page.locator('#pr-page')).to_contain_text('31 candidates')
        page.locator('#pr-select-all').click();expect(page.locator('#pr-selection')).to_contain_text('31 opportunities selected');capture(page,'selection',width)
        page.reload();expect(page.locator('#pr-state')).to_contain_text('Ready.');page.locator('[data-tab=pending]').click();expect(page.locator('#pr-selection')).to_contain_text('31 opportunities selected')
        page.locator('#pr-clear').click();expect(page.locator('#pr-selection')).to_contain_text('0 opportunities selected');page.locator('#pr-rows input[type=checkbox]').first.check()
        page.locator('#pr-preview').click();expect(page.locator('#pr-preview-body')).to_contain_text('si_LK');expect(page.locator('#pr-preview-body')).to_contain_text('SYNTHETIC-');capture(page,'preview',width)
        with v.sessions() as db:assert db.query(Operation).one().status=='PREVIEW'
        assert not [c for c in calls if '/approve' in c[1]]
        page.locator('#pr-approval input').check();page.locator('#pr-approval button').click();expect(page.locator('#pr-progress')).to_contain_text('QUEUED');capture(page,'queued',width)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
        assert not v.sends


def test_response_history_settings_and_disabled_controls(reminder,monkeypatch):
    v=reminder;sent(v);webhook(v,'later')
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.')
        for tab,text in [('responses','LATER'),('history','SYNTHETIC-REMINDER-ORDER'),('settings','Cached verification')]:
            page.locator('[data-tab='+tab+']').click();expect(page.locator('[data-panel='+tab+']')).to_contain_text(text);capture(page,tab,1366)
        assert not errors,errors
    monkeypatch.setattr(settings,'PAYMENT_REMINDER_FLOW_ENABLED',False)
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.');page.locator('[data-tab=pending]').click();expect(page.locator('#pr-preview')).to_be_disabled();assert not errors


def test_canonical_draft_editor_opens_without_creating_order(reminder,monkeypatch):
    v=reminder
    import main
    monkeypatch.setattr(main,'search_products_for_inbox',lambda *a:{'products':[{'id':'gid://shopify/Product/1','title':'Synthetic product','variants':[{'id':'gid://shopify/ProductVariant/1','title':'Default Title','sku':'SYN1','price':'3500','available':True}]}],'has_more':False})
    with v.sessions() as db:
        o=db.get(O,v.op);o.order_id=None;o.data={**o.data,'order_id':None};db.commit()
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders?opportunity='+str(v.op));expect(page.locator('#pr-page')).to_contain_text('1 candidates');page.locator('#pr-open-drafts').click();page.get_by_role('button',name='Review Draft Details').click()
        expect(page.locator('#pr-draft-dialog')).to_be_visible();expect(page.locator('#manual-order [name=customer_name]')).to_have_value('Synthetic purchaser');capture(page,'draft-review',412)
        page.locator('#manual-search').fill('Synthetic');page.locator('#manual-find').click();page.locator('#manual-products button').filter(has_text='Add').first.click()
        page.on('dialog',lambda d:d.accept());page.locator('#manual-order [type=submit]').click();expect(page.locator('#pr-draft-dialog')).not_to_be_visible();expect(page.locator('#pr-draft-review')).to_contain_text('Reviewed server total')
        assert not errors,errors
        with v.sessions() as db:assert db.query(SalesOrder).count()==1
