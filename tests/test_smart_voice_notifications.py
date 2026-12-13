"""Private read-only voice projection and durable staff preferences; no provider IO."""
from datetime import datetime, timedelta, date
import pytest
from sqlalchemy import event
from models import User, Customer, WhatsAppConversation as C, WhatsAppConversationMessage as M, AdAssignmentRule, WhatsAppMessageReferral
from staff_notification_models import StaffNotification as N, StaffNotificationPreference as P
from meta_intelligence_models import MetaReferralEvidence
from meta_ads_models import MetaAdsDaily
from sales_pipeline_models import SalesOpportunity
from settings import settings
import staff_notifications as notifications
import smart_voice_notifications as voice
from test_whatsapp_quick_messages import inbox
from test_staff_notifications import inbound, user_id


@pytest.fixture
def enabled(inbox, monkeypatch):
    monkeypatch.setattr(settings, 'SMART_VOICE_NOTIFICATIONS_ENABLED', True)
    client, sessions, ids, sends, login, csrf = inbox
    csrf = login('quick-staff')
    assert client.post('/crm/notifications/api/voice/preferences', json={'enabled': True}, headers={'X-CSRF-Token': csrf}).status_code == 200
    return client, sessions, ids, sends, login, csrf


def feed(client, after=0):
    response = client.get('/crm/notifications/api/voice', params={'after':after})
    assert response.status_code == 200 and response.headers['cache-control'] == 'private, no-store'
    return response.json()


def test_disabled_defaults_personal_isolation_persistence_and_csrf(inbox, monkeypatch):
    client, sessions, _, _, login, csrf = inbox
    state = client.get('/crm/notifications/api/voice').json()
    assert not state['enabled'] and not state['preferences']['enabled'] and not state['events']
    assert state['preferences']['preferred_name'] == 'quick-admin'
    path = '/crm/notifications/api/voice/preferences'
    assert client.post(path,json={'enabled':True}).status_code == 403
    assert client.post(path,json={'enabled':True,'preferred_name':'Prakash'},headers={'X-CSRF-Token':csrf}).status_code == 200
    assert client.get('/crm/notifications/api/voice').json()['preferences']['preferred_name'] == 'Prakash'
    with sessions() as db:
        row = db.get(P, user_id(sessions,'quick-admin'))
        assert row.voice_settings['enabled'] is True and row.sound is False
    login('quick-staff')
    assert not client.get('/crm/notifications/api/voice').json()['preferences']['enabled']
    login('quick-denied')
    assert client.get('/crm/notifications/api/voice').status_code == 403
    assert client.post(path,json={'enabled':True},headers={'X-CSRF-Token':csrf}).status_code == 403


@pytest.mark.parametrize('data', [{'rate':True},{'volume':2},{'pitch':-1},{'grouping_seconds':4},{'grouping_seconds':5.5},
    {'quiet_start':'25:00'},{'timezone':'nonexistent/zone'},{'language':'xx'},{'enabled':'true'},{'unexpected':'x'},
    {'preferred_name':'Prakash\u202e'},{'voice':'bad\nvoice'},{'preferred_name':'94770012345'}])
def test_invalid_preferences(enabled, data):
    client, _, _, _, _, csrf = enabled
    assert client.post('/crm/notifications/api/voice/preferences',json=data,headers={'X-CSRF-Token':csrf}).status_code == 422


def test_live_only_history_baseline_duplicates_receipts_and_access(enabled, monkeypatch):
    client, sessions, ids, sends, login, csrf = enabled
    mid = inbound(sessions,ids[0],text='Private payment address secret body')
    inbound(sessions,ids[1]) # Different owner must never leak.
    inbound(sessions,ids[0],live=False)
    with sessions() as db:
        c=db.get(C,ids[0]);m=db.get(M,mid)
        notifications.inbound(db,c,m,live=True) # Webhook retry.
        other=M(phone_number=c.phone_number,direction='outbound',message_text='Automated outgoing')
        db.add(other);db.flush();notifications.inbound(db,c,other,live=True);db.commit()
        assert db.query(N).filter_by(message_id=mid).count()==1
    assert client.get('/crm/notifications/api/voice').json()['events']==[] # Startup baseline.
    state=feed(client)
    assert len(state['events'])==1 and state['events'][0]['message_id']==mid
    assert not any(s in str(state) for s in ['secret body','94770012301','Automated outgoing'])
    assert feed(client,state['cursor'])['events']==[]
    nid=state['events'][0]['id']
    assert client.get(f'/crm/notifications/api/voice/event/{nid}').status_code==200
    with sessions() as db:
        db.get(C,ids[0]).assigned_to_user_id=user_id(sessions,'quick-agent');db.commit()
    assert not feed(client)['events']
    assert client.get(f'/crm/notifications/api/voice/event/{nid}').status_code==404
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',False)
    assert not feed(client)['events'] and not sends


def test_old_live_marker_is_not_catchup(enabled):
    client,sessions,ids,*_=enabled
    inbound(sessions,ids[0])
    with sessions() as db:
        row=db.query(N).one();row.created_at=datetime.utcnow()-timedelta(minutes=3);db.commit()
    assert not feed(client)['events']


def test_registered_profile_unidentified_and_conflicting_customers(enabled, monkeypatch):
    client,sessions,ids,*_=enabled
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    inbound(sessions,ids[0])
    with sessions() as db:
        customer=Customer(name='Verified Purchaser');other=Customer(name='Different Purchaser');db.add_all([customer,other]);db.flush()
        a=SalesOpportunity(conversation_id=ids[0],customer_id=customer.id,independent=True,data={'stage':'INTERESTED'})
        db.add(a);db.commit()
    result=feed(client)['events'][0]
    assert result['customer']=='Verified Purchaser' and result['identity_source']=='REGISTERED'
    with sessions() as db:
        db.add(SalesOpportunity(conversation_id=ids[0],customer_id=other.id,independent=True,data={'stage':'NEW'}));db.commit()
    assert feed(client)['events'][0]['identity_source']=='WHATSAPP_PROFILE'
    with sessions() as db:
        db.get(C,ids[0]).customer_name='\u202e +94770012345 https://private.example <script>\n';db.commit()
    result=feed(client)['events'][0]
    assert '9477' not in result['customer'] and '<' not in result['customer'] and '\u202e' not in result['customer']
    with sessions() as db:
        db.get(C,ids[0]).customer_name=' +94770012345 ';db.commit()
    assert feed(client)['events'][0]['identity_source']=='UNIDENTIFIED'


def test_current_signed_ad_label_synced_fallback_and_no_historical_direct_ad(enabled, monkeypatch):
    client,sessions,ids,*_=enabled
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    mid=inbound(sessions,ids[0]);uid=user_id(sessions)
    with sessions() as db:
        m=db.get(M,mid);m.whatsapp_message_id='wamid.voice-signed'
        r=WhatsAppMessageReferral(message_id=mid,source_id='1234',source_type='ad');db.add(r);db.flush()
        db.add(MetaReferralEvidence(referral_id=r.id,message_id=mid,provider_id=m.whatsapp_message_id,conversation_id=ids[0],waba_id='1',phone_id='2',occurred_at=datetime.utcnow(),data={'source_type':'ad','source_id':'1234','source_url':'https://www.facebook.com/example','ctwa_clid':'NEVER-EXPOSE-CLICK'}))
        rule=AdAssignmentRule(ad_id='1234',label='Bicycle advertisement',staff_user_id=uid,created_by_user_id=uid,updated_by_user_id=uid);db.add(rule);db.commit()
    assert feed(client)['events'][0]['advertisement']=='Bicycle advertisement'
    with sessions() as db:
        db.query(AdAssignmentRule).filter_by(ad_id='1234').one().label=''
        db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='1234',ad_id='1234',ad_name='Bicycle campaign',report_date=date.today(),currency='USD',source_start=date.today(),source_stop=date.today(),synced_at=datetime.utcnow()));db.commit()
    assert feed(client)['events'][0]['advertisement']=='Bicycle campaign'
    with sessions() as db:
        db.query(MetaAdsDaily).one().ad_name='';db.commit()
    assert feed(client)['events'][0]['advertisement']=='Facebook advertisement'
    direct=inbound(sessions,ids[0]);result=feed(client)
    assert next(e for e in result['events'] if e['message_id']==direct)['advertisement']==''
    assert '1234' not in str(result['events']) and 'NEVER-EXPOSE-CLICK' not in str(result)


def test_projection_is_zero_write(enabled):
    client,sessions,ids,*_=enabled
    inbound(sessions,ids[0]);writes=[]
    engine=sessions.kw['bind']
    def trace(conn,cursor,statement,params,context,many):
        if statement.lstrip().split()[0].upper() in {'INSERT','UPDATE','DELETE'}:writes.append(statement)
    event.listen(engine,'before_cursor_execute',trace)
    try:
        result=feed(client);client.get('/crm/notifications/api/voice/event/'+str(result['events'][0]['id']))
    finally:event.remove(engine,'before_cursor_execute',trace)
    assert not writes


def test_reviewed_historical_order_identity_is_reused_without_writes(enabled,monkeypatch):
    from models import SalesOrder
    from loyalty_models import LoyaltyOrderIdentity
    client,sessions,ids,*_=enabled
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    inbound(sessions,ids[0])
    with sessions() as db:
        original=Customer(name='Legacy identity');reviewed=Customer(name='Reviewed Purchaser');db.add_all([original,reviewed]);db.flush()
        order=SalesOrder(internal_order_number='VOICE-SYNTHETIC',idempotency_key='voice-only',crm_conversation_id=ids[0],customer_id=original.id,
            customer_name='Legacy display',whatsapp_phone='94770000001',created_by='quick-staff')
        db.add(order);db.flush();db.add(LoyaltyOrderIdentity(order_id=order.id,customer_id=reviewed.id,reason='Existing reviewed association',actor_id=user_id(sessions)))
        db.add(SalesOpportunity(conversation_id=ids[0],order_id=order.id,independent=1,data={'stage':'CONFIRMED','order_id':order.id}));db.commit();oid=order.id;rid=reviewed.id
    result=feed(client)['events'][0]
    assert result['customer']=='Reviewed Purchaser' and result['identity_source']=='REGISTERED'
    with sessions() as db:
        assert db.get(SalesOrder,oid).customer_id==original.id and db.get(LoyaltyOrderIdentity,oid).customer_id==rid
        assert db.get(C,ids[0]).unread_count==2


def test_personal_message_toggle_and_name_toggles_are_respected(enabled):
    client,sessions,ids,_,_,csrf=enabled
    inbound(sessions,ids[0])
    client.post('/crm/notifications/api/voice/preferences',json={'customer':False,'advertisement':False},headers={'X-CSRF-Token':csrf})
    e=feed(client)['events'][0]
    assert e['customer']==e['advertisement']=='' and e['identity_source']=='DISABLED'
    client.post('/crm/notifications/api/preferences',json={'messages':False},headers={'X-CSRF-Token':csrf})
    assert not feed(client)['events']
