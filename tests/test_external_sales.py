"""Prospective synthetic capture; no provider mutations or production customers."""
import copy,io,json
from datetime import datetime,timedelta
from decimal import Decimal
from uuid import uuid4
from types import SimpleNamespace
import pytest
from PIL import Image
from sqlalchemy import text,event
from fastapi import HTTPException
from models import User,SalesOrder,SalesPayment,Customer,JournalEntry,SalesFulfillment
from external_sales_models import SalesChannelAccount as Channel,SalesChannelStaff as Assignment,SalesAttribution as A,SalesEvidence as Evidence,ExternalSalesEvent as Audit,SalesTarget
from sales_pipeline_models import SalesOpportunity as Opportunity
from test_loyalty import loyalty,inbox,payload,line
from test_retail_postgres import pg
from settings import settings
import external_sales_service as s
import external_sales_access as access
import external_sales_reporting as reports
BASE='/api/external-sales'

@pytest.fixture
def external(loyalty,monkeypatch):
    v=loyalty
    for flag in ['EXTERNAL_SALES_ENABLED','MULTI_CHANNEL_REPORTING_ENABLED','SALES_TARGETS_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_PAYMENT_TRACKING_ENABLED']:monkeypatch.setattr(settings,flag,True)
    with v.sessions() as db:
        u=db.get(User,v.uid);c=s.configure(db,u,{'code':'WA_BUSINESS','name':'Synthetic Business Account','account_identifier':'synthetic-business','enabled':True,'reason':'Synthetic acceptance only'});db.flush();cid=c.id
        staff=db.query(User).filter_by(username='quick-staff').one();staff.section_access=['external.access','external.create'];v.rep=staff.id
        s.assign(db,u,cid,{'user_id':staff.id,'active':True,'reason':'Synthetic assignment'})
        other=User(username='external-other',password_hash='not-an-account-login',role='STAFF',section_access=['external.access','external.create'],is_active=True);db.add(other);db.flush();v.other=other.id
        s.assign(db,u,cid,{'user_id':other.id,'active':True,'reason':'Synthetic assignment'});db.commit();v.channel=cid
    original_login=v.login
    def login(name):
        original_login(name);result=v.client.get(BASE+'/bootstrap');assert result.status_code==200,result.text;v.csrf=result.json()['csrf_token']
    v.login=login
    return v

def call(v,path,p,method='POST',key=None):return v.client.request(method,BASE+path,json=p,headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':key or uuid4().hex})
def order(v,key=None,**changes):
    p={'channel_id':v.channel,'order':payload(v.cid,**changes)};r=call(v,'/orders',p,key=key);assert r.status_code==200,r.text;return r.json()['order']

def test_prospective_order_and_exact_idempotency(external):
    v=external;p={'channel_id':v.channel,'order':payload(v.cid)};k=uuid4().hex
    a=call(v,'/orders',p,key=k);assert a.status_code==200,a.text
    b=call(v,'/orders',p,key=k);assert b.status_code==200 and a.json()['order']['id']==b.json()['order']['id'] and not b.json()['created']
    p['order']['shipping_total']='10';assert call(v,'/orders',p,key=k).status_code==409
    with v.sessions() as db:
        o=db.query(SalesOrder).one();a=db.query(A).filter_by(order_id=o.id).one()
        assert o.sales_channel=='EXTERNAL' and not o.crm_conversation_id and o.created_by=='quick-admin' and a.creator_id==v.uid
        assert o.internal_order_number.startswith('SO-') and db.query(Customer).count()==1
        assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==db.query(SalesFulfillment).count()==0
    assert not v.sends


def test_flags_and_direct_permissions(external,monkeypatch):
    v=external;v.login('quick-staff');o=order(v)
    assert v.client.get('/api/sales-orders/'+str(o['id'])).status_code==200
    assert call(v,'/channels',{'code':'WA_BUSINESS'}).status_code==403
    assert v.client.post('/api/sales-orders/'+str(o['id'])+'/payments/1/verify',headers={'X-CSRF-Token':v.csrf}).status_code==403
    monkeypatch.setattr(settings,'EXTERNAL_SALES_ENABLED',False)
    assert call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid)}).status_code==404
    assert v.client.get('/api/sales-orders/'+str(o['id'])).status_code==200
    assert v.client.get('/crm/external-sales').status_code==404


def test_cross_staff_order_and_generic_endpoint_protection(external):
    v=external;v.login('quick-staff');o=order(v)
    with v.sessions() as db:
        user=db.get(User,v.rep);user.id # preserve original; test a different authenticated account via database grant switch
        user.section_access=['sales_orders','external.access','external.create'];a=db.query(A).filter_by(order_id=o['id']).one();a.owner_id=v.other;db.commit()
    for path in ['/api/sales-orders/','/crm/sales-orders/']:
        assert v.client.get(path+str(o['id'])).status_code==404
    result=v.client.get('/api/sales-orders').json();assert not result['orders']
    assert v.client.get(BASE+'/orders').json()['total']==0
    assert call(v,f'/orders/{o["id"]}/payments',{'amount':'100'}).status_code==404


def test_disabled_account_and_revoked_assignment(external):
    v=external;v.login('quick-staff')
    with v.sessions() as db:db.get(Channel,v.channel).enabled=False;db.commit()
    assert v.client.get(BASE+'/customers?q=Existing').status_code==403
    assert call(v,'/customers',{'name':'Blocked synthetic','phone':'+447700900999'}).status_code==403
    assert call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid)}).status_code==409
    with v.sessions() as db:db.get(Channel,v.channel).enabled=True;db.get(Assignment,(v.channel,v.rep)).active=False;db.commit()
    assert call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid)}).status_code==403


def test_registration_and_international_recipient(external):
    v=external;v.login('quick-staff')
    r=call(v,'/customers',{'name':'Synthetic Overseas','phone':'+447700900123'});assert r.status_code==200,r.text
    cid=r.json()['customer']['id']
    assert call(v,'/customers',{'name':'Synthetic Overseas','phone':'+447700900123'}).status_code==409
    p={'channel_id':v.channel,'order':payload(cid,customer_name='Synthetic Overseas',whatsapp_phone='+447700900123',delivery_contact_person='Synthetic local recipient',delivery_phone='0771234567',delivery_alternative_phone='0777654321')}
    r=call(v,'/orders',p);assert r.status_code==200,r.text
    assert r.json()['order']['whatsapp_phone'].endswith('447700900123') and r.json()['order']['delivery_phone'].endswith('94771234567')
    assert v.client.get(BASE+'/customers/'+str(cid)).status_code==200


def test_pending_payment_private_evidence_and_reference_dedup(external):
    v=external;v.login('quick-staff');r=call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid),'confirm':True});assert r.status_code==200,r.text;o=r.json()['order']
    p={'payment_method':'BANK_TRANSFER','amount':'1000','payment_reference':'synthetic-bank-'+uuid4().hex,'payment_date':'2026-12-02'};key=uuid4().hex
    r=call(v,f'/orders/{o["id"]}/payments',p,key=key);assert r.status_code==200,r.text;pid=r.json()['id']
    pending=v.client.get(BASE+'/orders?view=payment').json();assert pending['total']==1 and pending['rows'][0]['payment_status']=='PAYMENT_VERIFICATION'
    assert call(v,f'/orders/{o["id"]}/payments',p,key=key).json()['id']==pid
    assert call(v,f'/orders/{o["id"]}/payments',p).status_code==409
    image=io.BytesIO();Image.new('RGB',(80,60),'white').save(image,'PNG')
    url=BASE+f'/payments/{pid}/image';headers={'X-CSRF-Token':v.csrf,'Content-Type':'image/png'}
    r=v.client.put(url,content=image.getvalue(),headers=headers);assert r.status_code==200,r.text;eid=r.json()['id']
    assert v.client.put(url,content=image.getvalue(),headers=headers).json()['id']==eid
    r=v.client.get(BASE+f'/evidence/{eid}');assert r.status_code==200 and r.headers['cache-control']=='private, no-store'
    with v.sessions() as db:
        assert db.query(Audit).filter_by(action='PAYMENT_EVIDENCE_SUBMITTED').count()==1
        p=db.get(SalesPayment,pid);assert p.verification_status=='PENDING' and p.accounting_entry_id is None and db.get(SalesOrder,o['id']).payment_status!='PAID'
        db.query(A).filter_by(order_id=o['id']).one().owner_id=v.other;db.commit()
    assert v.client.get(BASE+f'/evidence/{eid}').status_code==404


def test_multiple_independent_opportunities_and_commitments(external):
    v=external;v.login('quick-staff');p={'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic gift','estimated':'10000'}
    a=call(v,'/opportunities',p);b=call(v,'/opportunities',p);assert a.status_code==b.status_code==200
    assert a.json()['id']!=b.json()['id']
    oid=a.json()['id'];r=call(v,f'/opportunities/{oid}',{'version':0,'stage':'FUTURE','precision':'EXACT','purchase_date':'2026-12-20'});assert r.status_code==200,r.text
    assert v.client.get(BASE+'/opportunities?stage=FUTURE').json()['total']==1
    with v.sessions() as db:assert db.query(Opportunity).count()==2 and all(o.conversation_id is None for o in db.query(Opportunity))
    assert not v.sends


def test_order_from_exact_opportunity_and_original_attribution(external):
    v=external;v.login('quick-staff');opp=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic'}).json()
    p={'channel_id':v.channel,'opportunity_id':opp['id'],'opportunity_version':0,'order':payload(v.cid)}
    r=call(v,'/orders',p);assert r.status_code==200,r.text
    assert call(v,'/orders',p).status_code==409
    v.login('quick-admin')
    with v.sessions() as db:a=db.query(A).filter_by(order_id=r.json()['order']['id']).one();aid=a.id
    assert call(v,f'/attribution/{aid}',{'version':1,'owner_id':v.other,'reason':'Synthetic handover'}).status_code==200
    with v.sessions() as db:assert db.get(A,aid).creator_id==v.rep and db.get(A,aid).owner_id==v.other and db.query(SalesOrder).one().created_by=='quick-staff'


def test_reporting_no_payment_fanout_and_dates(external):
    v=external;o=order(v);now=datetime.utcnow()
    with v.sessions() as db:
        row=db.get(SalesOrder,o['id']);row.order_status='CONFIRMED'
        for i in range(2):db.add(SalesPayment(sales_order_id=row.id,payment_method='CASH',amount=1000,verification_status='VERIFIED',currency='LKR',payment_date=now.date(),verified_at=now))
        db.commit()
    r=v.client.get(BASE+'/report?period=year');assert r.status_code==200,r.text;d=r.json()['totals']
    assert d['confirmed_orders']==1 and Decimal(d['confirmed_value'])==4500 and Decimal(d['verified_collections'])==2000 and Decimal(d['outstanding'])==2500
    with v.sessions() as db:db.query(SalesPayment).update({'verified_at':now-timedelta(days=400)});db.commit()
    d=v.client.get(BASE+'/report?period=today').json()['totals'];assert Decimal(d['verified_collections'])==0 and Decimal(d['outstanding'])==2500


def test_targets_flags_permissions_and_overlap(external,monkeypatch):
    v=external;p={'scope':'STAFF','scope_id':v.rep,'period':'MONTHLY','start':'2026-12-01','end':'2026-12-31','metric':'confirmed_value','amount':'100000','reason':'Synthetic target'}
    r=call(v,'/targets',p);assert r.status_code==200,r.text
    assert call(v,'/targets',p).status_code==409
    d=v.client.get(BASE+'/targets');assert d.status_code==200,d.text;assert d.json()['rows'][0]['achievement_percent']=='0.00'
    v.login('quick-staff');assert call(v,'/targets',p).status_code==403
    assert v.client.get(BASE+'/targets').json()['total']==1
    monkeypatch.setattr(settings,'SALES_TARGETS_ENABLED',False);assert v.client.get(BASE+'/targets').status_code==404


def test_gets_are_readonly_and_flags_do_not_activate_loyalty(external):
    v=external;statements=[]
    engine=v.sessions.kw['bind']
    def inspect(conn,cursor,sql,*args):
        if sql.split()[0].upper() in {'INSERT','UPDATE','DELETE'}:statements.append(sql.split()[0])
    event.listen(engine,'before_cursor_execute',inspect)
    try:
        for path in ['/bootstrap','/overview','/report','/channels','/targets','/orders','/opportunities']:
            r=v.client.get(BASE+path);assert r.status_code==200,(path,r.text)
    finally:event.remove(engine,'before_cursor_execute',inspect)
    assert not statements


def test_confirmed_order_uses_existing_transitions_and_no_inventory_write(external):
    v=external;v.login('quick-staff');p={'channel_id':v.channel,'order':payload(v.cid),'confirm':True}
    r=call(v,'/orders',p);assert r.status_code==200,r.text;assert r.json()['order']['order_status']=='CONFIRMED'
    from models import SalesOrderStatusHistory
    with v.sessions() as db:
        assert [h.new_status for h in db.query(SalesOrderStatusHistory).order_by(SalesOrderStatusHistory.id)]==['AWAITING_CUSTOMER_CONFIRMATION','CONFIRMED']
        assert db.query(SalesFulfillment).count()==db.query(JournalEntry).count()==0


@pytest.mark.parametrize('field,value',[('sales_channel','POS'),('crm_conversation_id',1),('crm_lead_id',1),('customer_id',None)])
def test_forged_or_missing_identity_rejected(external,field,value):
    v=external;p={'channel_id':v.channel,'order':payload(v.cid,**{field:value})};assert call(v,'/orders',p).status_code==422
    with v.sessions() as db:assert db.query(SalesOrder).count()==0


def test_admin_reassignment_never_moves_sales_credit(external):
    v=external;v.login('quick-staff');o=order(v)
    v.login('quick-admin')
    with v.sessions() as db:a=db.query(A).filter_by(order_id=o['id']).one();aid=a.id;db.get(SalesOrder,o['id']).order_status='CONFIRMED';db.commit()
    assert call(v,f'/attribution/{aid}',{'version':1,'owner_id':v.other,'reason':'Synthetic handover'}).status_code==200
    result=v.client.get(BASE+'/report').json()['staff'];assert len(result)==1 and str(result[0]['group'])==str(v.rep)
    assert call(v,f'/attribution/{aid}',{'version':1,'owner_id':v.rep,'reason':'Stale review'}).status_code==409


def test_channel_settings_preserve_identity_and_version(external):
    v=external;c=v.client.get(BASE+'/channels').json()['rows'][0]
    assert call(v,f'/channels/{v.channel}',{**c,'account_identifier':'replacement','reason':'Wrong identity'},method='PUT').status_code==422 # ID is not accepted as client data
    p={k:value for k,value in c.items() if k!='id'};p.update(account_identifier='replacement',reason='Wrong identity')
    assert call(v,f'/channels/{v.channel}',p,method='PUT').status_code==409
    p.update(account_identifier=c['account_identifier'],version=0)
    assert call(v,f'/channels/{v.channel}',p,method='PUT').status_code==409


def test_financial_permission_revocation_and_no_legacy_order_leak(external):
    v=external;v.login('quick-admin');legacy=__import__('test_loyalty').source(v)
    v.login('quick-staff')
    assert v.client.get('/api/sales-orders/'+str(legacy)).status_code==403
    assert v.client.get(BASE+'/customers/'+str(v.cid)).json()['orders']==[]
    assert v.client.get(BASE+'/report').json()['totals']['confirmed_orders']==0
    with v.sessions() as db:db.get(User,v.rep).section_access=[];db.commit()
    assert v.client.get(BASE+'/bootstrap').status_code==403


def test_transaction_rollback_leaves_no_draft_or_attribution(external,monkeypatch):
    v=external
    def fail(*args,**kwargs):raise HTTPException(409,'Synthetic attribution failure')
    monkeypatch.setattr(s,'attribution',fail)
    assert call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid)}).status_code==409
    with v.sessions() as db:assert db.query(SalesOrder).count()==db.query(A).count()==0


def test_quote_server_prices_and_stale_opportunity_version(external):
    v=external;p=payload(v.cid);p['lines'][0]['unit_price']='1'
    r=call(v,'/orders/quote',p);assert r.status_code==200,r.text;assert Decimal(r.json()['grand_total'])==4500
    o=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid}).json()
    assert call(v,'/orders',{'channel_id':v.channel,'order':p,'opportunity_id':o['id'],'opportunity_version':9}).status_code==409


@pytest.mark.parametrize('period,extra',[('today',{}),('yesterday',{}),('week',{}),('previous_week',{}),('month',{}),('previous_month',{}),('year',{}),('custom',{'start':'2026-12-01','end':'2026-12-02'})])
def test_business_date_periods(period,extra):
    start,end,lo,hi=reports.dates({'period':period,**extra});assert lo.hour==hi.hour==18 and lo.minute==hi.minute==30 and start<end


def test_distinct_target_cadences_and_edit(external):
    v=external;p={'scope':'BUSINESS','scope_id':0,'period':'MONTHLY','start':'2026-12-01','end':'2026-12-31','metric':'verified_collections','amount':'100000','reason':'Synthetic target'}
    r=call(v,'/targets',p);assert r.status_code==200,r.text;target=r.json()
    daily={**p,'period':'DAILY','start':'2026-12-02','end':'2026-12-02'};assert call(v,'/targets',daily).status_code==200
    p.update(version=target['version'],active=False)
    assert call(v,'/targets/'+str(target['id']),p,method='PUT').status_code==200


def test_external_edit_stale_version_and_purchaser_protection(external):
    v=external;o=order(v);p=payload(v.cid,shipping_total='25');p['expected_updated_at']=o['updated_at']
    r=call(v,'/orders/'+str(o['id']),p,method='PUT');assert r.status_code==200,r.text
    assert Decimal(r.json()['order']['grand_total'])==4525
    with v.sessions() as db:
        audit=db.query(Audit).filter_by(action='ORDER_MODIFIED').one();assert audit.previous['total']=='4500.00' and audit.current['total']=='4525.00'
    assert call(v,'/orders/'+str(o['id']),p,method='PUT').status_code==409
    p['expected_updated_at']=r.json()['order']['updated_at'];p['customer_id']=None
    assert call(v,'/orders/'+str(o['id']),p,method='PUT').status_code==409


def test_exact_barcode_search_and_duplicate_rejection(external):
    from retail_models import RetailVariant
    v=external
    with v.sessions() as db:row=db.get(RetailVariant,v.rid);row.barcode='0012345678901';db.commit()
    r=v.client.get(BASE+'/catalog?mode=barcode&q=0012345678901');assert r.status_code==200,r.text
    with v.sessions() as db:
        source=db.get(RetailVariant,v.rid);other=RetailVariant(shop=source.shop,product_id='gid://shopify/Product/2',variant_id='gid://shopify/ProductVariant/2',title='Synthetic duplicate',variant_title='Default',product_status='ACTIVE',tracked=True,currency='LKR',price=4500,barcode=source.barcode,options=[],collections=[]);db.add(other);db.commit()
    assert v.client.get(BASE+'/catalog?mode=barcode&q=0012345678901').status_code==409


def test_pipeline_scope_channel_and_account_filter(external):
    v=external;op=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic external'}).json()
    with v.sessions() as db:
        import sales_pipeline as pipeline
        u=db.get(User,v.uid);report=pipeline.report(db,u,{'channel':'WA_BUSINESS','channel_account':str(v.channel)},export=True)
        assert any(c['id']==op['id'] for c in report)
        cards=pipeline.batch(db,pipeline.scope(db,u).filter(Opportunity.id==op['id']).all());assert cards[0]['channel']=='WA_BUSINESS' and cards[0]['channel_account_id']==v.channel


def test_duplicate_shopify_order_not_double_counted_and_unknown_source_preserved(external):
    v=external;one=order(v);two=order(v)
    with v.sessions() as db:
        from sqlalchemy.exc import IntegrityError
        o=db.get(SalesOrder,one['id']);o.order_status='CONFIRMED';o.shopify_order_id='gid://shopify/Order/synthetic-duplicate';db.commit()
        o=db.get(SalesOrder,two['id']);o.order_status='CONFIRMED';o.shopify_order_id='gid://shopify/Order/synthetic-duplicate'
        with pytest.raises(IntegrityError):db.commit()
        db.rollback()
    result=v.client.get(BASE+'/report?period=year').json();assert result['totals']['confirmed_orders']==1
    with v.sessions() as db:assert db.query(SalesOrder).count()==2 and db.query(A).count()==2


def test_existing_finance_verifies_external_partial_claims_once(external):
    v=external;v.login('quick-staff');o=order(v);ids=[]
    for amount in ['1000','3500']:
        r=call(v,f'/orders/{o["id"]}/payments',{'payment_method':'CASH','amount':amount,'payment_date':'2026-12-02'});assert r.status_code==200,r.text;ids.append(r.json()['id'])
    url=f'/api/sales-orders/{o["id"]}/payments/{ids[0]}/verify'
    assert v.client.post(url,headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':uuid4().hex}).status_code==403
    v.login('quick-admin')
    for pid in ids:
        key=uuid4().hex;url=f'/api/sales-orders/{o["id"]}/payments/{pid}/verify';headers={'X-CSRF-Token':v.csrf,'Idempotency-Key':key}
        r=v.client.post(url,headers=headers);assert r.status_code==200,r.text
        assert v.client.post(url,headers=headers).status_code==200
    with v.sessions() as db:
        row=db.get(SalesOrder,o['id']);assert row.amount_paid==4500 and row.payment_status=='PAID'
        assert db.query(SalesPayment).count()==2
        from pos_models import POSCashMovement
        assert db.query(POSCashMovement).count()==0


def test_permission_and_capture_flag_revalidated_after_catalog_resolution(external,monkeypatch):
    v=external;v.login('quick-staff');import main
    def revoked(*args):
        with v.sessions() as db:db.get(User,v.rep).section_access=['external.access'];db.commit()
        return copy.deepcopy(v.product)
    monkeypatch.setattr(main,'resolve_inbox_product',revoked)
    assert call(v,'/orders',{'channel_id':v.channel,'order':payload(v.cid)}).status_code==403
    with v.sessions() as db:assert db.query(SalesOrder).count()==0


@pytest.mark.parametrize('value',[None,[],{},'bad'])
def test_malformed_quote_is_actionable_not_server_error(external,value):
    v=external;assert call(v,'/orders/quote',value).status_code==(400 if value is None else 422)


@pytest.mark.parametrize('flag,tab',[('SALES_TARGETS_ENABLED','targets'),('MULTI_CHANNEL_REPORTING_ENABLED','reports')])
def test_disabled_optional_feature_hides_and_blocks_configuration(external,monkeypatch,flag,tab):
    v=external;monkeypatch.setattr(settings,flag,False)
    assert v.client.get('/crm/external-sales?tab='+tab).status_code==404
    r=v.client.get('/crm/external-sales');assert r.status_code==200
    assert 'href="?tab='+tab+'"' not in r.text


def test_aggregate_export_permission_and_formula_safety(external):
    v=external;o=order(v)
    with v.sessions() as db:db.get(Channel,v.channel).name='=2+2';db.get(SalesOrder,o['id']).order_status='CONFIRMED';db.commit()
    r=v.client.get(BASE+'/export');assert r.status_code==200,r.text
    assert r.headers['cache-control']=='private, no-store' and 'attachment' in r.headers['content-disposition']
    assert "'=2+2" in r.text and 'Existing buyer' not in r.text and '94771234567' not in r.text
    v.login('quick-staff');assert v.client.get(BASE+'/export').status_code==403


def test_reporting_requires_narrowing_instead_of_truncating_many_accounts(external):
    from sqlalchemy import insert
    v=external
    with v.sessions() as db:
        db.execute(insert(Channel),[{'code':'PHONE','name':'Synthetic account '+str(i),'account_identifier':'bounded-'+str(i)} for i in range(1001)])
        account_ids=[i for i, in db.query(Channel.id).filter(Channel.code=='PHONE').order_by(Channel.id)]
        db.execute(insert(SalesOrder),[{'internal_order_number':'SO-BOUNDED-'+str(i),'idempotency_key':'bounded-'+str(i),'customer_name':'Synthetic','whatsapp_phone':'94771234567','created_by':'quick-admin','order_status':'CONFIRMED','grand_total':100,'currency':'LKR','sales_channel':'EXTERNAL'} for i in range(1001)])
        order_ids=[i for i, in db.query(SalesOrder.id).order_by(SalesOrder.id)]
        db.execute(insert(A),[{'order_id':oid,'channel_id':aid,'creator_id':v.uid,'owner_id':v.uid,'request_key':'bounded-'+str(i),'request_hash':'0'*64} for i,(oid,aid) in enumerate(zip(order_ids,account_ids))]);db.commit()
    assert v.client.get(BASE+'/report').status_code==422
    assert v.client.get(BASE+'/report?account_id='+str(account_ids[0])).status_code==200


@pytest.mark.parametrize('endpoint',['quote','create','edit'])
@pytest.mark.parametrize('bad_lines',[None,2,[]])
def test_invalid_line_shapes_fail_before_catalog_or_mutation(external,endpoint,bad_lines):
    v=external;p=payload(v.cid);p['lines']=bad_lines
    if endpoint=='quote':r=call(v,'/orders/quote',p)
    elif endpoint=='create':r=call(v,'/orders',{'channel_id':v.channel,'order':p})
    else:
        o=order(v);p['expected_updated_at']=o['updated_at'];r=call(v,'/orders/'+str(o['id']),p,method='PUT')
    assert r.status_code==422,r.text
    with v.sessions() as db:assert db.query(SalesPayment).count()==db.query(JournalEntry).count()==0
