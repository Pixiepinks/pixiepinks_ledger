from uuid import uuid4
from test_retail_postgres import pg
from test_whatsapp_quick_messages import inbox
from sales_order_service import create_draft, update_draft
from models import SalesOrder
from test_sales_orders_phase1 import payload


def test_new_numbers_idempotency_edits_and_legacy(inbox):
    _,sessions,_,_,_,_=inbox
    with sessions() as db:
        legacy=SalesOrder(internal_order_number='SO-20261201-ABCDEF12',idempotency_key=uuid4().hex,customer_name='Legacy',whatsapp_phone='94771234567',created_by='test',grand_total=1,subtotal=1)
        db.add(legacy);db.commit()
        key=uuid4().hex
        first,created=create_draft(db,payload(), 'test',key)
        assert created and first.internal_order_number==f'PP-{first.id:06d}'
        repeated,created=create_draft(db,payload(),'test',key)
        assert not created and repeated.id==first.id
        number=first.internal_order_number
        update_draft(db,first,payload(customer_name='Updated'),'test')
        assert first.internal_order_number==number
        second,_=create_draft(db,payload(),'test',uuid4().hex,commit=False)
        assert second.internal_order_number==f'PP-{second.id:06d}' and second.internal_order_number!=number
        db.commit();db.refresh(legacy)
        assert legacy.internal_order_number=='SO-20261201-ABCDEF12'


def test_rollback_does_not_expose_temporary_number(inbox):
    _,sessions,_,_,_,_=inbox
    key=uuid4().hex
    with sessions() as db:
        order,_=create_draft(db,payload(),'test',key,commit=False)
        assert order.internal_order_number.startswith('PP-')
        db.rollback()
    with sessions() as db:
        assert db.query(SalesOrder).filter_by(idempotency_key=key).first() is None
        order,_=create_draft(db,payload(),'test',key)
        assert order.internal_order_number==f'PP-{order.id:06d}'


def test_postgresql_concurrent_numbers(pg):
    from concurrent.futures import ThreadPoolExecutor
    _,sessions,_=pg
    def create(_):
        with sessions() as db:
            order,_=create_draft(db,payload(),'test',uuid4().hex)
            return order.id,order.internal_order_number
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(create,range(8)))
    assert len({number for _,number in rows})==8
    assert all(number==f'PP-{oid:06d}' for oid,number in rows)
