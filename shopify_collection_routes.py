"""Staff-reviewed Shopify collections sent through the existing image workflow."""
import asyncio
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

import shopify_collection_service as service
import collection_send_queue as queue
from collection_send_queue import CollectionSendJob as Job
from models import WhatsAppConversation, WhatsAppManualSend, WhatsAppConversationMessage
import collection_send_policy as policy
from collection_send_queue import CollectionSendPolicy as Policy, CollectionSendPolicyAudit as PolicyAudit
from quick_message_service import STAFF_ROLES, require_reply_window
from settings import settings
from shopify_catalog_service import ShopifyCatalogClient, ShopifyCatalogError, discover_collections


def signer():
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="shopify-image-collection-v1")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def item_key(batch, product_id):
    return "sci_" + service.fingerprint([batch.idempotency_key, product_id])


def authorize(user):
    if user.role not in STAFF_ROLES:
        raise HTTPException(403, "Staff access is required")


class CollectionRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()
        async def safe(request):
            try:
                response = await original(request)
            except service.CollectionError as error:
                response = JSONResponse({"detail": str(error)}, status_code=409)
            except ShopifyCatalogError:
                response = JSONResponse({"detail": "Shopify verification is unavailable. No new send was started."}, status_code=503)
            except SQLAlchemyError:
                response = JSONResponse({"detail": "Database operation failed. Check the existing batch status; do not create another batch."}, status_code=503)
            except HTTPException as error:
                response = JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)
            except TimeoutError:
                response = JSONResponse({"detail": "Request timed out. Check the existing batch status."}, status_code=408)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        return safe


async def read_json(request):
    raw = bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 262144:
                raise HTTPException(413, "Request is too large")
            raw.extend(chunk)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(422, "A JSON object is required")
    return body


def request_key(request):
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key):
        raise HTTPException(400, "A valid Idempotency-Key is required")
    return key


def get_conversation(db, cid):
    row = db.get(WhatsAppConversation, cid)
    if row is None:
        raise HTTPException(404, "Conversation not found")
    return row


def get_batch(db, cid, batch_id, user):
    row = db.get(WhatsAppManualSend, batch_id)
    if (row is None or row.conversation_id != cid or row.sent_by != user.username
            or not row.idempotency_key.startswith("scb_")):
        raise HTTPException(404, "Collection batch not found")
    data = json.loads(row.message_text)
    if data.get("kind") != "shopify_image_collection" or data.get("actor") != user.id:
        raise HTTPException(404, "Collection batch not found")
    return row, data


def children(db, batch, data):
    keys = [item_key(batch, item["id"]) for item in data["items"]]
    return {row.idempotency_key: row for row in db.query(WhatsAppManualSend).filter(
        WhatsAppManualSend.idempotency_key.in_(keys)).all()}


def state(db, batch, data):
    rows = children(db, batch, data)
    items = []
    for expected in data["items"]:
        row = rows[item_key(batch, expected["id"])]
        detail = json.loads(row.message_text)
        items.append({"product_id": expected["id"], "title": expected["title"],
            "variant_title": expected["variant_title"], "status": row.status,
            "reason": detail.get("reason", "")})
    ids=[row.whatsapp_message_id for row in rows.values() if row.whatsapp_message_id]
    delivery={m.whatsapp_message_id:m.send_status for m in db.query(WhatsAppConversationMessage).filter(WhatsAppConversationMessage.whatsapp_message_id.in_(ids or ['']))}
    for item,expected in zip(items,data['items']):
        item['delivery_status']=delivery.get(rows[item_key(batch,expected['id'])].whatsapp_message_id)
    limits=data.get('limits',policy.DEFAULT)
    job = db.get(Job, batch.id)
    return {"cancel_requested":bool(data.get("cancel_remaining")),"recipient":data.get("recipient"),"delivery_counts":{name:sum(item.get("delivery_status")==name for item in items) for name in ["sent","delivered","read","failed"]},"limits":limits,"estimated_batches":(len(items)+limits['batch_size']-1)//limits['batch_size'],"background": {"status": job.status, "reason": job.reason} if job else None, "batch_id": batch.id, "conversation_id": batch.conversation_id, "status": batch.status,
            "collection": data["collection"], "items": items,
            "counts": {status: sum(item["status"] == status for item in items)
                       for status in ["QUEUED", "VERIFYING", "PROCESSING", "SENT", "FAILED", "SKIPPED", "UNKNOWN", "CANCELED"]}}


def finish(db, batch, data):
    statuses = {row.status for row in children(db, batch, data).values()}
    batch.status = ("BLOCKED" if statuses & {"UNKNOWN", "PROCESSING", "VERIFYING"} else
                    "READY" if "QUEUED" in statuses else
                    "COMPLETE" if statuses == {"SENT"} else "PARTIAL")
    db.commit()
    return state(db, batch, data)


def slot():
    if not service.SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Product verification is busy. Retry this same action shortly.")


def build_router(get_db, require_user, require_csrf, csrf_token, resolve_product, send_image, caption, record_product):
    router = APIRouter(prefix="/crm/whatsapp/api", route_class=CollectionRoute)

    @router.get('/collection-settings')
    def configuration(request:Request,db=Depends(get_db),user=Depends(require_user)):
        authorize(user)
        if user.role!='ADMIN':raise HTTPException(403,'Administrator required')
        row=db.get(Policy,1)
        return {'limits':policy.read(db),'version':row.version if row else 0,'csrf_token':csrf_token(request),'audit':[{'at':a.created_at.isoformat(),'actor_id':a.actor_id,'detail':a.detail} for a in db.query(PolicyAudit).order_by(PolicyAudit.id.desc()).limit(30)]}

    @router.post('/collection-settings')
    async def save_configuration(request:Request,db=Depends(get_db),user=Depends(require_user)):
        authorize(user);require_csrf(request);body=await read_json(request)
        try:
            result=policy.update(db,user,body,request_key(request));db.commit();return result
        except IntegrityError:
            db.rollback();raise HTTPException(409,'Concurrent configuration save; reload before retrying') from None

    @router.get("/collections")
    def collection_search(request: Request, q: str = Query("", max_length=100), db=Depends(get_db), user=Depends(require_user)):
        authorize(user)
        slot()
        try:
            return {"collections": discover_collections(q, 100), "limits":policy.read(db), "csrf_token": csrf_token(request)}
        finally:
            service.SLOTS.release()

    @router.get("/conversations/{cid}/collection-preview")
    def preview(cid: int, request: Request,
            collection_id: str = Query(..., max_length=100, pattern=r"^gid://shopify/Collection/[0-9]{1,30}$"),
            db=Depends(get_db), user=Depends(require_user)):
        authorize(user)
        require_reply_window(db, get_conversation(db, cid))
        slot()
        try:
            result = service.load_collection(collection_id)
        finally:
            service.SLOTS.release()
        limits=policy.read(db)
        token = signer().dumps({"limits":limits,"actor": user.id, "conversation": cid, "collection": collection_id,
                                "phone":get_conversation(db,cid).phone_number,"snapshot": service.fingerprint(result)})
        conversation=get_conversation(db,cid)
        return {**result,"max_products":limits['max_products'],"limits":limits,"recipient":{"name":conversation.customer_name or 'Customer',"phone":conversation.phone_number},"eligibility":"Current 24-hour customer-service reply window verified; permissions, window and products are rechecked before each message.","preview_token": token, "csrf_token": csrf_token(request)}

    def create_batch(cid, db, user, body, key):
        conversation = get_conversation(db, cid)
        key = "scb_" + service.fingerprint(key)
        scope = service.fingerprint(body)
        existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
        if existing:
            batch, data = get_batch(db, cid, existing.id, user)
            if data["request"] != scope:
                raise HTTPException(409, "Request key belongs to another selection")
            return state(db, batch, data)
        limits=policy.read(db)
        if len(body['items'])>limits['max_products']:raise HTTPException(422,f"Selection exceeds configured limit of {limits['max_products']}")
        if len(body['items'])>min(limits['large_threshold'],20) and body.get('confirmed') is not True:raise HTTPException(422,'Explicit large-send confirmation required')
        require_reply_window(db, conversation)
        try:
            signed = signer().loads(body["preview_token"], max_age=600)
        except BadSignature:
            raise HTTPException(409, "Preview expired or invalid. Refresh and review the collection.") from None
        if signed.get('limits')!=limits:raise HTTPException(409,'Sending settings changed; refresh and review before queuing')
        if (signed.get("actor") != user.id or signed.get("conversation") != cid
                or signed.get("collection") != body["collection_id"]):
            raise HTTPException(409, "Preview belongs to another staff member or conversation")
        slot()
        try:
            current = service.load_collection(body["collection_id"])
        finally:
            service.SLOTS.release()
        if service.fingerprint(current) != signed.get("snapshot"):
            raise HTTPException(409, "Collection products, prices or availability changed. Refresh and review before sending.")
        # Serialize new batch creation on PostgreSQL and prevent a fresh request
        # key from abandoning an unfinished/unconfirmed batch for this customer.
        db.refresh(conversation, with_for_update=True)
        if signed.get('phone')!=conversation.phone_number:raise HTTPException(409,'Recipient changed; refresh and confirm the current number')
        existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
        if existing:
            batch, data = get_batch(db, cid, existing.id, user)
            if data["request"] != scope:
                raise HTTPException(409, "Request key belongs to another selection")
            return state(db, batch, data)
        active = db.query(WhatsAppManualSend).filter(
            WhatsAppManualSend.conversation_id == cid,
            WhatsAppManualSend.idempotency_key.like("scb\\_%", escape="\\"),
            WhatsAppManualSend.status.in_(["READY", "PROCESSING", "UPDATING", "BLOCKED"])).all()
        if any(db.get(Job, old.id) is None for old in active):
            raise HTTPException(409, "An unfinished collection batch exists. Reopen the collection picker and queue or review it first.")
        allowed = {(product["id"], variant["variant_id"]): variant for product in current["products"] for variant in product["variants"]}
        selected = []
        for item in body["items"]:
            product = allowed.get((item["product_id"], item["variant_id"]))
            if product is None:
                raise HTTPException(422, "Select only available variants from this collection")
            selected.append(service.snapshot(product))
        batch = WhatsAppManualSend(idempotency_key=key, conversation_id=cid, sent_by=user.username,
            status="READY", message_text=encode({"kind": "shopify_image_collection", "actor": user.id,
                "request": scope,"recipient":{"phone":conversation.phone_number,"name":conversation.customer_name or "Customer"}, "limits":limits, "collection": current["collection"], "items": selected}))
        db.add(batch)
        for product in selected:
            db.add(WhatsAppManualSend(idempotency_key=item_key(batch, product["id"]), conversation_id=cid,
                sent_by=user.username, status="QUEUED", message_text=encode({"reason": ""})))
        if body.get('background') is True:
            db.flush()
            db.add(Job(batch_id=batch.id, conversation_id=cid, actor_id=user.id, status='QUEUED'))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
            if not existing:
                raise
            batch, data = get_batch(db, cid, existing.id, user)
            if data["request"] != scope:
                raise HTTPException(409, "Request key belongs to another selection")
            return state(db, batch, data)
        return state(db, batch, json.loads(batch.message_text))

    @router.post("/conversations/{cid}/collection-batches")
    async def prepare(cid: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); require_csrf(request)
        key = request_key(request); body = await read_json(request)
        if (set(body)-{'collection_id','preview_token','items','background','confirmed'} or not {'collection_id','preview_token','items'}<=set(body)
                or ('background' in body and body['background'] is not True)
                or ('confirmed' in body and body['confirmed'] is not True)
                or not service.valid_id(body['collection_id'],'Collection')
                or not isinstance(body['preview_token'],str) or not 0<len(body['preview_token'])<=4096
                or not isinstance(body['items'],list) or not 1<=len(body['items'])<=1000
                or any(not isinstance(item,dict) or set(item)!={'product_id','variant_id'} or not service.valid_id(item['product_id'],'Product') or not service.valid_id(item['variant_id'],'ProductVariant') for item in body['items'])
                or len({item['product_id'] for item in body['items']})!=len(body['items'])):
            raise HTTPException(422,'Choose valid unique products and one available variant per product (maximum 1,000; configured selection limit also applies)')
        return await run_in_threadpool(create_batch, cid, db, user, body, key)

    @router.get('/conversations/{cid}/collection-batches/by-request/{key}')
    def recover_request(cid:int,key:str,db=Depends(get_db),user=Depends(require_user)):
        authorize(user)
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',key):raise HTTPException(422,'Invalid request reference')
        row=db.query(WhatsAppManualSend).filter_by(idempotency_key='scb_'+service.fingerprint(key)).one_or_none()
        if not row:raise HTTPException(404,'Request not committed yet; retain the same request key')
        return state(db,*get_batch(db,cid,row.id,user))

    @router.get("/conversations/{cid}/collection-batches/recent")
    def recent(cid: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); get_conversation(db, cid)
        row = db.query(WhatsAppManualSend).filter(WhatsAppManualSend.conversation_id == cid,
            WhatsAppManualSend.sent_by == user.username,
            WhatsAppManualSend.idempotency_key.like("scb\\_%", escape="\\")).order_by(WhatsAppManualSend.id.desc()).first()
        if row:
            batch, data = get_batch(db, cid, row.id, user)
            return {"batch": state(db, batch, data), "csrf_token": csrf_token(request)}
        return {"batch": None, "csrf_token": csrf_token(request)}

    @router.get("/conversations/{cid}/collection-batches/{batch_id}")
    def progress(cid: int, batch_id: int, db=Depends(get_db), user=Depends(require_user)):
        authorize(user)
        batch, data = get_batch(db, cid, batch_id, user)
        return state(db, batch, data)

    def send_one(cid, batch_id, product_id, db, user, *, background_token=None):
        job = db.get(Job, batch_id)
        if job:
            if not background_token or job.claim_token != background_token:
                raise HTTPException(409, "This batch sends in the background. Use Pause/Resume controls.")
            db.refresh(job)
            if job.status != 'RUNNING' or queue.earlier(db, job):
                return state(db, *get_batch(db, cid, batch_id, user))
            user = queue.allowed(db, job)
        batch, data = get_batch(db, cid, batch_id, user)
        expected = next((item for item in data["items"] if item["id"] == product_id), None)
        if expected is None:
            raise HTTPException(422, "Product is not part of this batch")
        row = children(db, batch, data)[item_key(batch, product_id)]
        if row.status != "QUEUED":
            return state(db, batch, data)
        conversation = get_conversation(db, cid)
        recipient_phone=data.get('recipient',{}).get('phone',conversation.phone_number)
        if conversation.phone_number!=recipient_phone:raise HTTPException(409,'Reviewed recipient number changed; cancel unsent items and review a fresh selection')
        require_reply_window(db, conversation)
        slot()
        try:
            claimed = db.query(WhatsAppManualSend).filter_by(id=batch.id, status="READY").update(
                {"status": "PROCESSING"}, synchronize_session=False)
            if not claimed:
                db.rollback(); db.refresh(batch)
                return state(db, batch, data)
            db.refresh(row); db.refresh(batch)
            if row.status != "QUEUED":
                return finish(db, batch, data)
            row.status = "VERIFYING"
            db.commit()
            # A durable claim precedes all external work. Interrupted VERIFYING or
            # PROCESSING work is never automatically re-sent.
            try:
                client = ShopifyCatalogClient()
                live = service.load_collection(data["collection"]["id"], client)
                member = any(product["id"] == product_id and any(
                    item["variant_id"] == expected["variant_id"] for item in product["variants"])
                    for product in live["products"])
                product = resolve_product(product_id, expected["variant_id"], client) if member else None
            except (ShopifyCatalogError, service.CollectionError):
                row.status, row.message_text = "FAILED", encode({"reason": "Verification unavailable; no customer message sent."})
                return finish(db, batch, data)
            if product is None or not service.available(product):
                row.status, row.message_text = "SKIPPED", encode({"reason": "No longer available, published or in this collection."})
                return finish(db, batch, data)
            if service.snapshot(product) != expected:
                row.status, row.message_text = "SKIPPED", encode({"reason": "Product details or price changed; refresh and review before sending."})
                return finish(db, batch, data)
            db.refresh(conversation)
            try:
                require_reply_window(db, conversation)
                if conversation.phone_number!=recipient_phone:raise HTTPException(409,'Reviewed recipient number changed')
            except HTTPException:
                row.status, row.message_text = "SKIPPED", encode({"reason": "Customer-service window or reviewed recipient changed before sending."})
                return finish(db, batch, data)
            if len(caption(product)) > 1024:
                row.status, row.message_text = "SKIPPED", encode({"reason": "Product caption exceeds WhatsApp's image-caption limit."})
                return finish(db, batch, data)
            job=db.get(Job,batch_id)
            if job:
                job=db.query(Job).filter_by(batch_id=batch_id).populate_existing().with_for_update().one()
                db.refresh(batch)
                if json.loads(batch.message_text).get('cancel_remaining') or job.status == 'CANCELED':
                    job.status='CANCELED'
                    row.status='CANCELED';row.message_text=encode({'reason':'Canceled before provider request'})
                    return finish(db,batch,data)
                if job.status == 'PAUSING':
                    row.status = 'QUEUED'; queue.pause(db, job, 'Paused by staff')
                    return finish(db, batch, data)
                try:
                    user = queue.allowed(db, job)
                except HTTPException:
                    row.status = 'QUEUED'; job.status = 'CANCELED'; job.reason = 'Sending staff access was removed. Remaining products will not be sent.'
                    return finish(db, batch, data)
            row.status = "PROCESSING"
            db.commit()
            try:
                from conversation_access import require_owned
                require_owned(db,user,conversation.id)
                outcome, message_id = send_image(recipient_phone, product["image"], caption(product))
            except Exception:
                outcome, message_id = "UNKNOWN", None
            if outcome == "SENT" and isinstance(message_id, str) and message_id:
                # Persist exactly the same product metadata/reply mapping used by
                # existing single-product sends and delivery-status webhooks.
                db.refresh(conversation)
                if conversation.phone_number==recipient_phone:
                    record_product(db, conversation, user, product, row, message_id)
                else:
                    from types import SimpleNamespace
                    record_product(db,SimpleNamespace(id=conversation.id,phone_number=recipient_phone,last_message_at=None),user,product,row,message_id)
            elif outcome == "FAILED":
                row.status, row.message_text = "FAILED", encode({"reason": "Meta rejected this image; no confirmed message sent."})
            else:
                row.status, row.message_text = "UNKNOWN", encode({"reason": "Delivery outcome unconfirmed. Do not resend; operator review required."})
            return finish(db, batch, data)
        finally:
            service.SLOTS.release()

    queue.SEND_ONE = send_one

    @router.get('/collection-batches/active')
    def active_jobs(request: Request, db=Depends(get_db), user=Depends(require_user)):
        from conversation_access import scope
        authorize(user)
        visible = scope(db.query(WhatsAppConversation.id), user).subquery()
        jobs = db.query(Job).filter(Job.actor_id == user.id, Job.conversation_id.in_(visible.select()),
            Job.status.notin_(['COMPLETE','CANCELED'])).order_by(Job.batch_id).limit(50).all()
        items = []
        for job in jobs:
            batch, data = get_batch(db, job.conversation_id, job.batch_id, user)
            c = get_conversation(db, job.conversation_id)
            items.append({**state(db, batch, data), 'customer': c.customer_name or 'Customer'})
        return {'viewer_id':user.id,'jobs': items, 'csrf_token': csrf_token(request)}

    @router.post('/conversations/{cid}/collection-batches/{batch_id}/start')
    def start_background(cid: int, batch_id: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); require_csrf(request)
        batch, data = get_batch(db, cid, batch_id, user)
        if data.get('cancel_remaining'):raise HTTPException(409,'Canceled selections cannot resume; retain uncertain history for review')
        c = get_conversation(db, cid); db.refresh(c, with_for_update=True)
        from conversation_access import require_owned
        from staff_access import allowed as section
        if not user.is_active or not section(user, 'whatsapp'): raise HTTPException(403, 'Inbox access required')
        require_owned(db, user, cid); require_reply_window(db, c)
        job = db.get(Job, batch_id)
        if job and job.status in {'QUEUED','RUNNING','PAUSING'}:
            return state(db, batch, data)
        statuses = {row.status for row in children(db, batch, data).values()}
        if statuses & {'UNKNOWN','PROCESSING','VERIFYING'} or (job and job.status in {'BLOCKED','CANCELED'}):
            raise HTTPException(409, 'Unconfirmed or interrupted delivery requires review, not a resend')
        if 'QUEUED' not in statuses: raise HTTPException(409, 'No queued products remain')
        if job is None:
            job = Job(batch_id=batch_id, conversation_id=cid, actor_id=user.id); db.add(job)
        job.status = 'QUEUED'; job.reason = None; job.next_at = datetime.utcnow()
        db.commit()
        return state(db, batch, data)

    @router.post('/conversations/{cid}/collection-batches/{batch_id}/pause')
    def pause_background(cid: int, batch_id: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); require_csrf(request)
        batch, data = get_batch(db, cid, batch_id, user)
        job = db.query(Job).filter_by(batch_id=batch_id).with_for_update().one_or_none()
        if not job: raise HTTPException(404, 'Background job not found')
        if job.status not in {'COMPLETE','BLOCKED','CANCELED'}:
            job.status = 'PAUSING' if job.lease_until is not None else 'PAUSED'
            job.reason = 'Paused by staff'; db.commit()
        return state(db, batch, data)

    @router.post('/conversations/{cid}/collection-batches/{batch_id}/cancel')
    def cancel_remaining(cid:int,batch_id:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        authorize(user);require_csrf(request)
        batch,data=get_batch(db,cid,batch_id,user)
        job=db.query(Job).filter_by(batch_id=batch_id).with_for_update().one_or_none()
        if job is None:
            job=Job(batch_id=batch_id,conversation_id=cid,actor_id=user.id,status='CANCELED');db.add(job)
        rows=children(db,batch,data)
        data={**data,'cancel_remaining':True,'canceled_by':user.id,'canceled_at':data.get('canceled_at') or datetime.utcnow().isoformat()}
        batch.message_text=encode(data)
        for row in rows.values():
            if row.status=='QUEUED':row.status='CANCELED';row.message_text=encode({'reason':'Canceled before sending'})
        uncertain=any(r.status=='UNKNOWN' for r in rows.values()) or job.status=='BLOCKED' or (job.lease_until is None and any(r.status in {'PROCESSING','VERIFYING'} for r in rows.values()))
        job.status='BLOCKED' if uncertain else 'PAUSING' if job.lease_until is not None else 'CANCELED'
        job.reason='Remaining products canceled; uncertain outcome still requires review' if uncertain else 'Cancel remaining requested by staff'
        return finish(db,batch,data)

    @router.post("/conversations/{cid}/collection-batches/{batch_id}/send-item")
    async def item_send(cid: int, batch_id: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); require_csrf(request)
        body = await read_json(request)
        if set(body) != {"product_id"} or not service.valid_id(body["product_id"], "Product"):
            raise HTTPException(422, "Choose a product in this batch")
        return await run_in_threadpool(send_one, cid, batch_id, body["product_id"], db, user)

    @router.post("/conversations/{cid}/collection-batches/{batch_id}/retry-failed")
    def retry_failed(cid: int, batch_id: int, request: Request, db=Depends(get_db), user=Depends(require_user)):
        authorize(user); require_csrf(request)
        batch, data = get_batch(db, cid, batch_id, user)
        if data.get('cancel_remaining'):raise HTTPException(409,'Canceled selections cannot be resumed or retried; retain uncertain history for review')
        if db.query(Job.batch_id).filter(Job.conversation_id == cid, Job.batch_id > batch_id, Job.status.notin_(['COMPLETE','CANCELED'])).first():
            raise HTTPException(409, 'Finish later queued collections before retrying this earlier batch')
        retry_key = "scr_" + service.fingerprint(request_key(request))
        scope = encode({"kind": "retry_failed_collection", "batch": batch.id, "actor": user.id})
        prior = db.query(WhatsAppManualSend).filter_by(idempotency_key=retry_key).one_or_none()
        if prior:
            if prior.message_text != scope:
                raise HTTPException(409, "Retry key belongs to another action")
            return state(db, batch, data)
        if not db.query(WhatsAppManualSend).filter(WhatsAppManualSend.id == batch.id,
                WhatsAppManualSend.status.in_(["PARTIAL", "READY"])).update({"status": "UPDATING"}, synchronize_session=False):
            db.rollback(); raise HTTPException(409, "Batch is busy or has an unconfirmed outcome; do not retry it")
        for row in children(db, batch, data).values():
            if row.status == "FAILED":
                row.status, row.message_text = "QUEUED", encode({"reason": ""})
        try:
            db.add(WhatsAppManualSend(idempotency_key=retry_key, conversation_id=cid, sent_by=user.username,
                status="SENT", message_text=scope))
            db.refresh(batch)
            job = db.get(Job, batch_id)
            if job: queue.pause(db, job, 'Failed items reset. Resume explicitly to send.')
            return finish(db, batch, data)
        except IntegrityError:
            db.rollback()
            prior = db.query(WhatsAppManualSend).filter_by(idempotency_key=retry_key).one_or_none()
            if not prior or prior.message_text != scope:
                raise HTTPException(409, "Retry key belongs to another action") from None
            db.refresh(batch)
            return state(db, batch, data)

    return router
