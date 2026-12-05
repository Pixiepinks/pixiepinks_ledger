from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime
import importlib.util
import pytest
from alembic.operations import Operations
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_retail_postgres import pg
from test_payment_reminder_postgres import pg_reminder
from models import User
from meta_phase2_models import MetaFxRate,MetaReadinessEvidence
import meta_phase2_service as service


def migration():
    spec=importlib.util.spec_from_file_location('meta69','alembic/versions/20261205_69_meta_phase2.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

@pytest.fixture
def phase(pg_reminder):
    with pg_reminder.engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):migration().upgrade()
    return pg_reminder


def test_empty_upgrade_rollback_and_immutable_history(phase):
    v=phase;m=migration()
    with v.engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):m.downgrade();m.upgrade();m.upgrade()
    with v.sessions() as db:
        service.save_fx(db,db.get(User,v.uid),{'date':str(date.today()),'rate':'315.125','version':0,'source':'Synthetic official historical publication reference','reason':'Synthetic administrator historical quote review'});db.commit()
        db.query(MetaFxRate).one().rate=1
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
    with v.engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            with pytest.raises(RuntimeError):m.downgrade()


def test_readonly_evidence_diagnostics_and_config_invalidation(phase):
    from scripts.validate_meta_conversions_readonly import validate
    v=phase
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));result=validate(db)
        assert result['database_write_count']==result['external_api_request_count']==0
        assert result['phase2_schema_ready'] and not result['readiness']['live_enabled']
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert not db.new and not db.dirty


def test_concurrent_rate_versions_cannot_overwrite(phase):
    v=phase
    def save(_):
        with v.sessions() as db:
            try:
                service.save_fx(db,db.get(User,v.uid),{'date':str(date.today()),'rate':'300','version':0,'source':'Synthetic source for concurrency test','reason':'Reviewed exact synthetic day rate'});db.commit();return True
            except Exception:db.rollback();return False
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(save,range(4)))
    assert sum(results)==1
    with v.sessions() as db:assert db.query(MetaFxRate).count()==1
