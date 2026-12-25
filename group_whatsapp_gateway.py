"""SLIS tenant transport. No pupil contact fields or message bodies in CRM tables."""
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timedelta
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import Column, DateTime, String, Boolean, Integer
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from database import Base, SessionLocal
from settings import settings

INBOUND_URL = "https://slis-e.com/internal/group-whatsapp/inbound"
PREFIX = "group-slis:"
MAX_BODY = 32_768


def utcnow():
    return datetime.utcnow()


class GroupSLISRoute(Base):
    __tablename__ = "group_slis_routes"
    recipient_key = Column(String(64), primary_key=True)
    brand = Column(String(20), nullable=False)
    opted_out = Column(Boolean, nullable=False, default=False)
    last_slis_inbound = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class GroupSLISSend(Base):
    __tablename__ = "group_slis_sends"
    request_id = Column(String(36), primary_key=True)
    recipient_key = Column(String(64), nullable=False, index=True)
    request_digest = Column(String(64), nullable=False)
    provider_id = Column(String(255), unique=True, nullable=True)
    state = Column(String(20), nullable=False)
    delivery = Column(String(20), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class GroupSLISInbound(Base):
    __tablename__ = "group_slis_inbound"
    message_id = Column(String(255), primary_key=True)
    recipient_key = Column(String(64), nullable=False)
    forwarded = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


def normalize_number(value):
    if not isinstance(value, str):
        return None
    v = value.strip().removeprefix("+")
    if re.fullmatch(r"07\d{8}", v):
        v = "94" + v[1:]
    return v if re.fullmatch(r"[1-9]\d{7,14}", v) else None


def enabled():
    return settings.GROUP_SLIS_GATEWAY_ENABLED


def configured():
    return (len(settings.GROUP_SLIS_GATEWAY_SECRET) >= 32
            and bool(settings.META_APP_SECRET)
            and bool(settings.META_WHATSAPP_ACCESS_TOKEN)
            and bool(settings.META_WHATSAPP_PHONE_NUMBER_ID)
            and (settings.GROUP_SLIS_LIVE_ENABLED or bool(pilot_numbers()))
            and all(normalize_number(x) for x in settings.GROUP_SLIS_PILOT_RECIPIENTS.split(",") if x.strip()))


def pilot_numbers():
    return {normalize_number(x) for x in settings.GROUP_SLIS_PILOT_RECIPIENTS.split(",") if x.strip()}


def pilot_allowed(number):
    return bool(number) and number in pilot_numbers()


def recipient_allowed(number):
    return bool(number) and (settings.GROUP_SLIS_LIVE_ENABLED or pilot_allowed(number))


def slis_ad_ids():
    # Exact Meta ad IDs only; never infer education intent from headline or URL.
    return {x.strip() for x in settings.GROUP_SLIS_AD_IDS.split(",")
            if re.fullmatch(r"[0-9]{5,32}", x.strip())}


def is_slis_ad(message):
    referral = message.get("referral")
    return (isinstance(referral, dict) and referral.get("source_type") == "ad"
            and isinstance(referral.get("source_id"), str)
            and referral["source_id"] in slis_ad_ids())


def digest(data):
    return hmac.new(settings.GROUP_SLIS_GATEWAY_SECRET.encode(), data, hashlib.sha256).hexdigest()


def signed_headers(direction, body, timestamp=None):
    ts = str(int(time.time()) if timestamp is None else timestamp)
    return {"Content-Type": "application/json", "X-Group-Timestamp": ts,
            "X-Group-Signature": digest(direction.encode() + b":" + ts.encode() + b":" + body)}


def verified(direction, body, headers):
    if len(body) > MAX_BODY or not configured():
        return False
    ts = headers.get("X-Group-Timestamp", "")
    if not re.fullmatch(r"\d{1,12}", ts) or abs(time.time() - int(ts)) > 300:
        return False
    signature = headers.get("X-Group-Signature", "")
    return hmac.compare_digest(signature, signed_headers(direction, body, int(ts))["X-Group-Signature"])


def recipient_key(number):
    return digest(b"recipient:" + number.encode())


def valid_template(data):
    name = data.get("name")
    names = {x.strip() for x in settings.GROUP_SLIS_TEMPLATE_NAMES.split(",")}
    if (not isinstance(name, str) or not re.fullmatch(r"slis_[a-z0-9_]{1,100}", name)
            or name not in names or data.get("language") not in {"en", "en_US", "en_GB", "si", "si_LK", "ta", "ta_IN"}):
        raise HTTPException(422, "SLIS template not permitted")
    params = data.get("body_params", [])
    if not isinstance(params, list) or len(params) > 12 or any(not isinstance(p, str) or len(p) > 500 for p in params):
        raise HTTPException(422, "Invalid template parameters")
    components = []
    image = data.get("header_image_url", "")
    if image:
        if image != settings.GROUP_SLIS_HEADER_IMAGE_URL or not image.startswith("https://"):
            raise HTTPException(422, "Unapproved SLIS template image")
        components.append({"type":"header","parameters":[{"type":"image","image":{"link":image}}]})
    if params:
        components.append({"type":"body","parameters":[{"type":"text","text":p} for p in params]})
    return {"name":name,"language":{"code":data["language"]},"components":components}


def outcome(row):
    return {"state": row.state, "accepted": row.state == "ACCEPTED", "provider_id": row.provider_id}


def transmit(db, data, raw, post=httpx.post):
    if not enabled() or not configured():
        raise HTTPException(503, "Group gateway unavailable")
    try:
        request_id = str(UUID(data.get("request_id", "")))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "Invalid request ID") from None
    number = normalize_number(data.get("recipient"))
    if not recipient_allowed(number):
        raise HTTPException(403, "Recipient is outside the authorized SLIS scope")
    kind = data.get("type")
    key = recipient_key(number)
    fingerprint = digest(raw)
    existing = db.get(GroupSLISSend, request_id)
    if existing:
        if not hmac.compare_digest(existing.request_digest, fingerprint):
            raise HTTPException(409, "Request ID already used")
        return outcome(existing)
    route = db.get(GroupSLISRoute, key)
    if route and route.opted_out:
        raise HTTPException(403, "Recipient has opted out of SLIS messages")
    payload = {"messaging_product":"whatsapp","recipient_type":"individual","to":number,
               "type":kind,"biz_opaque_callback_data":PREFIX+request_id}
    if kind == "template":
        # Broad launch enables only recipient-initiated support. Do not send
        # registration templates to unverified, non-pilot household numbers.
        if not pilot_allowed(number):
            raise HTTPException(403, "Proactive templates remain pilot-only")
        if set(data) - {"request_id","recipient","type","name","language","body_params","header_image_url"}:
            raise HTTPException(422, "Unexpected template fields")
        payload["template"] = valid_template(data)
    elif kind == "text":
        if set(data) - {"request_id","recipient","type","body"}:
            raise HTTPException(422, "Unexpected text fields")
        body = data.get("body")
        if not isinstance(body, str) or not 1 <= len(body.strip()) <= 4096:
            raise HTTPException(422, "Invalid text")
        route = db.get(GroupSLISRoute, key)
        if (not route or route.brand != "SLIS" or not route.last_slis_inbound
                or utcnow() - route.last_slis_inbound >= timedelta(hours=24)):
            raise HTTPException(409, "No current SLIS service window; use an approved template")
        payload["text"] = {"body":"SLIS | " + body.strip(), "preview_url":False}
        if len(payload["text"]["body"]) > 4096:
            raise HTTPException(422, "Text exceeds message limit")
    else:
        raise HTTPException(422, "Only SLIS text and approved templates are supported")
    # Commit claim before network transmission. Unknown outcomes are never resent.
    row = GroupSLISSend(request_id=request_id, recipient_key=key, request_digest=fingerprint, state="SENDING")
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.get(GroupSLISSend, request_id)
        if not existing or existing.request_digest != fingerprint:
            raise HTTPException(409, "Conflicting request")
        return outcome(existing)
    version = settings.META_GRAPH_API_VERSION.strip().strip("/")
    state, provider = "UNKNOWN", None
    try:
        response = post(f"https://graph.facebook.com/{version}/{settings.META_WHATSAPP_PHONE_NUMBER_ID}/messages",
                        headers={"Authorization":f"Bearer {settings.META_WHATSAPP_ACCESS_TOKEN}"},
                        json=payload, timeout=10, follow_redirects=False)
        if 200 <= response.status_code < 300:
            candidate = response.json().get("messages", [{}])[0].get("id")
            if isinstance(candidate, str) and 0 < len(candidate) <= 255:
                state, provider = "ACCEPTED", candidate
        elif 400 <= response.status_code < 500 and response.status_code not in (408,429):
            state = "REJECTED"
    except (httpx.HTTPError, ValueError, TypeError, IndexError, AttributeError):
        pass
    row = db.query(GroupSLISSend).filter_by(request_id=request_id).with_for_update().one()
    if row.provider_id:  # authenticated delivery callback may already have bound it
        row.state = "ACCEPTED"
    else:
        row.state, row.provider_id = state, provider
    db.commit()
    return outcome(row)


def route_for_message(db, message, phone_id):
    """Return SLIS or retail without copying retail messages into the SLIS inbox."""
    if not enabled() or phone_id != settings.META_WHATSAPP_PHONE_NUMBER_ID:
        return False
    number = normalize_number(message.get("from"))
    mid = message.get("id")
    if not recipient_allowed(number) or not isinstance(mid,str) or not mid or len(mid)>255:
        return False
    # If the live gateway has lost its signing configuration, it cannot safely
    # distinguish a previously elected education route. Fail closed instead of
    # copying an education message into retail. In pilot only, other customers
    # bypass this path entirely.
    if not configured():
        raise HTTPException(503, "Group gateway configuration unavailable")
    key = recipient_key(number)
    existing = db.get(GroupSLISInbound, mid)
    if existing:
        return True
    route = db.get(GroupSLISRoute, key)
    text = message.get("text") if message.get("type") == "text" else None
    body = text.get("body", "").strip() if isinstance(text,dict) and isinstance(text.get("body"),str) else ""
    opt_in = body.upper() == "START SLIS"
    opt_out = body.upper() in {"STOP","UNSUBSCRIBE","SLIS STOP"}
    switch_slis = opt_in or bool(re.match(r"^SLIS(?:$|\s|:)", body, re.I))
    switch_retail = bool(re.match(r"^PIXIE\s*PINKS(?:$|\s|:)", body, re.I))
    context = message.get("context")
    reply_id = context.get("id") if isinstance(context,dict) else None
    # Only an explicitly registered Meta ad ID can override the normal
    # referral-to-retail path, and only for a new text inquiry.
    slis_ad = is_slis_ad(message) and message.get("type") == "text"
    switch_slis = switch_slis or slis_ad
    retail_signal = switch_retail or (bool(message.get("referral")) and not slis_ad) or message.get("type") in ("interactive","button")
    if reply_id and isinstance(reply_id,str):
        if db.query(GroupSLISSend).filter_by(provider_id=reply_id,recipient_key=key).first():
            switch_slis = True
            retail_signal = switch_retail or (bool(message.get("referral")) and not slis_ad)
        else:
            from models import WhatsAppConversationMessage
            if db.query(WhatsAppConversationMessage.id).filter_by(whatsapp_message_id=reply_id).first():
                retail_signal = True
    if opt_out and not switch_slis and (not route or route.brand != "SLIS"):
        # Plain STOP may refer to either brand on a shared number. Suppress any
        # future education sends, but leave retail opt-out handling intact.
        if db.query(GroupSLISSend.request_id).filter_by(recipient_key=key).first():
            if route is None:
                route=GroupSLISRoute(recipient_key=key,brand="PIXIEPINKS",opted_out=True)
                db.add(route)
            else:route.opted_out=True
            db.commit()
    if retail_signal:
        if route and route.brand != "PIXIEPINKS":
            route.brand="PIXIEPINKS";route.updated_at=utcnow();db.commit()
        return False
    if not switch_slis and (not route or route.brand != "SLIS"):
        return False
    # Flag the verified inbound before forwarding. Exact provider retries retain
    # routing even if a household switches between brands meanwhile.
    try:
        when = datetime.utcfromtimestamp(int(message.get("timestamp")))
    except (ValueError,TypeError,OverflowError,OSError):
        when = utcnow()
    when = min(when, utcnow())
    if route is None:
        route=GroupSLISRoute(recipient_key=key,brand="SLIS")
        db.add(route)
    route.brand="SLIS"
    if opt_in:route.opted_out=False
    elif opt_out:route.opted_out=True
    if route.last_slis_inbound is None or when > route.last_slis_inbound:
        route.last_slis_inbound=when
    route.updated_at=utcnow()
    db.add(GroupSLISInbound(message_id=mid,recipient_key=key))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.get(GroupSLISInbound,mid) is None:
            raise HTTPException(503, "Group routing retry required") from None
    return True


def handle_inbound(message, phone_id, post=httpx.post):
    if not enabled():
        return False
    with SessionLocal() as db:
        if not route_for_message(db,message,phone_id):
            return False
        record = db.query(GroupSLISInbound).filter_by(message_id=message["id"]).with_for_update().one()
        if record.forwarded:
            return True
        number=normalize_number(message.get("from"))
        if record.recipient_key != recipient_key(number):
            raise HTTPException(403, "Group message identity mismatch")
        # Forward only the minimum structure accepted by the education inbox.
        # Do not forward a retail contact profile, ad data, raw attachments or other metadata.
        kind=message.get("type")
        if kind == "text" and isinstance(message.get("text"),dict):
            body=message["text"].get("body")
            if not isinstance(body,str):body=""
            mirror={"type":"text","text":{"body":body[:4096]}}
        else:
            mirror={"type":"text","text":{"body":"[Non-text WhatsApp message; please ask the sender to use text for SLIS support.]"}}
        mirror.update({"id":message["id"],"from":number,"timestamp":str(message.get("timestamp",""))[:20]})
        payload={"entry":[{"changes":[{"value":{"metadata":{"phone_number_id":phone_id},"messages":[mirror]}}]}]}
        raw=json.dumps(payload,separators=(",",":"),ensure_ascii=False).encode()
        try:
            response=post(INBOUND_URL,content=raw,headers=signed_headers("inbound",raw),timeout=10,follow_redirects=False)
            if response.status_code!=200 or response.json().get("success") is not True:
                raise HTTPException(503,"SLIS relay unavailable; retry required")
        except (httpx.HTTPError,ValueError,AttributeError):
            raise HTTPException(503,"SLIS relay unavailable; retry required") from None
        record.forwarded=True
        db.commit()
        return True


def handle_status(db, delivery, phone_id):
    if not enabled() or phone_id != settings.META_WHATSAPP_PHONE_NUMBER_ID or not configured():
        return False
    provider=delivery.get("id")
    cb=delivery.get("biz_opaque_callback_data")
    row=db.query(GroupSLISSend).filter_by(provider_id=provider).with_for_update().first() if provider else None
    if not row and isinstance(cb,str) and cb.startswith(PREFIX):
        row=db.query(GroupSLISSend).filter_by(request_id=cb[len(PREFIX):]).with_for_update().first()
    if not row:
        return False
    number=normalize_number(delivery.get("recipient_id"))
    if not number or row.recipient_key != recipient_key(number) or (row.provider_id and row.provider_id != provider):
        return True
    if isinstance(provider,str) and 0<len(provider)<=255:
        row.provider_id=provider
        row.state="ACCEPTED"
    rank={"sent":1,"failed":2,"delivered":3,"read":4}
    status=delivery.get("status")
    if status in rank and rank[status]>rank.get(row.delivery,0):
        row.delivery=status
    db.commit()
    return True


def build_router(get_db, require_user, templates):
    router=APIRouter()
    @router.post("/internal/group-whatsapp/slis/send")
    async def send(request:Request):
        if not enabled():
            raise HTTPException(404,"Group gateway disabled")
        if not configured():
            raise HTTPException(503,"Group gateway configuration unavailable")
        # Bound streamed body before decoding or signing.
        raw=b""
        async for chunk in request.stream():
            raw+=chunk
            if len(raw)>MAX_BODY:raise HTTPException(413,"Request too large")
        if not verified("outbound",raw,request.headers):
            raise HTTPException(403,"Invalid group gateway signature")
        try:data=json.loads(raw)
        except (ValueError,UnicodeDecodeError):raise HTTPException(400,"Invalid JSON") from None
        if not isinstance(data,dict):raise HTTPException(400,"Invalid payload")
        from starlette.concurrency import run_in_threadpool
        def work():
            try:
                with SessionLocal() as db:return transmit(db,data,raw)
            except SQLAlchemyError:
                raise HTTPException(503,"Group gateway persistence unavailable") from None
        return await run_in_threadpool(work)
    @router.get("/admin/group-communications")
    def dashboard(request:Request,db=Depends(get_db),user=Depends(require_user)):
        if user.role!="ADMIN":raise HTTPException(403,"Administrator required")
        return templates.TemplateResponse("group_communications.html",{
            "request":request,"user":user,"settings":settings,"page_title":"Group Communications",
            "enabled":enabled(),"configured":configured(),"pilot":bool(settings.GROUP_SLIS_PILOT_RECIPIENTS.strip()),
            "live":settings.GROUP_SLIS_LIVE_ENABLED,
            "slis_ad_count":len(slis_ad_ids()),
            "inbound":db.query(GroupSLISInbound).filter_by(forwarded=True).count(),
            "pending":db.query(GroupSLISInbound).filter_by(forwarded=False).count(),
            "accepted":db.query(GroupSLISSend).filter_by(state="ACCEPTED").count(),
            "review":db.query(GroupSLISSend).filter(GroupSLISSend.state.in_(["SENDING","UNKNOWN","REJECTED"])).count(),
        },headers={"Cache-Control":"private, no-store"})
    return router
