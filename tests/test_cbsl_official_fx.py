"""Synthetic shape/mapping tests, not verified live CBSL export contract fixtures."""
from datetime import date
import json
import httpx
import pytest
from fastapi import HTTPException
from test_meta_phase2 import configured,system,reminder,inbox
from test_meta_intelligence import post
from meta_phase2_models import MetaFxRate
from settings import settings
from cbsl_csv_adapter import convert,columns
from scripts.probe_cbsl_readonly import probe,URLS


def request(csv='Publication,USD Mid\n2026-11-06,310.1234\n2026-11-09,311.2345\n'):
    return {'csv':csv,'date_column':'Publication','rate_column':'USD Mid','date_format':'ISO','delimiter':',','decimal_separator':'.','source_reference':'https://www.cbsl.gov.lk/cbsl_custom/exrates/exrates_spot_mid.php','series':'USD_LKR_INDICATIVE_SPOT_MID'}


def test_readonly_conversion_keeps_dates_versions_and_review_provenance(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    p=request()
    assert v.client.post('/api/meta-intelligence/cbsl-csv-preview',json=p).status_code==403
    r=post(v,'cbsl-csv-preview',p);assert r.status_code==200,r.text
    d=r.json();assert d['database_write_count']==d['external_api_requests']==0 and d['derived_rates']==[]
    assert [r['date'] for r in d['preview']]==['2026-11-06','2026-11-09']
    assert 'NOT_SERVER_VERIFIED' in d['preview'][0]['classification']
    with v.sessions() as db:assert db.query(MetaFxRate).count()==0
    normalized=post(v,'historical-fx-import',{'csv':d['csv']});assert normalized.status_code==200
    assert post(v,'historical-fx-import',{'csv':d['csv'],'confirmation':'SAVE_REVIEWED_HISTORICAL_FX'}).status_code==200
    with v.sessions() as db:
        rows=db.query(MetaFxRate).order_by(MetaFxRate.effective_date).all();assert len(rows)==2
        assert rows[0].effective_date==date(2026,11,6) and 'submitted CSV SHA256' in rows[0].reason
        assert 'Publication (ISO)' in rows[0].reason
    v.login('quick-staff');assert post(v,'cbsl-csv-preview',p).status_code==403
    assert not settings.META_FX_AUTO_SYNC_ENABLED and not v.sends

@pytest.mark.parametrize('label',['Buying','Selling','Telegraphic Transfers','Monthly Average','Month-end','REER','NEER','Indices'])
def test_wrong_series_is_never_averaged_or_silently_mapped(configured,label):
    p=request('Publication,USD Mid,'+label+'\n2026-11-06,310,999\n')
    with configured.sessions() as db:
        with pytest.raises(HTTPException):convert(db,p)
        assert db.query(MetaFxRate).count()==0

@pytest.mark.parametrize('csv',[
 'Publication,USD Mid\n2026-11-06,NaN\n',
 'Publication,USD Mid\n2026-11-06,-1\n',
 'Publication,USD Mid\n2026-11-06,1,234.5\n',
 'Publication,USD Mid\n2026-11-06,310\n2026-11-06,311\n',
 'Publication,USD Mid\nNovember 2026,310\n',
 'Publication,USD Mid\n2026-11-06,=1+2\n'])
def test_invalid_or_ambiguous_rows_fail_whole_preview(configured,csv):
    with configured.sessions() as db:
        with pytest.raises(HTTPException):convert(db,request(csv))
        assert not db.new and not db.dirty


def test_explicit_semicolon_decimal_comma_and_day_first(configured):
    p={**request('Publication;USD Mid\n06/11/2026;310,1234\n'),'delimiter':';','decimal_separator':',','date_format':'DAY_FIRST'}
    with configured.sessions() as db:
        d=convert(db,p);assert d['preview'][0]['rate']=='310.1234' and d['preview'][0]['date']=='2026-11-06'
        assert columns({'csv':p['csv'],'delimiter':';'})['columns']==['Publication','USD Mid']

@pytest.mark.parametrize('source',['http://www.cbsl.gov.lk/en/node/146','https://evil.test/en/node/146','https://www.cbsl.gov.lk:bad/en/node/146','https://user:password@www.cbsl.gov.lk/en/node/146','https://www.cbsl.gov.lk/en/node/146?token=private'])
def test_source_reference_never_becomes_remote_fetch(configured,source):
    with configured.sessions() as db:
        with pytest.raises(HTTPException):convert(db,{**request(),'source_reference':source})


def test_probe_uses_only_fixed_gets_inspects_actual_forms_without_token_values():
    calls=[]
    def handle(req):
        calls.append(req);assert req.method=='GET' and req.url.host in {'cbsl.gov.lk','www.cbsl.gov.lk'}
        return httpx.Response(200,text='<form method="post" action="exrates_results_spot_mid.php"><input name="actual_date"><input type="hidden" name="csrf" value="DO_NOT_DISCLOSE"></form><a href="exrates_results_spot_mid.php?export=csv">CSV</a>')
    r=probe(transport=httpx.MockTransport(handle),urls=[URLS[0]])
    assert len(calls)==1 and r['database_write_count']==r['database_connections']==r['form_submissions']==0
    assert r['results'][0]['forms'][0]['method']=='POST' and r['results'][0]['forms'][0]['fields'][0]['name']=='actual_date'
    assert 'DO_NOT_DISCLOSE' not in json.dumps(r) and not r['historical_rates_verified']
    with pytest.raises(ValueError):probe(urls=['https://evil.test'])


def test_probe_refusal_is_not_historical_rate_verification():
    r=probe(transport=httpx.MockTransport(lambda req:httpx.Response(403,text='Not Allowed')),urls=[URLS[0]])
    assert r['results'][0]['forms']==[] and r['results'][0]['http_status']==403
    assert not r['historical_rates_verified'] and not r['provider_activation']
