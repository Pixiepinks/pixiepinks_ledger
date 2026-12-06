"""Actual shared UI and backend persistence; only synthetic purchases."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox
from test_payment_reminder_frontend_browser import browser
from models import SalesOrder
from meta_phase2_models import MetaReadinessEvidence as Evidence
import meta_capi_readiness as capi

OUT=Path('docs/meta-phase2h1/screenshots')

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_saved_order_and_create_shared_controls(ready_purchase,width,height):
    v=ready_purchase;OUT.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/sales-orders/'+str(v.order))
        root=page.locator('[data-capi-order]');expect(root.locator('[data-status]')).to_contain_text('not recorded');expect(root.locator('[data-agree]')).not_to_be_checked()
        root.locator('[data-evidence] summary').click();root.locator('[data-version]').fill('synthetic-v1');root.locator('[data-channel]').select_option('PHONE');root.locator('[data-note]').fill('SYNTHETIC customer expressly agreed during direct conversation');root.locator('[data-agree]').check()
        with page.expect_response(lambda r:r.url.endswith('/capi-permission') and r.request.method=='POST') as result:root.locator('[data-save]').click()
        assert result.value.status==200;expect(root.locator('[data-status]')).to_contain_text('agreed');expect(root.locator('[data-status]')).to_contain_text('Global privacy approval is pending')
        root.scroll_into_view_if_needed();page.screenshot(path=str(OUT/f'order-payment-{width}.png'),full_page=True)
        page.reload();expect(page.locator('[data-capi-order] [data-status]')).to_contain_text('agreed')
        page.goto('https://loyalty.test/crm/order-entry');create=page.locator('.capi-permission');expect(create.locator('[data-status]')).to_contain_text('not recorded');expect(create.locator('[data-agree]')).not_to_be_checked();create.scroll_into_view_if_needed();page.screenshot(path=str(OUT/f'create-{width}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation));
        if width<600:page.get_by_role('button',name='More message actions').click()
        page.locator('#create-order-button').click();drawer=page.locator('#order-drawer .capi-permission');expect(drawer.locator('[data-agree]')).not_to_be_checked();drawer.scroll_into_view_if_needed();page.screenshot(path=str(OUT/f'inbox-create-{width}.png'),full_page=True)
        assert not errors,errors
        assert not any('messages' in path and method=='POST' for method,path in calls)
    with v.sessions() as db:assert db.query(Evidence).filter_by(kind=capi.SHARING).count()==1
    assert not v.sends

@pytest.mark.parametrize('failure,decision',[('order','AGREED'),('permission','AGREED'),(None,'AGREED'),(None,'DECLINED'),(None,'WITHDRAWN')])
def test_create_order_canonical_attachment_and_explicit_recovery(ready_purchase,monkeypatch,failure,decision):
    import main
    v=ready_purchase
    monkeypatch.setattr(main,'search_products_for_inbox',lambda *a:{'products':[{'id':'gid://shopify/Product/1','title':'Synthetic product','variants':[{'id':'gid://shopify/ProductVariant/1','title':'Default Title','price':'3500'}]}]})
    with browser(v,390) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/order-entry');form=page.locator('#manual-order')
        form.locator('[name=customer_name]').fill('Synthetic purchaser');form.locator('[name=whatsapp_phone]').fill('+94770012301');form.locator('[name=delivery_method]').select_option('PICKUP');form.locator('[name=customer_id]').fill(str(v.customer))
        page.locator('#manual-search').fill('Synthetic');page.locator('#manual-find').click();page.get_by_role('button',name='Add variant').click()
        root=page.locator('.capi-permission');expect(root.locator('fieldset')).to_be_enabled();root.locator('[data-evidence] summary').click();root.locator('[data-version]').fill('synthetic-v1');root.locator('[data-channel]').select_option('PHONE');root.locator('[data-note]').fill('SYNTHETIC actual explicit permission obtained during customer interaction')
        if decision=='AGREED':root.locator('[data-agree]').check()
        else:
            root.locator('[data-decline]' if decision=='DECLINED' else '[data-withdraw]').click();root.locator('[data-note]').fill('SYNTHETIC actual customer refusal or withdrawal reviewed after staging the decision')
        if failure=='order':
            page.route('**/api/sales-orders',lambda r:r.fulfill(status=503,json={'detail':'Synthetic order save failure'}))
            form.get_by_role('button',name='Save local draft',exact=True).click();expect(page.locator('#manual-error')).to_contain_text('Synthetic order save failure')
            with v.sessions() as db:assert db.query(SalesOrder).count()==1 and db.query(Evidence).filter_by(kind=capi.SHARING).count()==0
            expect(root.locator('[data-agree]')).to_be_checked();page.unroute('**/api/sales-orders')
        if failure=='permission':
            page.route('**/capi-permission',lambda r:r.fulfill(status=503,json={'detail':'Synthetic permission unavailable'}) if r.request.method=='POST' else r.fallback())
        form.get_by_role('button',name='Save local draft',exact=True).click();page.wait_for_url('**/crm/sales-orders/*')
        saved=page.locator('[data-capi-order]')
        if failure=='permission':
            expect(saved.locator('[data-feedback]')).to_contain_text('Order saved; permission was not recorded')
            with v.sessions() as db:assert db.query(Evidence).filter_by(kind=capi.SHARING).count()==0
            page.unroute('**/capi-permission');saved.locator('[data-agree]').check();saved.locator('[data-save]').click()
        expect(saved.locator('[data-status]')).to_contain_text(decision.lower())
        with v.sessions() as db:
            order=db.query(SalesOrder).order_by(SalesOrder.id.desc()).first();e=db.query(Evidence).filter_by(kind=capi.SHARING).one()
            assert order.id!=v.order and order.customer_id==v.customer and e.data['order_id']==order.id and e.data['customer_id']==v.customer
            assert e.data['decision']=={'AGREED':'APPROVE','DECLINED':'DECLINE','WITHDRAWN':'REVOKE'}[decision]
            assert order.order_status=='DRAFT' and order.payment_status=='UNPAID' and not order.shopify_draft_order_id
        assert not errors,errors
    assert not v.sends
