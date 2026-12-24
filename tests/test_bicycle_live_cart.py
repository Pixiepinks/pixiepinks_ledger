"""Live cart snapshot and staff-approved continuation; all transport synthetic."""
from copy import deepcopy
from datetime import datetime,timedelta
from decimal import Decimal
from urllib.parse import urlsplit
import os,shutil
import pytest

import customer_questions as q
from settings import settings
from bicycle_shopping_models import BicycleShoppingMessage as Send
from models import WhatsAppConversation as C, WhatsAppConversationMessage as Message, SalesOrder, User
from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox,browsing,add
from bicycle_live_cart import PHOTO,PROMPT


def cart(v,cid=None):
    r=v.client.get(f'/crm/whatsapp/api/conversations/{cid or v.ids[0]}')
    assert r.status_code==200,r.text
    return r.json()['live_bicycle_cart']


def payload(c,action='summary'):
    return {**{k:c[k] for k in ['run_id','run_version','cart_version','digest']},'action':action}


def submit(v,c,action='summary',headers=None):
    return v.client.post(f'/crm/whatsapp/api/conversations/{v.ids[0]}/live-bicycle-cart',json=payload(c,action),
                         headers={'X-CSRF-Token':v.csrf} if headers is None else headers)


def active(v):
    with v.sessions() as db:return db.get(Send,v.state().data['active']).kind


def enabled(monkeypatch):
    monkeypatch.setattr(settings,'BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED',True)


def two(v):
    v=add(browsing(v));v.action('another');v.action('age');v.action('1');add(v,'no')
    return v


def test_live_cart_pending_and_totals_update_read_only(shopper,monkeypatch):
    enabled(monkeypatch);v=browsing(shopper)
    c=cart(v);assert c['status']=='BROWSING' and c['total']=='0.00' and not c['can_send']
    v.action('select');v.action('0')
    c=cart(v);assert c['status']=='AWAITING_GREASING' and c['pending']['title']=='Bicycle 1 - 16 inch' and not c['items'] and c['total']=='0.00'
    v.action('yes');c=cart(v);assert c['status']=='CHECKOUT_PENDING' and c['can_send']
    assert c['items'][0]['qty']==1 and Decimal(c['total'])==Decimal(c['subtotal'])+Decimal(c['greasing_total'])
    assert c['greasing_total']=='1800.00'
    state=v.state();count=len(v.cards)
    for _ in range(2):assert cart(v)==c
    assert v.state().version==state.version and len(v.cards)==count
    v.action('cart');v.action('0');v.action('quantity');v.action('2')
    c=cart(v);assert c['items'][0]['qty']==2 and c['greasing_total']=='3600.00' and c['total']=='93600.00'
    assert cart(v,v.ids[1]) is None


def test_staff_summary_queue_photos_and_checkout_without_order(shopper,monkeypatch):
    enabled(monkeypatch);v=two(shopper);c=cart(v)
    assert len(c['items'])==2 and c['total']=='91800.00' and c['can_send']
    assert len(c['preview']['photos'])==2 and '91,800.00' in c['preview']['body']
    before=len(v.cards);state=v.state()
    assert submit(v,c,headers={}).status_code==403
    assert submit(v,c).json()=={'status':'QUEUED'}
    assert len(v.cards)==before and cart(v)['status']=='SUMMARY_QUEUED'
    # Repeated UI click and stale preview are rejected, with no duplicate sends.
    assert submit(v,c).status_code==409
    v.dispatch();assert active(v)==PROMPT and len(v.cards)==before+2
    assert all(x is None for x in v.card_buttons[-2:])
    assert [x[2] for x in v.cards[-2:]]==[x['body'] for x in c['preview']['photos']]
    assert cart(v)['status']=='SUMMARY_SENT' and not cart(v)['can_send']
    history=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}').json()['messages']
    assert history[-1]['interactive_buttons']==[r[1] for r in c['preview']['rows']]
    with v.sessions() as db:
        assert db.query(Send).filter_by(kind=PHOTO,state='SENT').count()==2
        assert db.query(Send).filter_by(kind=PROMPT,state='SENT').count()==1
        assert db.query(Message).filter_by(response_kind='staff_cart_photo').count()==2
        assert db.query(SalesOrder).count()==0
        row=db.get(Send,v.state().data['active'])
        assert [r[0] for r in row.data['rows']]==['checkout','change','help']
        assert row.data['body']==c['preview']['body']
    v.action('checkout')
    assert v.state().data['mode']=='CHECKOUT' and len(v.state().data['lines'])==2
    assert v.state().data['preferences']==state.data['preferences']
    with v.sessions() as db:assert db.query(SalesOrder).count()==0
    assert cart(v)['status']=='CHECKOUT_IN_PROGRESS'


@pytest.mark.parametrize('choice,expected',[('change','CART'),('help','PAUSED')])
def test_customer_can_change_cart_or_request_staff_without_restart(shopper,monkeypatch,choice,expected):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v);before=deepcopy(v.state().data['lines'])
    assert submit(v,c).status_code==200;v.dispatch();v.action(choice)
    if expected=='PAUSED':assert v.state().run.status=='PAUSED'
    else:assert active(v)==expected
    assert v.state().data['lines']==before
    with v.sessions() as db:assert db.query(SalesOrder).count()==0


def test_closed_window_stale_preview_and_feature_flag(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v)
    v.action('cart');assert submit(v,c).status_code==409
    current=cart(v)
    with v.sessions() as db:
        db.get(C,v.ids[0]).last_customer_message_at=datetime.utcnow()-timedelta(hours=25)
        db.commit()
    assert not cart(v)['can_send'] and 'closed' in cart(v)['send_reason']
    assert submit(v,current).status_code==409
    monkeypatch.setattr(settings,'BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED',False)
    assert not cart(v)['can_send'] and 'not enabled' in cart(v)['send_reason']


def test_flag_disarmed_after_queue_stops_send_and_preserves_cart(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v);before=len(v.cards)
    assert submit(v,c).status_code==200
    monkeypatch.setattr(settings,'BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED',False)
    v.dispatch();assert len(v.cards)==before
    assert v.state().run.status=='PAUSED' and len(v.state().data['lines'])==1


def test_staff_assistance_explicitly_pauses_without_customer_message(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v);before=len(v.cards)
    assert c['can_assist'] and submit(v,c,'assistance').json()=={'status':'PAUSED'}
    assert cart(v)['status']=='PAUSED' and not cart(v)['can_send']
    assert len(v.cards)==before and len(v.state().data['lines'])==1


def test_owner_and_read_only_shared_permissions(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper))
    from models import ConversationShare
    with v.sessions() as db:
        user=db.query(User).filter_by(username='quick-agent').one()
        db.add(ConversationShare(conversation_id=v.ids[0],user_id=user.id,can_reply=False,granted_by=db.query(User).filter_by(username='quick-admin').one().id))
        db.commit()
    v.csrf=v.login('quick-agent')
    c=cart(v);assert c and not c['can_send'] and not c['can_assist']
    assert submit(v,c).status_code==403


def test_browser_cart_preview_and_explicit_confirmation(shopper,monkeypatch):
    enabled(monkeypatch);v=two(shopper)
    api=pytest.importorskip('playwright.sync_api');chrome=os.environ.get('CRM_TEST_CHROMIUM') or shutil.which('chromium')
    if not chrome:pytest.skip('Chromium unavailable')
    before=len(v.cards);posts=[]
    from PIL import Image
    from io import BytesIO
    buffer=BytesIO();Image.new('RGB',(80,60),(103,170,225)).save(buffer,format='PNG');png=buffer.getvalue()
    def serve(route):
        url=urlsplit(route.request.url)
        if url.hostname=='cdn.shopify.com':
            route.fulfill(status=200,body=png,content_type='image/png');return
        if url.hostname!='inbox.test':
            route.fulfill(status=200,body='');return
        if route.request.method=='POST' and url.path.endswith('/live-bicycle-cart'):posts.append(route.request.post_data_json)
        response=v.client.request(route.request.method,url.path+('?' +url.query if url.query else ''),
            content=route.request.post_data_buffer,headers={k:value for k,value in route.request.headers.items() if k.lower() in {'content-type','x-csrf-token','idempotency-key','x-history-query'}})
        route.fulfill(status=response.status_code,body=response.content,headers={k:value for k,value in response.headers.items() if k not in {'content-length','content-encoding','set-cookie'}})
    with api.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chrome,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1366,'height':768});page.add_init_script('window.setInterval=()=>0')
        page.route('**/*',serve);page.goto(f'https://inbox.test/crm/whatsapp?conversation={v.ids[0]}')
        panel=page.locator('#live-bicycle-cart');api.expect(panel).to_be_visible()
        api.expect(panel.locator('#live-cart-state')).to_have_text('Checkout pending')
        api.expect(panel.locator('#live-cart-items .live-cart-line')).to_have_count(2)
        api.expect(panel.locator('#live-cart-total')).to_contain_text('91,800.00')
        # Accessibility regression: button was clickable but white on white
        # because the existing .details-panel button rule reset its styles.
        primary=panel.get_by_role('button',name='Send Cart Summary')
        api.expect(primary).to_be_visible();api.expect(primary).to_be_enabled()
        colors=primary.evaluate("el=>{const s=getComputedStyle(el);return [s.color,s.backgroundColor,s.borderTopWidth,s.borderTopStyle]}")
        assert colors==['rgb(255, 255, 255)','rgb(183, 25, 94)','1px','solid']
        for label in ['View Cart','Request Staff Assistance']:
            secondary=panel.get_by_role('button',name=label)
            api.expect(secondary).to_be_visible()
            assert secondary.evaluate("el=>getComputedStyle(el).borderTopStyle")=='solid'
        page.screenshot(path='/tmp/live-cart-buttons-visible.png')
        primary.click()
        dialog=page.locator('#live-cart-dialog');api.expect(dialog).to_be_visible()
        api.expect(dialog.locator('.live-cart-message-preview')).to_have_count(2)
        api.expect(dialog.locator('.live-cart-option-preview')).to_have_count(3)
        page.wait_for_function('Array.from(document.querySelectorAll("#live-cart-dialog-content .live-cart-photo img")).length === 2 && Array.from(document.querySelectorAll("#live-cart-dialog-content .live-cart-photo img")).every(i=>i.complete && i.naturalWidth>0)')
        assert not posts and len(v.cards)==before
        dialog.get_by_role('button',name='Confirm and send').click()
        api.expect(dialog.locator('#live-cart-dialog-feedback')).to_contain_text('Summary queued.')
        assert len(posts)==1 and len(v.cards)==before
        api.expect(primary).to_be_disabled()
        assert primary.evaluate("el=>{const s=getComputedStyle(el);return [s.color,s.backgroundColor]}")==['rgb(89, 101, 121)','rgb(242, 244, 247)']
        page.screenshot(path='/tmp/live-cart-preview.png')
        browser.close()
    assert v.state().run.status=='QUEUED'


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_sinhala_summary_preview_and_actions_match_actual_labels(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v)
    assert c['preview']['language']=='si'
    assert [r[1] for r in c['preview']['rows']]==['ඇණවුම සම්පූර්ණ කරන්න','තේරීම් වෙනස් කරන්න','කාර්යමණ්ඩලය සමඟ චැට්']
    assert all(len(r[1])<=24 for r in c['preview']['rows'])
    assert 'මුළු මුදල' in c['preview']['body'] and 'ග්‍රීස් සේවාව' in c['preview']['photos'][0]['body']
    assert submit(v,c).status_code==200;v.dispatch()
    with v.sessions() as db:
        r=db.get(Send,v.state().data['active']);assert r.data['rows']==c['preview']['rows']


def test_staff_access_revoked_after_confirmation_prevents_delivery(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v);before=len(v.cards)
    assert submit(v,c).status_code==200
    with v.sessions() as db:
        db.query(User).filter_by(username='quick-admin').one().is_active=False;db.commit()
    v.dispatch()
    assert len(v.cards)==before and v.state().run.status=='PAUSED'
    assert len(v.state().data['lines'])==1


def test_uncertain_photo_send_cannot_be_replayed_or_complete_order(shopper,monkeypatch):
    enabled(monkeypatch);v=add(browsing(shopper));c=cart(v)
    attempts=[]
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',lambda *a,**kw:attempts.append(a) or ('UNKNOWN',None,'TRANSPORT_UNCERTAIN'))
    assert submit(v,c).status_code==200;v.dispatch()
    assert len(attempts)==1 and v.state().run.status=='UNCERTAIN' and len(v.state().data['lines'])==1
    assert not q.dispatch_one(v.sessions) and len(attempts)==1
    with v.sessions() as db:assert db.query(SalesOrder).count()==0
