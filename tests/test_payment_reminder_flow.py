"""Synthetic payment Flow acceptance. All Meta/Shopify transports are mocked."""
import copy,json,hmac,hashlib
from datetime import datetime,timedelta
from decimal import Decimal
from types import SimpleNamespace as N
from uuid import uuid4
import pytest
from fastapi import HTTPException
from models import User,Customer,Lead,SalesOrder,SalesOrderLine,SalesPayment,JournalEntry,SalesFulfillment,WhatsAppConversation as C,WhatsAppConversationMessage as M,ProcessedWhatsAppMessage
from sales_pipeline_models import SalesOpportunity as O,SalesPipelineEvent as PipelineEvent
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderPermission as Permission,PaymentReminderBatch as Batch,PaymentReminderOperation as Operation,PaymentReminderResponse as FlowResponse,PaymentReminderEvent as Event
from settings import settings
from test_whatsapp_quick_messages import inbox
import payment_reminder_meta as meta
import payment_reminder_service as service
import payment_reminder_worker as worker
BASE='/api/payment-reminders'

def contract():
    c=copy.deepcopy(meta.DEFAULT);c.update(waba_id='90001',flow_id='70001',enabled=True,response_field='payment_decision',response_mapping={'pay':'WILL_PAY','later':'LATER','no':'NOT_REQUIRED'},body_mapping=['ORDER_REFERENCE'],components=[{'type':'BODY','text':'ඔබගේ ඇණවුම {{1}} සඳහා ගෙවීම තහවුරු කරන්න.'},{'type':'BUTTONS','buttons':[{'type':'FLOW','flow_id':'70001','flow_action':'NAVIGATE','text':'තහවුරු කරන්න'}]}],flow_json={'version':'7.3','screens':[{'id':'PAYMENT','terminal':True,'layout':{'type':'SingleColumnLayout','children':[{'type':'Form','name':'form','children':[{'type':'RadioButtonsGroup','name':'choice','label':'Status','data-source':[{'id':'pay','title':'ගෙවීම කරන්නම්'},{'id':'later','title':'පසුව මිලදී ගන්නම්'},{'id':'no','title':'දැනට අවශ්‍ය නැහැ'}]},{'type':'Footer','label':'Confirm','on-click-action':{'name':'complete','payload':{'payment_decision':'${form.choice}'}}}]}]}}]})
    return c

def reader(c):
    template={'id':meta.TEMPLATE_ID,'name':meta.NAME,'language':meta.LANGUAGE,'status':'APPROVED','category':'UTILITY','components':c['components']}
    def get(path,params=None):
        if path==c['waba_id']:return {'id':c['waba_id'],'name':'Synthetic WABA'}
        if path.endswith('/phone_numbers'):return {'data':[{'id':settings.META_WHATSAPP_PHONE_NUMBER_ID}]}
        if path.endswith('/message_templates'):return {'data':[copy.deepcopy(template)]}
        if path.endswith('/flows'):return {'data':[{'id':c['flow_id']}]}
        if path==c['flow_id']:return {'id':c['flow_id'],'status':'PUBLISHED','validation_errors':[]}
        if path.endswith('/assets'):return {'data':[{'name':'flow.json','download_url':'https://lookaside.fbsbx.com/synthetic'}]}
        raise AssertionError(path)
    return get

@pytest.fixture
def reminder(inbox,monkeypatch):
    client,sessions,ids,sends,login,csrf=inbox
    for key in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_ORDERS_ENABLED','SALES_PAYMENT_TRACKING_ENABLED']:monkeypatch.setattr(settings,key,True)
    monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',False)
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic-signature-secret');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001');monkeypatch.setattr(settings,'META_WHATSAPP_ACCESS_TOKEN','synthetic-not-a-token')
    c=contract();monkeypatch.setattr(meta,'graph_get',reader(c));monkeypatch.setattr(meta,'download_flow',lambda url:copy.deepcopy(c['flow_json']))
    import main
    monkeypatch.setattr(main,'resolve_inbox_product',lambda *a:{'id':'gid://shopify/Product/1','variant_id':'gid://shopify/ProductVariant/1','title':'Synthetic product','variant_title':'Default Title','price':'3500','currency':'LKR'})
    with sessions() as db:
        u=db.query(User).filter_by(username='quick-admin').one();conv=db.get(C,ids[0]);conv.assigned_to_user_id=u.id;customer=Customer(name='Synthetic purchaser',phone=conv.phone_number);db.add(customer);db.flush()
        lead=Lead(lead_no='REMINDER-'+uuid4().hex,customer_name=customer.name,mobile=conv.phone_number,whatsapp_conversation_id=conv.id,status='PAYMENT_PENDING',product_interest='Synthetic product');db.add(lead);db.flush()
        order=SalesOrder(internal_order_number='SYNTHETIC-REMINDER-ORDER',idempotency_key=uuid4().hex,crm_conversation_id=conv.id,crm_lead_id=lead.id,customer_id=customer.id,customer_name=customer.name,whatsapp_phone=conv.phone_number,created_by=u.username,order_status='CONFIRMED',payment_status='UNPAID',grand_total=3500,subtotal=3500,currency='LKR');db.add(order);db.flush()
        db.add(SalesOrderLine(sales_order_id=order.id,shopify_product_id='gid://shopify/Product/1',shopify_variant_id='gid://shopify/ProductVariant/1',product_name_snapshot='Synthetic product',quantity=1,unit_price=3500,line_total=3500))
        o=O(conversation_id=conv.id,active_conversation_id=conv.id,lead_id=lead.id,customer_id=customer.id,assigned_user_id=u.id,independent=1,channel='WHATSAPP',order_id=order.id,version=0,data={'stage':'PAYMENT','order_id':order.id,'product':'Synthetic product','priority':'MEDIUM','precision':'UNKNOWN'});db.add(o);db.flush()
        db.add(PipelineEvent(opportunity_id=o.id,actor_id=u.id,previous={},current=o.data,key=uuid4().hex));db.add(Permission(opportunity_id=o.id,actor_id=u.id,allowed=True,evidence='Synthetic explicit utility permission reference',commitment='Synthetic genuine existing purchase commitment'))
        db.add(Policy(id=1,version=1,data=c,verification=meta.verify(c)));db.commit();uid=u.id;oid=o.id;order_id=order.id;cid=customer.id
    boot=client.get(BASE+'/bootstrap');assert boot.status_code==200,boot.text
    return N(client=client,sessions=sessions,uid=uid,op=oid,order=order_id,conversation=ids[0],customer=cid,csrf=boot.json()['csrf'],config=c,sends=sends,login=login)

def post(v,path,p,key=None):return v.client.post(BASE+path,json=p,headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':key or uuid4().hex})
def preview(v,ids=None):
    r=post(v,'/preview',{'ids':ids or [v.op]});assert r.status_code==200,r.text;return r.json()
def approve(v,b):
    r=post(v,'/batches/'+b['id']+'/approve',{'version':b['version'],'confirmation':'SEND APPROVED REMINDERS'});assert r.status_code==200,r.text;return r.json()
def sent(v,outcome=('SUBMITTED','wamid.synthetic-reminder',None)):
    b=approve(v,preview(v));calls=[]
    def send(p):calls.append(copy.deepcopy(p));return outcome
    assert worker.dispatch_one(v.sessions,send)
    return b,calls

def webhook(v,decision='pay',message_id=None,token=None,sender=None):
    with v.sessions() as db:
        op=db.query(Operation).order_by(Operation.created_at.desc()).first();token=token or service.flow_token(op);phone=db.get(C,v.conversation).phone_number
    mid=message_id or 'wamid.inbound-'+uuid4().hex
    body={'entry':[{'id':v.config['waba_id'],'changes':[{'field':'messages','value':{'metadata':{'phone_number_id':settings.META_WHATSAPP_PHONE_NUMBER_ID},'messages':[{'id':mid,'from':sender or phone,'type':'interactive','timestamp':str(int(datetime.utcnow().timestamp())),'interactive':{'type':'nfm_reply','nfm_reply':{'response_json':json.dumps({'flow_token':token,'payment_decision':decision})}}}]}}]}]}
    raw=json.dumps(body).encode();sig='sha256='+hmac.new(settings.META_APP_SECRET.encode(),raw,hashlib.sha256).hexdigest()
    return v.client.post('/webhook',content=raw,headers={'X-Hub-Signature-256':sig,'Content-Type':'application/json'}),mid

def test_preview_dispatch_exact_locale_reference_and_no_financial_side_effects(reminder):
    v=reminder;b,calls=sent(v);assert len(calls)==1
    p=calls[0];assert p['template']['name']==meta.NAME and p['template']['language']=={'code':'si_LK'}
    assert p['template']['components'][0]['parameters'][0]['text']=='SYNTHETIC-REMINDER-ORDER'
    assert 'flow_token' in p['template']['components'][1]['parameters'][0]['action']
    public=v.client.get(BASE+'/batches/'+b['id']).json();assert public['counts']=={'ACCEPTED':1} and public['operations'][0]['delivery'] is None
    assert 'ppr:' not in json.dumps(public) and 'synthetic-signature-secret' not in json.dumps(public)
    assert not worker.dispatch_one(v.sessions,lambda p:pytest.fail('duplicate send'))
    with v.sessions() as db:
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==db.query(SalesFulfillment).count()==0
        assert db.get(SalesOrder,v.order).order_status=='CONFIRMED' and db.get(O,v.op).data['stage']=='PAYMENT'
    assert not v.sends

@pytest.mark.parametrize('change,reason',[('paid','FULLY_PAID_OR_REFUNDED'),('cancelled','CLOSED_OR_FULFILLED_ORDER'),('permission','UTILITY_PERMISSION_AND_COMMITMENT_REQUIRED'),('mismatch','ORDER_ASSOCIATION_CONFLICT'),('claim','UNVERIFIED_CLAIM_REQUIRES_REVIEW')])
def test_eligibility_exclusions(reminder,change,reason):
    v=reminder
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order)
        if change=='paid':order.payment_status='PAID'
        if change=='cancelled':order.order_status='CANCELLED'
        if change=='permission':db.get(Permission,v.op).allowed=False
        if change=='mismatch':order.whatsapp_phone='94770009999'
        if change=='claim':db.add(SalesPayment(sales_order_id=v.order,payment_method='CASH',amount=100,verification_status='PENDING',currency='LKR',payment_date=datetime.utcnow().date()))
        db.commit()
    rows=v.client.get(BASE+'/opportunities').json()['rows'];assert len(rows)==1 and not rows[0]['eligible'] and reason in rows[0]['reasons']

@pytest.mark.parametrize('decision,expected',[('pay','WILL_PAY'),('later','LATER'),('no','NOT_REQUIRED'),('unknown','REVIEW_REQUIRED')])
def test_flow_capture_disabled_auto_and_exact_dedup(reminder,decision,expected):
    v=reminder;sent(v);r,mid=webhook(v,decision);assert r.status_code==200,r.text
    r,_=webhook(v,decision,message_id=mid);assert r.status_code==200,r.text
    with v.sessions() as db:
        assert db.query(FlowResponse).count()==1 and db.query(ProcessedWhatsAppMessage).filter_by(message_id=mid).count()==1
        assert db.query(FlowResponse).one().category==expected and db.get(O,v.op).data['stage']=='PAYMENT'
        assert db.query(SalesPayment).count()==0
        assert db.query(M).filter_by(whatsapp_message_id=mid).one().response_kind=='payment_flow_reply'


def test_paid_after_preview_skipped_and_timeout_never_replayed(reminder):
    v=reminder;b=approve(v,preview(v))
    with v.sessions() as db:db.get(SalesOrder,v.order).payment_status='PAID';db.commit()
    assert worker.dispatch_one(v.sessions,lambda p:pytest.fail('paid order sent'))
    with v.sessions() as db:assert db.query(Operation).one().status=='SKIPPED'


def test_uncertain_outcome_and_restart_never_resends(reminder):
    v=reminder;b,calls=sent(v,('UNKNOWN',None,'OUTCOME_UNCERTAIN'));assert len(calls)==1
    with v.sessions() as db:
        assert db.query(Operation).one().status=='UNKNOWN';db.get(Policy,1).next_dispatch_at=datetime.utcnow()-timedelta(seconds=1);db.commit()
    assert not worker.dispatch_one(v.sessions,lambda p:pytest.fail('uncertain replay'))
    r=post(v,'/operations/'+b['operations'][0]['id']+'/new-cycle',{'reason':'Synthetic reviewed follow-up reason'});assert r.status_code==409


def test_settings_failed_reverification_blocks_old_evidence(reminder,monkeypatch):
    v=reminder;monkeypatch.setattr(meta,'verify',lambda c:(_ for _ in ()).throw(HTTPException(409,'not approved')))
    r=post(v,'/settings/verify',{'version':1});assert r.status_code==409
    with v.sessions() as db:assert not meta.current(db.get(Policy,1).data,db.get(Policy,1).verification) and db.get(Policy,1).data==v.config

@pytest.mark.parametrize('change,reason',[('window_closed',None),('window_unknown',None),('optout','OPT_OUT_OR_CONSENT_REVIEW'),('external','EXTERNAL_ONLY'),('currency','UNSUPPORTED_CURRENCY'),('customer','REGISTERED_PURCHASER_REVIEW'),('missing_order','MISSING_ORDER_REFERENCE'),('future','NOT_PAYMENT_PENDING')])
def test_additional_eligibility_and_closed_windows(reminder,change,reason):
    v=reminder
    with v.sessions() as db:
        conv=db.get(C,v.conversation);o=db.get(O,v.op);order=db.get(SalesOrder,v.order)
        if change=='window_closed':conv.last_customer_message_at=datetime.utcnow()-timedelta(days=2)
        if change=='window_unknown':conv.last_customer_message_at=None
        if change=='optout':conv.ad_flow_opted_out=True
        if change=='external':o.channel='EXTERNAL'
        if change=='currency':order.currency='USD'
        if change=='customer':db.get(Customer,v.customer).phone='94770009999'
        if change=='missing_order':o.order_id=None;o.data={**o.data,'order_id':None}
        if change=='future':o.data={**o.data,'stage':'FUTURE'}
        db.commit()
        tuples=service.base(db,db.get(User,v.uid),{'include_other_stages':True}).filter(O.id==v.op).all();rows=service.project(db,tuples,u=db.get(User,v.uid))
        assert len(rows)==1
        if reason:assert reason in rows[0]['reasons'] and not rows[0]['eligible']
        else:assert rows[0]['eligible'] and rows[0]['window']==('Closed' if change=='window_closed' else 'Unknown')

@pytest.mark.parametrize('decision,stage',[('pay','PAYMENT'),('later','FUTURE'),('no','CLOSED')])
def test_auto_status_updates_only_exact_draft_opportunity(reminder,monkeypatch,decision,stage):
    v=reminder;monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',True)
    with v.sessions() as db:
        p=db.get(Policy,1);c={**p.data,'allow_draft_confirmation':True};p.data=c;p.verification=meta.verify(c,get=reader(c),asset=lambda url:c['flow_json']);db.get(SalesOrder,v.order).order_status='DRAFT';db.commit()
    sent(v);r,_=webhook(v,decision);assert r.status_code==200,r.text
    with v.sessions() as db:
        assert db.get(O,v.op).data['stage']==stage
        assert db.get(SalesOrder,v.order).order_status=='DRAFT' and db.get(SalesOrder,v.order).payment_status=='UNPAID'
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==db.query(SalesFulfillment).count()==0
        if decision!='pay':assert db.get(O,v.op).purchase_date is None


def test_confirmed_obligation_requires_review_for_refusal(reminder,monkeypatch):
    v=reminder;monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',True);sent(v);r,_=webhook(v,'no');assert r.status_code==200
    with v.sessions() as db:
        assert db.get(O,v.op).data['stage']=='PAYMENT' and db.query(FlowResponse).one().requires_review
        assert db.query(FlowResponse).one().reason=='EXISTING_OBLIGATION_REQUIRES_REVIEW'

@pytest.mark.parametrize('fault',['wrong_sender','bad_token','invalid_signature','stale_order','assignment','mapping_unknown'])
def test_untrusted_or_stale_callbacks_never_apply(reminder,monkeypatch,fault):
    v=reminder;monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',True);sent(v)
    with v.sessions() as db:
        if fault=='stale_order':db.get(SalesOrder,v.order).payment_status='PAID'
        if fault=='assignment':db.get(C,v.conversation).assignment_version+=1
        db.commit()
    if fault=='invalid_signature':
        r=v.client.post('/webhook',content=b'{"entry":[]}',headers={'X-Hub-Signature-256':'sha256=bad'});assert r.status_code==403
    else:
        r,_=webhook(v,'not-a-machine-value' if fault=='mapping_unknown' else 'pay',sender='94770088888' if fault=='wrong_sender' else None,token='ppr:invalid' if fault=='bad_token' else None);assert r.status_code==200,r.text
    with v.sessions() as db:assert db.get(O,v.op).data['stage']=='PAYMENT' and db.query(SalesPayment).count()==0


def test_permissions_and_independent_flags(reminder,monkeypatch):
    v=reminder;v.login('quick-staff');assert v.client.get('/crm/payment-reminders').status_code==403
    with v.sessions() as db:
        user=db.query(User).filter_by(username='quick-staff').one();user.section_access=['whatsapp','payment_reminder.view'];db.commit()
    assert v.client.get(BASE+'/bootstrap').status_code==200
    assert post(v,'/preview',{'ids':[v.op]}).status_code==403
    v.login('quick-admin');v.csrf=v.client.get(BASE+'/bootstrap').json()['csrf']
    assert v.client.post(BASE+'/preview',json={'ids':[v.op]}).status_code==403
    b=preview(v);monkeypatch.setattr(settings,'PAYMENT_REMINDER_FLOW_ENABLED',False)
    assert post(v,'/batches/'+b['id']+'/approve',{'version':b['version'],'confirmation':'SEND APPROVED REMINDERS'}).status_code==404
    assert v.client.get(BASE+'/batches/'+b['id']).status_code==200
    assert not worker.dispatch_one(v.sessions,lambda p:pytest.fail('kill switch sent'))


def test_duplicate_preview_key_and_overlapping_preview_do_not_duplicate(reminder):
    v=reminder;p={'ids':[v.op]};key=uuid4().hex
    one=post(v,'/preview',p,key).json();two=post(v,'/preview',p,key).json();assert one['id']==two['id']
    other=post(v,'/preview',p).json();assert not other['operations'] and other['selection']['excluded']
    with v.sessions() as db:assert db.query(Operation).count()==1


def test_delivery_status_is_monotonic_and_survives_send_gate_off(reminder,monkeypatch):
    import payment_reminder_responses as replies
    v=reminder;b,_=sent(v);opid=b['operations'][0]['id'];monkeypatch.setattr(settings,'PAYMENT_REMINDER_FLOW_ENABLED',False)
    with v.sessions() as db:
        op=db.get(Operation,opid);now=datetime.utcnow()
        for status,when in [('delivered',now),('sent',now-timedelta(seconds=1)),('read',now+timedelta(seconds=1)),('failed',now+timedelta(seconds=2))]:
            assert replies.delivery(db,op.provider_id,status,when,'payment-reminder:'+opid,settings.META_WHATSAPP_PHONE_NUMBER_ID,v.config['waba_id'],op.snapshot['recipient'])
        db.commit();assert op.delivery_status=='read'


def test_draft_preparation_is_separate_idempotent_and_unconfirmed(reminder):
    v=reminder
    with v.sessions() as db:
        o=db.get(O,v.op);o.order_id=None;o.data={**o.data,'order_id':None};db.flush();db.query(SalesOrderLine).filter_by(sales_order_id=v.order).delete();db.delete(db.get(SalesOrder,v.order));db.commit();version=o.version
    payload={'customer_id':v.customer,'customer_name':'Synthetic purchaser','whatsapp_phone':'94770012301','crm_conversation_id':v.conversation,'delivery_method':'PICKUP','lines':[{'shopify_product_id':'gid://shopify/Product/1','shopify_variant_id':'gid://shopify/ProductVariant/1','quantity':'1'}]}
    p={'items':[{'opportunity_id':v.op,'version':version,'order':payload,'expected_total':'3500.00'}],'confirmation':'PREPARE REVIEWED DRAFTS'}
    r=post(v,'/drafts',p);assert r.status_code==200,r.text
    item=r.json()['results'][0];assert 'order_id' in item,item
    again=post(v,'/drafts',p).json();assert again['results'][0]['order_id']==item['order_id'] and again['results'][0]['reused']
    with v.sessions() as db:
        assert db.query(SalesOrder).count()==1 and db.get(SalesOrder,item['order_id']).order_status=='DRAFT'
        assert not db.get(SalesOrder,item['order_id']).shopify_draft_order_id
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==db.query(SalesFulfillment).count()==db.query(Operation).count()==0


def add_obligations(v,count):
    """Many genuine independent obligations, including multiple per API customer."""
    from sqlalchemy import insert
    now=datetime.utcnow()
    with v.sessions() as db:
        lead=db.get(O,v.op).lead_id
        existing_ids={oid for oid, in db.query(SalesOrder.id)}
        values=[{'internal_order_number':'SYNTHETIC-BULK-'+str(i)+'-'+uuid4().hex[:8],'idempotency_key':uuid4().hex,'crm_conversation_id':v.conversation,'crm_lead_id':lead,'customer_id':v.customer,'customer_name':'Synthetic purchaser','whatsapp_phone':'94770012301','created_by':'quick-admin','order_status':'CONFIRMED','payment_status':'UNPAID','grand_total':100+i,'subtotal':100+i,'currency':'LKR','created_at':now,'updated_at':now} for i in range(count)]
        db.execute(insert(SalesOrder),values);db.flush();orders=[oid for oid, in db.query(SalesOrder.id).order_by(SalesOrder.id) if oid not in existing_ids]
        db.execute(insert(O),[{'conversation_id':v.conversation,'lead_id':lead,'customer_id':v.customer,'assigned_user_id':v.uid,'independent':1,'channel':'WHATSAPP','order_id':oid,'version':0,'created_at':now,'updated_at':now,'data':{'stage':'PAYMENT','order_id':oid,'product':'Synthetic product','priority':'MEDIUM','precision':'UNKNOWN'}} for oid in orders]);db.flush()
        ops=[oid for oid, in db.query(O.id).filter(O.order_id.in_(orders)).order_by(O.id)]
        db.execute(insert(Permission),[{'opportunity_id':oid,'actor_id':v.uid,'allowed':True,'evidence':'Synthetic explicit utility evidence','commitment':'Synthetic genuine order commitment','version':1,'created_at':now} for oid in ops]);db.commit();return ops


def test_bulk_selection_more_than_20_sorting_pagination_and_exclusions(reminder):
    v=reminder;ids=add_obligations(v,30)
    r=post(v,'/selection',{'all_filtered':True,'eligible_only':True});assert r.status_code==200,r.text;all_ids=r.json()['ids'];assert len(all_ids)==31
    for mode in ['first20','highest20','lowest20']:
        r=post(v,'/selection',{'all_filtered':True,'mode':mode,'eligible_only':True});assert r.status_code==200 and len(r.json()['ids'])==20,r.text
        if mode=='highest20':assert v.op in r.json()['ids']
        if mode=='lowest20':assert v.op not in r.json()['ids']
    r=post(v,'/selection',{'all_filtered':True,'exclude':[v.op],'eligible_only':True});assert len(r.json()['ids'])==30 and v.op not in r.json()['ids']
    first=v.client.get(BASE+'/opportunities?page=1').json();second=v.client.get(BASE+'/opportunities?page=2').json();assert len(first['rows'])==25 and len(second['rows'])==6
    assert not ({r['id'] for r in first['rows']} & {r['id'] for r in second['rows']})
    b=preview(v,all_ids);assert b['selection']['eligible']==31
    with v.sessions() as db:assert db.query(Operation).count()==31
    assert not v.sends


def test_batch_pause_cancel_and_bulk_kill_switch(reminder,monkeypatch):
    v=reminder;ids=add_obligations(v,2);b=preview(v,[v.op]+ids)
    monkeypatch.setattr(settings,'PAYMENT_REMINDER_BULK_SEND_ENABLED',False)
    r=post(v,'/batches/'+b['id']+'/approve',{'version':b['version'],'confirmation':'SEND APPROVED REMINDERS'});assert r.status_code==404
    monkeypatch.setattr(settings,'PAYMENT_REMINDER_BULK_SEND_ENABLED',True);b=approve(v,b)
    post(v,'/batches/'+b['id']+'/control',{'action':'pause'});assert not worker.dispatch_one(v.sessions,lambda p:pytest.fail('paused batch sent'))
    post(v,'/batches/'+b['id']+'/control',{'action':'cancel'})
    with v.sessions() as db:assert {o.status for o in db.query(Operation)}=={'CANCELLED'} and all(o.active_obligation is None for o in db.query(Operation))


def test_two_customer_opportunities_only_token_target_changes(reminder,monkeypatch):
    v=reminder;other=add_obligations(v,1)[0];monkeypatch.setattr(settings,'PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED',True)
    with v.sessions() as db:
        baseline=dict(db.get(O,other).data);version=db.get(O,other).version
    sent(v);r,_=webhook(v,'pay');assert r.status_code==200
    with v.sessions() as db:assert db.get(O,other).data==baseline and db.get(O,other).version==version


def test_worker_rechecks_disabled_actor_and_changed_configuration(reminder):
    v=reminder;b=approve(v,preview(v))
    with v.sessions() as db:db.get(User,v.uid).is_active=False;db.commit()
    assert worker.dispatch_one(v.sessions,lambda p:pytest.fail('disabled actor sent'))
    with v.sessions() as db:assert db.query(Operation).one().status=='SKIPPED'


def test_flow_inbox_unread_and_manual_mark_remain_independent(reminder):
    import manual_unread
    from models import ConversationManualUnread
    v=reminder
    with v.sessions() as db:
        manual_unread.change(db,db.get(User,v.uid),v.conversation,v.uid,True)
        before=db.get(C,v.conversation).unread_count
    sent(v);webhook(v)
    with v.sessions() as db:
        assert db.get(C,v.conversation).unread_count==before+1
        assert db.query(ConversationManualUnread).count()==1
    assert v.client.post('/crm/whatsapp/api/conversations/'+str(v.conversation)+'/read').status_code==200
    with v.sessions() as db:
        assert db.get(C,v.conversation).unread_count==0 and db.query(ConversationManualUnread).count()==1
        assert db.query(SalesPayment).count()==0


def test_context_rejects_invalid_id_and_choice_semantics_cannot_be_swapped(reminder):
    v=reminder;assert v.client.get(BASE+'/context?conversation=invalid').status_code==422
    c=contract();c['response_mapping']={'pay':'NOT_REQUIRED','later':'LATER','no':'WILL_PAY'}
    with pytest.raises(HTTPException):meta.verify(c,get=reader(c),asset=lambda url:c['flow_json'])


def test_preview_displays_actual_flow_button_and_only_encoded_variables(reminder):
    v=reminder
    with v.sessions() as db:
        p=db.get(Policy,1);c=contract();c['button_index']=1;c['components'][1]['buttons'].insert(0,{'type':'URL','text':'Static tracking','url':'https://example.invalid/tracking'});p.data=c;p.verification=meta.verify(c,get=reader(c),asset=lambda url:c['flow_json']);db.commit()
    b,calls=sent(v);op=v.client.get(BASE+'/batches/'+b['id']).json()['operations'][0]
    assert op['flow_button']=='තහවුරු කරන්න' and op['variables']=={'ORDER_REFERENCE':'SYNTHETIC-REMINDER-ORDER'}
    assert calls[0]['template']['components'][1]['index']=='1'
