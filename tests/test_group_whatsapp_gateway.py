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
