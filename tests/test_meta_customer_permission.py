"""Synthetic operational decisions; no provider calls or financial mutations."""
from uuid import uuid4
from copy import deepcopy
import pytest
from fastapi import HTTPException
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,user,policy_payload,approve_local_reviews
from models import SalesOrder,SalesPayment,User,Customer,WhatsAppConversationMessage as Message
from meta_phase2_models import MetaReadinessEvidence as Evidence
from meta_intelligence_models import MetaConversionAttempt as Attempt,MetaPurchaseIntent as Intent
from sales_pipeline_models import SalesOpportunity
import meta_customer_permission as manual
import meta_capi_readiness as capi
import staff_access


def payload(db,v,decision='AGREED',**overrides):
    s=manual.state(db,user(v,db),db.get(SalesOrder,v.order))
    return {'decision':decision,'context':s['context'],'policy_version':s['policy_version'] or 'synthetic-v1','policy_evidence_id':s['policy_evidence_id'],'channel':'PHONE','message_id':None,'note':'SYNTHETIC actual customer decision reviewed during direct conversation','request_key':uuid4().hex,'agreement_confirmed':decision=='AGREED',**overrides}


def test_record_unapproved_policy_and_decision_history_without_financial_changes(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);before=(order.payment_status,order.amount_paid,deepcopy(db.query(Intent).one().snapshot))
        assert manual.state(db,user(v,db),order)['status']=='NOT_RECORDED'
        for decision in ['AGREED','DECLINED','AGREED','WITHDRAWN']:
            p=payload(db,v,decision);row,retry=manual.save(db,user(v,db),v.order,p);db.commit()
            assert not retry and manual.state(db,user(v,db),order)['status']==decision
            assert not capi.sharing_status(db,order)['verified']
            again,retry=manual.save(db,user(v,db),v.order,p);assert retry and again.id==row.id
        assert db.query(Evidence).filter_by(kind=capi.SHARING).count()==4
        from meta_intelligence_models import MetaIntelligenceAudit
        assert db.query(MetaIntelligenceAudit).filter_by(action='CAPI_MANUAL_PERMISSION_RECORDED').count()==4
        assert len(manual.state(db,user(v,db),order)['history'])==4
        assert (order.payment_status,order.amount_paid,db.query(Intent).one().snapshot)==before
        assert db.query(SalesPayment).count()==1 and db.query(Attempt).count()==0
    assert not v.sends


def test_existing_policy_and_no_future_order_propagation(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        capi.save_review(db,user(v,db),policy_payload());db.flush()
        row,_=manual.save(db,user(v,db),v.order,payload(db,v));db.commit();order=db.get(SalesOrder,v.order)
        assert capi.sharing_status(db,order)['verified']
        other=SalesOrder(internal_order_number='SYNTHETIC-OTHER',idempotency_key=uuid4().hex,customer_id=v.customer,customer_name='SYNTHETIC purchaser',whatsapp_phone='94700000000',created_by=user(v,db).username,sales_channel='CRM_WHATSAPP');db.add(other);db.flush()
        assert manual.state(db,user(v,db),other)['status']=='NOT_RECORDED' and not capi.sharing_status(db,other)['verified']
        decline=payload(db,v,'DECLINED');manual.save(db,user(v,db),v.order,decline);db.commit();assert not capi.sharing_status(db,order)['verified']
        with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,{**decline,'request_key':row.data['request_key']})
        assert 'OFFICIAL_API_CONTRACT_UNVERIFIED' in capi.preflight(db,v.order)['blockers']


@pytest.mark.parametrize('override',[
    {'agreement_confirmed':False},{'note':'short'},{'policy_version':None},{'channel':'MARKETING'},
    {'message_id':-1,'channel':'WHATSAPP'},{'context':'stale'},{'policy_evidence_id':-1},
    {'extra':'credentials'},{'note':'Bearer secret credential injection'},{'decision':[]},{'channel':[]},{'policy_evidence_id':True},
])
def test_invalid_evidence_no_writes(ready_purchase,override):
    v=ready_purchase
    with v.sessions() as db:
        with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,payload(db,v,**override))
        db.rollback();assert db.query(Evidence).filter_by(kind=capi.SHARING).count()==0


def test_actual_inbound_reference_and_wrong_conversation(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        message=db.query(Message).filter_by(direction='inbound').first()
        s=manual.state(db,user(v,db),db.get(SalesOrder,v.order));mid=s['messages'][0]['id']
        assert set(s['messages'][0])=={'id','at'}
        manual.save(db,user(v,db),v.order,payload(db,v,channel='WHATSAPP',message_id=mid,note=''));db.commit()
        bad=Message(phone_number='94700000999',direction='inbound',message_text='Private must not be copied');db.add(bad);db.flush()
        with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,payload(db,v,channel='WHATSAPP',message_id=bad.id,note=''))


def test_staff_narrow_grant_and_scope(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        u=user(v,db);u.role='STAFF';u.section_access=['sales_orders','whatsapp'];db.commit()
        assert not staff_access.allowed(u,manual.GRANT)
        with pytest.raises(HTTPException) as e:manual.save(db,u,v.order,payload(db,v))
        assert e.value.status_code==403
        u.section_access=['sales_orders','whatsapp',manual.GRANT];db.get(__import__('models').WhatsAppConversation,v.conversation).assigned_to_user_id=u.id;db.commit()
        manual.save(db,u,v.order,payload(db,v));db.commit()
        with pytest.raises(HTTPException):capi.save_review(db,u,policy_payload())
        u.is_active=False;db.commit()
        with pytest.raises(HTTPException):manual.state(db,u,db.get(SalesOrder,v.order))


def test_global_withdrawal_cannot_be_rechecked_and_reopening_requires_fresh_evidence(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db)
        for decision in ['OPT_OUT','REOPEN_REVIEW']:
            restriction=capi.customer_restriction(db,db.get(SalesOrder,v.order))
            capi.save_review(db,user(v,db),{'action':'customer-sharing','decision':decision,'order_id':v.order,'expected_id':restriction.id if restriction else 0,'reference':'SYNTHETIC actual customer-wide withdrawal or renewed review reference','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'});db.commit()
            assert manual.state(db,user(v,db),db.get(SalesOrder,v.order))['status']=='WITHDRAWN'
            if decision=='OPT_OUT':
                with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,payload(db,v))
        manual.save(db,user(v,db),v.order,payload(db,v));db.commit();assert capi.sharing_status(db,db.get(SalesOrder,v.order))['verified']


def test_context_conflict_rollback_and_ambiguous_identity(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        stale=payload(db,v);manual.save(db,user(v,db),v.order,payload(db,v,'DECLINED'));db.commit()
        with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,stale)
        manual.save(db,user(v,db),v.order,payload(db,v));db.rollback()
        assert manual.state(db,user(v,db),db.get(SalesOrder,v.order))['status']=='DECLINED'
        op=db.get(SalesOpportunity,v.op);op.data={**op.data,'order_id':-100};db.commit()
        with pytest.raises(HTTPException):manual.save(db,user(v,db),v.order,payload(db,v))


def test_api_csrf_and_recording(ready_purchase):
    v=ready_purchase;base='/api/sales-orders/'+str(v.order)+'/capi-permission'
    cfg=v.client.get('/api/sales-orders/permission/config');assert cfg.status_code==200
    with v.sessions() as db:p=payload(db,v)
    assert v.client.post(base,json=p).status_code==403
    response=v.client.post(base,json=p,headers={'X-CSRF-Token':cfg.json()['csrf_token']});assert response.status_code==200,response.text
    assert response.json()['permission_authorizes_transmission'] is False
    s=v.client.get(base);assert s.status_code==200 and s.json()['status']=='AGREED' and s.headers['cache-control']=='private, no-store'
    assert not v.sends
