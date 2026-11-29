"""Synthetic authoritative report, scoped directory and read-only workspace tests."""
import json,time
from decimal import Decimal
from datetime import datetime
from uuid import uuid4
import pytest
from sqlalchemy import text,event
from models import Customer,SalesOrder,SalesPayment,JournalEntry,User
from loyalty_models import LoyaltyOrderIdentity,LoyaltyMember
from sales_pipeline_models import SalesOpportunity as O,CustomerLifecyclePolicy as Policy
from test_customer_lifecycle import enabled,fixture,inbox,order
from test_lifecycle_ui_refinement import workspace
from test_retail_postgres import pg
from settings import settings
import customer_lifecycle as lifecycle
import customer_workspace as ws

@pytest.fixture
def demo(workspace):return workspace

def report(v):
    r=v.client.get('/api/customer-lifecycle/report');assert r.status_code==200,r.text;return r.json()

def test_authoritative_kpis_and_no_writes(demo):
    v=demo
    with v.sessions() as db:
        before=(db.query(SalesOrder).count(),db.query(SalesPayment).count(),db.query(JournalEntry).count(),db.query(O).count())
    d=report(v)
    assert d['classifications']=={'NEW':0,'PAID':1,'REPEAT':0}
    assert d['customers']==d['paying_customers']==d['unique_orders']==1
    assert Decimal(d['net_sales'])==Decimal(d['average_order_value'])==350
    assert d['historical_revenue']=={'FIRST_PURCHASE':'350.00','RETURNING':'0','UNKNOWN':'0'}
    assert d['repeat_purchase_rate']==0 and d['scope']=='All Recorded History'
    assert sum(d['stage_distribution'].values())==d['opportunities']['total']==2
    assert d['opportunities']['active']==1 and d['opportunities']['won']==1
    assert d['opportunities']['conversion_rate']==.5
    assert Decimal(d['opportunities']['pipeline_value_lkr'])==1860
    assert d['unknown_active_estimates']==0 and d['opportunities']['closing_duration_known_count']==1
    assert d['generated_at'].endswith('+00:00')
    with v.sessions() as db:assert before==(db.query(SalesOrder).count(),db.query(SalesPayment).count(),db.query(JournalEntry).count(),db.query(O).count())


def test_repeat_denominator_segments_refunds_unknown_revenue(demo):
    v=demo
    with v.sessions() as db:
        c=Customer(name='Synthetic new');db.add(c);db.flush()
        c2=Customer(name='Synthetic repeat');db.add(c2);db.flush()
        order(db,c2.id);o=order(db,c2.id);o.shopify_total_refunded=50
        db.add(Policy(id=1,data={'loyal_orders':1,'loyal_net':'100','vip_orders':2,'vip_net':'500'}));db.commit()
    d=report(v)
    assert d['customers']==3 and d['paying_customers']==2 and d['repeat_purchase_rate']==.5
    assert d['classifications']=={'NEW':1,'PAID':1,'REPEAT':1}
    assert d['segments']=={'LOYAL':2,'VIP':1}
    assert Decimal(d['net_sales'])==1000 and Decimal(d['average_order_value'])==Decimal(1000)/3
    assert Decimal(d['historical_revenue']['RETURNING'])==300
    with v.sessions() as db:
        db.query(SalesPayment).update({'verified_at':None});db.commit()
    d=report(v);assert Decimal(d['historical_revenue']['UNKNOWN'])==1000
    assert Decimal(d['historical_revenue']['FIRST_PURCHASE'])==Decimal(d['historical_revenue']['RETURNING'])==0


def test_empty_report_nulls_and_unknown_estimates(demo):
    v=demo
    with v.sessions() as db:
        db.get(SalesOrder,v.sale_id).order_status='CANCELLED'
        o=db.get(O,v.active_id);o.estimated=None;o.data={**o.data,'estimated':None};o.assigned_user_id=None;db.commit()
    d=report(v)
    assert d['average_order_value'] is None and d['repeat_purchase_rate'] is None
    assert d['opportunities']['confirmed_not_qualifying']==1 and d['opportunities']['won']==0
    assert d['unknown_active_estimates']==1 and Decimal(d['opportunities']['pipeline_value_lkr'])==0
    assert d['opportunities']['average_closing_seconds'] is None
    assert d['staff_metrics']['None']['name']=='Unassigned' and d['staff_metrics']['None']['active']==1


@pytest.mark.parametrize('flag',['CUSTOMER_LIFECYCLE_ENABLED','CUSTOMER_LIFECYCLE_REPORTING_ENABLED'])
def test_disabled_report_registry_survives(demo,monkeypatch,flag):
    monkeypatch.setattr(settings,flag,False)
    assert demo.client.get('/api/customer-lifecycle/report').status_code==404
    assert demo.client.get('/customers').status_code==200
    assert demo.client.get('/api/customer-lifecycle/directory').status_code==200


def test_configured_staff_registry_allowed_global_admin_denied(demo):
    with demo.sessions() as db:
        u=db.query(User).filter_by(username='quick-agent').one();u.section_access=['customers'];db.commit()
    demo.client.post('/login',data={'username':'quick-agent','password':'password'})
    assert demo.client.get('/customers').status_code==200
    assert demo.client.get('/api/customer-lifecycle/directory').status_code==200
    for path in ['/report','/admin']:
        assert demo.client.get('/api/customer-lifecycle'+path).status_code==403
    assert demo.client.get('/api/customer-lifecycle/workspace-opportunities').json()['rows']==[]
    assert demo.client.post('/api/customer-lifecycle/customers/'+str(demo.customer_id)+'/review',json={'reason':'Forbidden'}).status_code==403


@pytest.mark.parametrize('query',['Synthetic Returning', '94770012301','+94770012301','0770012301'])
def test_directory_authorized_search(demo,query):
    r=demo.client.get('/api/customer-lifecycle/directory',params={'q':query});assert r.status_code==200,r.text
    assert [r['id'] for r in r.json()['rows']]==[demo.customer_id]


def test_directory_filter_sort_pagination_and_profile(demo):
    with demo.sessions() as db:
        db.add_all([Customer(name='A synthetic '+str(i),phone='94770010'+str(i).zfill(3)) for i in range(25)]);db.commit()
    first=demo.client.get('/api/customer-lifecycle/directory').json()
    assert first['total']==26 and len(first['rows'])==20 and first['has_next']
    second=demo.client.get('/api/customer-lifecycle/directory?page=2').json()
    assert len(second['rows'])==6 and not {c['id'] for c in first['rows']}&{c['id'] for c in second['rows']}
    paid=demo.client.get('/api/customer-lifecycle/directory?classification=PAID&sort=net').json()
    assert [c['id'] for c in paid['rows']]==[demo.customer_id] and paid['rows'][0]['active_opportunities']==1
    assert demo.client.get('/api/customer-lifecycle/directory?segment=VIP').json()['total']==0
    assert demo.client.get('/api/customer-lifecycle/directory?membership=NONE').json()['total']==26
    assert demo.client.get('/api/customer-lifecycle/directory?q='+str(demo.customer_id)).json()['total']==1
    assert demo.client.get('/api/customer-lifecycle/directory?sort=invalid').status_code==422
    profile=demo.client.get('/api/customer-lifecycle/customers/'+str(demo.customer_id)).json()
    assert profile['customer']['name']=='Synthetic Returning Customer' and profile['loyalty']['status']=='NOT_ENROLLED'


def test_scoped_opportunity_filters_and_data_quality(demo):
    v=demo
    d=v.client.get('/api/customer-lifecycle/workspace-opportunities?status=ACTIVE').json()
    assert len(d['rows'])==1 and d['rows'][0]['id']==v.active_id
    assert v.client.get('/api/customer-lifecycle/workspace-opportunities?channel=ONLINE').json()['total']==0
    assert v.client.get('/api/customer-lifecycle/workspace-opportunities?classification=PAID').json()['total']==2
    with v.sessions() as db:
        db.get(SalesOrder,v.sale_id).customer_id=None
        db.add(LoyaltyOrderIdentity(order_id=v.sale_id,customer_id=v.customer_id,actor_id=db.query(User).filter_by(username='quick-admin').one().id,reason='Synthetic reviewed mapping'));db.commit()
    d=report(v)
    assert d['association_quality']['without_direct_customer']==d['association_quality']['reviewed_without_direct_customer']==1
    assert d['data_quality']['opportunity_identity_conflicts']==0


def test_report_quality_reuses_financial_projection_once(demo,monkeypatch):
    original=lifecycle.projection;calls=[]
    def counted(db,cid):calls.append(cid);return original(db,cid)
    monkeypatch.setattr(lifecycle,'projection',counted)
    report(demo)
    # Card enrichment also computes badges once per distinct customer; quality
    # reuses report values rather than making another global financial pass.
    assert calls.count(demo.customer_id)==2


def test_postgres_workspace_reads_and_report_metadata_enforced_readonly(pg,monkeypatch):
    _,sessions,uid=pg
    for flag in ['SALES_ORDERS_ENABLED','SALES_PIPELINE_ENABLED','CUSTOMER_LIFECYCLE_ENABLED']:monkeypatch.setattr(settings,flag,True)
    with sessions() as db:
        c=Customer(name='Readonly synthetic',phone='94770000123');db.add(c);db.flush();order(db,c.id);db.commit()
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));user=db.get(User,uid)
        values=[lifecycle.projection(db,cid) for cid, in db.query(Customer.id)]
        assert ws.directory(db,user)['total']==1
        assert ws.reporting_metadata(db,values,[])['data_quality']['opportunity_identity_conflicts']==0
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback()


@pytest.mark.parametrize('count',[10,40,100])
def test_synthetic_reporting_query_performance(pg,monkeypatch,count):
    from pathlib import Path
    engine,sessions,uid=pg
    for flag in ['SALES_ORDERS_ENABLED','CUSTOMER_LIFECYCLE_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED']:monkeypatch.setattr(settings,flag,True)
    with sessions() as db:
        for i in range(count):
            c=Customer(name='Scale synthetic '+str(i));db.add(c);db.flush();order(db,c.id);db.add(O(customer_id=c.id,independent=1,assigned_user_id=uid,data={'stage':'NEW','product':'Scale inquiry','estimated':str(i+1)}))
        db.commit()
    queries=[]
    def log(*a):queries.append(1)
    event.listen(engine,'before_cursor_execute',log)
    started=time.perf_counter()
    try:
        with sessions() as db:
            values=[lifecycle.projection(db,cid) for cid, in db.query(Customer.id)]
            cards=__import__('sales_pipeline').batch(db,__import__('sales_pipeline').scope(db,db.get(User,uid)).all())
            result=ws.reporting_metadata(db,values,cards)
            assert result['stage_distribution']['NEW']==count
            assert len(values)==count and result['paying_customers']==count
    finally:event.remove(engine,'before_cursor_execute',log)
    elapsed=time.perf_counter()-started
    target=Path('docs/customer-workspace-performance.json');out=json.loads(target.read_text()) if target.exists() else {}
    out[str(count)]={'customers':count,'orders':count,'opportunities':count,'sql_queries':len(queries),'elapsed_seconds':round(elapsed,4),'database':'Disposable local PostgreSQL','scope':'Core financial projection, opportunity cards and reporting metadata; excludes HTTP/auth and browser'};target.write_text(json.dumps(out,indent=2)+'\n')


def test_membership_search_and_segment_filters(demo):
    with demo.sessions() as db:
        m=LoyaltyMember(customer_id=demo.customer_id,status='PENDING');db.add(m);db.commit();mid=m.membership_id
    r=demo.client.get('/api/customer-lifecycle/directory',params={'q':mid,'membership':'ENROLLED'})
    assert r.status_code==200 and [v['id'] for v in r.json()['rows']]==[demo.customer_id]
    assert r.json()['rows'][0]['membership']['status']=='PENDING'


def test_audited_historical_associations_count_even_when_not_selected(demo):
    from sales_pipeline_models import SalesPipelineEvent as E
    with demo.sessions() as db:
        o=db.get(O,demo.old_id);assert o.active_conversation_id is None
        uid=db.query(User.id).filter_by(username='quick-admin').scalar()
        db.add(E(opportunity_id=o.id,actor_id=uid,previous={},current={'source':'ADMIN_ORDER_RECONCILIATION','action':'ASSOCIATED','order_id':o.order_id},key=uuid4().hex));db.commit()
    assert report(demo)['association_quality']['verified']==1


def test_report_preserves_shopify_deduplication(demo,monkeypatch):
    from loyalty_models import LoyaltyHistoryScan,LoyaltyHistoricalOrder
    import loyalty_recovery
    monkeypatch.setattr(settings,'SHOPIFY_SHOP','synthetic-dedup')
    with demo.sessions() as db:
        sale=order(db,demo.customer_id);sale.shopify_order_id='gid://shopify/Order/SYNTHETIC-SAME'
        uid=db.query(User.id).filter_by(username='quick-admin').scalar()
        scan=LoyaltyHistoryScan(id=uuid4().hex,shop='synthetic-dedup',actor_id=uid);db.add(scan);db.flush()
        db.add(LoyaltyHistoricalOrder(shop=scan.shop,scan_id=scan.id,order_gid=sale.shopify_order_id,customer_id=demo.customer_id,evidence={},fingerprint='same-evidence',approved_fingerprint='same-evidence'));db.commit()
    def should_skip(*args):raise AssertionError('Duplicate historical order must be skipped before qualification')
    monkeypatch.setattr(loyalty_recovery,'remote_financial',should_skip)
    d=report(demo)
    assert d['unique_orders']==2 and Decimal(d['net_sales'])==700


def test_conflicting_opportunity_identity_is_reported_without_repair(demo):
    with demo.sessions() as db:
        c=Customer(name='Different synthetic customer');db.add(c);db.flush();other_id=c.id
        sale=order(db,demo.customer_id);o=db.get(O,demo.active_id);o.customer_id=other_id;o.order_id=sale.id;o.data={**o.data,'order_id':sale.id};db.commit();sale_id=sale.id
    d=report(demo)
    assert d['data_quality']['opportunity_identity_conflicts']==1
    cards=demo.client.get('/api/customer-lifecycle/workspace-opportunities').json()['rows']
    bad=next(o for o in cards if o['id']==demo.active_id)
    assert bad['identity_source']=='CONFLICT' and bad['customer_id'] is None
    with demo.sessions() as db:
        assert db.get(O,demo.active_id).customer_id==other_id and db.get(SalesOrder,sale_id).customer_id==demo.customer_id
