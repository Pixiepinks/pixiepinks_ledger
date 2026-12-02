"""Synthetic PostgreSQL scaling and bounded SQL statement counts."""
import json,time
from pathlib import Path
from datetime import datetime,date,timedelta
from decimal import Decimal
from sqlalchemy import insert,event,func,text
import pytest
from test_retail_postgres import pg
from test_external_sales_postgres import configured
from models import Customer,SalesOrder,SalesPayment,User
from external_sales_models import SalesAttribution as A,SalesChannelAccount as Channel,SalesTarget as Target
import external_sales_reporting as reports
from statistics import median
import external_sales_targets as targets
from test_multi_channel_reporting_refinement import baseline,numeric

@pytest.mark.parametrize('size',[1000,10000])
def test_channel_report_and_target_scaling(pg,monkeypatch,size):
    engine,sessions,uid,cid,aid=configured(pg,monkeypatch);now=datetime.utcnow()
    with sessions() as db:
        reps=[User(username=f'synthetic-benchmark-rep-{i}',role='STAFF',password_hash='not-a-login') for i in range(3)];db.add_all(reps);db.flush()
        accounts=[Channel(code=c,name='Synthetic '+c,account_identifier='benchmark-'+c,enabled=True) for c in ['PHONE','WEBSITE']];db.add_all(accounts);db.flush();accounts=[aid]+[a.id for a in accounts]
        customers=[Customer(name=f'Synthetic benchmark {i}',phone=f'+4477009{i:05}') for i in range(100)];db.add_all(customers);db.flush();customer_ids=[c.id for c in customers]
        values=[{'internal_order_number':f'SO-BENCH-{size}-{i}','idempotency_key':f'benchmark-{size}-{i}','customer_id':customer_ids[i%100],'customer_name':'Synthetic benchmark','whatsapp_phone':'+447700900111','order_status':'CONFIRMED','sales_channel':'EXTERNAL' if i%5<3 else 'POS' if i%5==3 else None,'created_by':reps[i%3].username,'grand_total':4500,'subtotal':4500,'currency':'LKR','created_at':now,'updated_at':now} for i in range(size)]
        db.execute(insert(SalesOrder),values);db.flush();ids=list(db.query(SalesOrder.id).order_by(SalesOrder.id));ids=[i for i, in ids]
        attrs=[{'order_id':oid,'channel_id':accounts[i%3],'creator_id':reps[i%3].id,'owner_id':reps[i%3].id,'request_key':f'bench-{size}-{i}','request_hash':'0'*64} for i,oid in enumerate(ids) if i%5<3]
        db.execute(insert(A),attrs)
        payments=[{'sales_order_id':oid,'payment_method':'BANK_TRANSFER','amount':1000,'verification_status':'VERIFIED','currency':'LKR','payment_date':now.date(),'verified_at':now} for oid in ids for j in range(2)]
        db.execute(insert(SalesPayment),payments)
        db.execute(insert(Target),[{'scope':'BUSINESS','scope_id':0,'period':'DAILY','start':date(2026,1,1)+timedelta(days=i),'end':date(2026,1,1)+timedelta(days=i),'metric':'confirmed_value','amount':100000,'active':True} for i in range(25)])
        db.commit()
        # Model a normally analyzed production database, not fresh bulk-load statistics.
        for table in ['sales_orders','sales_payments','sales_attribution','sales_channel_accounts','customers','users','sales_order_status_history','sales_targets']:db.execute(text('ANALYZE '+table))
        db.commit()
    with sessions() as db:
        user=db.get(User,uid);queries=[]
        def count(conn,cursor,sql,*a):queries.append(sql.split()[0])
        event.listen(engine,'before_cursor_execute',count)
        try:
            start=time.perf_counter();before=baseline.report(db,user,{'period':'year'});baseline_elapsed=time.perf_counter()-start;baseline_count=len(queries);queries.clear()
            start=time.perf_counter();result=reports.report(db,user,{'period':'year'});elapsed=time.perf_counter()-start;report_count=len(queries);queries.clear()
            start=time.perf_counter();t=targets.listing(db,user);target_elapsed=time.perf_counter()-start;target_count=len(queries)
        finally:event.remove(engine,'before_cursor_execute',count)
        baseline_samples=[];refined_samples=[]
        # Alternating warm runs distinguish first-use compilation from steady-state SQL work.
        for i in range(3):
            for service,samples in ((baseline,baseline_samples),(reports,refined_samples)) if i%2==0 else ((reports,refined_samples),(baseline,baseline_samples)):
                started=time.perf_counter();sample=service.report(db,user,{'period':'year'});samples.append(time.perf_counter()-started)
                assert numeric(sample)==numeric(result)
        assert median(refined_samples)<max(median(baseline_samples)*2.5,median(baseline_samples)+.15)
        assert numeric(before)==numeric(result)
        assert result['totals']['confirmed_orders']==size
        assert Decimal(result['totals']['confirmed_value'])==size*4500
        assert Decimal(result['totals']['verified_collections'])==size*2000
        assert Decimal(result['totals']['outstanding'])==size*2500
        assert report_count<=12 and target_count<=5 and len(t['rows'])==25
        assert elapsed<15 and target_elapsed<15
    folder=Path('docs/verification');folder.mkdir(parents=True,exist_ok=True)
    (folder/f'reporting-phase21-{size}.json').write_text(json.dumps({'dataset':{'customers':100,'orders':size,'verified_payments':size*2,'channel_accounts':3,'staff':3,'targets':25},'baseline_warm_median_seconds':round(median(baseline_samples),4),'refined_warm_median_seconds':round(median(refined_samples),4),'baseline_warm_samples_seconds':[round(v,4) for v in baseline_samples],'refined_warm_samples_seconds':[round(v,4) for v in refined_samples],'baseline_report_sql_statements':baseline_count,'baseline_report_seconds':round(baseline_elapsed,4),'report_sql_statements':report_count,'report_seconds':round(elapsed,4),'target_sql_statements':target_count,'target_seconds':round(target_elapsed,4),'environment':'Disposable local PostgreSQL; synthetic data; single run, not production SLA'},indent=2)+'\n')
