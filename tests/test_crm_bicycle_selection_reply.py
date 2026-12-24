"""Exact product quotes for signed carousel selections, including old history."""
from copy import deepcopy
import json
import pytest

from models import CustomerQuestionEvent as Event, WhatsAppConversation as Conversation, WhatsAppConversationMessage as Message
from bicycle_shopping_models import BicycleShoppingMessage as Send
from test_bicycle_carousel import setup, receipt, quick_reply
from test_bicycle_shopping import shopper, paying, collecting, greasing, voices, inbox
from whatsapp_carousel_selection import TAP


def reply(v, mid):
    with v.sessions() as db:
        row=db.query(Message).filter_by(whatsapp_message_id=mid).one()
        cid=db.query(Conversation.id).filter_by(phone_number=row.phone_number).scalar()
        id=row.id
    response=v.client.get(f'/crm/whatsapp/api/conversations/{cid}?around_message_id={id}&limit=1')
    assert response.status_code==200
    return next(m for m in response.json()['messages'] if m['id']==id)


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
@pytest.mark.parametrize('context',['parent','specific','absent'])
def test_signed_tap_exact_quote_and_no_new_order(shopper,monkeypatch,context):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v)
    received={'parent':provider,'specific':'wamid.card-specific','absent':None}[context]
    mid='wamid.selected.bike'
    assert quick_reply(v,f'ppb:{rid}:6',received,mid=mid).status_code==200
    v.dispatch()
    item=reply(v,mid);quote=item['reply_context']
    assert item['text']=='තෝරන්න'
    assert quote['type']=='carousel_selection' and quote['card_number']==7
    assert quote['text']=='Bicycle 7 - 16 inch' and quote['preview_url']=='https://cdn.shopify.com/7.png'
    assert quote['variant']=='Red' and quote['price']=='45000.00'
    assert not v.state().data['lines']
    assert rid not in json.dumps(item) and 'ppb:' not in json.dumps(item)
    assert quick_reply(v,f'ppb:{rid}:6',received,mid=mid).status_code==200
    with v.sessions() as db:assert db.query(Event).filter_by(action=TAP).count()==1
    v.action('no')
    assert v.state().data['lines'][0]['variant_id']=='gid://shopify/ProductVariant/701'
    assert reply(v,mid)['reply_context']==quote


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_tap_while_staff_owns_conversation_is_visible_without_restarting_flow(shopper,monkeypatch):
    from bicycle_flow_reliability import staff_takeover
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v)
    with v.sessions() as db:
        assert staff_takeover(db,db.get(Conversation,v.ids[0]),'quick-admin');db.commit()
    assert quick_reply(v,f'ppb:{rid}:8',provider,mid='wamid.paused.tap').status_code==200
    assert reply(v,'wamid.paused.tap')['reply_context']['text']=='Bicycle 9 - 16 inch'
    assert v.state().run.status=='PAUSED' and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_wrong_sender_index_and_context_never_expose_card(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v)
    assert quick_reply(v,f'ppb:{rid}:2',provider,sender='94777777777',mid='wamid.other.tap').status_code==200
    assert quick_reply(v,f'ppb:{rid}:99',provider,mid='wamid.invalid.tap').status_code==200
    assert quick_reply(v,f'ppb:{rid}:2',v.state().run.provider_id,mid='wamid.wrong.context').status_code==200
    with v.sessions() as db:assert db.query(Event).filter_by(action=TAP).count()==0
    for mid in ['wamid.other.tap','wamid.invalid.tap','wamid.wrong.context']:
        quote=reply(v,mid)['reply_context']
        assert quote is None or quote.get('type')!='carousel_selection'
    assert not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_legacy_taps_resolve_only_with_exact_complete_ordered_evidence(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v)
    monkeypatch.setattr('whatsapp_carousel_selection.record_tap',lambda *a:None)
    for idx in [7,1]:
        assert quick_reply(v,f'ppb:{rid}:{idx}',provider,mid=f'wamid.legacy.{idx}').status_code==200
        v.dispatch();v.action('no')
    # Both exact historical cards (not first product, most recent product, or
    # current price) are recoverable even though the old tap token was not saved.
    assert reply(v,'wamid.legacy.7')['reply_context']['text']=='Bicycle 8 - 16 inch'
    assert reply(v,'wamid.legacy.1')['reply_context']['text']=='Bicycle 2 - 16 inch'
    with v.sessions() as db:
        row=db.get(Send,rid);data=deepcopy(row.data)
        # A consumed card without matching accepted evidence makes chronology
        # ambiguous. Never assign a potentially wrong bicycle.
        data['consumed_indexes'].append(3);row.data=data;db.commit()
    assert reply(v,'wamid.legacy.7')['reply_context']['type']=='carousel'
    assert reply(v,'wamid.legacy.1')['reply_context']['type']=='carousel'
