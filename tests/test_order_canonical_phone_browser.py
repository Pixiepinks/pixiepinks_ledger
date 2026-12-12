from pathlib import Path
import pytest
from models import Customer,SalesOrder,JournalEntry
from test_loyalty import loyalty,inbox
from test_loyalty_browser import browser
from test_customer_registration_ui_fix import open_order

@pytest.mark.parametrize('width',[390,1280])
def test_short_international_customer_lookup_to_actual_order_save(loyalty,width,monkeypatch):
    from playwright.sync_api import expect
    import main
    v=loyalty
    with v.sessions() as db:
        c=db.get(Customer,v.cid);c.phone='+9607771234';c.normalized_mobile=c.phone;db.commit()
    product={'id':'gid://shopify/Product/1','title':'Synthetic bag','status':'ACTIVE','published':True,'image':None,'variants':[{'id':'gid://shopify/ProductVariant/1','title':'Pink','sku':'1001','price':'4500','available':True}]}
    monkeypatch.setattr(main,'search_products_for_inbox',lambda *a:{'products':[product],'has_more':False})
    out=Path('docs/order-canonical-phone');out.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        open_order(page,v,number='9607771234',width=width)
        page.locator('#order-phone').fill('+9607771234')
        expect(page.locator('#order-loyalty-customer option').filter(has_text='Existing buyer')).to_have_count(1)
        page.locator('#order-loyalty-customer').select_option(str(v.cid));page.locator('#order-select-customer').click()
        expect(page.locator('#order-registration-feedback')).to_contain_text('Customer selected')
        page.locator('#order-delivery-method').select_option('PICKUP')
        page.locator('#order-add-product').click();page.locator('#order-product-results button').filter(has_text='Add').click()
        page.locator('#save-order').click();page.wait_for_url('**/crm/sales-orders/*')
        page.screenshot(path=str(out/f'saved-{width}.png'),full_page=True)
        with v.sessions() as db:
            order=db.query(SalesOrder).one();assert order.customer_id==v.cid and order.whatsapp_phone=='9607771234'
            assert db.query(Customer).count()==1 and db.query(JournalEntry).count()==0 and not order.shopify_order_id
        assert not errors
    assert not v.sends
