"""Native media carousel tests using signed synthetic WhatsApp webhooks."""
from decimal import Decimal
import httpx
import pytest

from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox
from test_bicycle_shopping_dispatch import batch
from models import WhatsAppConversationMessage as Message
from bicycle_shopping_models import BicycleShoppingMessage as Send
from settings import settings
import customer_questions as q


def setup(v,monkeypatch,*,bad=None,outcome=None):
    products,_=batch(v,monkeypatch,bad)
    sends=[]
    def mock(phone,body,cards):
        sends.append((phone,body,cards))
        return outcome or ('SENT',f'wamid.carousel.{len(sends)}','ACCEPTED')
    monkeypatch.setattr('whatsapp_service.send_whatsapp_carousel',mock)
    v.dispatch();v.pref(0);v.pref(0)
    return sends,products


def receipt(v):
    with v.sessions() as db:
        row=db.query(Send).filter_by(kind='CAROUSEL',state='SENT').one()
        return row.id,row.provider_id,row.data


def tap(v,index):
    rid,provider,_=receipt(v)
    v.wire(f'ppb:{rid}:{index}',provider,reply_type='button_reply')
    return v.dispatch()


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_ten_bicycles_one_carousel_and_two_distinct_selections(shopper,monkeypatch):
    v=shopper;sends,products=setup(v,monkeypatch)
    assert len(sends)==1 and len(sends[0][2])==10 and not v.cards
    row,provider,data=receipt(v)
    assert [c['button']['id'] for c in sends[0][2]]==[f'ppb:{row}:{i}' for i in range(10)]
    with v.sessions() as db:
        assert db.query(Message).filter_by(whatsapp_message_id=provider,response_kind='question_carousel').count()==1
    tap(v,4);v.action('yes')
    tap(v,4);assert len(v.state().data['lines'])==1
    tap(v,7);v.action('no')
    assert [l['variant_id'] for l in v.state().data['lines']]==['gid://shopify/ProductVariant/501','gid://shopify/ProductVariant/801']
    assert len({l['id'] for l in v.state().data['lines']})==2
    v.action('checkout');from test_bicycle_shopping import delivery_review
    delivery_review(v);v.pref(0)
    assert v.state().data['mode']=='FROZEN'


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_invalid_items_and_fallback_list_use_actual_surviving_order(shopper,monkeypatch):
    v=shopper;sends,_=setup(v,monkeypatch,bad={1:None,5:None,10:None})
    assert len(sends[0][2])==7
    rid,provider,data=receipt(v);assert len(data['skipped'])==3
    # A fresh carousel removes the redundant Select bicycle row. History
    # still provides the list for a customer revisiting older recommendations.
    with v.sessions() as db:assert not any(a=='select' for a,_ in db.get(Send,v.state().data['active']).data['rows'])
    v.action('history');v.action(next(iter(v.state().data['groups'])))
    v.action('select');v.action('0');v.action('no')
    assert v.state().data['lines'][0]['variant_id']=='gid://shopify/ProductVariant/201'


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_single_survivor_is_selectable_normal_card(shopper,monkeypatch):
    v=shopper;sends,_=setup(v,monkeypatch,bad={i:None for i in range(1,10)})
    assert not sends and len(v.cards)==1
    rid,provider,data=receipt(v);assert data['format']=='single'
    tap(v,0);v.action('no')
    assert v.state().data['lines'][0]['variant_id']=='gid://shopify/ProductVariant/1001'


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
@pytest.mark.parametrize('failure',['price','delivery','stock'])
def test_selection_revalidates_exact_card(shopper,monkeypatch,failure):
    v=shopper;sends,products=setup(v,monkeypatch)
    if failure=='price':products[3]['price']=Decimal('1.00')
    elif failure=='stock':products[3]['inventory_quantity']=0
    else:
        with v.sessions() as db:
            msg=db.query(Message).filter_by(whatsapp_message_id=receipt(v)[1]).one()
            msg.send_status='failed';db.commit()
    tap(v,2);assert v.state().run.status=='PAUSED' and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_forged_context_index_and_wrong_sender_rejected(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v);version=v.state().version
    v.wire(f'ppb:{rid}:0','wamid.bad',reply_type='button_reply')
    v.wire(f'ppb:{rid}:20',provider,reply_type='button_reply')
    v.wire(f'ppb:{rid}:0',provider,sender='94777777777',reply_type='button_reply')
    assert v.state().version==version and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_uncertain_carousel_is_not_replayed_or_resubmitted_as_images(shopper,monkeypatch):
    v=shopper;sends,_=setup(v,monkeypatch,outcome=('UNKNOWN',None,'TRANSPORT_UNCERTAIN'))
    assert len(sends)==1 and not v.cards
    assert v.state().run.status=='UNCERTAIN' and not q.dispatch_one(v.sessions)


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':False}],indirect=True)
def test_disabled_carousel_keeps_regular_cards(shopper,monkeypatch):
    v=shopper;sends,_=setup(v,monkeypatch)
    assert not sends and len(v.cards)==10


def test_native_payload_matches_meta_media_carousel_quick_reply_schema(monkeypatch):
    import whatsapp_service as wa
    monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic')
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123')
    payloads=[]
    def post(url,**kw):
        payloads.append(kw['json'])
        return httpx.Response(200,json={'messages':[{'id':'wamid.synthetic'}]},request=httpx.Request('POST',url))
    monkeypatch.setattr(wa.httpx,'post',post)
    cards=[{'image':f'https://cdn.shopify.com/{i}.png','body':f'Bicycle {i}\\nRs. 1,000',
            'button':{'id':f'ppb:fake:{i}','title':'Select bicycle'}} for i in range(2)]
    assert wa.send_whatsapp_carousel('94770000001','Swipe to select',cards)==('SENT','wamid.synthetic','ACCEPTED')
    msg=payloads[0]['interactive']
    assert msg['type']=='carousel'
    for i,card in enumerate(msg['action']['cards']):
        assert card['card_index']==i and card['type']=='cta_url'
        assert card['action']['buttons']==[{'type':'quick_reply','quick_reply':cards[i]['button']}]
    assert wa.send_whatsapp_carousel('94770000001','Swipe',cards[:1])[0]=='FAILED'
    assert len(payloads)==1


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_tap_before_nav_retained_and_then_second_index_supported(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch)
    monkeypatch.setattr('whatsapp_service.send_whatsapp_carousel',lambda *args:('SENT','wamid.carousel.early','ACCEPTED'))
    v.dispatch();v.pref(0);r=v.state().run;v.wire(f'ppq:{r.token}:{r.step}:0')
    for _ in range(10):
        assert q.dispatch_one(v.sessions)
        with v.sessions() as db:
            if db.query(Send).filter_by(kind='CAROUSEL',state='SENT').count():break
    rid,provider,_=receipt(v)
    v.wire(f'ppb:{rid}:5',provider,reply_type='button_reply')
    assert v.state().data['deferred_product']['choice']==5
    v.dispatch();v.action('no')
    assert v.state().data['lines'][0]['variant_id']=='gid://shopify/ProductVariant/601'


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_disabled_queued_carousel_converts_to_individual_cards(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch)
    v.dispatch();v.pref(0);r=v.state().run;v.wire(f'ppq:{r.token}:{r.step}:0')
    assert q.dispatch_one(v.sessions)
    with v.sessions() as db:
        assert db.query(Send).filter_by(kind='CAROUSEL',state='QUEUED').count()==1
    monkeypatch.setattr(settings,'BICYCLE_FLOW_CAROUSEL_ENABLED',False)
    v.dispatch()
    assert len(v.cards)==10 and v.state().run.status=='WAITING'


def quick_reply(v,token,context=None,*,sender=None,mid=None,signature=True):
    """Actual Meta top-level quick reply callback, not the list/button simulation."""
    import json,hmac,hashlib,secrets
    from datetime import datetime
    from models import WhatsAppConversation
    with v.sessions() as db:phone=db.get(WhatsAppConversation,v.ids[0]).phone_number
    message={'id':mid or 'wamid.quick.'+secrets.token_hex(10),'from':sender or phone,
             'timestamp':str(int(datetime.utcnow().timestamp())),'type':'button',
             'button':{'payload':token,'text':'තෝරන්න'}}
    if context is not None:message['context']={'id':context}
    raw=json.dumps({'entry':[{'changes':[{'field':'messages','value':{'messages':[message]}}]}]}).encode()
    sig='sha256='+hmac.new(b'question-fixture',raw,hashlib.sha256).hexdigest() if signature else 'sha256=invalid'
    return v.client.post('/webhook',content=raw,headers={'Content-Type':'application/json','X-Hub-Signature-256':sig})


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
@pytest.mark.parametrize('reference',['parent','card','absent'])
def test_top_level_carousel_reply_saved_in_crm_and_opens_greasing(shopper,monkeypatch,reference):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v)
    context={'parent':provider,'card':'wamid.card.specific','absent':None}[reference]
    mid='wamid.quick.exact'
    assert quick_reply(v,f'ppb:{rid}:4',context,mid=mid).status_code==200
    v.dispatch()
    with v.sessions() as db:
        m=db.query(Message).filter_by(whatsapp_message_id=mid).one()
        assert m.message_text=='තෝරන්න' and m.response_kind=='question_card_reply'
        assert m.reply_to_whatsapp_message_id==context
        assert db.get(Send,v.state().data['active']).kind=='GREASE'
    assert quick_reply(v,f'ppb:{rid}:4',context,mid=mid).status_code==200
    v.action('no')
    assert [x['variant_id'] for x in v.state().data['lines']]==['gid://shopify/ProductVariant/501']
    assert quick_reply(v,f'ppb:{rid}:4',context).status_code==200
    v.dispatch();assert len(v.state().data['lines'])==1


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_top_level_reply_rejects_wrong_customer_known_wrong_context_index_and_unsigned(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch);rid,provider,_=receipt(v);state=v.state()
    token=f'ppb:{rid}:2'
    assert quick_reply(v,token,sender='94777777777').status_code==200
    assert quick_reply(v,token,state.run.provider_id).status_code==200
    assert quick_reply(v,f'ppb:{rid}:99',provider).status_code==200
    assert quick_reply(v,token,provider,signature=False).status_code==403
    assert quick_reply(v,f'ppb:{state.data["active"]}:0',state.run.provider_id).status_code==200
    assert v.state().version==state.version
    assert not v.state().data['lines']
    with v.sessions() as db:
        assert db.get(Send,rid).data['consumed_indexes']==[]


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_top_level_reply_before_menu_and_staff_takeover(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch)
    monkeypatch.setattr('whatsapp_service.send_whatsapp_carousel',lambda *args:('SENT','wamid.carousel.early','ACCEPTED'))
    v.dispatch();v.pref(0);r=v.state().run;v.wire(f'ppq:{r.token}:{r.step}:0')
    for _ in range(10):
        assert q.dispatch_one(v.sessions)
        with v.sessions() as db:
            if db.query(Send).filter_by(kind='CAROUSEL',state='SENT').count():break
    rid,provider,_=receipt(v)
    assert quick_reply(v,f'ppb:{rid}:5','wamid.card.early').status_code==200
    assert v.state().data['deferred_product']['choice']==5
    v.dispatch();v.action('no')
    assert v.state().data['lines'][0]['variant_id']=='gid://shopify/ProductVariant/601'
    from bicycle_flow_reliability import staff_takeover
    from models import WhatsAppConversation
    with v.sessions() as db:
        assert staff_takeover(db,db.get(WhatsAppConversation,v.ids[0]),'quick-admin')
        db.commit()
    assert quick_reply(v,f'ppb:{rid}:6',provider).status_code==200
    assert v.state().run.status=='PAUSED'
    assert len(v.state().data['lines'])==1


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True,'recovery':True}],indirect=True)
def test_top_level_old_carousel_requires_fresh_confirmation(shopper,monkeypatch):
    from copy import deepcopy
    v=shopper
    def pair(a,b):
        return [{'product_id':f'gid://shopify/Product/{i}','variant_id':f'gid://shopify/ProductVariant/{i}01','label':f'Bicycle {i}'} for i in [a,b]]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);definition=deepcopy(run.definition)
        definition['steps'][3]['products']=pair(1,2);definition['steps'][4]['products']=pair(3,4)
        run.definition=definition;db.commit()
    sends=[]
    def send(*args):
        sends.append(args);return ('SENT',f'wamid.carousel.alt.{len(sends)}','ACCEPTED')
    monkeypatch.setattr('whatsapp_service.send_whatsapp_carousel',send)
    v.dispatch();v.pref(0);v.pref(0)
    rid,provider,_=receipt(v)
    v.action('age');v.action('1')
    assert quick_reply(v,f'ppb:{rid}:1','wamid.old.card.specific').status_code==200
    v.dispatch()
    with v.sessions() as db:assert db.get(Send,v.state().data['active']).kind=='RECOVER_PRODUCT'
    assert not v.state().data['lines']
    v.action('yes');v.action('no')
    assert [x['variant_id'] for x in v.state().data['lines']]==['gid://shopify/ProductVariant/201']
