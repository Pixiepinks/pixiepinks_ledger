"""Real Chromium with synthetic Inbox records; providers remain mocked."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from playwright.sync_api import expect
from models import Customer,SalesOrder,SalesPayment,JournalEntry,WhatsAppConversation as C,User
from sales_pipeline_models import SalesOpportunity as O
from test_whatsapp_quick_messages import inbox
from test_loyalty_browser import browser

@pytest.fixture
def calc(inbox):
    client,sessions,ids,sends,login,csrf=inbox
    return SimpleNamespace(client=client,sessions=sessions,ids=ids,sends=sends,login=login)


def open_calc(page,v,width=1366):
    page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]))
    expect(page.locator('#chat')).to_be_visible()
    expect(page.locator('#chat-name')).not_to_have_text('')
    if width<=700:page.locator('#mobile-chat-plus').click()
    page.locator('#calculator-open').click()
    expect(page.locator('#smart-calculator')).to_be_visible()
    expect(page.locator('#calc-insert-result')).to_be_enabled()


def arithmetic(page,text='10000+10%'):
    page.locator('#smart-calculator').focus()
    page.keyboard.type(text)
    page.keyboard.press('Enter')


def sales_mode(page):
    page.locator('[data-calc-mode=sales]').click()
    line=page.locator('.calc-line').first
    line.get_by_label('Product name (optional)').fill('Synthetic Bicycle')
    line.get_by_label('Unit selling price',exact=True).fill('60450')
    line.get_by_label('Line discount',exact=True).fill('13350')
    page.locator('#calc-free').check();page.locator('#calc-advance').fill('10000')
    return line

@pytest.mark.parametrize('width,height',[(1920,1000),(1366,900),(768,900),(412,860),(360,740),(860,412)])
def test_layout_sales_drafts_history_and_stability(calc,width,height):
    v=calc;folder=Path('docs/images/smart-calculator');folder.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height})
        open_calc(page,v,width)
        if width==1366:
            page.locator('#calc-close').click();page.screenshot(path=str(folder/'composer-toolbar.png'),full_page=True);page.locator('#calculator-open').click()
        page.screenshot(path=str(folder/f'{width}x{height}-standard.png'),full_page=True)
        arithmetic(page)
        expect(page.locator('#calc-result')).to_have_text('11,000')
        page.locator('#calc-insert-result').click();expect(page.locator('#message-input')).to_have_value('11,000')
        assert not v.sends
        line=sales_mode(page)
        expect(page.locator('#calc-summary')).to_contain_text('47,100.00')
        expect(page.locator('#calc-summary')).to_contain_text('37,100.00')
        page.screenshot(path=str(folder/f'{width}x{height}-sales.png'),full_page=True)
        page.locator('#calc-add').click()
        second=page.locator('.calc-line').nth(1);second.get_by_label('Product name (optional)').fill('Synthetic Gift');second.get_by_label('Unit selling price',exact=True).fill('1000');second.get_by_label('Quantity',exact=True).fill('2')
        page.screenshot(path=str(folder/f'{width}x{height}-multiple.png'),full_page=True)
        if width==1366:
            page.locator('#calc-sales details summary').click();page.locator('#calc-quotation').scroll_into_view_if_needed();page.screenshot(path=str(folder/'multiple-product-quotation.png'),full_page=True);page.locator('#calc-sales details summary').click()
        page.locator('#calc-save-sales').click()
        if width>700:
            page.locator('#message-input').fill('Hello, customer. ');page.locator('#message-input').evaluate('e=>e.setSelectionRange(7,7)')
        else:
            page.locator('#message-input').fill('Hello ')
        before=page.locator('#message-input').input_value()
        page.locator('#calc-insert-quote').click()
        expect(page.locator('#calc-status')).to_contain_text('Nothing was sent')
        draft=page.locator('#message-input').input_value();assert 'PixiePinks Price Quotation' in draft
        if width>700:assert draft.startswith(before[:7]) and draft.endswith(before[7:])
        else:assert draft.startswith(before)
        page.screenshot(path=str(folder/f'{width}x{height}-inserted.png'),full_page=True)
        page.locator('#calc-history summary').click();expect(page.locator('#calc-history-list')).to_contain_text('sales');page.screenshot(path=str(folder/f'{width}x{height}-history.png'),full_page=True)
        raw=page.evaluate('localStorage.getItem("pixiepinks-calculator:v1:"+document.getElementById("inbox").dataset.userId)')
        assert 'Synthetic Bicycle' not in raw and 'Synthetic Gift' not in raw and 'Hello' not in raw
        page.locator('#calc-minimize').click();expect(page.locator('#calc-body')).to_be_hidden();page.screenshot(path=str(folder/f'{width}x{height}-minimized.png'),full_page=True)
        page.locator('#calc-restore').click();expect(page.locator('#calc-body')).to_be_visible()
        # Conversation remains usable and values persist through real switching.
        page.locator('#calc-close').click()
        if width<=700:page.locator('#back-list').click()
        page.locator('[data-conversation-id="'+str(v.ids[1])+'"]').click()
        expect(page.locator('#chat-name')).to_contain_text('Quick customer 2')
        if width<=700:page.locator('#mobile-chat-plus').click()
        page.locator('#calculator-open').click();expect(page.locator('#calc-sales')).to_be_visible();expect(page.locator('#calc-summary')).to_contain_text('49,100.00')
        assert page.locator('#message-input').input_value()==''
        page.screenshot(path=str(folder/f'{width}x{height}-switched.png'),full_page=True)
        handle=page.locator('#smart-calculator').element_handle()
        data=v.client.get('/crm/whatsapp/api/conversations/'+str(v.ids[1])).json()
        page.evaluate('d=>document.getElementById("inbox").dispatchEvent(new CustomEvent("inbox-conversation-data",{detail:{id:d.conversation.id,conversation:d.conversation}}))',data)
        assert page.locator('#smart-calculator').evaluate('(e,old)=>e===old',handle)
        rect=page.locator('#smart-calculator').bounding_box();assert rect['x']>=0 and rect['y']>=0 and rect['x']+rect['width']<=width+1 and rect['y']+rect['height']<=height+1
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not any(m=='POST' and not p.endswith('/read') for m,p in calls),calls
        assert not errors,errors
    assert not v.sends
    with v.sessions() as db:assert db.query(SalesOrder).count()==db.query(SalesPayment).count()==db.query(JournalEntry).count()==db.query(O).count()==0


def test_drag_keyboard_clipboard_and_mode_restore(calc):
    with browser(calc,1366) as (page,errors,calls):
        open_calc(page,calc)
        page.evaluate('Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>window.copiedValue=text}})')
        arithmetic(page,'0.1+0.2');expect(page.locator('#calc-result')).to_have_text('0.3');page.locator('#calc-copy-result').click();expect(page.locator('#calc-status')).to_contain_text('Copied');assert page.evaluate('window.copiedValue')=='0.3'
        box=page.locator('#calc-drag').bounding_box();page.mouse.move(box['x']+70,box['y']+20);page.mouse.down();page.mouse.move(-200,-200,steps=4);page.mouse.up()
        rect=page.locator('#smart-calculator').bounding_box();assert rect['x']>=0 and rect['y']>=0
        page.locator('[data-calc-mode=sales]').click();page.locator('#calc-discount').fill('5');page.locator('[data-calc-mode=standard]').click();expect(page.locator('#calc-result')).to_have_text('0.3')
        page.locator('#smart-calculator').focus();page.keyboard.press('Escape');expect(page.locator('#smart-calculator')).to_be_hidden()
        page.locator('#message-input').fill('draft12');page.locator('#message-input').press('Backspace');expect(page.locator('#message-input')).to_have_value('draft1')
        page.keyboard.press('Control+Shift+K');expect(page.locator('#smart-calculator')).to_be_visible();expect(page.locator('#calc-result')).to_have_text('0.3')
        page.locator('[data-calc-mode=sales]').click();expect(page.locator('#calc-discount')).to_have_value('5')
        page.reload();page.locator('#calculator-open').click();expect(page.locator('#calc-sales')).to_be_visible();expect(page.locator('#calc-discount')).to_have_value('0')
        assert not errors


def test_stale_insertion_and_permissions_cannot_touch_drafts(calc):
    v=calc
    with browser(v) as (page,errors,calls):
        open_calc(page,v)
        pending=[];page.route('**/api/conversations/*?limit=1',lambda r:pending.append(r))
        page.locator('#message-input').fill('Existing draft')
        page.locator('#calc-insert-result').click()
        page.locator('[data-conversation-id="'+str(v.ids[1])+'"]').click();expect(page.locator('#chat-name')).to_contain_text('Quick customer 2')
        response=v.client.get('/crm/whatsapp/api/conversations/'+str(v.ids[0]));pending[0].fulfill(status=200,content_type='application/json',body=response.text)
        expect(page.locator('#calc-status')).to_contain_text('changed')
        expect(page.locator('#message-input')).to_have_value('')
        assert not v.sends and not errors


def test_logout_and_cross_account_storage_isolation(calc):
    v=calc
    with browser(v) as (page,errors,calls):
        open_calc(page,v);arithmetic(page,'8+2')
        sales_mode(page)
        page.evaluate('localStorage.setItem("test-old-user",document.getElementById("inbox").dataset.userId)')
        # Fake-domain browser routing does not intercept the redirected /login.
        # Execute the real logout and serve its login landing document locally.
        def logout_landing(route):
            response=v.client.get('/logout',follow_redirects=False);assert response.status_code==303
            login=v.client.get('/login');route.fulfill(status=200,content_type='text/html',body=login.text)
        page.route('**/logout',logout_landing)
        with page.expect_navigation(wait_until='domcontentloaded'):
            page.evaluate('document.querySelector("a[href=\'/logout\']").click()')
        v.login('quick-agent');page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[1]));page.locator('#calculator-open').click()
        expect(page.locator('#calc-result')).to_have_text('0');page.locator('#calc-history summary').click();expect(page.locator('#calc-history-list')).to_contain_text('No saved calculations')
        assert page.locator('.calc-line input').first.input_value()==''
        assert not errors


@pytest.mark.parametrize('failure',['403','500','invalid-json'])
def test_insert_failure_preserves_draft_and_does_not_send(calc,failure):
    with browser(calc) as (page,errors,calls):
        open_calc(page,calc);page.locator('#message-input').fill('Untouched draft')
        def fail(route):
            if failure=='invalid-json':route.fulfill(status=200,content_type='text/html',body='<html>Unavailable</html>')
            else:route.fulfill(status=int(failure),content_type='application/json',body='{"detail":"Unavailable"}')
        page.route('**/api/conversations/*?limit=1',fail)
        page.locator('#calc-insert-result').click();expect(page.locator('#calc-status')).to_contain_text('inserted')
        expect(page.locator('#message-input')).to_have_value('Untouched draft')
        assert not calc.sends and not errors


def test_changed_draft_length_limit_and_safe_append_fallback(calc):
    v=calc
    with browser(v) as (page,errors,calls):
        open_calc(page,v);page.locator('#message-input').fill('Draft')
        held=[];pattern='**/api/conversations/*?limit=1';page.route(pattern,lambda r:held.append(r))
        page.locator('#calc-insert-result').click();page.locator('#message-input').fill('New draft')
        data=v.client.get('/crm/whatsapp/api/conversations/'+str(v.ids[0])).json();held[0].fulfill(status=200,content_type='application/json',body=json.dumps(data))
        expect(page.locator('#calc-status')).to_contain_text('draft changed');expect(page.locator('#message-input')).to_have_value('New draft')
        page.unroute(pattern)
        page.locator('#message-input').evaluate('e=>{e.setRangeText=undefined;e.setSelectionRange(0,e.value.length)}')
        page.locator('#calc-insert-result').click();expect(page.locator('#message-input')).to_have_value('New draft0')
        sales_mode(page);page.locator('#message-input').fill('x'*1990)
        page.locator('#calc-insert-quote').click();expect(page.locator('#calc-status')).to_contain_text('message limit');expect(page.locator('#message-input')).to_have_value('x'*1990)
        assert not calc.sends and not errors


def test_readonly_share_and_no_conversation_disable_insertion(calc):
    from models import ConversationShare
    v=calc
    with v.sessions() as db:
        uid=db.query(User.id).filter_by(username='quick-agent').scalar();admin=db.query(User.id).filter_by(username='quick-admin').scalar();db.add(ConversationShare(conversation_id=v.ids[0],user_id=uid,can_reply=False,granted_by=admin));db.commit()
    v.login('quick-agent')
    with browser(v) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp');page.keyboard.press('Control+Shift+K');expect(page.locator('#smart-calculator')).to_be_visible();expect(page.locator('#calc-insert-result')).to_be_disabled()
        page.locator('#calc-close').click();page.locator('[data-conversation-id="'+str(v.ids[0])+'"]').click();expect(page.locator('#chat-name')).to_contain_text('Quick customer 1')
        page.keyboard.press('Control+Shift+K');expect(page.locator('#calc-insert-result')).to_be_disabled();arithmetic(page,'2+3');expect(page.locator('#calc-result')).to_have_text('5')
        assert not calc.sends and not errors


def test_history_restore_overpayment_and_storage_account_reset(calc):
    with browser(calc) as (page,errors,calls):
        open_calc(page,calc);sales_mode(page);page.locator('#calc-advance').fill('50000');expect(page.locator('#calc-overpayment')).to_contain_text('2,900.00')
        page.locator('#calc-save-sales').click();page.locator('#calc-clear-sales').click();expect(page.locator('#calc-summary')).to_contain_text('LKR 0.00')
        page.locator('#calc-history summary').click();page.locator('#calc-history-list button').filter(has_text='Restore').first.click()
        expect(page.locator('#calc-summary')).to_contain_text('47,100.00');assert page.locator('.calc-line input').first.input_value()==''
        page.evaluate('window.dispatchEvent(new StorageEvent("storage",{key:"pixiepinks-calculator:active-staff",newValue:"another-staff"}))')
        expect(page.locator('#smart-calculator')).to_be_hidden();expect(page.locator('#calc-result')).to_have_text('0');assert page.locator('.calc-line').count()==0
        assert not errors


def test_storage_quota_failure_is_visible_without_losing_calculations(calc):
    with browser(calc) as (page,errors,calls):
        open_calc(page,calc)
        page.evaluate('()=>{Storage.prototype.setItem=function(){throw new DOMException("Synthetic quota","QuotaExceededError")}}')
        arithmetic(page,'2+3');expect(page.locator('#calc-result')).to_have_text('5');expect(page.locator('#calc-status')).to_contain_text('not saved')
        sales_mode(page);page.locator('#calc-save-sales').click();expect(page.locator('#calc-status')).to_contain_text('not saved')
        page.locator('#calc-history summary').click();page.locator('#calc-clear-history').click();expect(page.locator('#calc-status')).to_contain_text('could not be cleared')
        assert not errors


def test_open_recovers_a_missed_initial_conversation_snapshot(calc):
    with browser(calc) as (page,errors,calls):
        open_calc(page,calc)
        page.evaluate('document.getElementById("inbox").dispatchEvent(new CustomEvent("inbox-conversation",{detail:{id:Number(document.getElementById("inbox").dataset.activeConversation)}}))')
        expect(page.locator('#calc-insert-result')).to_be_disabled();page.locator('#calc-close').click();before=len(calls)
        page.locator('#calculator-open').click();expect(page.locator('#calc-insert-result')).to_be_enabled()
        assert any(m=='GET' and p=='/crm/whatsapp/api/conversations/'+str(calc.ids[0]) for m,p in calls[before:])
        assert not calc.sends and not errors


def test_open_and_minimized_state_survive_real_conversation_switching(calc):
    with browser(calc,1366) as (page,errors,calls):
        open_calc(page,calc);arithmetic(page,'10+2')
        page.locator('[data-conversation-id="'+str(calc.ids[1])+'"]').click();expect(page.locator('#chat-name')).to_contain_text('Quick customer 2');expect(page.locator('#smart-calculator')).to_be_visible();expect(page.locator('#calc-result')).to_have_text('12')
        page.locator('#calc-minimize').click();page.locator('[data-conversation-id="'+str(calc.ids[0])+'"]').click();expect(page.locator('#chat-name')).to_contain_text('Quick customer 1');expect(page.locator('#calc-body')).to_be_hidden();expect(page.locator('#smart-calculator')).to_be_visible()
        page.locator('#calc-restore').click();expect(page.locator('#calc-result')).to_have_text('12');expect(page.locator('#message-input')).to_have_value('');assert not calc.sends and not errors


def test_orientation_keyboard_height_and_hidden_mobile_chat(calc):
    with browser(calc,412) as (page,errors,calls):
        page.set_viewport_size({'width':412,'height':860});open_calc(page,calc,412);arithmetic(page,'5+6')
        for w,h in [(860,412),(360,480),(412,860)]:
            page.set_viewport_size({'width':w,'height':h});page.wait_for_timeout(80)
            box=page.locator('#smart-calculator').bounding_box();assert box['x']>=0 and box['y']>=0 and box['x']+box['width']<=w+1 and box['y']+box['height']<=h+1
            assert box['height']<h*.75;expect(page.locator('#calc-result')).to_have_text('11')
        page.locator('#back-list').click();expect(page.locator('#smart-calculator')).to_be_visible();expect(page.locator('#calc-insert-result')).to_be_disabled();assert not errors
