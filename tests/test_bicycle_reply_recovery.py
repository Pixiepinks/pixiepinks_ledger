"""Smart recovery of signed old customer controls; no live sends."""
from copy import deepcopy
import pytest
import customer_questions as q
from settings import settings
from bicycle_shopping_models import BicycleShoppingMessage as Send, BicyclePreferenceReceipt as Receipt
from models import WhatsAppConversationMessage as Message
from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox,browsing,add
from test_bicycle_direct_selection import card


def active(v):
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active'])
        return row.id,row.provider_id,row.kind,deepcopy(row.data)


def capture_notices(monkeypatch,outcome=True):
    sends=[]
    def send(phone,body,**kw):
        if kw.get('reply_to_message_id'):
            sends.append((body,kw))
            return f'wamid.recovery.{len(sends)}' if outcome else None
        return 'wamid.synthetic.text'
    monkeypatch.setattr('whatsapp_service.send_whatsapp_text',send)
    return sends


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_older_photo_confirm_or_decline_preserves_cart(shopper):
    v=browsing(shopper);old,provider=card(v)
    v.action('age');v.action('1')
    current=v.state().data['current_group']
    v.wire(old,provider,reply_type='button_reply');v.dispatch()
    assert active(v)[2]=='RECOVER_PRODUCT' and v.state().data['current_group']==current
    assert not v.state().data['lines']
    v.action('no');assert active(v)[2]=='NAV' and v.state().data['current_group']==current
    v.wire(old,provider,reply_type='button_reply');v.dispatch();v.action('yes')
    assert active(v)[2]=='GREASE'
    v.action('no');line=v.state().data['lines'][0]
    assert line['variant_id']=='gid://shopify/ProductVariant/101' and line['age']=='4 years'
    assert len(v.state().data['lines'])==1


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_older_carousel_exact_index_and_existing_cart(shopper,monkeypatch):
    v=shopper;sends=[]
    def two(first,second):
        return [{'product_id':f'gid://shopify/Product/{i}','variant_id':f'gid://shopify/ProductVariant/{i}01','label':f'Bicycle {i}'} for i in [first,second]]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);definition=deepcopy(run.definition)
        definition['steps'][3]['products']=two(1,2);definition['steps'][4]['products']=two(3,4);run.definition=definition;db.commit()
    def send(*args):
        sends.append(args);return ('SENT',f'wamid.carousel.recover.{len(sends)}','ACCEPTED')
    monkeypatch.setattr('whatsapp_service.send_whatsapp_carousel',send)
    v.dispatch();v.pref(0);v.pref(0)
    with v.sessions() as db:
        first=db.query(Send).filter_by(kind='CAROUSEL').one();old=f'ppb:{first.id}:1';provider=first.provider_id
    v.action('age');v.action('1')
    with v.sessions() as db:
        current=db.query(Send).filter_by(kind='CAROUSEL').order_by(Send.sequence.desc()).first();token=f'ppb:{current.id}:0';context=current.provider_id
    v.wire(token,context,reply_type='button_reply');v.dispatch();v.action('no')
    v.wire(old,provider,reply_type='button_reply');v.dispatch()
    assert active(v)[2]=='RECOVER_PRODUCT'
    v.action('yes');v.action('yes')
    assert [x['variant_id'] for x in v.state().data['lines']]==['gid://shopify/ProductVariant/301','gid://shopify/ProductVariant/201']
    assert len(sends)==2


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_stale_menu_notice_keeps_current_question_and_deduplicates(shopper,monkeypatch):
    v=browsing(shopper);rid,provider,_,data=active(v)
    older=f"ppb:{rid}:{next(i for i,r in enumerate(data['rows']) if r[0]=='select')}"
    v.action('age');current=active(v);version=v.state().version
    sends=capture_notices(monkeypatch)
    v.wire(older,provider);v.dispatch()
    assert len(sends)==1 and 'earlier message' in sends[0][0]
    assert active(v)==current and v.state().version==version
    v.wire(older,provider);v.dispatch();assert len(sends)==1
    v.action('1');assert len(v.cards)==2


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_stale_greasing_and_checkout_never_replay_actions(shopper,monkeypatch):
    v=browsing(shopper);v.action('select');v.action('0')
    rid,context,_,data=active(v);old=f"ppb:{rid}:0"
    v.action('yes');assert len(v.state().data['lines'])==1
    sends=capture_notices(monkeypatch);v.wire(old,context);v.dispatch()
    assert len(sends)==1 and len(v.state().data['lines'])==1
    rid,context,_,data=active(v);checkout=f"ppb:{rid}:{next(i for i,r in enumerate(data['rows']) if r[0]=='checkout')}"
    v.action('checkout');run=v.state().run
    v.wire(checkout,context);v.dispatch()
    assert len(sends)==2 and v.state().run.provider_id==run.provider_id
    assert v.state().data['mode']=='CHECKOUT' and len(v.state().data['lines'])==1


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_older_preference_correction_works_without_recovery_notice(shopper,monkeypatch):
    v=browsing(shopper);sends=capture_notices(monkeypatch)
    with v.sessions() as db:
        r=db.query(Receipt).filter_by(kind='age').one();token=f'ppq:{r.token}:{r.step}:1';provider=r.provider_id
    v.wire(token,provider);v.dispatch()
    assert not sends and v.state().data['preferences']['boy_age']=='8 years'


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_stale_ppq_checkout_context_is_guided_not_replayed(shopper,monkeypatch):
    from test_question_delivery_details import text
    v=add(browsing(shopper));v.action('checkout')
    # Capture a real older delivery question as the customer progresses.
    old=v.state().run
    assert text(v.collection,'අමායා පෙරේරා').status_code==200;v.dispatch()
    current=v.state().run
    assert current.provider_id!=old.provider_id
    sends=capture_notices(monkeypatch)
    v.wire(f'ppq:{old.token}:{old.step}:0',old.provider_id,reply_type='button_reply');v.dispatch()
    assert len(sends)==1 and v.state().run.provider_id==current.provider_id


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_notice_failure_does_not_halt_or_change_current_question(shopper,monkeypatch):
    v=browsing(shopper);rid,provider,_,_=active(v)
    v.action('age');current=active(v);version=v.state().version
    sends=capture_notices(monkeypatch,outcome=False)
    v.wire(f'ppb:{rid}:0',provider);v.dispatch()
    assert len(sends)==1 and active(v)==current and v.state().version==version
    with v.sessions() as db:assert db.query(Send).filter_by(kind='RECOVERY_NOTICE',state='UNCERTAIN').count()==1
    v.action('1');assert len(v.cards)==2


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_current_reply_before_pending_notice_prevents_stale_guidance(shopper,monkeypatch):
    v=browsing(shopper);rid,provider,_,_=active(v)
    v.action('age');sends=capture_notices(monkeypatch)
    v.wire(f'ppb:{rid}:0',provider)
    v.action('1')
    # Run a worker once more if the notice was still queued behind new question work.
    q.dispatch_one(v.sessions)
    assert not sends and len(v.cards)==2


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True}],indirect=True)
def test_forged_context_and_staff_takeover_do_not_trigger_recovery(shopper,monkeypatch):
    from bicycle_flow_reliability import staff_takeover
    from models import WhatsAppConversation
    v=browsing(shopper);old,provider=card(v)
    v.action('age');v.action('1');sends=capture_notices(monkeypatch)
    v.wire(old,'wamid.forged',reply_type='button_reply');v.dispatch()
    assert active(v)[2]=='NAV' and not sends
    with v.sessions() as db:
        c=db.get(WhatsAppConversation,v.ids[0]);assert staff_takeover(db,c,'quick-admin');db.commit()
    v.wire(old,provider,reply_type='button_reply');v.dispatch()
    assert v.state().run.status=='PAUSED' and not sends


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':True,'legacy':True}],indirect=True)
def test_stale_quantity_guidance_sinhala_and_quantity_not_replayed(shopper,monkeypatch):
    v=add(browsing(shopper))
    v.action('cart');v.action('0');v.action('quantity')
    rid,provider,_,_=active(v)
    v.action('1')
    current=active(v);sends=capture_notices(monkeypatch)
    v.wire(f'ppb:{rid}:4',provider);v.dispatch()
    assert len(sends)==1 and 'අලුත්ම ප්‍රශ්නයට' in sends[0][0]
    assert active(v)==current and v.state().data['lines'][0]['quantity']==1


@pytest.mark.parametrize('shopper',[{'direct':True,'recovery':False}],indirect=True)
def test_disabled_recovery_preserves_original_stale_reply_behavior(shopper,monkeypatch):
    v=browsing(shopper);rid,provider,_,_=active(v)
    v.action('age');sends=capture_notices(monkeypatch)
    v.wire(f'ppb:{rid}:0',provider);v.dispatch()
    assert not sends and active(v)[2]=='AGE'
