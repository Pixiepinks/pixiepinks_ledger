"""Exact locale and read-only compatibility with deployed migration-65 policies."""
import copy,json,hashlib,sys
from uuid import uuid4
from datetime import datetime,timedelta
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from alembic import command
from alembic.config import Config
from settings import settings
from models import User,WhatsAppConversation as C
from courier_models import CourierPolicy as Policy,CourierSend as Send,CourierEvent as Event
import courier_meta as meta
import courier_service as svc
from test_courier import courier,inbox,seed,definition,reader,original_verify,save,preview,send,post,BASE
from test_retail_postgres import pg


def legacy(db):
    row=db.get(Policy,1);data={**row.data,'language':'si'}
    old_hash=hashlib.sha256(json.dumps([data,settings.META_WHATSAPP_PHONE_NUMBER_ID,settings.META_GRAPH_API_VERSION],sort_keys=True).encode()).hexdigest()
    evidence={**row.verification,'verified':True,'language':'si','config_hash':old_hash}
    row.data=data;row.verification=evidence;db.commit()
    return copy.deepcopy(data),copy.deepcopy(evidence),row.version,old_hash


@pytest.mark.parametrize('locale',['si','si_lk','SI_LK','si-LK','en'])
def test_other_locales_never_match_or_fall_back(monkeypatch,locale):
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123');t=definition();t['language']=locale
    with pytest.raises(HTTPException):original_verify({**meta.DEFAULT,'waba_id':'456'},get=reader(t))


def test_canonical_locale_verification_and_exact_outbound_payload(monkeypatch):
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123')
    config={**meta.DEFAULT,'waba_id':'456'};proof=original_verify(config,get=reader())
    assert meta.LANGUAGE==meta.DEFAULT['language']==proof['language']=='si_LK'
    assert meta.current_verification(config,proof)
    p=meta.payload('94770000000','synthetic-media','SO-SYNTHETIC','MC00000001','UTILITY_TEMPLATE','unused',uuid4().hex)
    assert p['template']['language']=={'code':'si_LK'}
    assert p['template']['name']=='_order_dispatched_courier_slip_si'
    assert [c['type'] for c in p['template']['components']]==['header','body']
    assert [x['text'] for x in p['template']['components'][1]['parameters']]==['SO-SYNTHETIC','MC00000001']


def test_saved_si_policy_is_read_compatibly_without_losing_operator_fields(courier):
    v=courier
    with v.sessions() as db:data,evidence,version,old_hash=legacy(db);count=db.query(Event).count()
    response=v.client.get(BASE+'/settings').json()
    assert response['config']=={**data,'language':'si_LK'}
    assert response['config']['waba_id']=='456' and response['config']['care_phone']=='+94770000000'
    assert response['version']==version
    assert response['verification']['verified'] is False and response['verification']['requires_fresh_verification']
    assert response['verification']['expected_language']=='si_LK'
    with v.sessions() as db:
        row=db.get(Policy,1);assert row.data==data and row.verification==evidence and row.version==version and db.query(Event).count()==count
        assert meta.config_hash(svc.configuration(db))!=old_hash


def test_legacy_evidence_cannot_approve_closed_window_preview_then_live_reverify_works(courier):
    v=courier;s=save(v)
    with v.sessions() as db:
        data,evidence,version,old_hash=legacy(db);db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    assert post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':False,'reason':''}).status_code==409
    verified=post(v,'/settings/verify',{});assert verified.status_code==200,verified.text
    assert verified.json()['language']=='si_LK'
    n=preview(v,s);assert send(v,n).json()['status']=='SUBMITTED'
    assert v.outbound[0]['template']['language']=={'code':'si_LK'}
    with v.sessions() as db:
        row=db.get(Policy,1);assert row.data==data and row.version==version
        assert row.verification['config_hash']!=old_hash and row.verification['language']=='si_LK'


def test_even_new_hash_does_not_validate_si_language_evidence(courier):
    v=courier
    with v.sessions() as db:
        row=db.get(Policy,1);row.verification={**row.verification,'language':'si','config_hash':meta.config_hash(svc.configuration(db))};db.commit()
        assert not svc.verification_status(db)['verified']


def test_pre_hotfix_preview_hash_is_rejected_without_upload_or_send(courier):
    v=courier;s=save(v);n=preview(v,s)
    with v.sessions() as db:
        _,_,_,old_hash=legacy(db);row=db.get(Send,n['id']);row.snapshot={**row.snapshot,'config_hash':old_hash};db.commit()
    response=send(v,n);assert response.status_code==409 and not v.uploads and not v.outbound
    with v.sessions() as db:assert db.get(Send,n['id']).status=='PREVIEWED'


def test_readonly_diagnostic_reports_locale_and_stale_evidence_without_mutation(pg,monkeypatch,capsys):
    import scripts.validate_courier_readonly as diagnostic
    engine,sessions,uid=pg
    monkeypatch.setattr(settings,'META_WHATSAPP_PHONE_NUMBER_ID','123')
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    with sessions() as db:
        c=C(phone_number='94770012301',last_customer_message_at=datetime.utcnow());db.add(c);db.commit();cid=c.id
    seed(sessions,cid,uid)
    with sessions() as db:data,evidence,version,_=legacy(db)
    command.stamp(Config(str(Path('alembic.ini').resolve())),'20261201_65')
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions);monkeypatch.setattr(sys,'argv',['validate_courier_readonly'])
    diagnostic.main();result=json.loads(capsys.readouterr().out)
    assert result['transaction_read_only'] and result['language']=='si_LK'
    assert result['stored_verification'] is False and result['stored_verification_requires_refresh']
    assert not result['database_mutations'] and result['messages_sent']==0 and result['live_preflight']=='NOT_REQUESTED'
    monkeypatch.setattr(sys,'argv',['validate_courier_readonly','--verify-meta'])
    monkeypatch.setattr(meta,'verify',lambda config:original_verify(config,get=reader()))
    diagnostic.main();live=json.loads(capsys.readouterr().out)
    assert live['live_preflight']['language']=='si_LK' and live['live_preflight']['verified']
    assert live['stored_verification'] is False and not live['database_mutations']
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));row=db.get(Policy,1)
        assert row.data==data and row.verification==evidence and row.version==version
        assert svc.configuration(db)['language']=='si_LK' and not svc.verification_status(db)['verified']
        db.rollback()


def test_stale_evidence_cannot_replace_live_verification_for_normal_send(courier,monkeypatch):
    v=courier;s=save(v)
    with v.sessions() as db:legacy(db)
    n=preview(v,s);assert n['method']=='NORMAL_IMAGE'
    monkeypatch.setattr(meta,'verify',lambda config:(_ for _ in ()).throw(HTTPException(409,'Fresh Meta verification unavailable')))
    assert send(v,n).status_code==409 and not v.outbound and not v.uploads
