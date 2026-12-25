import json
import time
import uuid
from datetime import timedelta

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import group_whatsapp_gateway as g
from database import Base
from settings import settings
from models import WhatsAppConversationMessage

PHONE="94770000000"
PHONE_ID="test-phone-id"

@pytest.fixture
def db(monkeypatch):
    for key,val in {
        "GROUP_SLIS_GATEWAY_ENABLED":True,"GROUP_SLIS_GATEWAY_SECRET":"synthetic-secret-"*4,
        "GROUP_SLIS_TEMPLATE_NAMES":"slis_account_created_v2",
        "GROUP_SLIS_PILOT_RECIPIENTS":PHONE,"META_APP_SECRET":"synthetic-meta-secret",
        "META_WHATSAPP_ACCESS_TOKEN":"synthetic-token","META_WHATSAPP_PHONE_NUMBER_ID":PHONE_ID
    }.items():monkeypatch.setattr(settings,key,val)
    engine=create_engine("sqlite://",poolclass=StaticPool,connect_args={"check_same_thread":False})
    Base.metadata.create_all(engine)
    sessions=sessionmaker(bind=engine)
    monkeypatch.setattr(g,"SessionLocal",sessions)
    with sessions() as session:yield session


def msg(mid, body, **extra):
    return {"id":mid,"from":PHONE,"timestamp":str(int(time.time())),"type":"text","text":{"body":body},**extra}


def request(kind="template", **extra):
    data={"request_id":str(uuid.uuid4()),"recipient":PHONE,"type":kind}
    if kind=="template":data.update(name="slis_account_created_v2",language="en",body_params=["Synthetic"])
    else:data.update(body="Test education support")
    data.update(extra)
    return data,json.dumps(data,separators=(",",":")).encode()


def accepted(*args,**kwargs):
    return httpx.Response(200,json={"messages":[{"id":"wamid.slis"}]})


def test_signed_idempotent_outbound_and_no_raw_content(db):
    data,raw=request()
    h=g.signed_headers("outbound",raw)
    assert g.verified("outbound",raw,h)
    assert not g.verified("inbound",raw,h)
    assert not g.verified("outbound",raw+b" ",h)
    assert not g.verified("outbound",raw,g.signed_headers("outbound",raw,int(time.time())-301))
    calls=[]
    def post(*args,**kwargs):
        calls.append(kwargs)
        return accepted()
    result=g.transmit(db,data,raw,post)
    assert result["accepted"]
    assert g.transmit(db,data,raw,post)==result and len(calls)==1
    row=db.query(g.GroupSLISSend).one()
    assert row.recipient_key!=PHONE and "Synthetic" not in str(row.__dict__)
    assert calls[0]["json"]["biz_opaque_callback_data"].startswith(g.PREFIX)
    bad=dict(data,body_params=["changed"])
    with pytest.raises(HTTPException) as e:g.transmit(db,bad,json.dumps(bad).encode(),post)
    assert e.value.status_code==409


def test_allowlist_window_unknown_status_optout(db):
    data,raw=request("text")
    with pytest.raises(HTTPException) as e:g.transmit(db,data,raw,accepted)
    assert e.value.status_code==409
    data,raw=request(name="retail_payment")
    with pytest.raises(HTTPException):g.transmit(db,data,raw,accepted)
    data,raw=request(recipient="94771111111")
    with pytest.raises(HTTPException):g.transmit(db,data,raw,accepted)
    assert g.route_for_message(db,msg("wamid.in","SLIS"),PHONE_ID)
    data,raw=request("text")
    calls=[]
    def timeout(*a,**kw):
        calls.append(kw);raise httpx.ReadTimeout("unconfirmed")
    assert g.transmit(db,data,raw,timeout)["state"]=="UNKNOWN"
    assert g.transmit(db,data,raw,timeout)["state"]=="UNKNOWN"
    assert len(calls)==1
    assert g.handle_status(db,{"id":"wamid.ack","status":"delivered","recipient_id":PHONE,
                            "biz_opaque_callback_data":g.PREFIX+data["request_id"]},PHONE_ID)
    assert db.get(g.GroupSLISSend,data["request_id"]).delivery=="delivered"
    assert g.route_for_message(db,msg("wamid.stop","STOP"),PHONE_ID)
    data,raw=request()
    with pytest.raises(HTTPException) as e:g.transmit(db,data,raw,accepted)
    assert e.value.status_code==403
    assert g.route_for_message(db,msg("wamid.start","START SLIS"),PHONE_ID)
    assert g.transmit(db,data,raw,accepted)["accepted"]
    r=db.get(g.GroupSLISRoute,g.recipient_key(PHONE));r.last_slis_inbound=g.utcnow()-timedelta(hours=25);db.commit()
    data,raw=request("text")
    with pytest.raises(HTTPException) as e:g.transmit(db,data,raw,accepted)
    assert e.value.status_code==409


def test_inbound_routing_retry_and_switch(db):
    assert not g.route_for_message(db,msg("wamid.retail","Hello"),PHONE_ID)
    assert not g.route_for_message(db,msg("wamid.other","SLIS",**{"from":"94771111111"}),PHONE_ID)
    calls=[]
    def relay(*args,**kw):
        calls.append(kw)
        assert g.verified("inbound",kw["content"],kw["headers"])
        return httpx.Response(200,json={"success":True})
    assert g.handle_inbound(msg("wamid.s","SLIS"),PHONE_ID,relay)
    assert g.handle_inbound(msg("wamid.s","SLIS"),PHONE_ID,relay)
    assert len(calls)==1
    assert g.handle_inbound(msg("wamid.s2","Lesson question"),PHONE_ID,relay)
    assert not g.route_for_message(db,msg("wamid.retail2","PIXIEPINKS"),PHONE_ID)
    assert not g.route_for_message(db,msg("wamid.retail3","show bikes"),PHONE_ID)
    data,raw=request();g.transmit(db,data,raw,accepted)
    assert g.handle_inbound(msg("wamid.s3","Reply to student reminder",context={"id":"wamid.slis"}),PHONE_ID,relay)
    assert not g.route_for_message(db,{"id":"wamid.button","from":PHONE,"type":"interactive","interactive":{"type":"button_reply"}},PHONE_ID)
    assert not g.route_for_message(db,msg("wamid.ad","SLIS",referral={"source_id":"retail-ad"}),PHONE_ID)
    def bad(*a,**kw):return httpx.Response(503)
    with pytest.raises(HTTPException):g.handle_inbound(msg("wamid.retry","SLIS"),PHONE_ID,bad)
    db.expire_all();assert not db.get(g.GroupSLISInbound,"wamid.retry").forwarded
    assert g.handle_inbound(msg("wamid.retry","SLIS"),PHONE_ID,relay)
    db.expire_all();assert db.get(g.GroupSLISInbound,"wamid.retry").forwarded


def test_disabled_path_does_not_touch_db(db,monkeypatch):
    monkeypatch.setattr(settings,"GROUP_SLIS_GATEWAY_ENABLED",False)
    assert not g.handle_inbound(msg("wamid.no","SLIS"),PHONE_ID)
    assert db.query(g.GroupSLISInbound).count()==0


def test_invalid_pilot_configuration_never_blocks_normal_retail(db,monkeypatch):
    monkeypatch.setattr(settings,"GROUP_SLIS_GATEWAY_SECRET","")
    assert not g.route_for_message(db,msg("wamid.other2","Hello",**{"from":"94771111111"}),PHONE_ID)
    with pytest.raises(HTTPException) as e:g.route_for_message(db,msg("wamid.pilot2","SLIS"),PHONE_ID)
    assert e.value.status_code==503


def test_live_mode_allows_opt_in_not_random_retail_or_proactive_templates(db, monkeypatch):
    other = "94771111111"
    monkeypatch.setattr(settings, "GROUP_SLIS_LIVE_ENABLED", True)
    assert g.configured()
    def incoming(mid, body, **extra):
        return msg(mid, body, **{"from": other, **extra})
    def blocked(kind, status):
        data, raw = request(kind, recipient=other)
        with pytest.raises(HTTPException) as e:
            g.transmit(db, data, raw, lambda *a, **kw: pytest.fail("Unexpected provider send"))
        assert e.value.status_code == status
    assert not g.route_for_message(db, incoming("retail-hi", "Hi"), PHONE_ID)
    assert not g.route_for_message(db, incoming("retail-refer", "SLIS", referral={"source_id":"ad"}), PHONE_ID)
    assert db.query(g.GroupSLISRoute).count() == 0
    blocked("text", 409)
    blocked("template", 403)
    assert g.route_for_message(db, incoming("other-slis", "SLIS"), PHONE_ID)
    assert not g.route_for_message(db, msg("pilot-retail","Hi"), PHONE_ID)
    assert g.route_for_message(db, incoming("other-question", "Lesson question"), PHONE_ID)
    data, raw = request("text", recipient=other)
    assert g.transmit(db, data, raw, accepted)["accepted"]
    blocked("template", 403)
    assert g.route_for_message(db, incoming("other-stop","STOP"), PHONE_ID)
    blocked("text", 403)
    assert g.route_for_message(db, incoming("other-resume", "START SLIS"), PHONE_ID)
    assert not g.route_for_message(db, incoming("other-switch","PIXIEPINKS"), PHONE_ID)
    assert not g.route_for_message(db, incoming("other-bicycle","bicycle"), PHONE_ID)
    blocked("text", 409)
    assert g.route_for_message(db, incoming("other-original-context","Reply", context={"id":"wamid.slis"}), PHONE_ID)
    assert not g.route_for_message(db, incoming("old-retail-button","",type="interactive"), PHONE_ID)
    assert db.query(g.GroupSLISRoute).count() == 1
    assert all(r.recipient_key != other for r in db.query(g.GroupSLISRoute).all())


def test_live_flag_independent_of_pilot_and_master_kill_switch(db, monkeypatch):
    monkeypatch.setattr(settings, "GROUP_SLIS_PILOT_RECIPIENTS", "")
    assert not g.configured()
    monkeypatch.setattr(settings, "GROUP_SLIS_LIVE_ENABLED", True)
    assert g.configured()
    monkeypatch.setattr(settings, "GROUP_SLIS_GATEWAY_ENABLED", False)
    assert not g.route_for_message(db, msg("off","SLIS"), PHONE_ID)
    monkeypatch.setattr(settings, "GROUP_SLIS_GATEWAY_ENABLED", True)
    assert g.route_for_message(db, msg("on","SLIS"), PHONE_ID)


def test_registered_slis_ads_only(monkeypatch, db):
    monkeypatch.setattr(settings, "GROUP_SLIS_LIVE_ENABLED", True)
    monkeypatch.setattr(settings, "GROUP_SLIS_AD_IDS", "11111111111111, 22222222222222, malformed")
    other = "94771111111"
    def ad(mid, source_id, source_type="ad", **extra):
        return msg(mid,"Hi", **{"from":other,"referral":{"source_id":source_id,"source_type":source_type},**extra})
    assert not g.route_for_message(db,ad("random","33333333333333"),PHONE_ID)
    assert not g.route_for_message(db,ad("post","11111111111111","post"),PHONE_ID)
    assert not g.route_for_message(db,ad("match-prefix","111111111111110"),PHONE_ID)
    assert g.route_for_message(db,ad("education","11111111111111"),PHONE_ID)
    assert g.route_for_message(db,msg("education-follow-up","Question",**{"from":other}),PHONE_ID)
    assert not g.route_for_message(db,ad("retail","33333333333333"),PHONE_ID)
    assert not g.route_for_message(db,msg("retail-follow-up","Hi",**{"from":other}),PHONE_ID)
    assert not g.route_for_message(db,ad("retail-button","22222222222222",type="interactive"),PHONE_ID)
