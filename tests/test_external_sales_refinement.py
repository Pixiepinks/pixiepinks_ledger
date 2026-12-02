"""Synthetic Phase 1.1 acceptance; no production orders or providers."""
from datetime import datetime
from decimal import Decimal
import pytest
from sqlalchemy import text
from models import SalesOrder,SalesPayment,SalesFulfillment,JournalEntry,User
from external_sales_models import SalesAttribution as A,SalesChannelStaff as Assignment
from test_external_sales import external,loyalty,inbox,call,order,BASE
from test_loyalty import payload,line
from customer_display import local_datetime
from scripts.validate_external_sales_readonly import inspect_readiness
from settings import settings


def test_exact_350_draft_edit_preserves_identity_and_has_no_side_effects(external):
    v=external;v.product['price']='350';v.login('quick-staff')
    o=order(v,lines=[line('3')]);assert Decimal(o['grand_total'])==1050
    p=payload(v.cid,lines=[line('2')],expected_updated_at=o['updated_at'])
    r=call(v,'/orders/'+str(o['id']),p,'PUT');assert r.status_code==200,r.text
    saved=r.json()['order'];assert saved['id']==o['id'] and saved['internal_order_number']==o['internal_order_number']
    assert Decimal(saved['grand_total'])==700 and saved['order_status']=='DRAFT' and saved['payment_status']=='UNPAID'
    with v.sessions() as db:
        assert db.query(SalesOrder).count()==1
        row=db.get(SalesOrder,o['id']);assert row.created_by=='quick-staff' and not row.shopify_draft_order_id
        assert db.query(A).one().creator_id==v.rep
        assert db.query(SalesPayment).count()==db.query(SalesFulfillment).count()==db.query(JournalEntry).count()==0
    assert not v.sends


def test_drafts_are_not_confirmed_receivables_and_confirm_is_explicit(external):
    v=external;o=order(v)
    assert v.client.get(BASE+'/orders?view=payment').json()['total']==0
    ov=v.client.get(BASE+'/overview').json();assert ov['draft_orders']==1 and Decimal(ov['obligations']['current_outstanding'])==0
    p={'expected_updated_at':o['updated_at'],'confirmation':'CONFIRM ORDER'}
    assert call(v,'/orders/'+str(o['id'])+'/confirm',{**p,'confirmation':'yes'}).status_code==422
    r=call(v,'/orders/'+str(o['id'])+'/confirm',p);assert r.status_code==200,r.text
    assert r.json()['order']['order_status']=='CONFIRMED'
    assert call(v,'/orders/'+str(o['id'])+'/confirm',p).status_code==409
    pending=v.client.get(BASE+'/orders?view=payment').json();assert pending['total']==1 and pending['rows'][0]['confirmed_receivable']
    assert not v.sends


def test_scoped_mobile_filters_sort_and_colombo_midnight(external):
    v=external;a=order(v);b=order(v,shipping_total='50')
    with v.sessions() as db:
        db.get(SalesOrder,a['id']).created_at=datetime(2026,12,2,19,57)
        db.get(SalesOrder,b['id']).created_at=datetime(2026,12,2,18,29)
        db.commit()
    rows=v.client.get(BASE+'/orders?q=94771234567&start=2026-12-03&end=2026-12-03').json()['rows']
    assert [r['id'] for r in rows]==[a['id']]
    rows=v.client.get(BASE+'/orders?sort=value_high&status=DRAFT&payment_status=UNPAID').json()['rows'];assert [r['id'] for r in rows]==[b['id'],a['id']]
    assert v.client.get(BASE+'/orders?sort=sql').status_code==422
    assert v.client.get(BASE+'/orders?start=bad').status_code==422
    v.login('quick-staff');assert v.client.get(BASE+'/orders?q=94771234567').json()['total']==0
    assert local_datetime(datetime(2026,12,2,19,57))=='03 Dec 2026, 1:27 AM'


def test_draft_fulfillment_hidden_and_canonical_rejects_but_cod_preserved(external):
    import sales_fulfillment_service as fulfillment
    v=external;o=order(v)
    html=v.client.get('/crm/sales-orders/'+str(o['id']));assert html.status_code==200 and 'id="fulfillment-create"' not in html.text
    with v.sessions() as db:
        with pytest.raises(fulfillment.FulfillmentError):fulfillment.create_full_fulfillment(db,o['id'],'synthetic','draft-test')
        db.rollback();row=db.get(SalesOrder,o['id']);row.order_status='CONFIRMED';row.payment_method='COD';db.commit()
        f=fulfillment.create_full_fulfillment(db,o['id'],'synthetic','cod-test');assert f.sales_order_id==o['id']


def test_readiness_uses_assigned_staff_without_obsolete_names(external,monkeypatch):
    v=external
    with v.sessions() as db:
        db.execute(text('CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)'))
        db.execute(text('DELETE FROM alembic_version'));db.execute(text("INSERT INTO alembic_version VALUES ('20261202_66')"));db.commit()
        for flag in ['MULTI_CHANNEL_REPORTING_ENABLED','SALES_TARGETS_ENABLED']:monkeypatch.setattr(settings,flag,False)
        out=inspect_readiness(db)
        assert out['staff_ready'] and out['active_capture_ready'] and not out['reporting_enabled'] and not out['targets_enabled']
        assert all('requested_staff' not in row for row in out['staff_readiness'])
        assert not inspect_readiness(db,['unassigned-synthetic'])['expected_staff_ready']
        assert out['database_write_count']==out['external_api_request_count']==0


def test_order_list_query_count_is_bounded_and_pagination_is_scoped(external):
    from sqlalchemy import event
    v=external;first=order(v)
    with v.sessions() as db:engine=db.get_bind()
    def measured():
        queries=[]
        def track(conn,cursor,statement,parameters,context,many):queries.append(statement)
        event.listen(engine,'before_cursor_execute',track)
        try:r=v.client.get(BASE+'/orders?view=mine&sort=oldest')
        finally:event.remove(engine,'before_cursor_execute',track)
        assert r.status_code==200,r.text
        return r.json(),len(queries)
    small,small_count=measured()
    for _ in range(26):order(v)
    large,large_count=measured()
    assert large['total']==27 and len(large['rows'])==25 and large['rows'][0]['id']==first['id']
    assert large_count==small_count and large_count<=12
    next_page=v.client.get(BASE+'/orders?view=mine&page=2&sort=oldest').json()
    assert len(next_page['rows'])==2 and not ({o['id'] for o in large['rows']} & {o['id'] for o in next_page['rows']})
    v.login('quick-staff');assert v.client.get(BASE+'/orders?view=mine&page=2').json()['total']==0


def test_saved_confirmation_rechecks_gates_permissions_and_rolls_back_failure(external,monkeypatch):
    from fastapi import HTTPException
    import loyalty_service
    v=external;o=order(v);path='/orders/'+str(o['id'])+'/confirm'
    p={'expected_updated_at':o['updated_at'],'confirmation':'CONFIRM ORDER'}
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',False)
    assert call(v,path,p).status_code==404
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    def reject(*args,**kwargs):raise HTTPException(409,'Synthetic pricing review required')
    monkeypatch.setattr(loyalty_service,'ensure_confirmation_pricing',reject)
    assert call(v,path,p).status_code==422
    with v.sessions() as db:assert db.get(SalesOrder,o['id']).order_status=='DRAFT'
    v.login('quick-staff');assert call(v,path,p).status_code==404
