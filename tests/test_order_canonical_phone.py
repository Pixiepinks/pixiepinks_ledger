"""Explicit international input must survive digits-only order storage."""
from uuid import uuid4
import pytest
from models import Customer,SalesOrder
from test_loyalty import loyalty,inbox,payload

@pytest.mark.parametrize('phone',['+9607771234','+23057771234','+96550012345','+94771234567'])
def test_create_edit_and_confirm_explicit_registered_phone(loyalty,phone):
    v=loyalty
    with v.sessions() as db:
        c=db.get(Customer,v.cid);c.phone=phone;c.normalized_mobile=phone;db.commit()
    # Actual search and order POST, not merely a successful lookup.
    found=v.client.get('/api/customer-registration/search',params={'channel':'CRM','q':phone})
    assert found.status_code==200 and found.json()['rows'][0]['id']==v.cid
    h={'X-CSRF-Token':v.csrf,'Idempotency-Key':str(uuid4())}
    p=payload(v.cid,whatsapp_phone=phone,delivery_method='PICKUP')
    r=v.client.post('/api/sales-orders',json=p,headers=h)
    assert r.status_code==201,r.text
    oid=r.json()['order']['id']
    assert r.json()['order']['whatsapp_phone']==phone[1:]
    edited=v.client.put(f'/api/sales-orders/{oid}',json=p,headers=h)
    assert edited.status_code==200,edited.text
    for status in ['AWAITING_CUSTOMER_CONFIRMATION','CONFIRMED']:
        r=v.client.post(f'/api/sales-orders/{oid}/transition',json={'status':status},headers=h)
        assert r.status_code==200,r.text
    with v.sessions() as db:assert db.query(SalesOrder).count()==1
    assert not v.sends

@pytest.mark.parametrize('phone,status',[('9607771234',422),('+9607771235',409)])
def test_ambiguous_input_and_different_customer_still_rejected(loyalty,phone,status):
    v=loyalty
    with v.sessions() as db:
        c=db.get(Customer,v.cid);c.phone='+9607771234';c.normalized_mobile=c.phone;db.commit()
    r=v.client.post('/api/sales-orders',json=payload(v.cid,whatsapp_phone=phone,delivery_method='PICKUP'),headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':str(uuid4())})
    assert r.status_code==status,r.text
    with v.sessions() as db:assert db.query(SalesOrder).count()==0
