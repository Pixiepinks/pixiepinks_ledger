from datetime import datetime
from pathlib import Path
import pytest
from test_payment_reminder_flow import inbox,reminder
from test_payment_reminder_frontend_browser import browser
from models import SalesOrder,SalesPayment,User
from sales_pipeline_models import SalesOpportunity as O
import sales_pipeline as pipeline


def complete(v):
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);order.order_status='DELIVERED';order.payment_status='PAID'
        o=db.get(O,v.op);o.data={**o.data,'stage':'CONFIRMED','closed_at':datetime.utcnow().isoformat()}
        db.add(SalesPayment(sales_order_id=order.id,payment_method='CASH',amount=3500,currency='LKR',verification_status='VERIFIED',payment_date=datetime.utcnow().date(),verified_at=datetime.utcnow()))
        db.commit()


@pytest.mark.parametrize('change,expected',[(None,'COMPLETED'),('unpaid','CONFIRMED'),('label_only','CONFIRMED'),('partial','CONFIRMED'),('not_delivered','CONFIRMED'),('returned','CONFIRMED'),('refund','CONFIRMED'),('conflict','CONFIRMED'),('uncertain','CONFIRMED')])
def test_completion_evidence_and_no_mutation(reminder,change,expected):
    v=reminder;complete(v)
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);o=db.get(O,v.op)
        if change=='unpaid':order.payment_status='UNPAID'
        if change=='label_only':db.query(SalesPayment).delete()
        if change=='partial':db.query(SalesPayment).update({'amount':100})
        if change=='not_delivered':order.order_status='DISPATCHED'
        if change=='returned':order.order_status='RETURNED'
        if change=='refund':order.shopify_total_refunded=100;order.shopify_financial_status='PARTIALLY_REFUNDED'
        if change=='conflict':order.crm_conversation_id=None
        if change=='uncertain':order.shopify_payment_reconciliation_status='REVIEW'
        db.commit();before=dict(o.data);status=order.order_status
        item=pipeline.batch(db,[o],completion=True)[0]
        assert item['stage']==expected
        assert o.data==before and order.order_status==status and not db.dirty
        report=pipeline.report(db,db.get(User,v.uid),{})
        assert report['counts']['COMPLETED']==(1 if expected=='COMPLETED' else 0)
        if expected=='COMPLETED':assert report['kpi']['open']==0
    assert not v.sends


@pytest.mark.parametrize('width',[1366,412])
def test_six_columns_details_overlay_and_close(reminder,width):
    from playwright.sync_api import expect
    v=reminder;complete(v)
    with browser(v,width) as (page,errors,calls):
        page.clock.install()
        page.goto('https://loyalty.test/crm/sales-pipeline')
        expect(page.locator('.pl-column')).to_have_count(6)
        card=page.locator('[data-stage=COMPLETED] .pl-card')
        expect(card).to_have_count(1)
        card.click();expect(page.locator('#pl-details')).to_be_visible()
        assert page.locator('#pl-details').evaluate('(e)=>e.open && e.matches(":modal")')
        if width==412:
            rect=page.locator('#pl-details').bounding_box()
            assert rect['x']==0 and rect['y']==0 and rect['width']==412 and rect['height']==900
        out=Path('docs/screenshots/pipeline-completed');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'details-{width}.png'),full_page=False)
        page.keyboard.press('Escape');expect(page.locator('#pl-details')).not_to_be_visible()
        expect(card).to_have_count(1)
        page.clock.fast_forward(16000)
        expect(page.locator('#pl-details')).not_to_be_visible()
        expect(card).to_have_class(__import__('re').compile('selected'))
        page.screenshot(path=str(out/f'board-{width}.png'),full_page=True)
        assert not errors
    assert not v.sends


def test_cannot_manually_mark_completed(reminder):
    from fastapi import HTTPException
    from uuid import uuid4
    v=reminder
    with v.sessions() as db:
        with pytest.raises(HTTPException) as error:
            pipeline.update(db,db.get(User,v.uid),v.op,{'version':0,'stage':'COMPLETED'},uuid4().hex)
        assert error.value.status_code==422
        db.rollback()
        assert db.get(O,v.op).data['stage']=='PAYMENT'


from test_payment_reminder_postgres import pg_reminder
from test_retail_postgres import pg

def test_postgresql_completion_read_only(pg_reminder):
    from sqlalchemy import text
    v=pg_reminder;complete(v)
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        value=pipeline.batch(db,[db.get(O,v.op)],completion=True)[0]
        assert value['stage']=='COMPLETED'
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert not db.dirty and not db.new
