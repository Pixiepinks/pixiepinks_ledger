"""Actual CRM staff view at desktop/Android sizes, backed by signed synthetic flows."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox,browsing,add
from test_loyalty_browser import browser

SCREENSHOTS=Path(__file__).resolve().parents[1]/'docs/bicycle-shopping/screenshots'

@pytest.mark.parametrize('width',[1440,390])
def test_cart_staff_view_and_existing_controls(shopper,width):
    v=add(browsing(shopper));v.action('another');v.action('gender');v.action('1');v.pref(1);add(v,'no')
    SCREENSHOTS.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.goto(f'https://loyalty.test/crm/whatsapp?conversation={v.ids[0]}')
        expect(page.locator('#chat-phone')).to_have_text('94770012301')
        if width<600:page.get_by_role('button',name='More message actions').click()
        page.locator('#customer-question-button').click()
        expect(page.locator('.shopping-summary')).to_contain_text('2 recommendation groups')
        expect(page.locator('.shopping-summary')).to_contain_text('4 years')
        expect(page.locator('.shopping-summary')).to_contain_text('8 years')
        expect(page.get_by_role('button',name='Pause',exact=True)).to_be_visible()
        page.screenshot(path=str(SCREENSHOTS/f'cart-{width}.png'),full_page=True)
        page.get_by_role('button',name='Pause',exact=True).click()
        expect(page.get_by_role('button',name='Resume',exact=True)).to_be_visible()
        page.screenshot(path=str(SCREENSHOTS/f'paused-{width}.png'),full_page=True)
        assert not errors,errors
        assert v.state().data['halted'] and v.state().run.status=='PAUSED'
