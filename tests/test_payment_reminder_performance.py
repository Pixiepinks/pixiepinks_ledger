"""Synthetic scale and SQL-query budget checks, not production capacity claims."""
import json,time
from pathlib import Path
import pytest
from sqlalchemy import event
from test_payment_reminder_flow import inbox,reminder,add_obligations,post,preview,approve,webhook
from models import SalesOrder,User
from payment_reminder_models import PaymentReminderOperation as Operation
import payment_reminder_service as service
import payment_reminder_worker as worker
from uuid import uuid4

@pytest.mark.parametrize('size',[1000,5000])
def test_bounded_listing_filtered_selection_and_metrics(reminder,size):
    v=reminder;add_obligations(v,size-1);report={'records':size,'backend':'SQLite synthetic local','measurements':{}}
    with v.sessions() as db:engine=db.get_bind()
    queries=[]
    def record(*args):queries.append(1)
    event.listen(engine,'before_cursor_execute',record)
    try:
        for name,call in [('listing',lambda:v.client.get('/api/payment-reminders/opportunities')),('overview',lambda:v.client.get('/api/payment-reminders/overview')),('selection',lambda:post(v,'/selection',{'all_filtered':True,'eligible_only':True}))]:
            queries.clear();start=time.perf_counter();r=call();elapsed=time.perf_counter()-start
            assert r.status_code==200,r.text
            report['measurements'][name]={'seconds':round(elapsed,3),'sql_queries':len(queries)}
            assert len(queries)<1000 and elapsed<60,(name,report)
            if name=='listing':assert r.json()['total']==size and len(r.json()['rows'])==25
            if name=='overview':assert r.json()['counts']['eligible_opportunities']==size
            if name=='selection':assert len(r.json()['ids'])==size
        # Selection may exceed dispatch limit, but does not enqueue anything or silently truncate.
        with v.sessions() as db:assert db.query(Operation).count()==0 and db.query(SalesOrder).count()==size
        ids=post(v,'/selection',{'all_filtered':True,'mode':'first20','eligible_only':True}).json()['ids']
        # Multiple operators/batches plus accepted history and response, no live transport.
        with v.sessions() as db:
            second=User(username='synthetic-benchmark-admin',password_hash='unused',role='ADMIN');db.add(second);db.flush()
            service.preview(db,second,{'ids':[ids[-1]]},uuid4().hex)
        queries.clear();start=time.perf_counter();b=preview(v,ids[:10]);approve(v,b)
        report['measurements']['preview_10']={'seconds':round(time.perf_counter()-start,3),'sql_queries':len(queries)}
        queries.clear();start=time.perf_counter();assert worker.dispatch_one(v.sessions,lambda p:('SUBMITTED','wamid.benchmark',None))
        report['measurements']['dispatch_one_mocked']={'seconds':round(time.perf_counter()-start,3),'sql_queries':len(queries)}
        # Target the accepted operation rather than a queued sibling in the same batch.
        with v.sessions() as db:op=db.query(Operation).filter_by(provider_id='wamid.benchmark').one();token=service.flow_token(op)
        queries.clear();start=time.perf_counter();response,_=webhook(v,token=token);assert response.status_code==200
        report['measurements']['response_one']={'seconds':round(time.perf_counter()-start,3),'sql_queries':len(queries)}
        queries.clear();start=time.perf_counter();r=v.client.get('/api/payment-reminders/batches/'+b['id']);assert r.status_code==200
        report['measurements']['batch_report']={'seconds':round(time.perf_counter()-start,3),'sql_queries':len(queries)}
    finally:event.remove(engine,'before_cursor_execute',record)
    p=Path('docs/validation/payment-reminders');p.mkdir(parents=True,exist_ok=True);(p/f'benchmark-{size}.json').write_text(json.dumps(report,indent=2)+'\n')
