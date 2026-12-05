import importlib.util,os,sys,subprocess,json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from alembic.operations import Operations
from alembic.migration import MigrationContext
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_ad_payments import payment,approve,allocate,default,user
from meta_ad_payments_models import AdPayment,AdAllocation,AdPaymentVersion
from meta_ads_models import MetaAdsDaily as Daily
from settings import settings
import meta_ad_payments as s
import meta_ad_costs as c

@pytest.fixture
def pgledger(phase,monkeypatch):
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');monkeypatch.setattr(settings,'META_AD_PAYMENTS_ENABLED',True);monkeypatch.setattr(settings,'META_DEFAULT_FX_FALLBACK_ENABLED',True)
    spec=importlib.util.spec_from_file_location('meta70','alembic/versions/20261206_70_meta_ad_payments.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with phase.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):m.upgrade();m.upgrade()
    with phase.sessions() as db:
        for i in range(2):
            d=s.today()-timedelta(days=i)
            for aid,amount in [('33','60.0001'),('34','39.9999')]:db.add(Daily(account_id='act_123',level='ad',entity_id=aid,ad_id=aid,ad_name='SYNTHETIC PG ad',campaign_id='11',campaign_name='SYNTHETIC PG campaign',report_date=d,currency='USD',spend=Decimal(amount),source_start=d,source_stop=d,synced_at=s.datetime.utcnow()))
        db.commit()
    return phase


def test_immutable_approved_versions_default_and_allocation_integrity(pgledger):
    v=pgledger
    with v.sessions() as db:
        default(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit()
        row=db.query(AdPaymentVersion).filter_by(payment_id=p.id,status='APPROVED').one();row.lkr=1
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
        allocation=db.query(AdAllocation).one();allocation.lkr=1
        with pytest.raises(DBAPIError):db.commit()
        db.rollback();record=db.get(AdPayment,p.id);record.reference='wrong-reference'
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
        with pytest.raises(RuntimeError):
            spec=importlib.util.spec_from_file_location('rollback70','alembic/versions/20261206_70_meta_ad_payments.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
            with v.engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):m.downgrade()


def test_parallel_allocators_cannot_double_spend_same_cached_date(pgledger):
    v=pgledger
    with v.sessions() as db:
        payments=[approve(db,s.create(db,user(db),payment(ref=uuid4().hex))) for i in range(2)];db.commit();ids=[p.id for p in payments]
        request={'from':str(s.today()),'to':str(s.today()),'usd':'100'}
        previews=[s.allocation_preview(db,pid,request) for pid in ids]
    def save(i):
        try:
            with v.sessions() as db:s.allocate(db,user(db),ids[i],{**request,'digest':previews[i]['digest'],'confirmation':'ALLOCATE_REVIEWED_AD_PAYMENT','request_key':uuid4().hex});db.commit();return 'SAVED'
        except Exception:return 'CONFLICT'
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(save,[0,1]))
    assert sorted(results)==['CONFLICT','SAVED']
    with v.sessions() as db:assert sum(a.usd for a in c.active(db,'act_123'))==Decimal('100')


def test_pg_readonly_diagnostic_nonpersisting350_and_atomic_rollback(pgledger):
    v=pgledger
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));fs=s.facts(db,'act_123',s.today()-timedelta(days=1),s.today());before=c.resolve(db,fs)
        assert all(r['total'] is None for r in before.values()) and not db.new and not db.dirty
    with v.sessions() as db:
        schema=db.execute(text('SELECT current_schema()')).scalar();assert db.query(AdPayment).count()==0
    url=v.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    result=subprocess.run([sys.executable,'-m','scripts.validate_meta_ad_payments_readonly','--date-from',str(s.today()-timedelta(days=1)),'--date-to',str(s.today()),'--preview-default-350'],env={**os.environ,'DATABASE_URL':url,'META_ADS_ACCOUNT_ID':'123'},text=True,capture_output=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    data=json.loads(result.stdout);assert data['transaction_read_only'] and data['database_write_count']==data['external_api_requests']==0
    assert Decimal(data['nonpersisting_350_preview']['kpis']['spend'])==Decimal('70000.02')  # existing per-ad HALF_UP rounding
    with v.sessions() as db:assert db.query(AdPayment).count()==0


def test_empty_additive_upgrade_downgrade_never_seeds_payments_or_defaults(pgledger):
    v=pgledger;spec=importlib.util.spec_from_file_location('clean70','alembic/versions/20261206_70_meta_ad_payments.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with v.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):m.downgrade();m.upgrade()
    with v.sessions() as db:
        assert db.query(AdPayment).count()==0 and db.query(__import__('meta_ad_payments_models').AdDefaultRate).count()==0
        assert db.query(Daily).count()==4


def test_pg_credit_and_nonad_charges_respect_payment_budgets(pgledger):
    v=pgledger
    with v.sessions() as db:
        credit=s.create(db,user(db),{**payment('100','0'),'kind':'BILLING_CREDIT','fees':'0'})
        s.transition(db,user(db),credit.id,{'revision':credit.revision,'action':'submit','reason':'SYNTHETIC actual credit memo'})
        s.transition(db,user(db),credit.id,{'revision':credit.revision,'action':'approve','reason':'SYNTHETIC not already netted in cache','confirmation':'APPROVE_AD_PAYMENT','credit_reviewed':True});allocate(db,credit,'100')
        bank=approve(db,s.create(db,user(db),{**payment(),'non_ad_usd':'20'}));allocate(db,bank,'80');db.commit()
        assert len(c.active(db,'act_123'))==2 and sum(a.lkr for a in c.active(db,'act_123'))==Decimal('32850')
        cash=s.workspace(db);assert Decimal(cash['kpis']['usd_paid'])==Decimal('100') and Decimal(cash['kpis']['approved_credit_usd'])==Decimal('100')
        assert s.payment_detail(db,*s.load(db,credit.id))['data']['credit_not_already_netted']


def test_pg_constraint_failure_rolls_back_the_whole_allocation_batch(pgledger):
    v=pgledger
    with v.sessions() as db:
        p=approve(db,s.create(db,user(db),payment('150','49275')));db.commit();key=uuid4().hex
        for i in range(2):db.add(AdAllocation(account_id='act_123',payment_id=p.id,payment_version=p.current_version,kind='PAYMENT',spend_date=s.today()-timedelta(days=i),usd=Decimal('100'),lkr=Decimal('32850'),request_key=key,request_hash='x'*64,actor_id=user(db).id))
        with pytest.raises(DBAPIError):db.commit()
        db.rollback();assert db.query(AdAllocation).count()==0
