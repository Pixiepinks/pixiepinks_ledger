"""Render retained historical bicycle offers, with no live customer or Shopify IO."""
from copy import deepcopy
from decimal import Decimal
from datetime import datetime
from urllib.parse import urlsplit
import json
import os
import shutil
import pytest

from models import WhatsAppConversation as Conversation, WhatsAppConversationMessage as Message
from bicycle_shopping_models import BicycleShoppingMessage as Send
from test_bicycle_carousel import setup, receipt, quick_reply
from test_bicycle_shopping import shopper, paying, collecting, greasing, voices, inbox


def get_carousel(v):
    response = v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}')
    assert response.status_code == 200
    return next(m for m in response.json()['messages'] if m['source'] == 'question_carousel')


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_carousel_serializes_exact_retained_offers_and_scopes_receipt(shopper,monkeypatch):
    v=shopper;sends,products=setup(v,monkeypatch,bad={2:None,6:None})
    rid,provider,data=receipt(v)
    # Live catalogue price must not overwrite the historical sent price.
    products[1]['price']=Decimal('1.00')
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a,**k:pytest.fail('Preview must not query Shopify'))
    original=v.state()
    item=get_carousel(v)
    assert len(item['carousel']['cards'])==8
    assert item['carousel']['cards'][0]=={'title':'Bicycle 1 - 16 inch','variant':'Red',
        'price':'45000.00','currency':'LKR','image':'https://cdn.shopify.com/1.png',
        'url':'https://www.pixiepinks.shop/products/bicycle-1'}
    assert [c['title'] for c in item['carousel']['cards']]==[c['title'] for c in data['cards']]
    assert item['text'].startswith(item['carousel']['intro']) # preserved for search/copy
    payload=json.dumps(item)
    for private in [rid,provider,'gid://shopify','ppb:','consumed_indexes','variant_id']:
        assert private not in payload
    historical=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}?around_message_id={item["id"]}&limit=1').json()
    assert next(m for m in historical['messages'] if m['id']==item['id'])['carousel']==item['carousel']
    with v.sessions() as db:
        # Even a duplicate provider reference in another conversation cannot
        # disclose this conversation's retained cards.
        db.add(Message(phone_number=db.get(Conversation,v.ids[1]).phone_number,direction='outbound',
                       response_kind='question_carousel',whatsapp_message_id=provider,message_text='Unlinked carousel'))
        db.commit()
    other=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[1]}').json()
    assert all(m['carousel'] is None for m in other['messages'])
    assert v.state().version==original.version and len(sends)==1


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_carousel_preview_safe_links_single_survivor_and_missing_snapshot(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch,bad={i:None for i in range(2,11)})
    rid,_,_=receipt(v)
    assert len(get_carousel(v)['carousel']['cards'])==1
    with v.sessions() as db:
        row=db.get(Send,rid);d=deepcopy(row.data)
        d['cards'][0]['image']='https://user:password@cdn.shopify.com/1.png'
        d['cards'][0]['url']='https://not-pixiepinks.example/products/bicycle-1'
        row.data=d;db.commit()
    card=get_carousel(v)['carousel']['cards'][0]
    assert card['image'] is None and card['url'] is None and card['title']=='Bicycle 1 - 16 inch'
    with v.sessions() as db:
        row=db.get(Send,rid);d=deepcopy(row.data);d.pop('cards')
        row.data=d;db.commit()
    assert get_carousel(v)['carousel'] is None and 'Price: Rs.' in get_carousel(v)['text']


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_carousel_quote_compact_and_browser_scrolls_without_sending(shopper,monkeypatch):
    v=shopper;sends,_=setup(v,monkeypatch)
    rid,provider,_=receipt(v)
    # A real selection must still go to greasing and CRM displays a short quote.
    assert quick_reply(v,f'ppb:{rid}:4',provider).status_code==200;v.dispatch()
    carousel=get_carousel(v)
    all_messages=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}').json()['messages']
    inbound=next(m for m in all_messages if m['source']=='question_card_reply')
    assert inbound['reply_context']['type']=='carousel_selection'
    assert inbound['reply_context']['card_number']==5
    assert inbound['reply_context']['text']=='Bicycle 5 - 16 inch'
    assert inbound['reply_context']['preview_url']=='https://cdn.shopify.com/5.png'
    assert inbound['reply_context']['message_id']==carousel['id']
    assert 'Price:' not in inbound['reply_context']['text']
    state=v.state()

    api=pytest.importorskip('playwright.sync_api');chrome=os.environ.get('CRM_TEST_CHROMIUM') or shutil.which('chromium')
    if not chrome:pytest.skip('Chromium unavailable')
    from PIL import Image
    from io import BytesIO
    buffer=BytesIO();Image.new('RGB',(90,60),(103,170,225)).save(buffer,format='PNG');png=buffer.getvalue()
    def serve(route):
        url=urlsplit(route.request.url)
        if url.hostname=='cdn.shopify.com':
            route.fulfill(status=200,body=png,content_type='image/png');return
        if url.hostname!='inbox.test':
            route.fulfill(status=200,body='');return
        response=v.client.request(route.request.method,url.path+('?' +url.query if url.query else ''),
            content=route.request.post_data_buffer,headers={k:value for k,value in route.request.headers.items() if k.lower() in {'content-type','x-csrf-token','idempotency-key','x-history-query'}})
        route.fulfill(status=response.status_code,body=response.content,headers={k:value for k,value in response.headers.items() if k not in {'content-length','content-encoding','set-cookie'}})

    with api.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chrome,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1366,'height':768})
        page.add_init_script('window.setInterval=()=>0')
        page.route('**/*',serve)
        page.goto(f'https://inbox.test/crm/whatsapp?conversation={v.ids[0]}')
        wrap=page.locator(f'[data-message-id="{carousel["id"]}"]')
        api.expect(wrap.locator('.carousel-card')).to_have_count(10)
        api.expect(wrap.locator('.carousel-title').first).to_have_text('Bicycle 1 - 16 inch')
        assert wrap.locator('.carousel-card a').first.get_attribute('href')=='https://www.pixiepinks.shop/products/bicycle-1'
        assert '45,000' in wrap.locator('.carousel-price').first.inner_text()
        assert 'Price: Rs.' not in wrap.locator('.bubble').inner_text()
        quote=page.locator(f'[data-message-id="{inbound["id"]}"] .selected-bicycle-quote')
        api.expect(quote.locator('.selected-bicycle-name')).to_have_text('Bicycle 5 - 16 inch')
        api.expect(quote.locator('.selected-bicycle-details')).to_contain_text('45,000.00')
        assert quote.locator('img').get_attribute('src')=='https://cdn.shopify.com/5.png'
        assert quote.locator('strong').inner_text()=='Customer selected bicycle 5'
        rail=wrap.locator('.carousel-rail');wrap.scroll_into_view_if_needed()
        assert rail.evaluate('n=>n.scrollWidth>n.clientWidth')
        api.expect(wrap.get_by_role('button',name='Previous bicycle')).to_be_disabled()
        wrap.get_by_role('button',name='Next bicycle').click()
        page.wait_for_function('document.querySelector(".carousel-rail").scrollLeft > 100')
        assert rail.evaluate('n=>n.scrollLeft')>100
        page.wait_for_function('!document.querySelector(".carousel-controls button").disabled')
        wrap.get_by_role('button',name='Previous bicycle').click()
        page.wait_for_function('document.querySelector(".carousel-rail").scrollLeft < 2')
        page.wait_for_function('document.querySelector(".carousel-picture img")?.classList.contains("is-loaded")')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path='/tmp/crm-carousel-desktop.png')
        page.set_viewport_size({'width':390,'height':844})
        page.reload();api.expect(wrap.locator('.carousel-card')).to_have_count(10)
        wrap.scroll_into_view_if_needed()
        assert rail.evaluate('n=>n.scrollWidth>n.clientWidth')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        # Horizontal carousel gestures cannot begin the surrounding swipe-to-reply gesture.
        rail.evaluate("""el => {const touch=new Touch({identifier:1,target:el,clientX:200,clientY:100});el.dispatchEvent(new TouchEvent('touchstart',{touches:[touch],bubbles:true}));const move=new Touch({identifier:1,target:el,clientX:50,clientY:100});el.dispatchEvent(new TouchEvent('touchmove',{touches:[move],bubbles:true,cancelable:true}));el.dispatchEvent(new TouchEvent('touchend',{changedTouches:[move],bubbles:true}));}""")
        assert page.locator('#quoted-reply').is_hidden()
        page.screenshot(path='/tmp/crm-carousel-mobile.png')
        browser.close()
    assert v.state().version==state.version and len(sends)==1
