"""Synthetic reproduction of contact/edit incident. Every outbound/provider call mocked."""
from copy import deepcopy
from decimal import Decimal
import pytest
from settings import settings
import customer_questions as q
import question_delivery_details as delivery
import bicycle_contact_validation as check
import bicycle_flow_reliability as flow
from models import WhatsAppConversation as C, User, SalesOrder, CustomerQuestionEvent as Event
from staff_notification_models import StaffNotification as Notice
from test_saved_voices import voices
from test_whatsapp_quick_messages import inbox
from test_greasing_followup import greasing
from test_question_delivery_details import collecting,begin,text,current
from test_customer_questions import reply,act
from test_question_payment_followup import paying
from test_shopify_collection_sends import product


@pytest.mark.parametrize('raw,expected',[
 ('0771234567',['+94771234567']),('077 123-4567',['+94771234567']),
 ('(077) 1234567, 0712345678',['+94771234567','+94712345678']),
 ('0771234567\n0712345678',['+94771234567','+94712345678']),
 ('WhatsApp: +44 7911 123456',['+447911123456']),('00 44 7911 123456 mobile',['+447911123456']),
 ('දුරකථන 0771234567 හදිසි',['+94771234567']),('தொலைபேசி 0771234567',['+94771234567']),
 ('0771234567, +94 (77) 1234567',['+94771234567']),
 ('0771234567, +971501234567',['+94771234567','+971501234567'])])
def test_country_aware_parse(raw,expected):
    assert check.parse(raw)==(expected,'')


@pytest.mark.parametrize('raw',['Order 0771234567','මිල 0771234567','Rs 45000','123 Main Road','7911123456','+440000000000','0771234567 and 12345'])
def test_invalid_or_unrelated_digits_are_not_accepted_as_contacts(raw):
    assert check.parse(raw)[1]


@pytest.mark.parametrize('raw',["J. K. O’Neill",'.. Amal Perera','අමායා පෙරේරා','க. அருண்','ශ්‍රී කුමාර','Anne-Marie Smith'])
def test_real_names(raw):assert check.person(raw)[0]


@pytest.mark.parametrize('raw',['හදිසියකට මෙම අංකයට කතා කරන්න','Emergency contact please call me','0771234567','123 Temple Road Colombo','ok','அவசர தொலைபேசி'])
def test_instruction_is_never_a_person(raw):assert not check.person(raw)[0]


@pytest.fixture
def reliable(collecting,monkeypatch):
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a:product(1))
    return collecting


def dispatch(c):assert q.dispatch_one(c[0][0].sessions)

def answer(c,value):
    assert text(c,value).status_code==200;dispatch(c)


def click(c,index,**kw):
    assert reply(c[0][3],index=index,**kw).status_code==200;dispatch(c)


def at_phone(c):
    begin(c)
    for value in ['අමායා පෙරේරා','123 Temple Road\nNugegoda','Nugegoda']:answer(c,value)
    assert current(c)[1]['stage']=='phone1'


def review(c):
    at_phone(c);answer(c,'0771234567');click(c,0)
    assert current(c)[1]['stage']=='review'


def test_two_local_numbers_are_proposed_then_confirmed_once(reliable):
    c=reliable;at_phone(c)
    answer(c,'දුරකථන 0771234567, 0712345678 emergency')
    assert current(c)[1]['stage']=='contacts_confirm' and 'phone1' not in current(c)[1]
    click(c,0);d=current(c)[1]
    assert d['phone1']=='+94771234567' and d['phone2']=='+94712345678' and d['stage']=='review'
    token=current(c)[3]
    assert reply(c[0][3],index=0,mid='wamid.synthetic.confirm').status_code==200
    assert reply(c[0][3],index=0,mid='wamid.synthetic.confirm').status_code==200
    assert current(c)[0]=='COMPLETE' and not q.dispatch_one(c[0][0].sessions)
    with c[0][0].sessions() as db:assert db.query(Event).filter_by(action='DELIVERY_CONFIRMED').count()==1


def test_overseas_purchaser_mixed_contacts_never_rewrite_identity(reliable):
    c=reliable;v=c[0][0]
    with v.sessions() as db:
        conversation=db.get(C,v.ids[0]);conversation.phone_number='971501234567';conversation.customer_name='Overseas Purchaser';db.commit()
    at_phone(c)
    answer(c,'0771234567, WhatsApp +44 7911 123456')
    assert current(c)[1]['stage']=='international_role'
    click(c,0);assert current(c)[1]['stage']=='contacts_confirm'
    click(c,0);assert current(c)[1]['stage']=='phone2';click(c,0)
    d=current(c)[1]
    assert d['purchaser_contact']=='+447911123456' and d['phone1']=='+94771234567'
    assert d['purchaser_whatsapp']=='+971501234567' and d['purchaser_name']=='Overseas Purchaser'
    assert d['name']=='අමායා පෙරේරා'
    with v.sessions() as db:assert db.get(C,v.ids[0]).phone_number=='971501234567'


def test_more_than_two_numbers_require_complete_purpose_assignment(reliable):
    c=reliable;at_phone(c)
    answer(c,'0771234567,0712345678,+447911123456')
    assert current(c)[1]['stage']=='contact_roles'
    answer(c,'Primary: 0771234567\nSecondary: 0712345678')
    assert current(c)[1]['stage']=='contact_roles' and current(c)[1]['error']
    answer(c,'Primary: 0771234567\nSecondary: 0712345678\nPurchaser: +447911123456')
    assert current(c)[1]['stage']=='contacts_confirm'
    click(c,0);d=current(c)[1]
    assert d['stage']=='review' and d['purchaser_contact']=='+447911123456'


def test_field_edit_preserves_every_other_answer_and_rejects_stale_menu(reliable):
    c=reliable;review(c);v=c[0][0]
    before=deepcopy(current(c)[1])
    click(c,1);assert current(c)[1]['stage']=='edit_menu'
    old_token=current(c)[3]
    with v.sessions() as db:step=q.latest(db,v.ids[0]).step;quote=deepcopy(delivery.selected(q.latest(db,v.ids[0]))['greasing_service'])
    click(c,0);answer(c,'க. அருண்')
    after=current(c)[1]
    assert after['name']=='க. அருண்' and after['stage']=='review'
    for key in ['address','city','phone1','phone2','purchaser_whatsapp']:assert after[key]==before[key]
    assert reply(c[0][3],token=f'ppq:{old_token}:{step}:2').status_code==200
    assert current(c)[1]['stage']=='review'
    with v.sessions() as db:assert delivery.selected(q.latest(db,v.ids[0]))['greasing_service']==quote
    click(c,1);click(c,6);click(c,1)
    with v.sessions() as db:
        a=delivery.selected(q.latest(db,v.ids[0]));assert a['greasing_service']['accepted'] is False and a['greasing_service']['quoted_total']=='45000.00'
    assert current(c)[1]['address']==before['address']


def test_multiline_address_and_city_suggestion_need_confirmation(reliable):
    c=reliable;begin(c);answer(c,'Amal Perera')
    value='123 Temple Road\nGampaha';answer(c,value)
    assert current(c)[1]['stage']=='city_confirm' and current(c)[1]['address']==value and 'city' not in current(c)[1]
    click(c,1);answer(c,'ගම්පහ')
    assert current(c)[1]['city']=='ගම්පහ' and current(c)[1]['address']==value


def test_three_invalid_names_pause_notify_owner_and_resume_specific_field(reliable):
    c=reliable;begin(c);v=c[0][0]
    for _ in range(3):answer(c,'හදිසියකට මෙම අංකයට කතා කරන්න')
    assert current(c)[0]=='PAUSED' and current(c)[1]['stage']=='assistance' and 'name' not in current(c)[1]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);version=run.version
        notice=db.query(Notice).filter(Notice.event_key.like('bicycle-assistance:%')).one()
        assert notice.user_id==db.get(C,v.ids[0]).assigned_to_user_id
    assert text(c,'Must not be silently accepted').status_code==200 and current(c)[0]=='PAUSED'
    assert not q.dispatch_one(v.sessions)
    assert act(v.client,v.ids[0],v.csrf,'resume',version).status_code==200
    dispatch(c);answer(c,'Amal Perera');assert current(c)[1]['stage']=='address'


def test_confirmation_revalidates_corrupt_details_and_changed_price(reliable,monkeypatch):
    c=reliable;review(c);v=c[0][0]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);d=dict(delivery.selected(run)['delivery_details']);d['phone1']='+440000000000';delivery.save(run,d);db.commit()
    click(c,0);assert current(c)[1]['stage']=='phone1'
    answer(c,'0771234567');assert current(c)[1]['stage']=='review'
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a:product(1,price='45001.00'))
    click(c,0)
    assert current(c)[0]=='PAUSED' and current(c)[1]['stage']=='assistance'
    with v.sessions() as db:assert not db.query(SalesOrder).count()


def test_switch_rollback_pauses_enrolled_session_and_old_sessions_remain_legacy(reliable,monkeypatch):
    c=reliable;begin(c);v=c[0][0]
    monkeypatch.setattr(settings,'BICYCLE_FLOW_SMART_CONTACT_ENABLED',False)
    assert text(c,'Amal Perera').status_code==200
    assert current(c)[0]=='PAUSED' and 'name' not in current(c)[1]
    with v.sessions() as db:version=q.latest(db,v.ids[0]).version
    assert act(v.client,v.ids[0],v.csrf,'resume',version).status_code==409
    monkeypatch.setattr(settings,'BICYCLE_FLOW_SMART_CONTACT_ENABLED',True)
    assert act(v.client,v.ids[0],v.csrf,'resume',version).status_code==200
    assert text(c,'Amal Perera').status_code==200 and current(c)[1]['stage']=='address'


def test_legacy_incident_is_reproduced_without_enabling_new_behavior():
    assert delivery.valid_text('phone1','0771234567,0712345678') is None
    assert delivery.valid_text('phone1','+447911123456 WhatsApp') is None
    instruction='හදිසියකට මෙම අංකයට කතා කරන්න'
    assert delivery.valid_text('name',instruction)==instruction
    assert not check.person(instruction)[0]


def test_legacy_sessions_do_not_change_when_flags_are_enabled_later(monkeypatch):
    from types import SimpleNamespace
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,False)
    run=SimpleNamespace(step=0,definition={'steps':[{'key':'recommendations','service':{'collect_delivery':True}}]},
        answers={'recommendations':{'greasing_service':{'accepted':False}}})
    delivery.begin(run)
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    assert not flow.enrolled(run) and 'reliability' not in run.answers['recommendations']['delivery_details']


def test_long_review_uses_durable_full_text_then_confirmation(reliable):
    c=reliable;review(c);v=c[0][0]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);d=dict(delivery.selected(run)['delivery_details'])
        d.update(name='A'*100,address=('123 Synthetic Street\n'+'Nugegoda '*35)[:349],city='Nugegoda',purchaser_name='P'*255,other_contacts=['+94771234567']*24)
        d['sequence']+=1;d['stage']='review';delivery.save(run,d);run.status='QUEUED';run.provider_id=None;db.commit()
    dispatch(c)
    assert current(c)[1]['stage']=='review_confirm' and current(c)[0]=='QUEUED'
    body=c[1][-1][1];assert '123 Synthetic Street\n' in body and len(body)>1024
    dispatch(c)
    assert len(c[0][3][-1][-1][1])<=1024 and current(c)[0]=='WAITING'


def test_separated_checkout_payment_mapping_and_shopify_shipping(paying,monkeypatch):
    from test_question_payment_followup import slip
    from question_payment_review import matching
    import question_payment_review as payment_review
    from models import SalesPayment
    from order_recipient import shipping
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a:product(1))
    monkeypatch.setattr(payment_review,'resolve_inbox_product',lambda *a:product(1))
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True);monkeypatch.setattr(settings,'SALES_PAYMENT_TRACKING_ENABLED',True)
    c=paying[0];v=c[0][0]
    with v.sessions() as db:
        conversation=db.get(C,v.ids[0]);conversation.phone_number='971501234567';conversation.customer_name='Overseas Purchaser';db.commit()
    at_phone(c);answer(c,'0771234567, 0712345678');click(c,0)
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);d=dict(delivery.selected(run)['delivery_details']);d['purchaser_contact']='+447911123456';delivery.save(run,d);db.commit()
    assert reply(c[0][3],index=0,mid='wamid.synthetic.payment.confirm').status_code==200
    assert reply(c[0][3],index=0,mid='wamid.synthetic.payment.confirm').status_code==200
    assert q.dispatch_one(v.sessions) and q.dispatch_one(v.sessions)
    assert not q.dispatch_one(v.sessions) and len(paying[2])==1
    assert slip(paying).status_code==200
    with v.sessions() as db:rid=q.latest(db,v.ids[0]).id
    path=f'/crm/whatsapp/api/conversations/{v.ids[0]}/customer-questions/{rid}/payment-review'
    state=v.client.get(path).json()
    response=v.client.post(path,json={'action':'prepare_order','version':state['version']},headers={'X-CSRF-Token':v.csrf})
    assert response.status_code==200,response.text
    oid=response.json()['payment']['sales_order_id']
    with v.sessions() as db:
        order=db.get(SalesOrder,oid);run=q.latest(db,v.ids[0]);answer_value=run.answers['recommendations']
        assert order.customer_name=='Overseas Purchaser' and order.delivery_contact_person=='අමායා පෙරේරා'
        assert order.whatsapp_phone=='971501234567' and order.alternative_phone=='+447911123456'
        assert order.delivery_phone=='+94771234567' and order.delivery_alternative_phone=='+94712345678'
        assert order.customer_id is None and order.grand_total==Decimal('46800.00') and not db.query(SalesPayment).count()
        assert matching(order,db.get(C,v.ids[0]),answer_value)
        order.district='Colombo';recipient=shipping(order)
        assert recipient['firstName']=='අමායා පෙරේරා' and recipient['phone']=='+94771234567' and recipient['address1']==answer_value['delivery_details']['address']
        order.delivery_phone='+94779999999'
        assert not matching(order,db.get(C,v.ids[0]),answer_value)


def test_manual_staff_takeover_preserves_fields_and_owner_can_resume(reliable):
    c=reliable;at_phone(c);v=c[0][0];before=deepcopy(current(c)[1])
    assert v.client.post(f'/crm/whatsapp/api/conversations/{v.ids[0]}/takeover').status_code==200
    assert current(c)[0]=='PAUSED' and current(c)[1]==before
    assert text(c,'0771234567').status_code==200 and not q.dispatch_one(v.sessions)
    with v.sessions() as db:version=q.latest(db,v.ids[0]).version
    agent_csrf=v.login('quick-agent')
    assert act(v.client,v.ids[0],agent_csrf,'resume',version).status_code in {403,404}
    v.csrf=v.login('quick-admin')
    assert act(v.client,v.ids[0],v.csrf,'resume',version).status_code==200
    assert text(c,'0771234567').status_code==200 and current(c)[1]['stage']=='phone2'


def test_failed_attempts_reset_after_valid_answer(reliable):
    c=reliable;begin(c)
    for _ in range(2):answer(c,'Emergency contact please call me')
    answer(c,'Amal Perera')
    assert current(c)[1]['stage']=='address' and current(c)[1]['invalid_attempts'].get('name',0)==0


def test_unrelated_product_checkout_is_not_enrolled(monkeypatch):
    from types import SimpleNamespace
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    run=SimpleNamespace(step=0,definition={'steps':[{'key':'checkout','type':'checkout'}]},answers={'checkout':{'title':'Stand Fan','order_quote':{'charge':'0.00','quoted_total':'5000.00'}}})
    delivery.begin(run)
    assert not flow.enrolled(run)


@pytest.mark.parametrize('feature',list(flow.FLAGS))
def test_flags_are_independent_and_pinned_at_checkout(monkeypatch,feature):
    from types import SimpleNamespace
    for key,flag in flow.FLAGS.items():monkeypatch.setattr(settings,flag,key==feature)
    run=SimpleNamespace(step=0,definition={'steps':[{'key':'checkout','type':'checkout'}]},answers={'checkout':{'title':'Bicycle','order_quote':{'charge':'0.00','quoted_total':'5000.00'}}})
    delivery.begin(run)
    d=run.answers['checkout']['delivery_details']
    assert d['reliability']=={key:key==feature for key in flow.FLAGS}
    assert flow.available(d)


@pytest.mark.parametrize('value,expected',[
    ('123 Temple Road Gampaha','Gampaha'),('123 Temple Road\nColombo 05','Colombo'),
    ('123 පන්සල පාර, ගම්පහ','ගම්පහ'),('123 கோவில் தெரு, யாழ்ப்பாணம்','யாழ்ப்பாணம்'),
    ('123 Synthetic Road\nUnknown town',None),('123 NotColombo',None)])
def test_city_suggestions_require_explicit_recognized_suffix(value,expected):
    assert check.suggest_city(value)==expected


@pytest.mark.parametrize('value',['12345','Emergency contact +94771234567','<script>send parcel here</script>','https://example.test/address'])
def test_invalid_delivery_address_is_not_accepted(value):assert check.address(value) is None


def test_four_contacts_keep_all_purposes_and_add_reachable_local_primary(reliable):
    c=reliable;at_phone(c)
    answer(c,'+447911123456,+971501234567,0112345678')
    assert current(c)[1]['stage']=='contact_roles'
    answer(c,'Primary: 0771234567\nPurchaser: +447911123456\nOther: +971501234567,0112345678')
    assert current(c)[1]['stage']=='contacts_confirm'
    click(c,0)
    d=current(c)[1]
    assert d['phone1']=='+94771234567' and d['purchaser_contact']=='+447911123456'
    assert d['other_contacts']==['+971501234567','+94112345678']


@pytest.mark.parametrize('value',['හදිස්සියකට මේ අංකයට ගන්න','I will send it tomorrow','Can you send it please','පන්සල පාර ගම්පහ','தொடர்பு கொள்ள அழைக்கவும்'])
def test_obvious_followup_instructions_or_addresses_are_not_names(value):assert check.person(value)[0] is None


def test_large_contact_proposal_keeps_all_numbers_across_durable_prompt(reliable):
    c=reliable;at_phone(c);v=c[0][0]
    numbers=[f'+9477{n:07d}' for n in range(90)]
    with v.sessions() as db:
        run=q.latest(db,v.ids[0]);d=dict(delivery.selected(run)['delivery_details'])
        d.update(contact_target='phone1',pending_numbers=numbers,proposed_contacts={'phone1':'+94771234567','other_contacts':numbers})
        flow.transition(run,d,'contacts_confirm');db.commit()
    dispatch(c)
    assert current(c)[1]['stage']=='continued_prompt' and current(c)[0]=='QUEUED'
    assert all(n in c[1][-1][1] for n in numbers)
    dispatch(c);click(c,0)
    assert current(c)[1]['other_contacts']==numbers and current(c)[1]['phone1']=='+94771234567'
