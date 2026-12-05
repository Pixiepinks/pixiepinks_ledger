from sqlalchemy import text
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_cbsl_official_fx import request
from models import User
from meta_phase2_models import MetaFxRate
from cbsl_csv_adapter import convert
import unified_fx_import
import meta_phase2_service


def test_mapped_publication_dates_are_readonly_then_versioned_on_explicit_save(phase):
    v=phase
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));d=convert(db,request())
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert d['database_write_count']==0 and not db.new and not db.dirty
    with v.sessions() as db:
        rows=unified_fx_import.parse(db,d['csv']);user=db.get(User,v.uid)
        for row in rows:meta_phase2_service.save_fx(db,user,row)
        db.commit();assert db.query(MetaFxRate).count()==2
        after=convert(db,request());assert all(row['version']==1 for row in after['preview'])
        assert all('NOT_SERVER_VERIFIED' in row['classification'] for row in after['preview'])
