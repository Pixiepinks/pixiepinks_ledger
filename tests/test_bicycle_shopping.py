"""Signed synthetic customer conversations; no live catalogue or WhatsApp IO."""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
import secrets,json,hmac,hashlib
import pytest
from models import User,CustomerQuestionRun as Run,SalesOrder,SalesPayment,CustomerQuestionEvent,WhatsAppConversation as C
from settings import settings
import customer_questions as q
import bicycle_shopping as shop
from bicycle_shopping_models import BicycleShoppingSession as Session,BicycleShoppingMessage as Send,BicyclePreferenceReceipt as Receipt
from test_question_payment_followup import paying,collecting,greasing,voices,inbox
from test_customer_questions import settings as configure,act
from test_shopify_collection_sends import product


@pytest.fixture
def shopper(paying,monkeypatch,request):
    c,_,_,_=paying;v=c[0][0]
    chosen=getattr(request,'param',{})
    for key,flag in shop.FLAGS.items():monkeypatch.setattr(settings,flag,chosen.get(key,True))
    monkeypatch.setattr(settings,'BICYCLE_FLOW_DIRECT_SELECTION_ENABLED',chosen.get('direct',False))
    monkeypatch.setattr(settings,'BICYCLE_FLOW_CAROUSEL_ENABLED',chosen.get('carousel',False))
    monkeypatch.setattr(settings,'BICYCLE_FLOW_SMART_REPLY_RECOVERY_ENABLED',chosen.get('recovery',False))
    for flag in ['BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED','BICYCLE_FLOW_VALIDATION_ENABLED','BICYCLE_FLOW_FIELD_EDIT_ENABLED','BICYCLE_FLOW_SMART_CONTACT_ENABLED']:monkeypatch.setattr(settings,flag,True)
    service=deepcopy(c[0][2]['steps'][0]['service']);leaves=[]
    for gender in ['boy','girl']:
        for size in [16,20,26]:
            n=len(leaves)+1;leaves.append({'key':gender+str(size),'type':'products','choose':True,'products':[{'product_id':f'gid://shopify/Product/{n}','variant_id':f'gid://shopify/ProductVariant/{n}01','label':f'{size} inch bicycle'}],'service':deepcopy(service)})
    definition={'title':'Bicycle shopping','steps':[{'key':'gender','body':'Boy or girl?','options':['Boy','Girl'],'next':['boy_age','girl_age']},
        {'key':'boy_age','body':'Age?','type':'list','options':['4 years','8 years','Over 11 years'],'next':['boy16','boy20','boy26']},
        {'key':'girl_age','body':'Age?','type':'list','options':['4 years','8 years','Over 11 years'],'next':['girl16','girl20','girl26']},*leaves]}
    products={i:product(i,title=f'Bicycle {i} - {[16,20,26][(i-1)%3]} inch',inventory_tracked=True,inventory_quantity=20,image=f'https://cdn.shopify.com/bicycle-{i}.png') for i in range(1,7)}
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda pid,vid,**kw:deepcopy(products[int(pid.rsplit('/',1)[-1])]))
    if chosen.get('legacy'):
        definition=production_definition(service)
        products={i:product(i,title=f'Bicycle {i} - {[12,16,20,26][(i-1)%4]} inch',inventory_tracked=True,inventory_quantity=20,image=f'https://cdn.shopify.com/bicycle-{i}.png') for i in range(1,9)}
    cards=[];card_buttons=[]
    def send_card(phone,image,body,**kw):
        cards.append((phone,image,body));card_buttons.append(kw.get('reply_button'))
        return 'SENT',f'wamid.shopping.card.{len(cards)}'
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',send_card)
    assert configure(v.client,v.csrf,definition=definition,enabled=True).status_code==200
    response=act(v.client,v.ids[0],v.csrf);assert response.status_code==200,response.text
    def state():
        with v.sessions() as db:
            run=q.latest(db,v.ids[0]);s=db.get(Session,run.id);return SimpleNamespace(run=deepcopy(run),data=deepcopy(s.data),version=s.version)
    def dispatch():
        for _ in range(50):
            if not q.dispatch_one(v.sessions):break
            with v.sessions() as db:
                run=q.latest(db,v.ids[0])
                if run.status in {'WAITING','PAUSED','UNCERTAIN','COMPLETE'}:break
        return state()
    def wire(button,provider=None,mid=None,sender=None,reply_type=None):
        current=state()
        with v.sessions() as db:phone=db.get(C,v.ids[0]).phone_number
        msg={'id':mid or 'wamid.shop.in.'+secrets.token_hex(10),'from':sender or phone,'type':'interactive','timestamp':str(int(datetime.utcnow().timestamp())),
            'interactive':{'type':reply_type or ('list_reply' if button.startswith('ppb:') or (button.startswith('ppq:') and current.run.definition['steps'][int(button.split(':')[2])].get('type')=='list') else 'button_reply')}}
        kind=msg['interactive']['type'];msg['interactive'][kind]={'id':button,'title':'Untrusted reply title'}
        msg['context']={'id':provider or current.run.provider_id}
        raw=json.dumps({'entry':[{'changes':[{'field':'messages','value':{'messages':[msg]}}]}]}).encode()
        response=v.client.post('/webhook',content=raw,headers={'Content-Type':'application/json','X-Hub-Signature-256':'sha256='+hmac.new(b'question-fixture',raw,hashlib.sha256).hexdigest()});assert response.status_code==200,response.text
        return response
    def pref(index):
        r=state().run;wire(f'ppq:{r.token}:{r.step}:{index}');return dispatch()
    def action(key):
        with v.sessions() as db:
            s=db.get(Session,state().run.id);row=db.get(Send,s.data['active']);rows=row.data['rows'];index=next(i for i,r in enumerate(rows) if r[0]==str(key));button=f'ppb:{row.id}:{index}';provider=row.provider_id
        wire(button,provider);return dispatch()
    v.state=state;v.dispatch=dispatch;v.wire=wire;v.pref=pref;v.action=action;v.cards=cards;v.card_buttons=card_buttons;v.products=products;v.collection=c
    return v


def browsing(v,age=0,gender=0):
    v.dispatch();v.pref(gender);v.pref(age)
    assert v.state().run.status=='WAITING' and len(v.cards)==1
    return v


def add(v,grease='yes'):
    v.action('select');v.action('0');v.action(grease)
    return v


def test_old_boy_over11_to_age4_and_identical_replies(shopper):
    v=browsing(shopper,2)
    with v.sessions() as db:r=db.query(Receipt).filter_by(kind='age').one();button=f'ppq:{r.token}:{r.step}:0';provider=r.provider_id
    v.wire(button,provider);v.dispatch();s=v.state()
    assert s.data['preferences']['boy_age']=='4 years' and len(s.data['groups'])==2 and len(v.cards)==2 and not s.data['lines']
    version=s.version;v.wire(button,provider);assert not q.dispatch_one(v.sessions) and v.state().version==version and len(v.cards)==2


def test_gender_correction_history_three_groups_no_duplicate_batches(shopper):
    v=browsing(shopper)
    v.action('age');v.action('1');v.action('age');v.action('2');assert len(v.cards)==3
    v.action('history')
    first=next(iter(v.state().data['groups']));v.action(first)
    assert len(v.cards)==3 and v.state().data['preferences']['boy_age']=='4 years'
    with v.sessions() as db:r=db.query(Receipt).filter_by(kind='gender').one();button=f'ppq:{r.token}:{r.step}:1';provider=r.provider_id
    v.wire(button,provider);v.dispatch();assert v.state().data['preferences']['gender']=='Girl'
    # New girl branch asks its own retained age question; old boy product controls cannot select it.
    v.pref(0);assert len(v.cards)==4 and not v.state().data['lines']


def test_cart_two_children_greasing_quantity_remove_and_forged_old_selection(shopper):
    v=add(browsing(shopper));assert len(v.state().data['lines'])==1
    v.action('another');v.action('age');v.action('1');add(v,'no')
    lines=v.state().data['lines'];assert len(lines)==2 and lines[0]['age']!=lines[1]['age'] and lines[0]['greasing'] and not lines[1]['greasing']
    v.action('cart');v.action('0');v.action('quantity');v.action('3');assert v.state().data['lines'][0]['quantity']==3
    with v.sessions() as db:
        old=db.query(Send).filter_by(kind='GREASE',state='SENT').first();button=f'ppb:{old.id}:0';provider=old.provider_id
    version=v.state().version;v.wire(button,provider,mid='wamid.duplicate.cart');v.wire(button,provider,mid='wamid.duplicate.cart')
    assert v.state().version==version and len(v.state().data['lines'])==2
    v.action('1');v.action('remove');assert len(v.state().data['lines'])==1
    v.wire('ppb:'+'f'*32+':0',provider);assert len(v.state().data['lines'])==1


def test_stock_price_and_takeover_preserve_cart(shopper):
    v=add(browsing(shopper));v.products[1]['price']=Decimal('1.00')
    v.action('checkout');assert v.state().data['lines'][0]['price']=='1.00' # Fresh complete summary, not a confirmation.
    assert v.state().data['mode']=='CHECKOUT'
    from bicycle_flow_reliability import staff_takeover
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);assert staff_takeover(db,db.get(__import__('models').WhatsAppConversation,v.ids[0]),'quick-admin');db.commit()
    assert v.state().run.status=='PAUSED' and v.state().data['halted']
    assert not q.dispatch_one(v.sessions)


def delivery_review(v):
    from test_question_delivery_details import text
    for value in ['අමායා පෙරේරා','123 Temple Road','Homagama','0771234567','skip']:
        assert text(v.collection,value).status_code==200;v.dispatch()
    with v.sessions() as db:
        r=q.latest(db,v.ids[0]);assert r.answers[r.definition['steps'][r.step]['key']]['delivery_details']['stage']=='review'


def test_replace_item_and_cart_language_controls(shopper):
    v=add(browsing(shopper));v.action('cart');v.action('0');v.action('replace')
    v.action('age');v.action('1');add(v,'no')
    assert len(v.state().data['lines'])==1 and v.state().data['lines'][0]['product_id'].endswith('/2')
    v.action('another');v.action('language');v.action('ta');v.action('cart')
    with v.sessions() as db:assert 'இலவச' in db.get(Send,v.state().data['active']).data['body']
    v.action('back');v.action('language');v.action('si');assert v.state().data['language']=='si'


def test_changed_price_after_review_blocks_confirmation(shopper):
    v=add(browsing(shopper));v.action('checkout');delivery_review(v)
    v.products[1]['price']=Decimal('999.00');v.pref(0)
    assert v.state().run.status=='PAUSED' and v.state().data['mode']!='FROZEN'
    with v.sessions() as db:assert not db.query(SalesOrder).count() and not db.query(SalesPayment).count()


def test_multiple_quantities_stock_and_cross_customer_replies(shopper):
    v=add(browsing(shopper));v.action('cart');v.action('0');v.action('quantity')
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active']);token=f'ppb:{row.id}:2';provider=row.provider_id
    version=v.state().version;v.wire(token,provider,sender='94770012302');assert v.state().version==version
    v.products[1]['inventory_quantity']=1;v.action('3')
    assert v.state().run.status=='PAUSED' and v.state().data['lines'][0]['quantity']==1


def test_takeover_before_selection_never_restarts(shopper):
    v=browsing(shopper)
    with v.sessions() as db:
        from bicycle_flow_reliability import staff_takeover
        r=q.latest(db,v.ids[0]);c=db.get(__import__('models').WhatsAppConversation,v.ids[0]);assert staff_takeover(db,c,'quick-admin');db.commit()
    assert not q.dispatch_one(v.sessions) and not v.state().data['lines']
    assert v.state().data['halted'] and v.state().run.status=='PAUSED'


def test_confirmed_combined_invoice_archive_voice_image_and_frozen_corrections(shopper,monkeypatch,env,wire):
    from test_crm_invoice_phase2 import configure_store
    from test_crm_invoices import approve,BASE,photo
    import crm_invoice_storage as storage
    import crm_invoice_service as invoices
    import outbound_media_service as media
    from crm_invoice_models import Invoice,InvoiceSend
    v=add(browsing(shopper));v.action('another');v.action('age');v.action('1');add(v,'no');v.action('checkout');delivery_review(v)
    for flag in ['CRM_INVOICE_ENABLED','CRM_INVOICE_AUTO_GENERATE_ENABLED','CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED','CRM_INVOICE_ARCHIVE_ENABLED']:monkeypatch.setattr(settings,flag,True)
    configure_store(monkeypatch,env)
    with v.sessions() as db:uid=db.query(User.id).filter_by(username='quick-admin').scalar()
    assert v.client.post(BASE+'/settings',json={'version':0,'automation_actor_id':uid,'replace_bank_image':True},headers={'X-CSRF-Token':v.csrf}).status_code==200
    approve((v.client,v.sessions,v.ids,v.csrf,None,v.login))
    monkeypatch.setattr(invoices,'product_images',lambda snapshot:([photo() for _ in snapshot['lines']],[{'state':'SNAPSHOTTED'} for _ in snapshot['lines']]))
    events=[];monkeypatch.setattr(media,'send_media',lambda phone,mid,data:events.append(data['media_type']) or ('SENT','wamid.cart.invoice.'+str(len(events))))
    # Confirm without dispatching subsequent payment stages before archive.
    r=v.state().run;v.wire(f'ppq:{r.token}:{r.step}:0')
    assert v.state().data['mode']=='FROZEN'
    assert q.dispatch_one(v.sessions) and not events
    with v.sessions() as db:
        doc=db.query(Invoice).one();assert len(doc.snapshot['lines'])==2 and doc.snapshot['service']=='1800.00'
        assert doc.snapshot['total']=='91800.00';iid=doc.id
        receipt=db.query(Receipt).filter_by(kind='age').first();old=f'ppq:{receipt.token}:{receipt.step}:2';provider=receipt.provider_id
    v.wire(old,provider);assert v.state().data['mode']=='FROZEN' and len(v.state().data['lines'])==2
    assert storage.process_one(v.sessions) and q.dispatch_one(v.sessions) and events==['document']
    assert q.dispatch_one(v.sessions) and q.dispatch_one(v.sessions) and events==['document'] # voice retained; bank image explicitly replaced
    with v.sessions() as db:assert db.query(Invoice).count()==1 and db.get(InvoiceSend,iid).state=='SENT' and not db.query(SalesOrder).count()

from test_railway_media_archive import env,wire


def test_repeated_gender_wrong_context_and_concurrent_add(shopper):
    from concurrent.futures import ThreadPoolExecutor
    v=browsing(shopper)
    with v.sessions() as db:
        r=db.query(Receipt).filter_by(kind='gender').one();token=f'ppq:{r.token}:{r.step}:0';provider=r.provider_id
    version=v.state().version;v.wire(token,provider);assert v.state().version==version and not q.dispatch_one(v.sessions)
    v.wire(token.replace(':0',':1'),'wamid.unrelated');assert v.state().version==version
    v.action('select');v.action('0')
    with v.sessions() as db:row=db.get(Send,v.state().data['active']);token=f'ppb:{row.id}:0';provider=row.provider_id
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda i:v.wire(token,provider,mid='wamid.race.'+str(i)),range(2)))
    assert len(v.state().data['lines'])==1


def test_disable_flag_pauses_checkout_without_reinterpreting_it(shopper,monkeypatch):
    v=add(browsing(shopper));v.action('checkout');monkeypatch.setattr(settings,'BICYCLE_FLOW_MULTI_CART_ENABLED',False)
    from test_question_delivery_details import text
    assert text(v.collection,'Synthetic Recipient').status_code==200
    assert v.state().run.status=='PAUSED' and not q.dispatch_one(v.sessions)


def test_cart_order_adapter_reuses_original_order_and_waits_for_verified_payment(shopper,monkeypatch):
    import question_payment_review as review
    import crm_invoice_service as invoice
    v=add(browsing(shopper));v.action('another');v.action('age');v.action('1');add(v,'no');v.action('checkout');delivery_review(v);v.pref(0)
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True);monkeypatch.setattr(settings,'CRM_INVOICE_ENABLED',True);monkeypatch.setattr(settings,'CRM_INVOICE_FINAL_ENABLED',True)
    # Existing staff adapter is tested with the retained confirmed quote. No
    # Shopify API mutation or synthetic production payment is involved.
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);key=run.definition['steps'][run.step]['key'];answer=run.answers[key];user=db.query(User).filter_by(username='quick-admin').one();conversation=db.get(__import__('models').WhatsAppConversation,v.ids[0])
        order=review.prepare(db,conversation,run,key,answer,user);db.commit();oid=order.id
        assert len(order.lines)==2 and order.grand_total==Decimal('91800.00') and order.delivery_phone=='+94771234567'
        assert review.prepare(db,conversation,run,key,run.answers[key],user).id==oid and review.matching(order,conversation,answer)
        from fastapi import HTTPException
        with pytest.raises(HTTPException):invoice.issue(db,user,invoice.order_snapshot(db,order),'order:'+str(oid),'INV',order=order)
        assert not db.query(SalesPayment).count()
        from crm_invoice_models import InvoicePolicy
        from datetime import date
        monkeypatch.setattr(invoice,'product_images',lambda snapshot:([None]*len(snapshot['lines']),[{'state':'UNAVAILABLE'}]*len(snapshot['lines'])))
        db.add(InvoicePolicy(id=1,version=1,data=deepcopy(invoice.DEFAULT)));db.commit()
        pi=invoice.issue(db,user,invoice.order_snapshot(db,order),'order:'+str(oid),'PI',order=order);db.commit()
        db.add(SalesPayment(sales_order_id=oid,payment_method='BANK_TRANSFER',amount=order.grand_total,payment_date=date.today(),verification_status='VERIFIED',verified_by='quick-admin'))
        order.order_status='CONFIRMED';db.commit()
        final=invoice.issue(db,user,invoice.order_snapshot(db,order),'order:'+str(oid),'INV',order=order);db.commit()
        assert final.order_id==pi.order_id==oid and final.snapshot['outstanding']=='0.00'
        assert invoice.issue(db,user,invoice.order_snapshot(db,order),'order:'+str(oid),'INV',order=order).id==final.id


def test_correction_during_inflight_send_is_retained_not_lost(shopper):
    v=browsing(shopper,2)
    with v.sessions() as db:
        r=db.query(Receipt).filter_by(kind='age').one();token=f'ppq:{r.token}:{r.step}:0';provider=r.provider_id
        run=q.latest(db,v.ids[0]);run.status='SENDING';db.commit()
    v.wire(token,provider)
    assert v.state().data['preferences']['boy_age']=='Over 11 years' and v.state().data['deferred_correction']
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);run.status='WAITING';s=db.get(Session,run.id);c=db.get(__import__('models').WhatsAppConversation,v.ids[0]);shop.apply_deferred(db,c,run,s);db.commit()
    v.dispatch();assert v.state().data['preferences']['boy_age']=='4 years' and len(v.cards)==2


def test_large_cart_summary_uses_text_then_bounded_interactive_controls(shopper,monkeypatch):
    v=add(browsing(shopper));bodies=[]
    monkeypatch.setattr('whatsapp_service.send_whatsapp_text',lambda phone,body,**kw:bodies.append(body) or 'wamid.shopping.full.summary')
    with v.sessions() as db:
        s=db.get(Session,v.state().run.id);d=deepcopy(s.data)
        line=d['lines'][0];d['lines']=[{**line,'id':'child-'+str(i),'title':'Synthetic bicycle '+'long product description '*8} for i in range(8)];shop.touch(s,d);db.commit()
    # A fresh navigation receipt is issued by the existing authorized flow path.
    with v.sessions() as db:run=q.latest(db,v.ids[0]);s=db.get(Session,run.id);shop.prompt(db,run,s,'CART');db.commit()
    v.dispatch();assert len(bodies)==1 and '8.' in bodies[0]
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active']);assert len(row.data['body'])<=1024 and len(row.data['rows'])==10


def test_size_browsing_preserves_actual_child_age(shopper):
    v=browsing(shopper,2);v.action('size');v.action('0');assert len(v.cards)==2
    add(v);line=v.state().data['lines'][0]
    assert line['age']=='Over 11 years' and line['size']=='16' and v.state().data['preferences']['boy_age']=='Over 11 years'


def test_unconsumed_old_product_list_is_rejected_after_correction(shopper):
    v=browsing(shopper);v.action('select')
    with v.sessions() as db:
        row=db.get(Send,v.state().data['active']);token=f'ppb:{row.id}:0';provider=row.provider_id
        age=db.query(Receipt).filter_by(kind='age').one();correction=f'ppq:{age.token}:{age.step}:1';context=age.provider_id
    v.wire(correction,context);v.dispatch();version=v.state().version
    v.wire(token,provider);assert v.state().version==version and not v.state().data['lines']


@pytest.mark.parametrize('shopper',[{'cart':False}],indirect=True)
def test_browsing_without_multi_cart_retains_single_bicycle_checkout(shopper):
    v=browsing(shopper);v.action('select');v.action('0');v.pref(0);delivery_review(v)
    v.pref(0);assert v.state().data['mode']=='FROZEN' and not v.state().data['lines']
    run=v.state().run;answer=run.answers[run.definition['steps'][run.step]['key']]
    assert not answer.get('cart_lines') and answer['price']=='45000.00' and answer['delivery_details']['status']=='CONFIRMED'


@pytest.mark.parametrize('shopper',[{'correct':False}],indirect=True)
def test_correction_flag_does_not_weaken_legacy_tokens_or_disable_new_browse_controls(shopper):
    v=browsing(shopper)
    with v.sessions() as db:row=db.query(Receipt).filter_by(kind='age').one();token=f'ppq:{row.token}:{row.step}:1';provider=row.provider_id
    version=v.state().version;v.wire(token,provider);assert v.state().version==version and len(v.cards)==1
    v.action('age');v.action('1');assert len(v.cards)==2 and v.state().data['preferences']['boy_age']=='8 years'


def test_each_child_retains_own_gender_after_switching_groups(shopper):
    v=add(browsing(shopper));v.action('another');v.action('gender');v.action('1');v.pref(1);add(v,'no')
    lines=v.state().data['lines']
    assert [(l['gender'],l['age']) for l in lines]==[('Boy','4 years'),('Girl','8 years')]


def test_staff_assistance_pauses_and_cannot_restart_automatically(shopper):
    v=browsing(shopper);v.action('help')
    assert v.state().run.status=='PAUSED' and v.state().data['halted'] and not q.dispatch_one(v.sessions)


def test_cart_checkout_does_not_bypass_existing_recipient_validation_flag(shopper,monkeypatch):
    v=add(browsing(shopper));monkeypatch.setattr(settings,'BICYCLE_FLOW_VALIDATION_ENABLED',False);v.action('checkout')
    assert v.state().run.status=='PAUSED' and v.state().data['mode']=='BROWSE' and len(v.state().data['lines'])==1


def test_international_cart_purchaser_is_not_local_delivery_recipient(shopper):
    v=shopper
    with v.sessions() as db:
        c=db.get(C,v.ids[0]);c.phone_number='971501234567';c.customer_name='Synthetic Overseas Purchaser';db.commit()
    add(browsing(v));v.action('checkout');delivery_review(v)
    run=v.state().run;answer=run.answers[run.definition['steps'][run.step]['key']];d=answer['delivery_details']
    assert d['purchaser_whatsapp']=='+971501234567' and d['purchaser_name']=='Synthetic Overseas Purchaser'
    assert d['phone1']=='+94771234567' and d['name']=='අමායා පෙරේරා'
    v.pref(0)
    with v.sessions() as db:
        from models import WhatsAppConversationMessage
        voice=db.query(WhatsAppConversationMessage).filter_by(response_kind='payment_voice').one()
        assert voice.phone_number=='971501234567' and db.get(C,v.ids[0]).phone_number=='971501234567'


def test_existing_question_work_is_not_starved_by_cart_browsing(shopper):
    v=add(browsing(shopper))
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);s=db.get(Session,run.id);shop.prompt(db,run,s,'CART')
        legacy=Run(conversation_id=v.ids[1],flow_id=1,definition={'title':'Unrelated flow','steps':[{'key':'legacy','body':'Unrelated question','options':['Yes','No']}]},status='QUEUED',step=0,answers={},token='legacy-test-token',created_by='quick-admin')
        db.add(legacy);db.commit();rid=legacy.id
    assert q.dispatch_one(v.sessions)
    with v.sessions() as db:
        assert db.get(Run,rid).status=='WAITING' and db.query(Send).filter_by(state='QUEUED').count()==1
    assert q.dispatch_one(v.sessions)


def test_existing_invoice_worker_keeps_priority(monkeypatch):
    import crm_invoice_flow
    calls=[]
    monkeypatch.setattr(crm_invoice_flow,'process_one',lambda s:calls.append('invoice') or True)
    monkeypatch.setattr(shop,'dispatch_one',lambda s:calls.append('browsing') or True)
    assert q.dispatch_one(object()) and calls==['invoice']


def test_uncertain_recommendation_send_is_not_automatically_replayed(shopper,monkeypatch):
    v=shopper;attempts=[]
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',lambda *a,**kw:attempts.append(a) or ('UNKNOWN',None))
    v.dispatch();v.pref(0);v.pref(0)
    assert v.state().run.status=='UNCERTAIN' and v.state().data['halted'] and len(attempts)==1
    q.dispatch_one(v.sessions);assert not q.dispatch_one(v.sessions) and len(attempts)==1


def test_worker_restart_retains_unknown_shopping_claim_without_retry(shopper):
    v=add(browsing(shopper))
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);s=db.get(Session,run.id);row=shop.enqueue(db,run,s,'CART');row.state='SENDING';run.status='SENDING';db.commit();sid=row.id
    assert not q.dispatch_one(v.sessions)
    response=v.client.post(f'/crm/whatsapp/api/conversations/{v.ids[0]}/customer-questions',json={'action':'resume','version':v.state().run.version},headers={'X-CSRF-Token':v.csrf})
    assert response.status_code==409
    with v.sessions() as db:assert db.get(Send,sid).state=='SENDING'


def test_mixed_product_workflow_is_not_partially_enrolled(monkeypatch):
    for flag in shop.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    run=SimpleNamespace(definition={'title':'Bicycle and accessories','steps':[{'key':'age','options':['4 years']},{'key':'bike','type':'products','choose':True,'service':{'collect_delivery':True}},{'key':'accessory','type':'products','choose':False}]},answers={})
    shop.enroll(object(),run)
    assert run.answers=={}


@pytest.mark.parametrize('status',['STOPPED','UNCERTAIN','SENDING'])
def test_disarming_does_not_downgrade_stopped_or_unknown_claims(shopper,monkeypatch,status):
    v=browsing(shopper)
    with v.sessions() as db:
        receipt=db.query(Receipt).filter_by(kind='age').one();token=f'ppq:{receipt.token}:{receipt.step}:1';provider=receipt.provider_id
        q.latest(db,v.ids[0]).status=status;db.commit()
    monkeypatch.setattr(settings,'BICYCLE_FLOW_MULTI_CART_ENABLED',False)
    v.wire(token,provider)
    assert v.state().run.status==status and not q.dispatch_one(v.sessions)


def test_genuine_age_change_same_recommendations_reuses_accepted_cards(shopper):
    v=shopper
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);definition=deepcopy(run.definition);step=definition['steps'][1]
        step['options']=['4 years','5 years','8 years','Over 11 years'];step['next']=['boy16','boy16','boy20','boy26'];run.definition=q.validate(definition);db.commit()
    browsing(v);v.action('age');v.action('1')
    assert v.state().data['preferences']['boy_age']=='5 years' and len(v.cards)==1 and len(v.state().data['groups'])==2


def test_failed_product_delivery_cannot_be_selected_from_cached_list(shopper):
    v=browsing(shopper);v.action('select')
    with v.sessions() as db:
        from models import WhatsAppConversationMessage
        db.query(WhatsAppConversationMessage).filter_by(response_kind='question_product').one().send_status='failed';db.commit()
    v.action('0');assert not v.state().data['lines'] and v.state().run.status=='PAUSED'


@pytest.mark.parametrize('size',['14','18','24','27.5'])
def test_catalogue_stated_sizes_are_retained_instead_of_age_guide(size):
    session=SimpleNamespace(data={'preferences':{'gender':'Boy','age':'4 years'}})
    age,gender,actual=shop.dimensions(session,{'title':'Controlled bicycle '+size+' inch','variant_title':'Red'})
    assert actual==size and age=='4 years' and gender=='Boy'


def test_staff_stop_wins_race_with_unknown_send_bookkeeping(shopper,monkeypatch):
    v=shopper;v.dispatch();v.pref(0)
    run=v.state().run;v.wire(f'ppq:{run.token}:{run.step}:0');assert q.dispatch_one(v.sessions) # Prepare the group only.
    monkeypatch.setattr('whatsapp_service.send_whatsapp_image',lambda *a,**kw:('UNKNOWN',None))
    original=v.sessions.class_.rollback;stopped=[]
    def rollback(session):
        original(session)
        if not stopped:
            stopped.append(True)
            with v.sessions() as other:
                current=q.latest(other,v.ids[0]);current.status='STOPPED';shop.halt(other,current,'stop');other.commit()
    monkeypatch.setattr(v.sessions.class_,'rollback',rollback)
    assert q.dispatch_one(v.sessions)
    assert stopped and v.state().run.status=='STOPPED'
    with v.sessions() as db:assert db.query(Send).filter_by(state='UNCERTAIN').count()==1


def production_definition(service=None):
    """Synthetic saved flow with exact production keys; no production records."""
    service=service or {'collect_delivery':True,'charge':'1800'}
    leaves=[]
    for gender in ['boy','girl']:
        for size in ['12','16','20','24_26']:
            n=len(leaves)+1
            leaves.append({'key':'send'+('girlsize' if gender=='girl' else 'boysize')+size,'type':'products','choose':True,
                'products':[{'product_id':f'gid://shopify/Product/{n}','variant_id':f'gid://shopify/ProductVariant/{n}01','label':'බයිසිකලය '+size}], 'service':deepcopy(service)})
    return {'title':'Bicycles','steps':[
        {'key':'product','body':'පුතාටද දුවටද?','options':['පිරිමි ළමයාට','ගැහැණු ළමයාට'],'next':['boyage','girlage']},
        *[{'key':gender+'age','type':'list','body':'වයස කීයද?','options':['අවුරුදු 2 - 3','අවුරුදු 4 - 5','අවුරුදු 6 - 10','අවුරුදු 11 ට වැඩි'],
           'next':['send'+('girlsize' if gender=='girl' else 'boysize')+size for size in ['12','16','20','24_26']]} for gender in ['boy','girl']],*leaves]}


def test_legacy_classifier_requires_bicycle_options_and_routes():
    definition=production_definition();step=definition['steps'][0]
    assert shop.enrollment_eligibility(definition)=={'eligible':True,'rejection_reasons':[],'preference_counts':{'age':2,'gender':1},'product_steps':8}
    standard=deepcopy(definition);standard['steps'][0]['key']='gender';standard['steps'][3]['key']='product';standard['steps'][1]['next'][0]='product'
    assert shop.enrollment_eligibility(standard)['eligible']
    assert shop.preference(standard['steps'][3],standard) is None
    assert shop.preference(step) is None
    for mutate in [lambda d:d.update(title='Gift packs'),lambda d:d['steps'][0].update(options=['Bicycle','Helmet']),lambda d:d['steps'][0].update(options=['Boy or girl','Girl']),
                   lambda d:d['steps'][0].update(next=['girlage','boyage']),lambda d:d['steps'][1].update(next=['missing']*4),
                   lambda d:d['steps'][-1].update(choose=False)]:
        invalid=deepcopy(definition);mutate(invalid)
        assert shop.preference(invalid['steps'][0],invalid) is None
        assert not shop.enrollment_eligibility(invalid)['eligible']
    assert shop.preference({'key':'boyage'})=='age' and shop.preference({'key':'girlage'})=='age'
    assert shop.preference({'key':'product','options':['Boy','Girl']}) is None
    for key in ['age','boy_age','age_girl','gender','child_gender','gender_child']:
        assert shop.preference({'key':key})==('age' if 'age' in key else 'gender')


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_old_age_gender_history_dimensions_and_checkout(shopper):
    v=browsing(shopper,3)
    assert v.state().data['preferences']=={'product':'පිරිමි ළමයාට','boyage':'අවුරුදු 11 ට වැඩි'}
    with v.sessions() as db:
        age=db.query(Receipt).filter_by(kind='age').one();old=f'ppq:{age.token}:{age.step}:1';provider=age.provider_id
    v.wire(old,provider);v.dispatch()
    assert v.state().data['preferences']['boyage']=='අවුරුදු 4 - 5' and len(v.cards)==2
    version=v.state().version;v.wire(old,provider);assert v.state().version==version
    add(v);first=v.state().data['lines'][0]
    assert first['age']=='අවුරුදු 4 - 5' and first['gender']=='පිරිමි ළමයාට' and first['size']=='16'
    v.action('another');v.action('gender');v.action('1');v.pref(2)
    assert v.state().data['preferences']=={'product':'ගැහැණු ළමයාට','girlage':'අවුරුදු 6 - 10'}
    add(v,'no');second=v.state().data['lines'][1]
    assert second['age']=='අවුරුදු 6 - 10' and second['gender']=='ගැහැණු ළමයාට' and second['size']=='20'
    assert len(v.state().data['groups'])==3 and len(v.cards)==3
    v.action('another');v.action('history');v.action(next(iter(v.state().data['groups'])))
    assert len(v.cards)==3 and len(v.state().data['lines'])==2
    v.action('checkout');delivery_review(v);v.pref(0)
    assert v.state().data['mode']=='FROZEN'
    version=v.state().version;v.wire(old,provider);assert v.state().version==version


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_original_gender_receipt_and_cross_branch_age(shopper):
    v=browsing(shopper,3)
    with v.sessions() as db:
        gender=db.query(Receipt).filter_by(kind='gender').one();old=f'ppq:{gender.token}:{gender.step}:1';provider=gender.provider_id
        age=db.query(Receipt).filter_by(kind='age').one();old_age=f'ppq:{age.token}:{age.step}:1';age_provider=age.provider_id
    v.wire(old,provider);v.dispatch()
    assert v.state().data['preferences']=={'product':'ගැහැණු ළමයාට'}
    v.wire(old_age,age_provider);v.dispatch()
    assert v.state().data['preferences']=={'product':'ගැහැණු ළමයාට','girlage':'අවුරුදු 4 - 5'}
    assert not v.state().data['lines'] and len(v.cards)==2


# Exercise the existing full integration/protection assertions with exact legacy
# definitions as well as the original standard-key fixtures above.
@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_combined_encrypted_invoice(shopper,monkeypatch,env,wire):
    test_confirmed_combined_invoice_archive_voice_image_and_frozen_corrections(shopper,monkeypatch,env,wire)


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_canonical_order_idempotency(shopper,monkeypatch):
    test_cart_order_adapter_reuses_original_order_and_waits_for_verified_payment(shopper,monkeypatch)


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_takeover(shopper,monkeypatch):
    test_stock_price_and_takeover_preserve_cart(shopper)


@pytest.mark.parametrize('shopper',[{'legacy':True}],indirect=True)
def test_legacy_duplicate_context_concurrency(shopper):
    test_repeated_gender_wrong_context_and_concurrent_add(shopper)
