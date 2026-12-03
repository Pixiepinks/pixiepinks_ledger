import copy
from datetime import datetime,timedelta
import pytest
from fastapi import HTTPException
from settings import settings
from test_payment_reminder_flow import contract,reader
import payment_reminder_meta as meta

@pytest.mark.parametrize('fault',['name','id','locale','status','category','components','phone','waba','flow','publication','asset','mapping','variables','data_exchange'])
def test_exact_metadata_contract_fails_closed(monkeypatch,fault):
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001')
    c=contract();original=reader(c)
    def get(path,params=None):
        v=copy.deepcopy(original(path,params))
        if path==c['waba_id'] and fault=='waba':v['id']='wrong'
        if path.endswith('/phone_numbers') and fault=='phone':v['data']=[]
        if path.endswith('/message_templates'):
            row=v['data'][0]
            if fault in ['name','id','status','category']:row[fault]={'name':'another','id':'1234','status':'PENDING','category':'MARKETING'}[fault]
            if fault=='locale':row['language']='si'
            if fault=='components':row['components'][0]['text']='Different {{1}}'
        if path==c['flow_id']:
            if fault=='publication':v['status']='DRAFT'
            if fault=='flow':v['id']='wrong'
            if fault=='data_exchange':v['endpoint_uri']='https://example.invalid/private'
        return v
    if fault=='mapping':c['response_mapping']={'approximate Sinhala':'WILL_PAY','later':'LATER','no':'NOT_REQUIRED'}
    if fault=='variables':c['body_mapping']=['CUSTOMER_NAME']
    asset=lambda url:({'screens':[]} if fault=='asset' else copy.deepcopy(c['flow_json']))
    with pytest.raises(HTTPException):meta.verify(c,get=get,asset=asset)


def test_exact_metadata_passes_then_age_config_phone_invalidate(monkeypatch):
    monkeypatch.setattr(settings,'META_APP_SECRET','synthetic');monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80001')
    c=contract();v=meta.verify(c,get=reader(c),asset=lambda url:c['flow_json']);assert meta.current(c,v)
    assert not meta.current(c,{**v,'checked_at':(datetime.utcnow()-timedelta(hours=25)).isoformat()})
    assert not meta.current({**c,'cooldown_hours':24},v)
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','80002');assert not meta.current(c,v)

@pytest.mark.parametrize('url',['http://lookaside.fbsbx.com/a','https://evil.example/a','https://lookaside.fbsbx.com.evil/a','https://secret@lookaside.fbsbx.com/a'])
def test_asset_download_host_does_not_allow_ssrf(url):
    with pytest.raises(HTTPException):meta.download_flow(url)
