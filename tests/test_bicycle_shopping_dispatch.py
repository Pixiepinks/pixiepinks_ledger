"""Dispatch boundaries using signed synthetic conversations; never live sends."""
from copy import deepcopy
from decimal import Decimal
import httpx,pytest
from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox,browsing,add
from test_shopify_collection_sends import product
from bicycle_shopping_models import BicycleShoppingMessage as Send,BicyclePreferenceReceipt as Receipt
from models import SalesOrder,SalesPayment
import bicycle_shopping as shop
import customer_questions as q


def batch(v,monkeypatch,bad=None,*,preserve_current=False):
    products={i:product(i,title=f'Bicycle {i} - 16 inch',inventory_tracked=True,inventory_quantity=20,image=f'https://cdn.shopify.com/{i}.png') for i in range(1,11)}
    if bad:
        for i,value in bad.items():products[i]=value
    calls=[]
    def resolve(pid,vid,**kw):
        i=int(pid.rsplit('/',1)[-1]);calls.append(i)
        value=products[i]
        if isinstance(value,Exception):raise value
        return deepcopy(value)
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',resolve)
    with v.sessions() as db:
        r=q.latest(db,v.ids[0]);definition=deepcopy(r.definition)
        selections=[{'product_id':f'gid://shopify/Product/{i}','variant_id':f'gid://shopify/ProductVariant/{i}01','label':f'Bicycle {i}'} for i in range(1,11)]
        for step in definition['steps']:
            if step.get('type')=='products' and (not preserve_current or step['key']!=r.definition['steps'][r.step]['key']):step['products']=deepcopy(selections)
        r.definition=definition;db.commit()
    return products,calls


def receipts(v):
    with v.sessions() as db:return [(r.state,deepcopy(r.data)) for r in db.query(Send).filter_by(kind='PRODUCT').order_by(Send.sequence)]


@pytest.mark.parametrize('position',[1,5,10])
@pytest.mark.parametrize('unavailable',['missing','out_of_stock','unpublished'])
def test_unavailable_card_skips_and_continues_ten_product_batch(shopper,monkeypatch,position,unavailable):
    v=shopper;products,calls=batch(v,monkeypatch)
    if unavailable=='missing':products[position]=None
    elif unavailable=='out_of_stock':products[position]['inventory_quantity']=0
    else:products[position]['published']=False
    v.dispatch();v.pref(0);v.pref(0)
    assert v.state().run.status=='WAITING' and len(v.cards)==9
    rows=receipts(v);assert rows[position-1][0]=='SKIPPED' and sum(state=='SENT' for state,_ in rows)==9
    assert rows[position-1][1]['failure']=={'stage':'AVAILABILITY','reason':'PRODUCT_UNAVAILABLE'}
    v.action('select')
    with v.sessions() as db:
        active=db.get(Send,v.state().data['active']);assert len(active.data['rows'])==9
    assert all(not p['product_id'].endswith('/'+str(position)) for g in v.state().data['groups'].values() for p in g['products'])
    # Restarted workers never reprocess skipped claims or resend accepted cards.
    assert not q.dispatch_one(v.sessions) and len(calls)==10 and len(v.cards)==9


@pytest.mark.parametrize('image',[None,'http://cdn.shopify.com/a.png','https://attacker.invalid/a.png','https://user:pass@cdn.shopify.com/a.png','https://cdn.shopify.com:444/a.png','https://[invalid/a.png'])
def test_invalid_images_never_cross_send_boundary(shopper,monkeypatch,image):
    v=shopper;products,_=batch(v,monkeypatch);products[2]['image']=image
    v.dispatch();v.pref(0);v.pref(0)
    assert len(v.cards)==9 and receipts(v)[1][1]['failure']=={'stage':'IMAGE','reason':'INVALID_IMAGE'}
    assert v.state().run.status=='WAITING'


def test_caption_and_invalid_price_are_skipped_before_sending(shopper,monkeypatch):
    v=shopper;products,_=batch(v,monkeypatch);products[1]['title']='x'*1100;products[10]['price']=Decimal('NaN')
    v.dispatch();v.pref(0);v.pref(0)
    assert len(v.cards)==8 and v.state().run.status=='WAITING'
    assert receipts(v)[0][1]['failure']['reason']=='CAPTION_TOO_LONG'
    assert receipts(v)[9][1]['failure']['reason']=='INVALID_PRODUCT_DATA'


def test_empty_group_offers_browsing_and_staff_without_retry_loop(shopper,monkeypatch):
    v=shopper;_,calls=batch(v,monkeypatch,{i:None for i in range(1,11)})
    v.dispatch();v.pref(0);v.pref(0)
    assert not v.cards and v.state().run.status=='WAITING'
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active']);actions=[key for key,_ in row.data['rows']]
        assert 'select' not in actions and 'age' in actions and 'help' in actions and 'No bicycles available' in row.data['body']
    v.action('age');v.action('0')
    assert len(calls)==10 and not v.cards and v.state().run.status=='WAITING'
    assert not q.dispatch_one(v.sessions)
    v.action('help');assert v.state().run.status=='PAUSED' and v.state().data['halted']


@pytest.mark.parametrize('result,expected,reason',[
    (('FAILED',None,'PROVIDER_REJECTED'),'FAILED','PROVIDER_REJECTED'),
    (('FAILED',None,'PROVIDER_AUTHORIZATION_REJECTED'),'FAILED','PROVIDER_AUTHORIZATION_REJECTED'),
    (('FAILED',None,'CONFIGURATION_UNAVAILABLE'),'FAILED','CONFIGURATION_UNAVAILABLE'),
    (('UNKNOWN',None,'PROVIDER_HTTP_UNCERTAIN'),'UNCERTAIN','PROVIDER_HTTP_UNCERTAIN'),
    (('UNKNOWN',None,'TRANSPORT_UNCERTAIN'),'UNCERTAIN','TRANSPORT_UNCERTAIN'),
    (('SENT',None,'ACCEPTED'),'UNCERTAIN','MISSING_PROVIDER_ID'),
])
def test_provider_failures_pause_cancel_remainder_and_never_replay(shopper,monkeypatch,result,expected,reason):
    v=shopper;batch(v,monkeypatch);attempts=[]
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',lambda *a,**kw:attempts.append(a) or result)
    v.dispatch();v.pref(0);v.pref(0)
    rows=receipts(v);assert rows[0][0]==expected and all(state=='CANCELLED' for state,_ in rows[1:])
    assert rows[0][1]['failure']['reason']==reason and v.state().data['halted']
    assert v.state().run.status==('UNCERTAIN' if expected=='UNCERTAIN' else 'PAUSED')
    assert not q.dispatch_one(v.sessions) and len(attempts)==1
    assert all(not group['products'] for group in v.state().data['groups'].values())


def test_transport_exception_after_one_accepted_card_is_uncertain(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch);attempts=[]
    def send(*args,**kw):
        attempts.append(args)
        if len(attempts)==2:raise httpx.ReadTimeout('private provider body and telephone must never be stored')
        return 'SENT','wamid.accepted.first'
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',send)
    v.dispatch();v.pref(0);v.pref(0)
    assert [state for state,_ in receipts(v)]==['SENT','UNCERTAIN']+['CANCELLED']*8
    assert len(next(iter(v.state().data['groups'].values()))['products'])==1
    assert receipts(v)[1][1]['failure']=={'stage':'PROVIDER','reason':'TRANSPORT_UNCERTAIN'}
    assert not q.dispatch_one(v.sessions) and len(attempts)==2


def test_catalogue_failure_is_definite_presend_pause_not_skip_or_uncertain(shopper,monkeypatch):
    from shopify_catalog_service import ShopifyCatalogError
    v=shopper;batch(v,monkeypatch,{1:ShopifyCatalogError('private auth data')})
    v.dispatch();v.pref(0);v.pref(0)
    assert not v.cards and v.state().run.status=='PAUSED'
    assert receipts(v)[0]==('FAILED',{'group':receipts(v)[0][1]['group'],'selection':receipts(v)[0][1]['selection'],'failure':{'stage':'CATALOGUE','reason':'CATALOGUE_UNAVAILABLE'}})
    assert not q.dispatch_one(v.sessions)


def test_correction_after_skipped_batch_preserves_cart_and_deduplicates(shopper,monkeypatch):
    v=add(browsing(shopper));original=deepcopy(v.state().data['lines'])
    batch(v,monkeypatch,{1:None},preserve_current=True);v.action('another');v.action('age');v.action('2')
    assert any(state=='SKIPPED' for state,_ in receipts(v))
    assert len(v.state().data['lines'])==1 and v.state().data['lines']==original
    with v.sessions() as db:
        r=db.query(Receipt).filter_by(kind='age').first();button=f'ppq:{r.token}:{r.step}:1';provider=r.provider_id
    v.wire(button,provider);v.dispatch();cards=len(v.cards)
    assert v.state().data['preferences']['boy_age']=='8 years' and len(v.state().data['lines'])==1
    v.wire(button,provider,mid='wamid.dispatch.duplicate');v.wire(button,provider,mid='wamid.dispatch.duplicate');v.dispatch()
    assert len(v.cards)==cards
    with v.sessions() as db:assert not db.query(SalesOrder).count() and not db.query(SalesPayment).count()


@pytest.mark.parametrize('status,state,reason',[(400,'FAILED','PROVIDER_REJECTED'),(403,'FAILED','PROVIDER_AUTHORIZATION_REJECTED'),(429,'UNKNOWN','PROVIDER_HTTP_UNCERTAIN'),(503,'UNKNOWN','PROVIDER_HTTP_UNCERTAIN')])
def test_shared_transport_reason_is_opt_in_and_keeps_legacy_outcomes(monkeypatch,status,state,reason):
    import whatsapp_service as wa
    from settings import settings
    monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic-token');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','synthetic-phone')
    monkeypatch.setattr(wa.httpx,'post',lambda *a,**kw:httpx.Response(status,request=httpx.Request('POST','https://graph.facebook.com/messages'),json={'error':{'message':'private provider content'}}))
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_outcome=True)==(state,None)
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_reason=True)==(state,None,reason)
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png') is False


def test_shared_transport_presend_and_timeout_reasons(monkeypatch):
    import whatsapp_service as wa
    from settings import settings
    monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','')
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_reason=True)==('FAILED',None,'CONFIGURATION_UNAVAILABLE')
    assert wa.send_whatsapp_image('94770000001','https://invalid.test/a.png',return_reason=True)==('FAILED',None,'INVALID_IMAGE')
    monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic-token');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','synthetic-phone')
    def timeout(*a,**kw):raise httpx.ReadTimeout('do not store raw timeout details')
    monkeypatch.setattr(wa.httpx,'post',timeout)
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_reason=True)==('UNKNOWN',None,'TRANSPORT_UNCERTAIN')
    monkeypatch.setattr(wa.httpx,'post',lambda *a,**kw:httpx.Response(200,json={'messages':[]},request=httpx.Request('POST','https://graph.facebook.com/messages')))
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_reason=True)==('UNKNOWN',None,'MISSING_PROVIDER_ID')
    monkeypatch.setattr(wa.httpx,'post',lambda *a,**kw:httpx.Response(200,json={'messages':[{'id':'wamid.accepted'}]},request=httpx.Request('POST','https://graph.facebook.com/messages')))
    assert wa.send_whatsapp_image('94770000001','https://cdn.shopify.com/a.png',return_reason=True)==('SENT','wamid.accepted','ACCEPTED')


def test_automatic_authorization_failure_is_presend_failed_not_uncertain(shopper,monkeypatch):
    from global_ai_control import AutoReplyBlocked
    v=shopper;batch(v,monkeypatch)
    def blocked(*a,**kw):raise AutoReplyBlocked()
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',blocked)
    v.dispatch();v.pref(0);v.pref(0)
    assert receipts(v)[0][0]=='FAILED' and receipts(v)[0][1]['failure']=={'stage':'GUARD','reason':'AUTHORIZATION_BLOCKED'}
    assert v.state().run.status=='PAUSED' and not v.cards and not q.dispatch_one(v.sessions)


def test_worker_restart_never_reclaims_sending_product(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch);v.dispatch();v.pref(0)
    r=v.state().run;v.wire(f'ppq:{r.token}:{r.step}:0');assert q.dispatch_one(v.sessions)
    with v.sessions() as db:
        row=db.query(Send).filter_by(kind='PRODUCT',state='QUEUED').order_by(Send.sequence).first()
        row.state='SENDING';run=q.latest(db,v.ids[0]);run.status='SENDING';db.commit();sid=row.id
    assert not q.dispatch_one(v.sessions) and not v.cards
    with v.sessions() as db:assert db.get(Send,sid).state=='SENDING'


def test_failed_delivery_is_removed_before_new_selection_controls(shopper):
    from models import WhatsAppConversationMessage as Message
    v=browsing(shopper)
    with v.sessions() as db:
        db.query(Message).filter_by(response_kind='question_product').one().send_status='failed';db.commit()
    v.action('select')
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active']);assert row.kind=='NAV'
        assert 'select' not in [key for key,_ in row.data['rows']]
    assert v.state().run.status=='WAITING' and not v.state().data['lines'] and len(v.cards)==1


@pytest.mark.parametrize('after_commit',[False,True])
def test_history_commit_failure_never_replays_a_card(shopper,monkeypatch,after_commit):
    from models import WhatsAppConversationMessage as Message
    v=shopper;batch(v,monkeypatch);original=v.sessions.class_.commit;injected=[]
    def commit(session):
        history=any(isinstance(row,Message) and row.response_kind=='question_product' for row in session.new)
        if history and not injected:
            injected.append(True)
            if after_commit:original(session)
            raise RuntimeError('synthetic lost history/commit acknowledgement')
        return original(session)
    monkeypatch.setattr(v.sessions.class_,'commit',commit)
    v.dispatch();v.pref(0);v.pref(0)
    assert injected
    if after_commit:
        assert len(v.cards)==10 and v.state().run.status=='WAITING'
        assert all(state=='SENT' for state,_ in receipts(v))
    else:
        assert len(v.cards)==1 and v.state().run.status=='UNCERTAIN'
        assert receipts(v)[0][1]['failure']=={'stage':'HISTORY','reason':'HISTORY_UNCERTAIN'}
        assert not next(iter(v.state().data['groups'].values()))['products']
    assert not q.dispatch_one(v.sessions)


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_girls_branch_skip_then_earlier_age_correction_retains_eligible_cards(shopper,monkeypatch):
    v=shopper;batch(v,monkeypatch,{2:None});v.dispatch();v.pref(1);v.pref(3)
    assert v.state().run.definition['steps'][v.state().run.step]['key']=='sendgirlsize24_26'
    assert len(v.cards)==9 and receipts(v)[1][0]=='SKIPPED'
    with v.sessions() as db:
        r=db.query(Receipt).filter_by(kind='age').one();button=f'ppq:{r.token}:{r.step}:1';provider=r.provider_id
    v.wire(button,provider);v.dispatch()
    assert v.state().run.definition['steps'][v.state().run.step]['key']=='sendgirlsize16'
    assert v.state().data['preferences']=={'product':'ගැහැණු ළමයාට','girlage':'අවුරුදු 4 - 5'}
    add(v);line=v.state().data['lines'][0]
    assert line['age']=='අවුරුදු 4 - 5' and line['gender']=='ගැහැණු ළමයාට' and len(v.cards)==9
