from pathlib import Path
from types import SimpleNamespace
import pytest
from test_customer_lifecycle import enabled,fixture,inbox,order
from models import Customer,User
import multiple_opportunities as multi
from uuid import uuid4
from test_loyalty_browser import browser

@pytest.mark.parametrize('width',[1366,412])
def test_lifecycle_and_independent_opportunity_ui(enabled,width):
    from playwright.sync_api import expect
    client,sessions,ids,csrf,_=enabled
    with sessions() as db:
        c=Customer(name='Synthetic returning customer',phone='94770000000');db.add(c);db.flush();cid=c.id;order(db,cid);db.commit()
        u=db.query(User).filter_by(username='quick-admin').one();multi.create(db,u,ids[0],{'product':'Synthetic new purchase'},uuid4().hex);db.commit()
    folder=Path('docs/images/customer-lifecycle');folder.mkdir(parents=True,exist_ok=True)
    with browser(SimpleNamespace(client=client),width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':915 if width==412 else 768})
        page.goto('https://loyalty.test/customers');page.locator('#cw-directory button').filter(has_text='Synthetic returning customer').click();expect(page.locator('#lc-profile')).to_contain_text('Paid Customer');expect(page.locator('#lc-profile')).to_contain_text('350.00')
        page.screenshot(path=str(folder/f'{width}-customer.png'),full_page=True)
        page.goto('https://loyalty.test/crm/sales-pipeline');expect(page.locator('.pl-card')).to_have_count(2);page.screenshot(path=str(folder/f'{width}-opportunities.png'),full_page=True)
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(ids[0]));expect(page.locator('select[aria-label="Current opportunity"] option')).to_have_count(2);
        if width==412:page.locator('#mobile-chat-menu').click()
        page.locator('#opportunities-open').click()
        expect(page.get_by_role('dialog',name='Sales Opportunities')).to_be_visible()
        page.locator('#op-new').click()
        page.locator('#op-product').fill('Third synthetic purchase')
        page.locator('#op-create-submit').click()
        expect(page.locator('select[aria-label="Current opportunity"] option')).to_have_count(3)
        page.locator('select[aria-label="Current opportunity"]').select_option(index=1)
        expect(page.locator('#op-feedback')).to_contain_text('Selected OP-')
        page.screenshot(path=str(folder/f'{width}-inbox.png'),full_page=True)
        assert not errors,errors
