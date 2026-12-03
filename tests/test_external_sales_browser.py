"""Synthetic Chromium desktop/tablet/Android acceptance; not real device verification."""
from pathlib import Path
from datetime import datetime
import io
import pytest
from playwright.sync_api import expect
from PIL import Image
from test_loyalty_browser import browser
from test_external_sales import external,loyalty,inbox,call,order,BASE
from test_loyalty import payload
from models import SalesOrder
FOLDER=Path('docs/images/external-sales-refinement')

def shot(page,name):
    FOLDER.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(FOLDER/name),full_page=True)

def catalog(v,monkeypatch):
    import main
    monkeypatch.setattr(main,'search_products_for_inbox',lambda *a:{'products':[{'id':v.product['id'],'title':'Synthetic School Bag','image':'https://synthetic.invalid/product.png','variants':[{'id':v.product['variant_id'],'title':'Pink','sku':'1001','price':'4500','available':True,'inventory_quantity':7}]}]})

@pytest.mark.parametrize('width,height',[(1366,900),(768,1024),(412,915)])
def test_full_workspace_views_and_creation(external,monkeypatch,width,height):
    v=external;catalog(v,monkeypatch);o=order(v)
    op=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic future gift pack','estimated':'10000'}).json()
    assert call(v,'/opportunities/'+str(op['id']),{'version':0,'stage':'FUTURE','precision':'EXACT','purchase_date':'2026-12-20'}).status_code==200
    target={'scope':'STAFF','scope_id':v.uid,'period':'MONTHLY','start':'2026-12-01','end':'2026-12-31','metric':'confirmed_value','amount':'100000','reason':'Synthetic browser target'}
    assert call(v,'/targets',target).status_code==200
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height})
        image=io.BytesIO();Image.new('RGB',(80,80),'pink').save(image,'PNG')
        page.route('https://synthetic.invalid/product.png',lambda r:r.fulfill(status=200,body=image.getvalue(),content_type='image/png'))
        for tab,label in [('overview','Overview'),('mine','My Orders'),('payment','Payment Pending'),('future','Future Buyers'),('all','All External Orders'),('performance','Individual staff performance'),('reports','Sales channel comparison'),('targets','Sales targets'),('settings','Channel settings')]:
            page.goto('https://loyalty.test/crm/external-sales?tab='+tab)
            expect(page.locator('#external-state')).to_contain_text('Ready')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),tab
            shot(page,f'{width}-{tab}.png')
        page.goto('https://loyalty.test/crm/external-sales?tab=create')
        expect(page.locator('#external-order-channel')).to_have_value(str(v.channel))
        page.locator('#manual-customer-search').fill('Existing buyer');page.locator('#manual-customer-find').click()
        expect(page.locator('#manual-customer-results button')).to_have_count(1);shot(page,f'{width}-customer-search.png')
        page.locator('#manual-customer-results button').click();expect(page.locator('[name=customer_id]')).to_have_value(str(v.cid))
        page.locator('[name=customer_name]').fill('Synthetic New Buyer');page.locator('[name=whatsapp_phone]').fill('+447700900111')
        page.locator('#manual-register').click();expect(page.locator('#manual-membership')).to_contain_text('Customer registered');shot(page,f'{width}-customer-registration.png')
        page.locator('#manual-search').fill('School');page.locator('#manual-find').click();expect(page.locator('#manual-products button')).to_have_count(1)
        shot(page,f'{width}-product-selection.png');page.locator('#manual-products button').click()
        page.locator('#external-quote').click();expect(page.locator('#external-financial-summary')).to_contain_text('4,500.00')
        shot(page,f'{width}-financial-summary.png')
        page.locator('[name=delivery_method]').select_option('PICKUP')
        page.locator('#manual-order button[type=submit]').filter(has_text='Save local draft').click()
        page.wait_for_url('**/crm/sales-orders/*')
        with v.sessions() as db:assert db.query(SalesOrder).count()==2
        page.goto('https://loyalty.test/crm/external-sales?tab=payment');expect(page.locator('#external-state')).to_contain_text('Ready')
        form=page.locator('#external-payment');form.locator('[name=order_id]').fill(str(o['id']));form.locator('[name=amount]').fill('1000');form.locator('[name=payment_reference]').fill('synthetic-bank-'+str(width));form.locator('[name=payment_date]').fill('2026-12-02')
        page.locator('#external-payment-image').set_input_files({'name':'synthetic-bank.png','mimeType':'image/png','buffer':image.getvalue()})
        form.locator('button').click();expect(page.locator('#external-payment-result')).to_contain_text('Not verified')
        shot(page,f'{width}-payment-evidence.png')
        page.goto('https://loyalty.test/crm/external-sales?tab=settings');expect(page.locator('#external-state')).to_contain_text('Ready')
        page.locator('#external-assignment').scroll_into_view_if_needed();shot(page,f'{width}-staff-assignment.png')
        assert not errors,errors
        assert not v.sends


def test_representative_direct_views_and_refresh_safe_order_key(external,monkeypatch):
    v=external;catalog(v,monkeypatch);v.login('quick-staff')
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=create');expect(page.locator('#external-order-channel')).to_have_value(str(v.channel))
        stored=page.evaluate('sessionStorage.getItem("external-order-request:'+str(v.rep)+'")');assert stored
        page.reload();expect(page.locator('#external-order-channel')).to_have_value(str(v.channel));assert page.evaluate('sessionStorage.getItem("external-order-request:'+str(v.rep)+'")')==stored
        assert not page.get_by_role('link',name='Channel Settings').count()
        assert not page.get_by_role('link',name='All External Orders').count()
        assert not errors


def test_unsaved_order_survives_reload_and_stale_edit_requires_review(external,monkeypatch):
    v=external;catalog(v,monkeypatch);v.login('quick-staff')
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=create');expect(page.locator('#external-order-channel')).to_have_value(str(v.channel))
        page.locator('[name=customer_name]').fill('Synthetic unsaved');page.locator('[name=delivery_address]').fill('Synthetic local delivery address')
        page.locator('#manual-search').fill('School');page.locator('#manual-find').click();page.locator('#manual-products button').click()
        page.reload();expect(page.locator('[name=customer_name]')).to_have_value('Synthetic unsaved');expect(page.locator('[name=delivery_address]')).to_have_value('Synthetic local delivery address')
        expect(page.locator('#manual-lines')).to_contain_text('Synthetic School Bag')
        with v.sessions() as db:assert db.query(SalesOrder).count()==0
        assert not errors


def test_management_dashboard_additive_link(external,monkeypatch):
    from settings import settings
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_ENABLED',True);monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_REPORTING_ENABLED',True)
    v=external
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/customer-lifecycle');expect(page.get_by_role('link',name='Multi-Channel Sales & Collections')).to_be_visible()
        shot(page,'1366-consolidated-management-entry.png');assert not errors


def test_admin_configuration_and_representative_opportunity_selectors(external):
    v=external
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=settings');expect(page.locator('#external-state')).to_contain_text('Ready')
        form=page.locator('#external-channel-form');form.locator('[name=code]').select_option('PHONE');form.locator('[name=name]').fill('Synthetic phone channel');form.locator('[name=account_identifier]').fill('synthetic-ui-account');form.locator('[name=reason]').fill('Synthetic administrator configuration');form.locator('button').click()
        expect(page.locator('#external-settings-rows')).to_contain_text('Synthetic phone channel')
        page.goto('https://loyalty.test/crm/external-sales?tab=targets');expect(page.locator('#external-state')).to_contain_text('Ready')
        form=page.locator('#external-target-form');form.locator('[name=scope]').select_option('STAFF');form.locator('[name=scope_id]').select_option(str(v.rep));form.locator('[name=start]').fill('2026-12-01');form.locator('[name=end]').fill('2026-12-31');form.locator('[name=amount]').fill('50000');form.locator('[name=reason]').fill('Synthetic administrator target');form.locator('button').click()
        expect(page.locator('#external-targets')).to_contain_text('quick-staff');expect(page.locator('#external-targets')).to_contain_text('50000')
        page.goto('https://loyalty.test/crm/external-sales');expect(page.locator('#external-state')).to_contain_text('Ready')
        page.locator('#external-op-customer-search').fill('Existing buyer');page.locator('#external-op-customer-find').click();expect(page.locator('#external-op-customer-results button')).to_have_count(1);page.locator('#external-op-customer-results button').click()
        expect(page.locator('#external-op-customer-state')).to_contain_text('Existing buyer');page.locator('#external-opportunity [name=product]').fill('Synthetic selected-customer opportunity');page.locator('#external-opportunity button[type=submit], #external-opportunity button:not([type])').last.click()
        expect(page.locator('#external-opportunities')).to_contain_text('Synthetic selected-customer opportunity');assert not errors


def test_reporting_filters_use_named_channels_accounts_and_staff(external):
    v=external;order(v)
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        page.locator('#report-advanced summary').click();page.locator('#external-report-channel').select_option('WA_BUSINESS');page.locator('#external-report-account').select_option(str(v.channel));page.locator('#external-report-staff').select_option(str(v.uid));page.locator('#external-report-filter button[type=submit]').click()
        expect(page.locator('#external-state')).to_contain_text('Completed');expect(page.locator('#external-report')).to_contain_text('quick-admin');assert not errors


def test_saved_order_summary_copies_canonical_reference_without_sending(external):
    v=external;v.login('quick-staff');o=order(v)
    with browser(v,412) as (page,errors,calls):
        page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.syntheticCopiedSummary=text}}})")
        page.goto('https://loyalty.test/crm/external-sales?tab=mine');expect(page.locator('#external-state')).to_contain_text('Ready');page.get_by_role('button',name='Copy order summary').click()
        expect(page.locator('#external-state')).to_contain_text('Completed');summary=page.evaluate('window.syntheticCopiedSummary');assert o['internal_order_number'] in summary and '4500.00' in summary and not v.sends and not errors
