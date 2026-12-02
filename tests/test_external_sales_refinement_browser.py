"""Synthetic desktop and Android-size acceptance, including response ordering."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_external_sales import external,loyalty,inbox,order,BASE
from test_external_sales_browser import catalog
from test_loyalty_browser import browser

FOLDER=Path('docs/images/external-sales-refinement')

def shot(page,name):
    FOLDER.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(FOLDER/name),full_page=True)

@pytest.mark.parametrize('width',[1366,412])
def test_automatic_quote_quantity_duplicate_selection_and_edit(external,monkeypatch,width):
    v=external;v.product['price']='350';catalog(v,monkeypatch)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=create')
        expect(page.locator('#external-order-channel')).to_have_value(str(v.channel))
        page.locator('#manual-customer-search').fill('Existing buyer');page.locator('#manual-customer-find').click();page.locator('#manual-customer-results button').click()
        page.locator('#manual-search').fill('School');expect(page.get_by_role('button',name='Add to Order')).to_have_count(1)
        page.get_by_role('button',name='Add to Order').click()
        expect(page.locator('#external-financial-summary')).to_contain_text('350.00')
        expect(page.locator('#manual-products')).to_be_hidden()
        page.get_by_role('button',name='Continue searching products').click();page.get_by_role('button',name='Add to Order').click()
        expect(page.locator('#manual-lines input')).to_have_value('2')
        expect(page.locator('#manual-lines .selected-line')).to_have_count(1)
        page.locator('#manual-lines input').fill('3')
        expect(page.locator('#external-financial-summary')).to_contain_text('1,050.00')
        expect(page.locator('.line-total')).to_contain_text('1,050.00')
        shot(page,f'{width}-selected-products-1050.png')
        page.locator('[name=shipping_total]').fill('50');expect(page.locator('#external-financial-summary')).to_contain_text('1,100.00')
        page.locator('[name=shipping_total]').fill('0');expect(page.locator('#external-financial-summary')).to_contain_text('1,050.00')
        page.locator('[name=delivery_method]').select_option('PICKUP');page.get_by_role('button',name='Save local draft').click();page.wait_for_url('**/crm/sales-orders/*')
        oid=page.url.rsplit('/',1)[-1];expect(page.locator('#external-order-info')).to_be_visible();shot(page,f'{width}-canonical-detail.png')
        page.goto('https://loyalty.test/crm/external-sales?tab=create&edit_order='+oid)
        expect(page.locator('#external-sales h2')).to_contain_text('Edit Draft Order — SO-')
        expect(page.locator('#manual-lines input')).to_have_value('3');page.locator('#manual-lines input').fill('2')
        expect(page.locator('#external-financial-summary')).to_contain_text('700.00');shot(page,f'{width}-edit-draft-700.png')
        page.get_by_role('button',name='Save Changes').click();page.wait_for_url('**/crm/sales-orders/'+oid)
        assert not errors and not v.sends


def test_quote_stale_success_and_failure_cannot_overwrite_latest_state(external,monkeypatch):
    v=external;catalog(v,monkeypatch)
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=create');expect(page.locator('#external-order-channel')).to_have_value(str(v.channel))
        # Hold only synthetic quote responses in the browser; all real app APIs still use local fixtures.
        page.evaluate("""() => {const original=window.fetch;window.heldQuotes=[];window.fetch=(url,options)=>String(url).endsWith('/orders/quote')?new Promise(resolve=>heldQuotes.push(resolve)):original(url,options);window.finishQuote=(i,ok,total)=>heldQuotes[i]({ok,json:async()=>ok?{subtotal:total,discount_total:'0',shipping_total:'0',tax_total:'0',grand_total:total,lines:[]}:{detail:'At least one valid product line is required'}});} """)
        page.locator('#external-quote').click();page.wait_for_function('heldQuotes.length===1')
        page.evaluate("finishQuote(0,false,'0')");expect(page.locator('#manual-error')).to_contain_text('valid product line')
        shot(page,'1366-validation-error.png')
        page.locator('#manual-search').fill('School');page.locator('#manual-find').click();page.get_by_role('button',name='Add to Order').click();page.wait_for_function('heldQuotes.length===2')
        page.locator('#manual-lines input').fill('2');page.wait_for_function('heldQuotes.length===3')
        page.evaluate("finishQuote(2,true,'9000')");expect(page.locator('#external-financial-summary')).to_contain_text('9,000.00');expect(page.locator('#manual-error')).to_be_empty()
        page.evaluate("finishQuote(1,false,'0')");expect(page.locator('#external-financial-summary')).to_contain_text('9,000.00');expect(page.locator('#manual-error')).to_be_empty()
        page.locator('#external-quote').click();page.wait_for_function('heldQuotes.length===4')
        page.locator('#external-quote').click();page.wait_for_function('heldQuotes.length===5')
        page.evaluate("finishQuote(4,false,'0')");expect(page.locator('#manual-error')).to_contain_text('valid product line')
        page.evaluate("finishQuote(3,true,'4500')");expect(page.locator('#external-financial-summary')).to_contain_text('unavailable');expect(page.locator('#manual-error')).to_contain_text('valid product line')
        assert not errors
