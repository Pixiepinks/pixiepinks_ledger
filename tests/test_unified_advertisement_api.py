import pytest
from test_meta_phase2 import configured,system,reminder,inbox
from test_meta_intelligence import post
from settings import settings
from meta_phase2_models import MetaFxRate


def test_unified_flag_and_admin_preview_permissions(configured,monkeypatch):
    v=configured
    assert v.client.get('/api/meta-intelligence/unified-report').status_code==404
    monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    assert v.client.get('/api/meta-intelligence/unified-report').status_code==200
    assert v.client.get('/api/meta-intelligence/sales-attribution?opportunity='+str(v.op)).status_code==200
    v.login('quick-staff')
    assert v.client.get('/api/meta-intelligence/sales-attribution').status_code==403
    assert post(v,'historical-fx-import',{'csv':'anything'}).status_code==403


def test_fx_csv_preview_commit_and_version_conflict(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    csv='date,rate,source,reason,version\n2026-11-27,315.125,SYNTHETIC source reference,SYNTHETIC reviewed dated rate,0\n'
    assert v.client.post('/api/meta-intelligence/historical-fx-import',json={'csv':csv}).status_code==403
    preview=post(v,'historical-fx-import',{'csv':csv});assert preview.status_code==200 and preview.json()['database_write_count']==0
    with v.sessions() as db:assert db.query(MetaFxRate).count()==0
    assert post(v,'historical-fx-import',{'csv':csv,'confirmation':'wrong'}).status_code==422
    assert post(v,'historical-fx-import',{'csv':csv,'confirmation':'SAVE_REVIEWED_HISTORICAL_FX'}).status_code==200
    assert post(v,'historical-fx-import',{'csv':csv}).status_code==409
    with v.sessions() as db:assert db.query(MetaFxRate).count()==1
    assert not settings.META_CONVERSIONS_LIVE_SEND_ENABLED and not settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED
