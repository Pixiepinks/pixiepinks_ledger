"""Disposable PostgreSQL concurrency, rollback, append-only and read-only checks."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_meta_capi_readiness_postgres import purchase,phase,pg,pg_reminder
from test_meta_customer_permission import payload
from test_meta_capi_readiness import user
from models import SalesOrder,SalesPayment
from meta_phase2_models import MetaReadinessEvidence as Evidence
from meta_intelligence_models import MetaConversionAttempt as Attempt
import meta_customer_permission as manual
import meta_capi_readiness as capi


def test_concurrent_decisions_rollback_immutability_and_readonly(purchase):
    v=purchase
    with v.sessions() as db:p=payload(db,v)
    def write(i):
        with v.sessions() as db:
            try:manual.save(db,user(v,db),v.order,{**p,'request_key':str(i)*32});db.commit();return True
            except Exception:db.rollback();return False
    with ThreadPoolExecutor(3) as pool:out=list(pool.map(write,range(1,4)))
    assert sum(out)==1
    with v.sessions() as db:
        before=manual.state(db,user(v,db),db.get(SalesOrder,v.order))
        manual.save(db,user(v,db),v.order,payload(db,v,'WITHDRAWN'));db.rollback()
        assert manual.state(db,user(v,db),db.get(SalesOrder,v.order))['evidence_id']==before['evidence_id']
        row=db.query(Evidence).filter_by(kind=capi.SHARING).one();row.data={**row.data,'decision':'REVOKE'}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback();db.execute(text('SET TRANSACTION READ ONLY'))
        assert manual.summary(db)['record_count']==1
        assert manual.state(db,user(v,db),db.get(SalesOrder,v.order))['status']=='AGREED'
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        db.execute(text('SAVEPOINT probe'))
        with pytest.raises(DBAPIError):manual.save(db,user(v,db),v.order,payload(db,v,'DECLINED'))
        db.execute(text('ROLLBACK TO SAVEPOINT probe'));assert db.query(SalesPayment).count()==1 and db.query(Attempt).count()==0
