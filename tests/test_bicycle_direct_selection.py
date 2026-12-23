"""Signed webhook tests for image-card selection, without live customer sends."""
from datetime import datetime
from decimal import Decimal
import httpx
import pytest

import bicycle_shopping as shop
from bicycle_shopping_models import BicycleShoppingMessage as Send
from models import WhatsAppConversationMessage as Message
from settings import settings
import customer_questions as q
from test_bicycle_shopping import shopper, browsing
# Import the fixtures of the reusable synthetic customer flow.
from test_question_payment_followup import paying, collecting, greasing, voices, inbox


def card(v,index=0):
    with v.sessions() as db:
        row=db.query(Send).filter_by(kind='PRODUCT',state='SENT').order_by(Send.sequence).all()[index]
        return f'ppb:{row.id}:0',row.provider_id


def tap(v,index=0,**kwargs):
    button,provider=card(v,index)
    v.wire(button,provider,reply_type='button_reply',**kwargs)
    return v.dispatch()


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_photo_tap_selects_exact_variant_and_repeated_taps_are_safe(shopper):
    v=browsing(shopper)
    button,provider=card(v)
    assert v.card_buttons==[{'id':button,'title':'Select bicycle'}]
    v.wire(button,provider,reply_type='button_reply',mid='wamid.direct.once')
    v.dispatch();assert not v.state().data['lines']
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active'])
        assert row.kind=='GREASE'
        assert row.data['pending']['variant_id']=='gid://shopify/ProductVariant/101'
    v.wire(button,provider,reply_type='button_reply',mid='wamid.direct.twice')
    v.action('yes')
    assert len(v.state().data['lines'])==1
    v.wire(button,provider,reply_type='button_reply');v.dispatch()
    assert len(v.state().data['lines'])==1
    v.action('another');v.action('age');v.action('1')
    tap(v,1);v.action('no')
    assert [l['variant_id'] for l in v.state().data['lines']]==['gid://shopify/ProductVariant/101','gid://shopify/ProductVariant/201']


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_wrong_context_wrong_kind_and_old_group_rejected(shopper):
    v=browsing(shopper)
    button,provider=card(v)
    initial=v.state().version
    v.wire(button,'wamid.wrong',reply_type='button_reply')
    v.wire(button,provider,reply_type='list_reply')
    v.wire(button,provider,reply_type='button_reply',sender='94777777777')
    assert v.state().version==initial and not v.state().data['lines']
    v.action('age');v.action('1')
    version=v.state().version
    v.wire(button,provider,reply_type='button_reply')
    assert v.state().version==version and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_early_reply_waits_for_navigation_without_duplicate_sends(shopper):
    v=shopper;v.dispatch();v.pref(0)
    run=v.state().run
    v.wire(f'ppq:{run.token}:{run.step}:0')
    for _ in range(10):
        assert q.dispatch_one(v.sessions)
        with v.sessions() as db:
            if db.query(Send).filter_by(kind='PRODUCT',state='SENT').count():break
    assert v.state().run.status=='QUEUED'
    button,provider=card(v)
    v.wire(button,provider,reply_type='button_reply')
    assert v.state().data.get('deferred_product')
    v.dispatch()
    with v.sessions() as db:
        assert db.get(Send,v.state().data['active']).kind=='GREASE'
    assert not v.state().data.get('deferred_product') and len(v.cards)==1
    v.action('no');assert len(v.state().data['lines'])==1


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
@pytest.mark.parametrize('failure',['price','stock','delivery'])
def test_direct_selection_rechecks_price_stock_and_delivery(shopper,failure):
    v=browsing(shopper)
    button,provider=card(v)
    if failure=='price':v.products[1]['price']=Decimal('1.00')
    elif failure=='stock':v.products[1]['inventory_quantity']=0
    else:
        with v.sessions() as db:
            m=db.query(Message).filter_by(whatsapp_message_id=provider).one();m.send_status='failed';db.commit()
    v.wire(button,provider,reply_type='button_reply')
    assert v.state().run.status=='PAUSED' and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_disable_direct_flag_keeps_original_list_available(shopper,monkeypatch):
    v=browsing(shopper);monkeypatch.setattr(settings,'BICYCLE_FLOW_DIRECT_SELECTION_ENABLED',False)
    version=v.state().version
    tap(v);assert v.state().version==version
    v.action('select');v.action('0');v.action('no')
    assert len(v.state().data['lines'])==1


def test_flag_default_uses_original_image_and_list(shopper):
    v=browsing(shopper);assert v.card_buttons==[None]
    v.action('select');v.action('0');v.action('yes')
    assert len(v.state().data['lines'])==1


def test_image_header_and_reply_payload(monkeypatch):
    from whatsapp_service import send_whatsapp_image
    monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic')
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123')
    payloads=[]
    def post(url,**kw):
        payloads.append(kw['json'])
        return httpx.Response(200,json={'messages':[{'id':'wamid.synthetic'}]},request=httpx.Request('POST',url))
    monkeypatch.setattr('whatsapp_service.httpx.post',post)
    result=send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png','Bicycle\nPrice: Rs. 100',return_reason=True,
                               reply_button={'id':'ppb:'+('a'*32)+':0','title':'Select bicycle'})
    assert result==('SENT','wamid.synthetic','ACCEPTED')
    p=payloads[0]
    assert p['type']=='interactive' and p['interactive']['header']['image']['link']=='https://cdn.shopify.com/a.png'
    assert p['interactive']['action']['buttons'][0]['reply']['title']=='Select bicycle'


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_direct_selection_reuses_existing_checkout_and_freezes_cards(shopper):
    from test_bicycle_shopping import delivery_review
    v=browsing(shopper);tap(v);v.action('yes')
    v.action('checkout');delivery_review(v)
    v.pref(0)
    s=v.state();answer=s.run.answers[s.run.definition['steps'][s.run.step]['key']]
    assert s.data['mode']=='FROZEN' and answer['delivery_details']['status']=='CONFIRMED'
    assert answer['cart_lines'][0]['variant_id']=='gid://shopify/ProductVariant/101'
    button,provider=card(v);version=s.version
    v.wire(button,provider,reply_type='button_reply')
    assert v.state().version==version


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_early_tap_multiple_cards_then_second_card(shopper,monkeypatch):
    from test_bicycle_shopping_dispatch import batch
    v=shopper;batch(v,monkeypatch);v.dispatch();v.pref(0)
    run=v.state().run;v.wire(f'ppq:{run.token}:{run.step}:0')
    while not v.cards:assert q.dispatch_one(v.sessions)
    button,provider=card(v)
    v.wire(button,provider,reply_type='button_reply')
    v.dispatch()
    assert len(v.cards)==10
    v.action('no')
    tap(v,1);v.action('yes')
    assert [l['variant_id'] for l in v.state().data['lines']]==['gid://shopify/ProductVariant/101','gid://shopify/ProductVariant/201']


@pytest.mark.parametrize('shopper',[{'direct':True,'legacy':True}],indirect=True)
def test_legacy_localized_selection_label(shopper):
    v=browsing(shopper)
    assert v.card_buttons[0]['title']=='තෝරන්න'


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_old_card_cannot_restart_after_staff_takeover(shopper):
    from bicycle_flow_reliability import staff_takeover
    from models import WhatsAppConversation
    v=browsing(shopper)
    with v.sessions() as db:
        c=db.get(WhatsAppConversation,v.ids[0]);assert staff_takeover(db,c,'quick-admin');db.commit()
    tap(v)
    assert v.state().run.status=='PAUSED' and not v.state().data['lines']
