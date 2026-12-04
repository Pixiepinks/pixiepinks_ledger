"""Four access points, responsive layout and exact-context refresh; synthetic records only."""
from pathlib import Path
import copy
import pytest
from playwright.sync_api import expect
from test_payment_reminder_flow import inbox,reminder
from contextlib import contextmanager
from urllib.parse import urlsplit

@contextmanager
def browser(v,width=1280):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as runtime:
        chromium=runtime.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox']);context=chromium.new_context(viewport={'width':width,'height':900});page=context.new_page();errors=[];calls=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def serve(route):
            request=route.request;url=urlsplit(request.url)
            if url.hostname!='loyalty.test':route.fulfill(status=200,body='');return
            calls.append((request.method,url.path))
            allowed={'content-type','x-csrf-token','idempotency-key','x-sales-pipeline-opportunity','x-sales-pipeline-version'}
            result=v.client.request(request.method,url.path+('?' +url.query if url.query else ''),content=request.post_data_buffer,headers={k:value for k,value in request.headers.items() if k in allowed},follow_redirects=False)
            route.fulfill(status=result.status_code,body=result.content,headers={k:value for k,value in result.headers.items() if k in {'content-type','cache-control','location'}})
        page.context.route('**/*',serve)
        try:yield page,errors,calls
        finally:chromium.close()
from payment_reminder_models import PaymentReminderPermission as Permission,PaymentReminderOperation as Operation
from sales_pipeline_models import SalesOpportunity as O
from models import SalesOrder,SalesPayment,JournalEntry
from settings import settings
OUT=Path('docs/screenshots/payment-reminder-frontend-access')

def capture(page,name,width):OUT.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=True)

def review_only(v,monkeypatch):
    with v.sessions() as db:db.delete(db.get(Permission,v.op));db.get(SalesOrder,v.order).order_status='DRAFT';db.commit()
    for key in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,key,False)

@pytest.mark.parametrize('width',[412,1366])
def test_all_four_access_points_and_review_destination(reminder,monkeypatch,width):
    v=reminder;review_only(v,monkeypatch)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/sales-pipeline');expect(page.locator('.pl-card').first).to_be_visible()
        header=page.locator('.pl-header a[href="/crm/payment-reminders"]');expect(header).to_be_visible();capture(page,'pipeline-header',width)
        if width<700:page.locator('#mobile-menu').click()
        expect(page.locator('#sidebar a[href="/crm/payment-reminders"]')).to_be_visible();capture(page,'sidebar',width)
        if width<700:page.locator('#sidebar-scrim').click(position={'x':350,'y':20},force=True)
        page.goto('https://loyalty.test/crm/sales-pipeline?selected='+str(v.op));link=page.locator('#payment-reminder-context')
        expect(link).to_have_attribute('href','/crm/payment-reminders?opportunity='+str(v.op));link.scroll_into_view_if_needed();capture(page,'lead-details',width)
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation));expect(page.locator('#chat-name')).not_to_be_empty()
        if width<700:page.locator('#mobile-chat-plus').click()
        expect(page.locator('#payment-reminder-context')).to_be_visible();expect(page.locator('#payment-reminder-context')).to_have_attribute('aria-disabled','false')
        assert page.locator('#payment-reminder-context').evaluate('el=>el.previousElementSibling.id')=='create-order-button'
        capture(page,'inbox-actions',width)
        page.locator('#payment-reminder-context').click();page.wait_for_url('**/crm/payment-reminders?opportunity='+str(v.op))
        expect(page.locator('#pr-rows')).to_contain_text('UTILITY PERMISSION AND COMMITMENT REQUIRED');expect(page.locator('#pr-preview')).to_be_disabled()
        with v.sessions() as db:assert db.query(Operation).count()==db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
        assert not errors,errors
        assert not v.sends


def test_same_customer_order_edit_and_clear_selection_refresh_without_reload(reminder):
    v=reminder
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation));link=page.locator('#payment-reminder-context');expect(link).to_have_attribute('data-order',str(v.order))
        # Server state changes exactly as a canonical order link is removed/replaced.
        with v.sessions() as db:o=db.get(O,v.op);o.order_id=None;o.data={**o.data,'order_id':None};db.commit()
        page.evaluate("document.dispatchEvent(new CustomEvent('sales-order-saved',{detail:{order_id:1}}))")
        expect(link).not_to_have_attribute('data-order',str(v.order));expect(link).to_have_attribute('href','/crm/payment-reminders?opportunity='+str(v.op))
        with v.sessions() as db:o=db.get(O,v.op);o.order_id=v.order;o.data={**o.data,'order_id':v.order};db.commit()
        page.evaluate("window.dispatchEvent(new StorageEvent('storage',{key:'pixiepinks-order-context',newValue:'synthetic'}))")
        expect(link).to_have_attribute('data-order',str(v.order))
        page.evaluate("const r=document.getElementById('inbox');r.dataset.activeConversation='';r.dispatchEvent(new CustomEvent('inbox-conversation',{detail:{id:null}}))")
        expect(link).not_to_have_attribute('href','/crm/payment-reminders?opportunity='+str(v.op));expect(link).to_have_attribute('aria-disabled','true')
        assert not errors


def test_old_response_cannot_replace_new_customer_context(reminder):
    v=reminder
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation));link=page.locator('#payment-reminder-context');expect(link).to_have_attribute('aria-disabled','false')
        # Delay only the context fetch in page memory; no provider request occurs.
        page.evaluate("""window.originalFetch=fetch;window.pendingContexts=[];window.fetch=(url,opts)=>String(url).includes('/api/payment-reminders/context?')?new Promise(resolve=>pendingContexts.push(resolve)):originalFetch(url,opts);document.dispatchEvent(new Event('sales-order-saved'));""")
        page.wait_for_function('pendingContexts.length===1');expect(link).to_have_attribute('aria-disabled','true')
        page.evaluate("const r=document.getElementById('inbox');r.dataset.activeConversation='2';r.dispatchEvent(new CustomEvent('inbox-conversation',{detail:{id:2}}))")
        page.wait_for_function('pendingContexts.length===2')
        page.evaluate("pendingContexts[1](new Response(JSON.stringify({eligible:false,review_available:false}),{status:200}))")
        page.evaluate("pendingContexts[0](new Response(JSON.stringify({eligible:true,review_available:true,opportunity_id:999,url:'/crm/payment-reminders?opportunity=999'}),{status:200}))")
        expect(link).to_have_attribute('aria-disabled','true');assert not link.get_attribute('href')
        assert not errors


def test_actual_canonical_draft_edit_publishes_refresh_and_keeps_save_navigation(reminder):
    v=reminder
    with v.sessions() as db:db.get(SalesOrder,v.order).order_status='DRAFT';db.commit()
    with browser(v,1366) as (page,errors,calls):
        page.add_init_script("document.addEventListener('sales-order-saved',e=>sessionStorage.setItem('synthetic-save-event',JSON.stringify(e.detail)))")
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation)+'&edit_order='+str(v.order))
        expect(page.locator('#order-drawer')).to_be_visible();page.locator('#order-shipping').fill('125');page.locator('#save-order').click()
        page.wait_for_url('**/crm/sales-orders/'+str(v.order));assert page.evaluate("JSON.parse(sessionStorage.getItem('synthetic-save-event')).order_id")==v.order
        expect(page.locator('#payment-reminder-context')).to_have_attribute('href','/crm/payment-reminders?opportunity='+str(v.op))
        with v.sessions() as db:
            assert db.get(SalesOrder,v.order).shipping_total==125 and db.query(SalesOrder).count()==1
            assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
        assert not errors,errors


def test_actual_canonical_draft_creation_uses_selected_pipeline_identity(reminder,monkeypatch):
    import main
    v=reminder
    product={'id':'gid://shopify/Product/1','title':'Synthetic product','status':'ACTIVE','published':True,'variants':[{'id':'gid://shopify/ProductVariant/1','title':'Default Title','sku':'SYN1','price':'3500','available':True}]}
    monkeypatch.setattr(main,'search_products_for_inbox',lambda *a:{'products':[copy.deepcopy(product)],'has_more':False})
    with v.sessions() as db:
        o=db.get(O,v.op);o.order_id=None;o.data={**o.data,'order_id':None};db.get(SalesOrder,v.order).crm_conversation_id=None;db.commit()
    with browser(v,1366) as (page,errors,calls):
        page.add_init_script("document.addEventListener('sales-order-saved',e=>sessionStorage.setItem('synthetic-save-event',JSON.stringify(e.detail)))")
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation)+'&pipeline='+str(v.op)+'&pipeline_version=0')
        expect(page.locator('#payment-reminder-context')).to_have_attribute('aria-disabled','false')
        receiver=page.context.new_page();receiver.on('pageerror',lambda e:errors.append(str(e)));receiver.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation))
        expect(receiver.locator('#payment-reminder-context')).to_have_attribute('aria-disabled','false');receiver.evaluate('window.syntheticNoReload=true');receiver_url=receiver.url
        page.locator('#create-order-button').click()
        page.locator('#order-customer-search summary').click();page.locator('#order-loyalty-search').fill('Synthetic purchaser');page.wait_for_function('document.getElementById("order-loyalty-customer").options.length>1');page.locator('#order-loyalty-customer').select_option(str(v.customer));page.locator('#order-select-customer').click()
        page.locator('#order-add-product').click();page.locator('#order-product-results button').filter(has_text='Add').first.click();page.locator('#save-order').click();page.wait_for_url('**/crm/sales-orders/*')
        new_id=int(page.url.rsplit('/',1)[1]);assert new_id!=v.order and page.evaluate("JSON.parse(sessionStorage.getItem('synthetic-save-event')).order_id")==new_id
        expect(page.locator('#payment-reminder-context')).to_have_attribute('data-order',str(new_id))
        expect(receiver.locator('#payment-reminder-context')).to_have_attribute('data-order',str(new_id));assert receiver.url==receiver_url and receiver.evaluate('window.syntheticNoReload===true')
        with v.sessions() as db:
            o=db.get(O,v.op);assert o.order_id==new_id and db.get(SalesOrder,new_id).customer_id==v.customer and db.get(SalesOrder,new_id).crm_conversation_id==v.conversation
            assert db.get(SalesOrder,new_id).order_status=='DRAFT' and db.query(SalesPayment).count()==0
        assert not errors and not v.sends


def test_new_opportunity_deeplink_cannot_restore_previous_selection_preview_or_approval(reminder):
    from test_payment_reminder_flow import add_obligations
    v=reminder;other=add_obligations(v,1)[0]
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders?opportunity='+str(v.op));expect(page.locator('#pr-page')).to_contain_text('1 candidates')
        page.locator('#pr-preview').click();expect(page.locator('#pr-preview-body')).to_contain_text('Batch ');page.locator('#pr-approval input').check()
        page.goto('https://loyalty.test/crm/payment-reminders?opportunity='+str(other));expect(page.locator('#pr-page')).to_contain_text('1 candidates')
        page.locator('[data-tab=preview]').click();expect(page.locator('#pr-preview-body')).not_to_contain_text('Batch ')
        expect(page.locator('#pr-approval input')).not_to_be_checked();expect(page.locator('#pr-approval button')).to_be_disabled()
        assert not errors and not v.sends
