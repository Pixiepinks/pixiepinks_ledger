"""Real responsive modal controls with synthetic catalog and mocked send provider."""
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime,timedelta
import pytest
from playwright.sync_api import expect
from test_collection_bulk import setup_products,prepare_bulk
from test_shopify_collection_sends import inbox,catalog,BASE
from test_loyalty_browser import browser
from collection_send_queue import CollectionSendJob as Job
import collection_send_queue as queue


def open_picker(page,f,width):
    page.route('**/crm/whatsapp/api/products**',lambda r:r.fulfill(status=200,json={'products':[],'has_next_page':False}))
    page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(f[2][0]));expect(page.locator('#chat-name')).not_to_have_text('')
    if width<=700:page.locator('#mobile-chat-plus').click()
    page.locator('#catalog-button').click();page.locator('#collection-open').click();expect(page.locator('#collection-select option')).to_have_count(1)
    page.locator('#collection-preview').click();expect(page.locator('.collection-card')).to_have_count(25)

@pytest.mark.parametrize('width',[1920,1366,768,412,360])
def test_bulk_selection_summary_confirmation_and_progress(inbox,catalog,width):
    f=inbox;setup_products(catalog,52);v=SimpleNamespace(client=f[0]);folder=Path('docs/images/collection-bulk');folder.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':900})
        open_picker(page,f,width);expect(page.locator('#collection-summary')).to_contain_text('52 selected')
        page.screenshot(path=str(folder/f'{width}-selection.png'),full_page=True)
        page.locator('#collection-summary').scroll_into_view_if_needed()
        page.screenshot(path=str(folder/f'{width}-products.png'),full_page=True)
        page.locator('[data-collection-action=none]').click();expect(page.locator('#collection-summary')).to_contain_text('0 selected')
        page.locator('#collection-quantity').select_option('30');expect(page.locator('#collection-summary')).to_contain_text('0 selected')
        page.locator('[data-collection-action=first]').click();expect(page.locator('#collection-summary')).to_contain_text('30 selected')
        page.locator('#collection-page-next').click();expect(page.locator('#collection-items .collection-card input:checked')).to_have_count(5)
        page.locator('#collection-sort').select_option('name-desc');expect(page.locator('#collection-summary')).to_contain_text('30 selected')
        page.locator('#collection-product-query').fill('Bicycle 1');expect(page.locator('[data-collection-action=all]')).to_have_text('Select All Matching Products')
        page.locator('[data-collection-action=all]').click();expect(page.locator('#collection-summary')).to_contain_text('11 selected')
        page.locator('[data-collection-action=entire]').click();expect(page.locator('#collection-summary')).to_contain_text('52 selected')
        page.locator('#collection-send').click();expect(page.locator('#collection-confirm-dialog')).to_be_visible();expect(page.locator('#collection-confirm-summary')).to_contain_text('52');expect(page.locator('#collection-confirm-summary')).to_contain_text('3 (up to 20')
        page.screenshot(path=str(folder/f'{width}-confirmation.png'),full_page=True)
        page.locator('#collection-confirm-send').click();expect(page.locator('#collection-confirm-error')).to_contain_text('Explicitly approve');assert not catalog[2]
        page.locator('#collection-large-approved').check();page.locator('#collection-confirm-send').dblclick();expect(page.locator('#collection-status')).to_contain_text('Background: QUEUED')
        assert len([p for m,p in calls if m=='POST' and p.endswith('/collection-batches')])==1 and not catalog[2]
        page.screenshot(path=str(folder/f'{width}-queued.png'),full_page=True)
        page.locator('#collection-minimize').click();assert not page.locator('#collection-dialog').evaluate('e=>e.open')
        assert queue.dispatch_one(f[1]) and len(catalog[2])==1
        page.reload();activity='#collection-mobile-activity' if width<=700 else '#collection-activity';expect(page.locator(activity)).to_contain_text('1/52')
        page.locator(activity+' summary').click();page.locator(activity+' button').click();expect(page.locator('#collection-summary')).to_contain_text('Provider accepted: 1')
        page.screenshot(path=str(folder/f'{width}-progress.png'),full_page=True)
        page.locator('#collection-cancel').click();expect(page.locator('#collection-summary')).to_contain_text('Canceled: 51')
        assert len(catalog[2])==1 and not errors,errors
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_custom_ranking_filters_and_selection_across_close(inbox,catalog):
    f=inbox;setup_products(catalog,52)
    for i,p in enumerate(catalog[1]):p['price']=i+1
    from test_shopify_collection_sends import listing
    catalog[0].update(listing(catalog[1]))
    with browser(SimpleNamespace(client=f[0]),1366) as (page,errors,calls):
        open_picker(page,f,1366);page.locator('#collection-quantity').select_option('custom');page.locator('#collection-custom').fill('5');page.locator('[data-collection-action=highest]').click()
        expect(page.locator('#collection-summary')).to_contain_text('5 selected')
        page.locator('#collection-min-price').fill('40');page.locator('#collection-max-price').fill('50');expect(page.locator('#collection-summary')).to_contain_text('11 filtered')
        page.locator('#collection-close').click();page.locator('#catalog-button').click();page.locator('#collection-open').click();expect(page.locator('#collection-summary')).to_contain_text('5 selected')
        assert not catalog[2] and not errors


def test_admin_settings_save_and_refresh_preview(inbox,catalog):
    with browser(SimpleNamespace(client=inbox[0]),1366) as (page,errors,calls):
        setup_products(catalog,52);open_picker(page,inbox,1366)
        page.locator('#collection-settings summary').click()
        form=page.locator('#collection-settings-form')
        expect(form.locator('[name=max_products]')).to_have_value('200')
        form.locator('[name=max_products]').fill('300')
        form.locator('[name=batch_size]').fill('10')
        form.locator('button').click()
        expect(page.locator('#collection-settings-status')).to_contain_text('saved')
        page.screenshot(path='docs/images/collection-bulk/1366-admin-settings.png',full_page=True)
        page.locator('#collection-settings summary').click();page.locator('#collection-preview').click()
        expect(page.locator('#collection-summary')).to_contain_text('Limit: 300')
        assert not catalog[2] and not errors
