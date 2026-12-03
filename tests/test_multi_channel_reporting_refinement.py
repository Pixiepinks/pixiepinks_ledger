"""Phase 2.1 synthetic equivalence and permission acceptance; zero live providers."""
from datetime import datetime,timedelta
from decimal import Decimal
from pathlib import Path
import importlib.util
import json
from uuid import uuid4
import pytest
from models import SalesOrder,SalesPayment,User
from external_sales_models import SalesAttribution as A,SalesChannelAccount as Channel
from test_external_sales import external,loyalty,inbox,call,order,BASE
from settings import settings
import external_sales_reporting as reports

spec=importlib.util.spec_from_file_location('reporting_pre_phase21',Path(__file__).parent/'fixtures/reporting_pre_phase21.py')
baseline=importlib.util.module_from_spec(spec);spec.loader.exec_module(baseline)

def numeric(v):
    keys=['confirmed_orders','confirmed_value','verified_collections','actual_received','outstanding','submitted','cancelled','delivered','pending_fulfillment','average_order_value','future_buyers','future_estimated','new_customers','returning_customers','gross_profit','recognized_revenue']
    return {'totals':v['totals'],**{kind:{str(r['group']):{k:r[k] for k in keys if k in r} for r in v[kind]} for kind in ['channels','accounts','staff']}}

@pytest.fixture
def reporting(external):
    v=external;now=datetime.utcnow()
    with v.sessions() as db:
        for i in range(27):
            value=Decimal('350') if i<5 else Decimal('12000') if i<26 else Decimal('8790')
            o=SalesOrder(internal_order_number='SYNTHETIC-REPORT-'+str(i),idempotency_key='synthetic-report-'+str(i),customer_id=v.cid,customer_name='Synthetic purchaser',whatsapp_phone='+447700900111',sales_channel='POS' if i<5 else 'EXTERNAL',created_by='quick-staff' if i<5 else 'quick-admin',created_at=now,updated_at=now,order_status='DELIVERED' if i<18 else 'CONFIRMED',payment_status='PAID',grand_total=value,subtotal=value,currency='LKR');db.add(o);db.flush()
            if i>=5:db.add(A(order_id=o.id,channel_id=v.channel,creator_id=v.uid,owner_id=v.rep,request_key='report-'+str(i),request_hash='0'*64))
            db.add(SalesPayment(sales_order_id=o.id,payment_method='BANK_TRANSFER',amount=value,received_amount=value+(Decimal('2612') if i==26 else 0),verification_status='VERIFIED',currency='LKR',payment_date=now.date(),verified_at=now))
        db.commit()
    order(v,shipping_total='0') # separate ordinary unpaid draft; excluded from sales/receivables
    return v

@pytest.mark.parametrize('filters',[{'period':'year'},{'period':'today'},{'period':'year','channel':'POS'},{'period':'year','account_id':'ACCOUNT'},{'period':'year','staff_id':'REP'},{'period':'year','order_status':'DELIVERED'},{'period':'year','payment_status':'PAID'},{'period':'year','fulfillment_status':'UNFULFILLED'}])
def test_exact_before_after_metrics(reporting,filters):
    v=reporting;p={k:str(v.channel) if x=='ACCOUNT' else str(v.rep) if x=='REP' else x for k,x in filters.items()}
    with v.sessions() as db:
        user=db.get(User,v.uid);before=baseline.report(db,user,p);after=reports.report(db,user,p)
        assert numeric(before)==numeric(after)
        if p=={'period':'year'}:
            assert after['totals']['confirmed_orders']==27
            assert Decimal(after['totals']['confirmed_value'])==Decimal('262540')
            assert Decimal(after['totals']['verified_collections'])==Decimal('262540')
            assert Decimal(after['totals']['actual_received'])==Decimal('265152')
            assert after['totals']['delivered']==18 and after['totals']['pending_fulfillment']==9
            assert Decimal(after['totals']['outstanding'])==0
            folder=Path('docs/verification');folder.mkdir(exist_ok=True,parents=True)
            (folder/'reporting-phase21-reconciliation.json').write_text(json.dumps({'dataset':'27 synthetic confirmed orders, one excluded draft; no production data','filters':p,'before':numeric(before),'after':numeric(after),'numerically_equal':True},indent=2)+'\n')


def test_representative_and_assigned_team_scope(reporting):
    v=reporting;v.login('quick-staff')
    d=v.client.get(BASE+'/report?period=year').json();assert d['totals']['confirmed_orders']==5 and Decimal(d['totals']['confirmed_value'])==1750
    assert {r['name'] for r in d['staff']}=={'quick-staff'}
    assert v.client.get(BASE+'/report?staff_id='+str(v.uid)).status_code==403
    assert v.client.get(BASE+'/export').status_code==403
    with v.sessions() as db:db.get(User,v.rep).section_access=['external.access','external.create','external.view_all'];db.commit()
    d=v.client.get(BASE+'/report?period=year').json();assert d['totals']['confirmed_orders']==27
    with v.sessions() as db:
        # Unassigned other external account remains outside team scope.
        c=Channel(code='PHONE',name='Synthetic restricted account',account_identifier='restricted',enabled=True);db.add(c);db.flush()
        db.query(A).filter(A.order_id.is_not(None)).update({'channel_id':c.id});db.commit()
    assert v.client.get(BASE+'/report?period=year').json()['totals']['confirmed_orders']==5

@pytest.mark.parametrize('key',['order_status','payment_status','fulfillment_status'])
def test_manipulated_statuses_rejected_before_query(external,key):
    v=external;assert v.client.get(BASE+'/report?'+key+'=__INVALID__').status_code==422
    assert v.client.get(BASE+'/export?'+key+'=__INVALID__').status_code==422


def test_targets_and_reporting_gates_remain_independent(reporting,monkeypatch):
    v=reporting;monkeypatch.setattr(settings,'SALES_TARGETS_ENABLED',False)
    r=v.client.get(BASE+'/report');assert r.status_code==200 and 'targets' not in r.json()
    monkeypatch.setattr(settings,'EXTERNAL_SALES_ENABLED',False)
    assert v.client.get(BASE+'/report').status_code==200
    monkeypatch.setattr(settings,'MULTI_CHANNEL_REPORTING_ENABLED',False)
    assert v.client.get(BASE+'/report').status_code==404
    assert v.client.get(BASE+'/export').status_code==404


def test_midnight_filters_do_not_reclassify_dates(external):
    v=external;o=order(v)
    with v.sessions() as db:
        row=db.get(SalesOrder,o['id']);row.order_status='CONFIRMED';row.created_at=datetime(2026,12,2,18,30);db.commit()
        u=db.get(User,v.uid)
        for start,end,count in [('2026-12-02','2026-12-02',0),('2026-12-03','2026-12-03',1)]:
            p={'period':'custom','start':start,'end':end};assert numeric(reports.report(db,u,p))==numeric(baseline.report(db,u,p));assert reports.report(db,u,p)['totals']['confirmed_orders']==count

@pytest.mark.parametrize('start,end',[('0001-01-01','0001-01-01'),('9999-12-31','9999-12-31'),('2026-02-30','2026-03-01')])
def test_extreme_or_invalid_dates_are_actionable_not_server_errors(external,start,end):
    v=external;r=v.client.get(BASE+'/report',params={'period':'custom','start':start,'end':end});assert r.status_code==422,r.text


def test_future_only_representative_has_verified_source_context(external):
    from sales_pipeline import today
    v=external;o=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic future-only commitment','estimated':'10000'}).json()
    r=call(v,'/opportunities/'+str(o['id']),{'version':0,'stage':'FUTURE','purchase_date':str(today()),'precision':'EXACT'});assert r.status_code==200,r.text
    with v.sessions() as db:
        user=db.get(User,v.uid);before=baseline.report(db,user,{'period':'month'});after=reports.report(db,user,{'period':'month'})
        assert numeric(before)==numeric(after)
        row=after['staff'][0];assert row['future_buyers']==1 and row['confirmed_orders']==0
        assert row['sources']==[{'channel':'WA_BUSINESS','account_name':'Synthetic Business Account'}]
