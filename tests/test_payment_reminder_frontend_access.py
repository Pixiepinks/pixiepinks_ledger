"""Read-only navigation/context identity, not permission or sending bypasses."""
import copy
from uuid import uuid4
import pytest
from test_payment_reminder_flow import inbox,reminder,BASE,post
from models import User,SalesOrder,Customer,WhatsAppConversation as C,SalesPayment,JournalEntry
from sales_pipeline_models import SalesOpportunity as O
from payment_reminder_models import PaymentReminderPermission as Permission,PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation
from settings import settings
import payment_reminder_service as service
import payment_reminder_meta as meta
from test_retail_postgres import pg


def context(v,**params):return v.client.get(BASE+'/context',params=params)


def test_ineligible_review_identifies_exact_customer_opportunity_order_with_gates_off(reminder,monkeypatch):
    v=reminder
    with v.sessions() as db:db.delete(db.get(Permission,v.op));db.get(SalesOrder,v.order).order_status='DRAFT';db.commit()
    for key in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,key,False)
    monkeypatch.setattr(meta,'graph_get',lambda *a:pytest.fail('Review contacted Meta'))
    for params in [{'conversation':v.conversation},{'opportunity':v.op},{'order':v.order}]:
        r=context(v,**params);assert r.status_code==200,r.text;p=r.json()
        assert p['review_available'] and not p['eligible']
        assert (p['opportunity_id'],p['conversation_id'],p['customer_id'],p['order_id'])==(v.op,v.conversation,v.customer,v.order)
        assert 'UTILITY_PERMISSION_AND_COMMITMENT_REQUIRED' in p['reasons']
    assert post(v,'/preview',{'ids':[v.op]}).status_code==404
    with v.sessions() as db:assert db.query(Operation).count()==db.query(SalesPayment).count()==db.query(JournalEntry).count()==0

@pytest.mark.parametrize('params',[{}, {'conversation':'bad'},{'conversation':0},{'opportunity':-1},{'order':'01'},{'q':'phone'},{'opportunity':1,'include_other_stages':True}])
def test_context_never_guesses_from_absent_or_invalid_selectors(reminder,params):assert context(reminder,**params).status_code==422


def test_new_stage_and_missing_order_are_reviewable_but_not_sendable(reminder):
    v=reminder
    with v.sessions() as db:o=db.get(O,v.op);o.order_id=None;o.data={**o.data,'order_id':None,'stage':'NEW'};db.commit()
    r=context(v,conversation=v.conversation).json();assert r['review_available'] and not r['eligible'] and r['order_id'] is None
    rows=v.client.get(BASE+'/opportunities',params={'opportunity':v.op}).json()['rows'];assert len(rows)==1 and rows[0]['id']==v.op and 'NOT_PAYMENT_PENDING' in rows[0]['reasons']
    assert v.client.get(BASE+'/opportunities').json()['rows']==[]


def test_multiple_opportunities_require_exact_selected_pointer_and_order_is_not_latest(reminder):
    v=reminder
    with v.sessions() as db:
        original=db.get(O,v.op);other=O(conversation_id=v.conversation,customer_id=v.customer,lead_id=original.lead_id,assigned_user_id=v.uid,independent=1,channel='WHATSAPP',data={'stage':'PAYMENT'});db.add(other);db.flush();otherid=other.id;db.commit()
    assert context(v,conversation=v.conversation).json()['opportunity_id']==v.op
    r=context(v,opportunity=otherid).json();assert r['review_available'] and r['order_id'] is None
    with v.sessions() as db:db.get(O,v.op).active_conversation_id=None;db.get(O,otherid).active_conversation_id=v.conversation;db.commit()
    assert context(v,conversation=v.conversation).json()['opportunity_id']==otherid
    assert context(v,opportunity=otherid,order=v.order).json()['review_available'] is False
    from sqlalchemy.exc import IntegrityError
    with v.sessions() as db:
        db.get(O,otherid).order_id=v.order;db.get(O,otherid).data={'stage':'PAYMENT','order_id':v.order}
        with pytest.raises(IntegrityError):db.commit()
        db.rollback()
    assert context(v,order=v.order).json()['opportunity_id']==v.op
    with v.sessions() as db:db.get(O,otherid).active_conversation_id=None;db.commit()
    assert not context(v,conversation=v.conversation).json()['review_available']

@pytest.mark.parametrize('fault',['conversation','customer','json_order'])
def test_conflicting_identities_do_not_produce_context_links(reminder,fault):
    v=reminder
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);o=db.get(O,v.op)
        if fault=='conversation':order.crm_conversation_id=None
        if fault=='customer':c=Customer(name='Unrelated synthetic',phone='94771234111');db.add(c);db.flush();o.customer_id=c.id
        if fault=='json_order':o.data={**o.data,'order_id':v.order+999}
        db.commit()
    assert not context(v,opportunity=v.op).json()['review_available']


def test_explicit_view_and_inbox_grants_and_scope_remain_required(reminder):
    v=reminder
    with v.sessions() as db:
        u=db.query(User).filter_by(username='quick-agent').one();u.section_access=['whatsapp','payment_reminder.view'];uid=u.id;db.commit()
    v.login('quick-agent');assert not context(v,opportunity=v.op).json()['review_available']
    with v.sessions() as db:db.get(C,v.conversation).assigned_to_user_id=uid;db.commit()
    assert context(v,opportunity=v.op).json()['review_available']
    assert post(v,'/preview',{'ids':[v.op]}).status_code==403
    with v.sessions() as db:db.get(User,uid).section_access=['payment_reminder.view'];db.commit()
    assert context(v,opportunity=v.op).status_code==403


def test_postgres_context_is_readonly_and_ambiguity_fails_closed(pg,monkeypatch):
    from sqlalchemy import text
    engine,sessions,uid=pg
    with sessions() as db:
        c=C(phone_number='94770123456',customer_name='Synthetic PG',assigned_to_user_id=uid);customer=Customer(name='Synthetic PG',phone=c.phone_number);db.add_all([c,customer]);db.flush()
        o=O(conversation_id=c.id,active_conversation_id=c.id,customer_id=customer.id,independent=1,channel='WHATSAPP',data={'stage':'NEW'});db.add(o);db.commit();cid=c.id;oid=o.id
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));v=service.access_context(db,db.get(User,uid),{'conversation':str(cid)});assert v['opportunity_id']==oid and v['order_id'] is None
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback()
    # Duplicate selected pointers are prevented by the existing database constraint.
    from sqlalchemy.exc import IntegrityError
    with sessions() as db:
        db.add(O(conversation_id=cid,active_conversation_id=cid,independent=1,channel='WHATSAPP',data={'stage':'PAYMENT'}))
        with pytest.raises(IntegrityError):db.commit()
        db.rollback()


def test_navigation_requires_companion_grants_without_send_permission(reminder):
    v=reminder
    with v.sessions() as db:
        u=db.query(User).filter_by(username='quick-agent').one();u.section_access=['whatsapp'];uid=u.id;db.get(C,v.conversation).assigned_to_user_id=uid;db.commit()
    v.login('quick-agent')
    assert 'id="payment-reminder-context"' not in v.client.get('/crm/whatsapp').text
    assert 'href="/crm/payment-reminders"' not in v.client.get('/crm/sales-pipeline').text
    with v.sessions() as db:db.get(User,uid).section_access=['whatsapp','payment_reminder.view'];db.commit()
    assert 'id="payment-reminder-context"' in v.client.get('/crm/whatsapp').text
    pipeline=v.client.get('/crm/sales-pipeline');assert pipeline.status_code==200 and pipeline.text.count('href="/crm/payment-reminders"')==2
    assert context(v,conversation=v.conversation).json()['review_available']
    assert post(v,'/preview',{'ids':[v.op]}).status_code==403
