import voice_trace
import inbox_reply_queue
import global_ai_control
import group_whatsapp_gateway
import asyncio
import threading
import hashlib
import hmac
import json
import logging
import re
import secrets
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote, urlparse

from fastapi import (
    BackgroundTasks,
    Depends,
    File,
    FastAPI,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile
import outbound_media_service as outbound_media
import quick_message_service as quick_messages
from phone_country_service import phone_country
from whatsapp_reply_service import extract_reply_id, reply_previews, interactive_previews
from sqlalchemy import func, inspect, text, or_, and_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from settings import settings, production_environment
import crm_auth_security
import history_identity
from conversation_history import Window, history_flags, VOICE
from database import SessionLocal, engine
from finance_reporting import income_statement_totals
from zoneinfo import ZoneInfo
from models import (
    Account,
    Base,
    CRMUser,
    Customer,
    Item,
    JournalEntry,
    JournalLine,
    Lead,
    LeadNote,
    LeadTask,
    ProcessedWhatsAppMessage,
    Supplier,
    User,
    WhatsAppConversation,
    WhatsAppConversationMessage,
    WhatsAppMessageAttachment,
    WhatsAppMessageReferral,
    WhatsAppManualSend,
    WhatsAppQuickMessage,
    WhatsAppOrderIntent,
    WhatsAppOutboundProductMessage,
    BotAuditEvent, BotConfiguration, BotConfigurationVersion, ShopifyCollectionReference,
    SalesOrder, SalesOrderStatusHistory, SalesPayment, SalesPaymentAuditEvent, ShopifySyncEvent,
    ShopifyPaymentSyncOperation, ShopifyPaymentSyncAuditEvent,
    SalesFulfillment, SalesFulfillmentItem, SalesDeliveryDetail, SalesFulfillmentEvent,
    ShopifyFulfillmentOperation,
    ShopifyFulfillmentWebhookEvent,
)
from ai_service import FALLBACK_REPLY, generate_customer_reply
from image_understanding_service import inspect_customer_image, image_language, private_image_processing
from whatsapp_referral_service import extract_referral, public_referral
from referral_preview_service import preview_candidate, preview_candidates, get_preview, PreviewError
from seed import init_db
from whatsapp_service import (
    AttachmentMediaError,
    download_whatsapp_attachment,
    UNSUPPORTED_MESSAGE_REPLY,
    download_whatsapp_media,
    send_whatsapp_audio,
    send_whatsapp_image,
    send_whatsapp_text,
    send_whatsapp_consent_buttons,
    upload_whatsapp_audio,
)
from audio_service import NORMALIZATION_VERSION, MAX_AUDIO_BYTES, VoiceAudioError, normalize_voice_audio, ffmpeg_encoder_enabled, stage_browser_voice
from shopify_catalog_service import (
    ShopifyCatalogError, bicycle_collection, format_product, is_product_image_request,
    get_product_by_handle, parse_search_intent, search_bicycles_by_collection, search_products,
    diagnose_bicycle_collections, discover_collections, search_products_for_management,
    search_products_for_inbox, resolve_inbox_product,
    resolve_products_for_management,
    products_for_collection,
)
from bicycle_recommendation import (
    asks_about_fit,
    available_bicycle_matches,
    detect_bicycle_preference,
    extract_child_age,
    format_bicycle_product,
    format_bicycle_results,
    has_available_variant,
    infer_bicycle_result_size,
    infer_guided_state,
    is_bicycle_request,
    is_bicycle_results_follow_up,
    is_new_bicycle_request,
    recommended_bicycle_size,
)
from order_intent_service import (
    OrderIntentStatus, calculate_total, delivery_window, extract_sri_lankan_phones,
    get_bicycle_initial_service_charge, is_cancellation, service_decision,
)
from bot_configuration_service import (
    HARD_GUARDRAILS, ensure_configuration, get_snapshot, publish as publish_bot_config,
    recommended_size as configured_bicycle_size, restore_as_draft, save_draft, vision_settings,
    service_charge as configured_service_charge, validate_snapshot, draft_change_summary,
)
from sales_order_service import (
    ORDER_STATUSES, InvalidOrderTransition, SalesOrderValidationError, create_draft,
    transition_order, update_draft,
)
from migrations import upgrade_database
from shopify_draft_order_service import (
    ELIGIBLE_ORDER_STATUSES, ShopifyDraftSyncError, create_shopify_draft, refresh_shopify_draft,
    shopify_admin_draft_url,
)
from shopify_order_lifecycle_service import (
    ShopifyLifecycleError, process_orders_create, reconcile_order,
    shopify_admin_order_url, verify_shopify_webhook,
)
from sales_payment_service import (
    PAYMENT_CATEGORIES, PAYMENT_METHODS, PaymentValidationError, decide_payment, record_payment_claim,
    refresh_shopify_payment_status,
)
from shopify_payment_sync_service import (
    ShopifyPaymentSyncError, create_preflight, execute_operation, recover_operation,
)
from sales_fulfillment_service import (FulfillmentError, create_full_fulfillment,
    transition as transition_fulfillment, update_delivery)
from shopify_fulfillment_service import (ShopifyFulfillmentError,
    create_preflight as create_fulfillment_preflight, execute as execute_shopify_fulfillment,
    reconcile as reconcile_shopify_fulfillment)

logger = logging.getLogger(__name__)

# ---------------------- App & Middleware ----------------------
_public_api_docs = not production_environment()
app = FastAPI(
    title=settings.APP_NAME,
    docs_url="/docs" if _public_api_docs else None,
    redoc_url="/redoc" if _public_api_docs else None,
    openapi_url="/openapi.json" if _public_api_docs else None,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SECRET_KEY,
    same_site="lax",
    https_only=True,
)


app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
from customer_display import local_datetime, lkr
templates.env.filters["customer_local_time"] = local_datetime
templates.env.filters["customer_lkr"] = lkr
templates.env.globals["settings"] = settings
import staff_access
import loyalty_models
import loyalty_events
import manual_unread
import conversation_access
templates.env.globals['can_access_section']=staff_access.allowed

# ---------------------- DB Session ----------------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@app.post("/webhooks/shopify/orders")
async def receive_shopify_order_webhook(request: Request, db: Session = Depends(get_db)):
    """Authenticate and idempotently ingest a bounded Shopify order lifecycle event."""
    if not settings.SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED:
        raise HTTPException(status_code=404, detail="Shopify order lifecycle synchronization is disabled")
    raw_body = await request.body()
    if not verify_shopify_webhook(raw_body, request.headers.get("X-Shopify-Hmac-Sha256", ""),
                                  settings.SHOPIFY_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid Shopify webhook signature")
    topic = request.headers.get("X-Shopify-Topic", "")
    webhook_id = request.headers.get("X-Shopify-Webhook-Id", "")
    shop_domain = request.headers.get("X-Shopify-Shop-Domain", "").casefold()
    expected_domain = f"{settings.SHOPIFY_SHOP}.myshopify.com".casefold()
    if not settings.SHOPIFY_SHOP or shop_domain != expected_domain:
        raise HTTPException(status_code=403, detail="Shopify webhook store is not authorized")
    if topic != "orders/create":
        return Response(status_code=204)
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid Shopify webhook JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid Shopify webhook payload")
    try:
        result = process_orders_create(db, payload, webhook_id=webhook_id,
                                       shop_domain=shop_domain, raw_body=raw_body)
    except ShopifyLifecycleError as exc:
        raise HTTPException(status_code=503 if exc.retryable else exc.status_code,
                            detail=str(exc)) from None
    return {"status": result}


@app.post("/webhooks/shopify/fulfillments")
async def receive_shopify_fulfillment_webhook(request: Request, db: Session = Depends(get_db)):
    """Record authenticated external state without replacing internal delivery evidence."""
    if not settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED:
        raise HTTPException(404, "Shopify fulfillment synchronization is disabled")
    raw=await request.body()
    if not verify_shopify_webhook(raw,request.headers.get("X-Shopify-Hmac-Sha256",""),settings.SHOPIFY_WEBHOOK_SECRET):
        raise HTTPException(401,"Invalid Shopify webhook signature")
    topic=request.headers.get("X-Shopify-Topic","");webhook_id=request.headers.get("X-Shopify-Webhook-Id","")
    shop=request.headers.get("X-Shopify-Shop-Domain","").casefold();expected=f"{settings.SHOPIFY_SHOP}.myshopify.com".casefold()
    if not settings.SHOPIFY_SHOP or shop!=expected:raise HTTPException(403,"Shopify webhook store is not authorized")
    if topic not in {"fulfillments/create","fulfillments/update"}:return Response(status_code=204)
    try:payload=json.loads(raw)
    except (ValueError,UnicodeDecodeError):raise HTTPException(400,"Invalid Shopify webhook JSON") from None
    if not isinstance(payload,dict) or not webhook_id:raise HTTPException(400,"Invalid Shopify webhook payload")
    prior=db.query(ShopifyFulfillmentWebhookEvent).filter_by(webhook_id=webhook_id).one_or_none()
    if prior:return {"status":prior.status}
    remote_id=str(payload.get("admin_graphql_api_id") or "")
    fulfillment=db.query(SalesFulfillment).filter_by(shopify_fulfillment_id=remote_id).one_or_none()
    remote_updated_at = None
    if payload.get("updated_at"):
        try:
            remote_updated_at = datetime.fromisoformat(
                str(payload["updated_at"]).replace("Z", "+00:00")
            ).replace(tzinfo=None)
        except ValueError:
            raise HTTPException(400, "Invalid Shopify fulfillment timestamp") from None
    is_stale = bool(
        fulfillment and remote_updated_at and fulfillment.shopify_remote_updated_at
        and remote_updated_at < fulfillment.shopify_remote_updated_at
    )
    event=ShopifyFulfillmentWebhookEvent(webhook_id=webhook_id,topic=topic,shop_domain=shop,
        payload_hash=hashlib.sha256(raw).hexdigest(),shopify_fulfillment_id=remote_id or None,
        fulfillment_id=fulfillment.id if fulfillment else None,
        status="IGNORED" if is_stale or not fulfillment else "PROCESSED",
        error_summary=("Out-of-order Shopify fulfillment event" if is_stale else
                       None if fulfillment else "No linked Ledger fulfillment"),
        processed_at=datetime.utcnow())
    if fulfillment and not is_stale:
        fulfillment.shopify_fulfillment_status=str(payload.get("status") or payload.get("shipment_status") or "UNKNOWN")[:40]
        fulfillment.shopify_remote_updated_at=remote_updated_at
        fulfillment.shopify_synced_at=datetime.utcnow()
    db.add(event)
    try:db.commit()
    except IntegrityError:
        db.rollback();prior=db.query(ShopifyFulfillmentWebhookEvent).filter_by(webhook_id=webhook_id).one();return {"status":prior.status}
    return {"status":event.status}

# ---------------------- Helpers ----------------------
LOGIN_PATH = "/login"


LEAD_STATUSES = [
    "NEW",
    "REPLIED",
    "AWAITING_CUSTOMER_REPLY",
    "NOT_RESPONDING",
    "INTERESTED",
    "FUTURE_BUYER",
    "FOLLOW_UP",
    "NEGOTIATING",
    "OUT_OF_STOCK",
    "PAYMENT_PENDING",
    "PAID",
    "ORDER_CONFIRMED",
    "DISPATCHED",
    "DELIVERED",
    "LOST",
    "NOT_INTERESTED",
    "INVALID_SPAM",
]
LEAD_STATUS_LABELS = {
    "AWAITING_CUSTOMER_REPLY": "Awaiting Customer Reply",
    "FUTURE_BUYER": "Future Buyer",
    "PAID": "Paid",
    "DISPATCHED": "Dispatched",
    "NOT_RESPONDING": "Not Responding",
    "OUT_OF_STOCK": "Out of Stock",
    "NOT_INTERESTED": "Not Interested",
    "INVALID_SPAM": "Invalid/Spam",
}
CLOSED_LEAD_STATUSES = ("DELIVERED", "LOST", "NOT_INTERESTED", "INVALID_SPAM")

HUMAN_HANDOVER_REPLY = (
    "Certainly. I'll leave this conversation for the PixiePinks team to assist you."
)
HUMAN_HANDOVER_PHRASES = (
    "human", "agent", "person", "staff", "customer service", "call me",
    "talk to someone", "representative", "speak to a person", "මනුස්සයෙක්",
    "කෙනෙක් එක්ක කතා", "සේවකයෙක්", "නියෝජිතයෙක්", "මට කතා කරන්න",
)
SHOPIFY_FALLBACK_REPLY = (
    "I’m unable to check our live product catalogue right now. "
    "Our team can assist you shortly."
)
PRODUCT_TERMS = (
    "product", "bicycle", "bike", "bag", "toy", "chocolate", "stationery", "gift",
    "price", "cost", "stock", "available", "availability", "size", "colour", "color",
    "variant", "brand", "model", "under rs", "below", "lkr", "how much", "recommend",
    "බයිසික", "මිල", "තියෙනවද", "පාට", "ප්‍රමාණ", "රු ", "ට අඩු",
)
FOLLOW_UP_TERMS = ("this", "that", "one", "second", "pink ones", "it", "මේ", "ඒක")

AWAITING_BICYCLE_GENDER = "AWAITING_BICYCLE_GENDER"
AWAITING_BICYCLE_AGE = "AWAITING_BICYCLE_AGE"
AWAITING_IMAGE_BICYCLE_MATCH = "AWAITING_IMAGE_BICYCLE_MATCH"
SHOWING_PRODUCTS = "SHOWING_PRODUCTS"


def _generate_with_learning(sender, message, profile_name, context, catalog=None):
    # Keep the existing generator injectable and its existing argument contract.
    if not settings.LEARNING_RETRIEVAL_ENABLED:
        return generate_customer_reply(message, profile_name, context, catalog) if catalog is not None else generate_customer_reply(message, profile_name, context)
    from learning_runtime import reply_scope
    # Resolve the sender only inside bounded telemetry work, never on the reply path.
    with reply_scope(sender):
        return generate_customer_reply(message, profile_name, context, catalog) if catalog is not None else generate_customer_reply(message, profile_name, context)


def needs_product_catalog(message: str, recent_context: list | None = None) -> bool:
    normalized = " ".join(message.casefold().split())
    if (any(term in normalized for term in PRODUCT_TERMS)
            or normalized.startswith(("do you have ", "have you got ", "show me "))):
        return True
    if any(term in normalized for term in FOLLOW_UP_TERMS):
        context = " ".join(item.get("message_text", "") for item in (recent_context or [])[-4:]).casefold()
        return any(term in context for term in PRODUCT_TERMS)
    return False


def requests_human_handover(message: str) -> bool:
    normalized = " ".join(message.casefold().split())
    return any(
        phrase in normalized
        if any(ord(character) > 127 for character in phrase)
        else re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", normalized) is not None
        for phrase in HUMAN_HANDOVER_PHRASES
    )


def _message_storage_sqlstate(error):
    original=getattr(error,'orig',None)
    code=getattr(original,'sqlstate',None) or getattr(original,'pgcode',None)
    return code if isinstance(code,str) and re.fullmatch(r'[0-9A-Z]{5}',code) else None


def _store_conversation_message(
    phone_number: str,
    direction: str,
    message_text: str,
    *,
    customer_name: str | None = None,
    whatsapp_message_id: str | None = None,
    response_kind: str | None = None,
    media_id: str | None = None,
    media_mime_type: str | None = None,
    media_duration_seconds: float | None = None,
    created_at: datetime | None = None,
    attachment_metadata: dict | None = None,
    referral_metadata: dict | None = None,
    referral_account: dict | None = None,
    reply_to_whatsapp_message_id: str | None = None,
    processed_record: ProcessedWhatsAppMessage | None = None,
    consent_button_id: str | None = None,
    question_button_id: str | None = None,
    payment_flow_data: dict | None = None,
) -> str:
    processed_message_id = processed_record.message_id if processed_record is not None else None
    try:
        with SessionLocal() as db:
            import customer_questions
            question_stop=(direction=='inbound' and response_kind not in {'question_reply','question_list','question_card_reply','consent_button'} and
                (processed_record is None or processed_record.message_type=='text') and
                (message_text or '').strip().casefold() in customer_questions.STOP_WORDS)
            question_text=(direction=='inbound' and response_kind is None and
                (processed_record is None or processed_record.message_type=='text'))
            delivery_owned=False
            if direction=='inbound':
                customer_questions.write_transaction(db)
                if question_button_id is not None:customer_questions.config(db,True)
                elif customer_questions.config(db,True,optional=True) is None:question_stop=False
            if processed_record is not None:
                db.add(processed_record)
                # Claim the unique Meta delivery ID in this same transaction.
                db.flush()
            message = WhatsAppConversationMessage(
                phone_number=phone_number,
                customer_name=customer_name,
                direction=direction,
                message_text=message_text,
                whatsapp_message_id=whatsapp_message_id,
                reply_to_whatsapp_message_id=reply_to_whatsapp_message_id,
                response_kind=response_kind,
                media_id=media_id,
                media_mime_type=media_mime_type,
                media_duration_seconds=media_duration_seconds,
                created_at=created_at or datetime.utcnow(),
            )
            db.add(message)
            if attachment_metadata is not None or referral_metadata is not None:
                db.flush()
            if attachment_metadata is not None:
                db.add(WhatsAppMessageAttachment(message_id=message.id, **attachment_metadata))
            if referral_metadata is not None:
                db.add(WhatsAppMessageReferral(message_id=message.id, **referral_metadata))
            phone = _normalize_whatsapp_phone(phone_number)
            conversation = db.query(WhatsAppConversation).filter_by(phone_number=phone).one_or_none()
            when = created_at or datetime.utcnow()
            ad_flow_new_conversation = conversation is None
            if conversation is None:
                conversation = WhatsAppConversation(phone_number=phone, mode="AI", unread_count=0)
                db.add(conversation)
            if customer_name:
                conversation.customer_name = customer_name
            conversation.last_message_at = max(conversation.last_message_at or when,when)
            conversation.updated_at = datetime.utcnow()
            if direction == "inbound":
                conversation.last_customer_message_at = max(conversation.last_customer_message_at or when,when)
                conversation.unread_count = (conversation.unread_count or 0) + 1
            db.flush()
            if direction=='inbound' and payment_flow_data is not None:
                import payment_reminder_responses,conversation_work_service,staff_notifications
                if __import__('sqlalchemy').inspect(db.connection()).has_table('payment_reminder_responses'):payment_reminder_responses.inbound(db,conversation,message,payment_flow_data,when)
                else:message.message_text='Payment Flow response — reminder migration required for review'
                conversation_work_service.inbound(db,conversation,message,True)
                if processed_record is not None:processed_record.ai_reply_generation=None
                staff_notifications.inbound(db,conversation,message,live=True)
                db.commit();return 'stored'
            if direction == 'inbound':
                import ad_flow_service
                if question_text and settings.META_APP_SECRET and ad_flow_service.normalized_stop(message.message_text):
                    conversation.ad_flow_opted_out=True
                    ad_flow_service.stop(db,conversation,'Customer')
                if question_text and settings.META_APP_SECRET and (ad_flow_service.normalized_stop(message.message_text) or ' '.join((message.message_text or '').casefold().split())=='start ad flows'):
                    question_text=False  # Customer control commands are never delivery-detail answers.
                active_question=customer_questions.latest(db,conversation.id)
                if active_question:ad_flow_service.guard_run(db,active_question,conversation)
                if referral_metadata is not None and settings.META_AD_REFERRAL_CAPTURE_ENABLED:
                    # Optional local evidence failure must not lose the inbound message.
                    try:
                        with db.begin_nested():
                            import meta_intelligence_service
                            meta_intelligence_service.capture(db,conversation,message,referral_metadata,referral_account,verified=bool(settings.META_APP_SECRET))
                    except Exception:
                        logging.getLogger(__name__).warning('Optional Meta referral evidence unavailable')
                if referral_metadata is not None:
                    import ad_assignment_service
                    ad_assignment_service.inbound(db,conversation,message,referral_metadata,verified=bool(settings.META_APP_SECRET))
                import conversation_work_service
                conversation_work_service.inbound(db,conversation,message,processed_record is None or question_button_id is not None or processed_record.message_type in {'text','image','audio','video','document','sticker','interactive'})
                import marketing_consent_service
                if consent_button_id is not None:
                    import marketing_consent_buttons
                    marketing_consent_buttons.inbound(db,message,consent_button_id)
                elif question_button_id is None:
                    if not question_stop and (question_text or attachment_metadata is not None):
                        import question_payment_followup
                        attachment=db.query(WhatsAppMessageAttachment).filter_by(message_id=message.id).one_or_none() if attachment_metadata is not None else None
                        delivery_owned=question_payment_followup.inbound(db,conversation,message,attachment,verified=bool(settings.META_APP_SECRET))
                        if question_text and not delivery_owned:
                            import question_delivery_details
                            delivery_owned=question_delivery_details.receive_text(db,conversation,message,verified=bool(settings.META_APP_SECRET))
                        if delivery_owned and processed_record is not None:processed_record.ai_reply_generation=None
                    if not delivery_owned:marketing_consent_service.inbound(db,message)
                if question_button_id is not None:
                    import customer_questions
                    customer_questions.inbound(db,conversation,message,question_button_id)
                if question_stop:customer_questions.stop_for_customer(db,conversation)
                ad_flow_owned=ad_flow_service.inbound(db,conversation,message,referral_metadata,ad_flow_new_conversation,verified=bool(settings.META_APP_SECRET))
                if ad_flow_owned and processed_record is not None:processed_record.ai_reply_generation=None
            if direction == 'inbound' and processed_record is not None:
                import staff_notifications
                staff_notifications.inbound(db, conversation, message, live=bool(settings.META_APP_SECRET))
            db.commit()
            return "stored_delivery" if delivery_owned else "stored"
    except IntegrityError as error:
        if processed_message_id is not None:
            try:
                with SessionLocal() as db:
                    if db.query(ProcessedWhatsAppMessage).filter_by(message_id=processed_message_id).first() is not None:
                        return "duplicate"
            except SQLAlchemyError:
                pass
        # SQL exception text can contain private referral/attribution parameters.
        logger.error("Could not store WhatsApp conversation message direction=%s error_type=%s sqlstate=%s", direction,type(error).__name__,_message_storage_sqlstate(error))
        return "failed"
    except SQLAlchemyError as error:
        logger.error("Could not store WhatsApp conversation message direction=%s error_type=%s sqlstate=%s", direction,type(error).__name__,_message_storage_sqlstate(error))
        return "failed"


INCOMING_MEDIA_TYPES = {"image", "document", "video", "audio", "sticker"}


def _incoming_media_metadata(message: dict) -> dict | None:
    """Allowlist provider metadata, ignoring malformed fields and unknown data."""
    media_type = message["type"]
    media = message.get(media_type)
    if not isinstance(media, dict):
        return None
    media_id = media.get("id")
    if not isinstance(media_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", media_id):
        return None
    metadata = {"media_id": media_id, "media_type": media_type}
    for key, limit in (("mime_type", 100), ("filename", 255), ("caption", 2000)):
        value = media.get(key)
        if isinstance(value, str) and value.strip() and "\x00" not in value:
            metadata[key] = value[:limit]
    checksum = media.get("sha256")
    if isinstance(checksum, str) and re.fullmatch(r"[A-Za-z0-9+/=_-]{1,64}", checksum):
        metadata["sha256"] = checksum
    size = media.get("file_size")
    if type(size) is int and 0 <= size <= 2_147_483_647:
        metadata["file_size_bytes"] = size
    duration = media.get("duration")
    if type(duration) in (int, float) and 0 <= duration <= 86400:
        metadata["duration_seconds"] = duration
    return metadata


def _normalize_whatsapp_phone(value: str) -> str:
    """Use Meta's digit-only canonical form for stable conversation identity."""
    return history_identity.normalize_whatsapp_phone(value)


def _conversation_for_phone(db: Session, phone: str) -> WhatsAppConversation | None:
    return db.query(WhatsAppConversation).filter_by(
        phone_number=_normalize_whatsapp_phone(phone)
    ).one_or_none()


def _set_conversation_mode(phone: str, mode: str, staff: str | None = None) -> None:
    with SessionLocal() as db:
        if mode=="HUMAN":
            import ad_flow_service
            ad_flow_service.lock(db)
        conversation = _conversation_for_phone(db, phone)
        if conversation is None:
            conversation = WhatsAppConversation(phone_number=_normalize_whatsapp_phone(phone))
            db.add(conversation)
        conversation.mode = mode
        conversation.updated_at = datetime.utcnow()
        if mode == "HUMAN":
            ad_flow_service.stop(db,conversation,staff or "System",retain_bicycle=True)
            conversation.taken_over_at = datetime.utcnow()
            conversation.taken_over_by = staff
        else:
            conversation.returned_to_ai_at = datetime.utcnow()
        db.commit()


def _set_bicycle_workflow(phone: str, state: str | None, *, gender: str | None = None,
                          age: int | None = None, size: int | None = None) -> None:
    """Persist deterministic discovery state independently of webhook workers."""
    with SessionLocal() as db:
        conversation = _conversation_for_phone(db, phone)
        if conversation is None:
            conversation = WhatsAppConversation(phone_number=_normalize_whatsapp_phone(phone))
            db.add(conversation)
        conversation.active_product_category = "bicycle" if state else None
        conversation.workflow_state = state
        conversation.bicycle_gender = gender
        conversation.bicycle_age = age
        conversation.bicycle_size = size
        conversation.updated_at = datetime.utcnow()
        db.commit()


def _is_explicit_category_switch(message: str) -> bool:
    """Allow an unambiguous new category request to supersede discovery."""
    normalized = message.casefold()
    return any(term in normalized for term in ("chocolate", "toy", "school bag", "stationery", "gift"))


def _store_product_message(message_id: str | None, phone: str, product: dict) -> None:
    handle = product.get("handle")
    if not message_id or not handle:
        return
    try:
        with SessionLocal() as db:
            db.add(WhatsAppOutboundProductMessage(
                whatsapp_message_id=message_id, customer_phone=phone,
                shopify_product_handle=handle, product_title=product.get("title"),
            ))
            db.commit()
    except IntegrityError:
        logger.info("Outbound product mapping already exists message_id=%s", message_id)
    except SQLAlchemyError:
        logger.exception("Could not store outbound product mapping message_id=%s", message_id)


@global_ai_control.automatic_send
def _send_text_with_id(sender: str, text: str):
    """Use the existing sender while retaining real provider IDs for later quotes."""
    try:
        return send_whatsapp_text(sender, text, return_message_id=True)
    except TypeError:  # Compatibility with existing injected two-argument senders.
        return send_whatsapp_text(sender, text)


def _real_message_id(result):
    return result if isinstance(result, str) and result.strip() else None


@global_ai_control.automatic_send
def _send_ai_image(*args, **kwargs):
    return send_whatsapp_image(*args, **kwargs)


def _send_product_message(sender: str, product: dict, text: str) -> str | None:
    """Send image (or text fallback) and return only a real Meta message ID."""
    result = None
    image_url = product.get("featured_image")
    if product.get("featured_image_verified") and image_url:
        try:
            result = _send_ai_image(sender, image_url, text, return_message_id=True)
        except TypeError:  # compatibility with simple injected/test senders
            try:
                result = _send_ai_image(sender, image_url, text)
            except Exception:
                logger.error("Unexpected WhatsApp product image failure")
                result = None
        except Exception:
            logger.error("Unexpected WhatsApp product image failure")
    if not result:
        result = _send_text_with_id(sender, text)
    message_id = result if isinstance(result, str) else None
    _store_product_message(message_id, sender, product)
    return message_id


def _variant_choices(product: dict) -> list[str]:
    choices = []
    for variant in product.get("variants", []):
        title = str(variant.get("title") or "").strip()
        if title and title.casefold() != "default title" and title not in choices:
            choices.append(title)
    return choices


def _format_replied_product(product: dict, customer_text: str) -> str:
    normalized = " ".join(customer_text.casefold().strip().rstrip("?!. ").split())
    title = product.get("title") or "this product"
    url = product.get("url") or ""
    variants = product.get("variants") or []
    available = [variant for variant in variants if variant.get("available")]
    choices = _variant_choices(product)
    asks_link = "link" in normalized
    asks_name = "name" in normalized
    asks_price = any(term in normalized for term in ("how much", "price", "cost", "කීය", "kiyada"))
    asks_stock = any(term in normalized for term in ("available", "stock", "තියෙනවද", "thiyenawada"))
    if asks_link:
        return f"Here is the link for {title}:\n{url}"
    if asks_name:
        return f"The product is: {title}"
    if asks_price and len(variants) == 1:
        return format_product(product)
    if asks_stock and not available:
        return f"Sorry, {title} is currently unavailable. Would you like to see alternatives?"
    if choices and len(choices) > 1 and not (asks_price or asks_stock):
        return f"Sure 😊 Which option would you like: {', '.join(choices)}?"
    if not available:
        return f"Sorry, {title} is currently unavailable. Would you like to see alternatives?"
    if asks_stock:
        return f"✅ {title} is currently available."
    if asks_price and len(variants) > 1:
        return f"Which option would you like a price for: {', '.join(choices)}?" if choices else format_product(product)
    return f"Great 😊 You selected:\n\n{format_product(product)}\n\nWould you like to place an order?"


def _product_is_bicycle(product: dict) -> bool:
    facts = " ".join((str(product.get("title") or ""),
                      str(product.get("product_type") or ""),
                      *(str(tag) for tag in product.get("tags", []))))
    return is_bicycle_request(facts)


def _variant_size(variant: dict) -> int | None:
    facts = " ".join((str(variant.get("title") or ""),
                      *(str(value) for value in variant.get("selected_options", {}).values())))
    match = re.search(r"(?<!\d)(12|16|20|26)(?:\s*(?:inch|inches|\"))?(?!\d)", facts, re.I)
    return int(match.group(1)) if match else None


def _start_bicycle_intent(sender: str, product: dict) -> str | None:
    available = [item for item in product.get("variants", []) if item.get("available")]
    if len(available) != 1 or not _product_is_bicycle(product):
        return None
    variant = available[0]
    size = _variant_size(variant)
    with SessionLocal() as config_db:
        charge = configured_service_charge(config_db, size) if size else None
    if charge is None:
        return "Please select the bicycle size before I quote the optional service charge."
    price = Decimal(str(variant["price"]))
    with SessionLocal() as db:
        intent = WhatsAppOrderIntent(
            customer_whatsapp_phone=sender, shopify_product_reference=product.get("id"),
            shopify_product_handle=product["handle"], shopify_variant_reference=variant.get("id"),
            product_title=product.get("title") or "Bicycle", variant_title=variant.get("title"),
            product_url=product.get("url"), product_image_url=product.get("featured_image"),
            product_price=price, currency=variant.get("currency") or "LKR",
            product_category="bicycle", bicycle_size=size, initial_service_offered=True,
            initial_service_charge=Decimal("0"), delivery_charge=Decimal("0"),
            final_total=price, status=OrderIntentStatus.AWAITING_SERVICE_DECISION.value,
        )
        db.add(intent)
        db.commit()
    return ("Would you like us to do the bicycle's optional initial service/greasing "
            f"before delivery? 🔧\n\nFor this {size}-inch bicycle, the service charge is "
            f"Rs. {charge:,.0f}. This service is optional.")


def _active_order_reply(sender: str, text_body: str) -> str | None:
    """Advance privacy-sensitive checkout without sending its fields to OpenAI."""
    # A clear category switch pauses checkout rather than interpreting a product
    # request as a service answer or delivery field.
    if needs_product_catalog(text_body) and not is_bicycle_request(text_body):
        return None
    with SessionLocal() as db:
        intent = (db.query(WhatsAppOrderIntent).filter(
            WhatsAppOrderIntent.customer_whatsapp_phone == sender,
            WhatsAppOrderIntent.status.in_([
                OrderIntentStatus.AWAITING_SERVICE_DECISION.value,
                OrderIntentStatus.COLLECTING_DELIVERY_DETAILS.value,
            ])).order_by(WhatsAppOrderIntent.id.desc()).first())
        if not intent:
            return None
        if is_cancellation(text_body):
            intent.status = OrderIntentStatus.CANCELLED.value
            db.commit()
            return "Your current order request has been cancelled. We won't request payment details."
        if intent.status == OrderIntentStatus.AWAITING_SERVICE_DECISION.value:
            normalized = text_body.casefold()
            if any(term in normalized for term in
                   ("what is the service", "what is greasing", "what do you do")):
                return ("It is PixiePinks' optional initial bicycle service/greasing "
                        "preparation before delivery. Would you like this optional service?")
            choice = service_decision(text_body)
            if choice is None:
                return ("Please confirm whether you would like the optional initial "
                        "service/greasing: yes or no.")
            charge = configured_service_charge(db, intent.bicycle_size) if choice else Decimal("0")
            intent.initial_service_requested = choice
            intent.initial_service_charge = charge
            intent.final_total = calculate_total(intent.product_price, charge, 0)
            intent.status = OrderIntentStatus.COLLECTING_DELIVERY_DETAILS.value
            db.commit()
            service = f"Rs. {charge:,.0f}" if choice else "Not requested"
            return (f"Bicycle: Rs. {intent.product_price:,.0f}\nInitial Service: {service}\n"
                    f"Delivery: FREE\nTotal: Rs. {intent.final_total:,.0f}\n\n"
                    "Please send your delivery details:\nContact Person Name:\nDelivery Address:\n"
                    "Phone Number 1:\nPhone Number 2:")
        phones = extract_sri_lankan_phones(text_body)
        for phone in phones:
            if not intent.primary_phone:
                intent.primary_phone = phone
            elif phone != intent.primary_phone and not intent.alternative_phone:
                intent.alternative_phone = phone
        name_match = re.search(r"(?:name|contact person)\s*:\s*([^\n]+)", text_body, re.I)
        address_match = re.search(r"(?:address|delivery address)\s*:\s*([^\n]+)", text_body, re.I)
        if name_match and not intent.contact_person_name:
            intent.contact_person_name = name_match.group(1).strip()
        if address_match and not intent.delivery_address:
            intent.delivery_address = address_match.group(1).strip()
        plain = text_body.strip()
        if not phones and not name_match and not address_match:
            if not intent.contact_person_name:
                intent.contact_person_name = plain
            elif not intent.delivery_address:
                intent.delivery_address = plain
        missing = []
        if not intent.contact_person_name: missing.append("Contact Person Name")
        if not intent.delivery_address: missing.append("Delivery Address")
        if not intent.primary_phone: missing.append("Phone Number 1")
        if not intent.alternative_phone: missing.append("a different Phone Number 2")
        db.commit()
        if missing:
            return "Please send: " + ", ".join(missing) + "."
        # Shopify is re-read immediately before handover; no stale price/stock is accepted.
        fresh = get_product_by_handle(intent.shopify_product_handle)
        variant = next((v for v in (fresh or {}).get("variants", [])
                        if v.get("id") == intent.shopify_variant_reference), None)
        if not variant or not variant.get("available"):
            return "Sorry, this exact bicycle is no longer available. I won't proceed to payment handover; our team can help with alternatives."
        intent.product_price = Decimal(str(variant["price"]))
        intent.final_total = calculate_total(intent.product_price, intent.initial_service_charge, 0)
        intent.status = OrderIntentStatus.READY_FOR_PAYMENT_HANDOVER.value
        intent.details_completed_at = datetime.utcnow()
        intent.payment_handover_at = datetime.utcnow()
        db.add(Lead(
            lead_no=_generate_lead_no(db), customer_name=intent.contact_person_name,
            mobile=intent.primary_phone, source="WhatsApp", status="PAYMENT_PENDING",
            product_interest=f"{intent.product_title} / {intent.variant_title or 'Selected variant'}",
            notes=("PAYMENT DETAILS REQUIRED\n"
                   f"WhatsApp: {intent.customer_whatsapp_phone}\n"
                   f"Delivery address: {intent.delivery_address}\n"
                   f"Alternative phone: {intent.alternative_phone}\n"
                   f"Size: {intent.bicycle_size}\n"
                   f"Initial service: {'YES' if intent.initial_service_requested else 'NO'}\n"
                   f"Service charge: Rs. {intent.initial_service_charge:,.0f}\n"
                   "Delivery charge: FREE\n"
                   f"Final total: Rs. {intent.final_total:,.0f}\n"
                   f"Shopify: {intent.product_url or ''}"),
        ))
        db.commit()
        delivery_config, _ = get_snapshot(db)
        minimum_days = delivery_config["delivery"]["minimum_working_days"]
        maximum_days = delivery_config["delivery"]["maximum_working_days"]
        today, earliest, latest = delivery_window(
            minimum_days=minimum_days, maximum_days=maximum_days)
        return (f"Thank you 😊 Your delivery details have been received.\n\n🚲 {intent.product_title}\n"
                f"Variant: {intent.variant_title or 'Selected variant'}\nTotal: Rs. {intent.final_total:,.0f}\n"
                "🚚 Islandwide Delivery: FREE\n\nOur PixiePinks team will send you the bank/payment details.\n\n"
                f"If payment is arranged today, {today.strftime('%d %B %Y')}, delivery is normally "
                f"expected within approximately {minimum_days}–{maximum_days} working days: {earliest.strftime('%d %B %Y')} "
                f"to {latest.strftime('%d %B %Y')}. Weekends are skipped; public holidays are not "
                "currently included. This is an estimate, not a guaranteed delivery date.")


@global_ai_control.automatic_job(lambda: SessionLocal)
def _reply_to_text_message(
    sender: str, message_id: str, text_body: str, profile_name: str | None,
    context_message_id: str | None = None,
    image_reply_language: str | None = None,
) -> None:
    """Generate and send after Meta has already received its HTTP 200 acknowledgement."""
    bicycle_delivery = None
    product_image_delivery = None
    automatic_delivery = None
    automatic_enabled = False
    with SessionLocal() as db:
        conversation = _conversation_for_phone(db, sender)
        if conversation and conversation.mode == "HUMAN":
            logger.info("WhatsApp route mode=HUMAN workflow_state=%s detected_route=store_only",
                        conversation.workflow_state)
            return
        if not image_reply_language and not requests_human_handover(text_body) and conversation:
            from ad_campaign_service import conversation_campaign, send_reply
            try:
                campaign = conversation_campaign(db, conversation.phone_number, message_id, text_body)
                if campaign:
                    send_reply(db, conversation, campaign, message_id, text_body, profile_name,
                               _send_text_with_id, generate_customer_reply)
                    return
            except SQLAlchemyError:
                db.rollback()
                logger.warning("Ad campaign reply database unavailable; no automatic retry")
                return
            except HTTPException as exc:
                if exc.status_code != 409: raise
                logger.info("Ad campaign reply skipped: customer-service window unavailable")
                return
        persisted_state = conversation.workflow_state if conversation else None
        persisted_gender = conversation.bicycle_gender if conversation else None
        persisted_age = conversation.bicycle_age if conversation else None
        persisted_size = conversation.bicycle_size if conversation else None
        previous = None
        if image_reply_language is None and persisted_state in {AWAITING_IMAGE_BICYCLE_MATCH, AWAITING_BICYCLE_GENDER, AWAITING_BICYCLE_AGE, SHOWING_PRODUCTS}:
            previous = db.query(WhatsAppConversationMessage).filter_by(
                phone_number=sender, direction="outbound").order_by(WhatsAppConversationMessage.id.desc()).first()
            if previous and previous.response_kind == "image_bicycle":
                current_config, _ = get_snapshot(db)
                if vision_settings(current_config)["enabled"]:
                    image_reply_language = (image_language(previous.message_text) if len(text_body.split()) <= 2
                                            else image_language(text_body, image_language(previous.message_text)))
        if persisted_state == AWAITING_IMAGE_BICYCLE_MATCH:
            current_config, _ = get_snapshot(db)
            if not vision_settings(current_config)["enabled"]:
                _set_bicycle_workflow(sender, None)
                persisted_state = None
        if (persisted_state == AWAITING_IMAGE_BICYCLE_MATCH and not requests_human_handover(text_body)
                and not _is_explicit_category_switch(text_body)):
            # This confirmation is discovery only. Age/gender are taken from
            # customer text, never inferred from image appearance.
            if _image_match_preference(text_body):
                gender = detect_bicycle_preference(text_body) or persisted_gender
                age = extract_child_age(text_body) or persisted_age
                language = image_reply_language or image_language(text_body)
                _set_bicycle_workflow(sender, None)
                request_text = "bicycle" + (f" for a {gender}" if gender else "") + (f" {age} years old" if age else "")
                with private_image_processing():
                    _reply_to_text_message(sender, message_id, request_text, profile_name,
                                           image_reply_language=language)
            else:
                _send_image_reply(sender, _image_copy("same", image_language(text_body)), profile_name)
            return
        logger.info(
            "WhatsApp route mode=AI workflow_state=%s category=%s gender=%s age=%s size=%s",
            persisted_state, conversation.active_product_category if conversation else None,
            persisted_gender, persisted_age, persisted_size,
        )
    if requests_human_handover(text_body):
        reply = HUMAN_HANDOVER_REPLY
        response_kind = "handover"
        _set_conversation_mode(sender, "HUMAN")
        logger.info("WhatsApp human handover requested message_id=%s", message_id)
    else:
        response_kind = None
        try:
            if persisted_state and _is_explicit_category_switch(text_body):
                logger.info("WhatsApp route mode=AI workflow_state=%s detected_route=category_switch",
                            persisted_state)
                _set_bicycle_workflow(sender, None)
                persisted_state = None
            elif persisted_state == AWAITING_BICYCLE_GENDER:
                gender_answer = detect_bicycle_preference(text_body)
                if gender_answer is None:
                    reply = "Is it for a boy or a girl?"
                    response_kind = "bicycle_state"
                    logger.info("WhatsApp route mode=AI workflow_state=%s detected_route=bicycle_gender_invalid",
                                persisted_state)
                    raise StopIteration
                if image_reply_language and persisted_age is not None:
                    with SessionLocal() as config_db:
                        persisted_size, _ = configured_bicycle_size(config_db, persisted_age)
                    persisted_gender, persisted_state = gender_answer, SHOWING_PRODUCTS
                    _set_bicycle_workflow(sender, SHOWING_PRODUCTS, gender=gender_answer,
                                          age=persisted_age, size=persisted_size)
                    text_body = f"bicycle for a {gender_answer} {persisted_age} years old"
                else:
                    _set_bicycle_workflow(sender, AWAITING_BICYCLE_AGE, gender=gender_answer)
                    persisted_gender = gender_answer
                    persisted_state = AWAITING_BICYCLE_AGE
                    logger.info("WhatsApp route mode=AI workflow_state=%s detected_route=bicycle_gender gender=%s",
                                persisted_state, gender_answer)
                    reply = f"Great. How old is {'he' if gender_answer == 'boy' else 'she'}?"
                    response_kind = "bicycle_state"
                    raise StopIteration
            elif persisted_state == AWAITING_BICYCLE_AGE:
                age_answer = extract_child_age(text_body, standalone=True)
                if age_answer is None:
                    reply = "Please tell me the child's age."
                    response_kind = "bicycle_state"
                    logger.info("WhatsApp route mode=AI workflow_state=%s detected_route=bicycle_age_invalid gender=%s",
                                persisted_state, persisted_gender)
                    raise StopIteration
                with SessionLocal() as config_db:
                    size_answer, _ = configured_bicycle_size(config_db, age_answer)
                _set_bicycle_workflow(sender, SHOWING_PRODUCTS, gender=persisted_gender,
                                      age=age_answer, size=size_answer)
                persisted_age, persisted_size = age_answer, size_answer
                logger.info("WhatsApp route mode=AI workflow_state=%s detected_route=bicycle_age gender=%s age=%s size=%s",
                            persisted_state, persisted_gender, age_answer, size_answer)
                # Continue into the catalogue branch below; these authoritative
                # values override all transcript inference.
            active_reply = _active_order_reply(sender, text_body)
            if active_reply is not None:
                reply = active_reply
                response_kind = "order_intent"
                raise StopIteration
            replied_mapping = None
            if context_message_id:
                with SessionLocal() as db:
                    replied_mapping = db.query(WhatsAppOutboundProductMessage).filter_by(
                        whatsapp_message_id=context_message_id, customer_phone=sender,
                    ).one_or_none()
                    replied_handle = (replied_mapping.shopify_product_handle
                                      if replied_mapping else None)
            else:
                replied_handle = None
            if replied_handle:
                replied_product = get_product_by_handle(replied_handle)
                buying = any(term in text_body.casefold() for term in
                             ("want this", "take it", "this one", "meka ona", "මේක ඕන"))
                order_reply = (_start_bicycle_intent(sender, replied_product)
                               if replied_product and buying else None)
                reply = (order_reply or _format_replied_product(replied_product, text_body) if replied_product
                         else "Sorry, I couldn't verify that product in our live catalogue right now.")
                response_kind = "product_reply"
                logger.info("Resolved WhatsApp product reply context_id=%s handle=%s",
                            context_message_id, replied_handle)
            else:
                reply = None
            if reply is not None:
                raise StopIteration
            with SessionLocal() as db:
                history = (
                    db.query(WhatsAppConversationMessage)
                    .filter(
                        WhatsAppConversationMessage.phone_number == sender,
                        or_(WhatsAppConversationMessage.response_kind.is_(None),
                            WhatsAppConversationMessage.response_kind != "ai_product"),
                        or_(
                            WhatsAppConversationMessage.whatsapp_message_id.is_(None),
                            WhatsAppConversationMessage.whatsapp_message_id != message_id,
                        ),
                    )
                    .order_by(WhatsAppConversationMessage.created_at.desc())
                    .limit(8)
                    .all()
                )
            context = [
                {"direction": item.direction, "message_text": item.message_text}
                for item in reversed(history)
            ]
            state_context = context
            if (context and context[-1]["direction"] == "inbound"
                    and " ".join(context[-1]["message_text"].casefold().split())
                    == " ".join(text_body.casefold().split())):
                # Some callers persist the current inbound row before dispatch;
                # derive the pending question from the turn immediately before it.
                state_context = context[:-1]
            preference, age, bicycle_stage = infer_guided_state(state_context)
            from product_requirements import requirements
            shopping_topic = requirements("", state_context)["category"]
            if shopping_topic and shopping_topic != "bicycle" and not persisted_state:
                # Generic English age questions must not create a bicycle flow.
                preference, age, bicycle_stage = None, None, None
            if persisted_state == AWAITING_BICYCLE_AGE:
                preference, age, bicycle_stage = persisted_gender, persisted_age, "age"
            elif persisted_state == SHOWING_PRODUCTS and persisted_age is not None:
                preference, age, bicycle_stage = persisted_gender, persisted_age, "age"
            prior_result_size = infer_bicycle_result_size(state_context)
            explicit_preference = detect_bicycle_preference(text_body)
            explicit_age = extract_child_age(text_body, standalone=bicycle_stage == "age")
            if image_reply_language and is_bicycle_request(text_body):
                explicit_age = extract_child_age(text_body) or explicit_age
            intent = parse_search_intent(text_body)
            direct_size = intent["filters"]["size"]
            had_bicycle_context = bicycle_stage in {"gender", "age", "results"}

            # Current-message intent is the gate. History supplies values only to
            # an immediate pending answer or a recognizable results follow-up.
            explicit_bicycle = is_bicycle_request(text_body)
            pending_answer = (
                (bicycle_stage == "gender" and explicit_preference is not None)
                or (bicycle_stage == "age" and explicit_age is not None)
            )
            result_follow_up = (
                bicycle_stage == "results"
                and (is_bicycle_results_follow_up(text_body) or asks_about_fit(text_body))
            )
            if result_follow_up and not direct_size:
                direct_size = prior_result_size
            demographic_request = (
                bicycle_stage == "results" and explicit_preference is not None
                and explicit_age is not None
            )
            new_bicycle_request = is_new_bicycle_request(text_body) or demographic_request
            bicycle_related = explicit_bicycle or pending_answer or result_follow_up
            bicycle_related = bicycle_related or demographic_request
            ignored_stale_context = had_bicycle_context and not bicycle_related
            current_intent = (
                "bicycle_new" if new_bicycle_request else
                "bicycle_pending_answer" if pending_answer else
                "bicycle_follow_up" if result_follow_up else
                "bicycle" if explicit_bicycle else
                "product" if needs_product_catalog(text_body, context) else "general"
            )
            logger.debug(
                "WhatsApp routing intent=%s bicycle_flow=%s pending_bicycle_question=%s "
                "new_bicycle_request=%s bicycle_follow_up=%s ignored_stale_bicycle_context=%s",
                current_intent, bicycle_related, bicycle_stage in {"gender", "age"},
                new_bicycle_request, result_follow_up, ignored_stale_context,
            )
            # Do not pass a stale guided bicycle transcript into the general AI
            # or product answer after the customer has switched intent.
            routing_context = [] if ignored_stale_context else context
            with SessionLocal() as config_db:
                response_snapshot, response_version = get_snapshot(config_db)
            automatic_enabled = (response_snapshot.get("global", {}).get("automatic_product_attachments", False)
                                 and response_snapshot["global"].get("send_product_images", True))
            logger.info("WhatsApp configuration version=%s automatic_products=%s product_images=%s bicycle_route=%s",
                        response_version, response_snapshot.get("global", {}).get("automatic_product_attachments", False),
                        response_snapshot["global"].get("send_product_images", True), bicycle_related)

            if automatic_enabled and not bicycle_related:
                from product_recommendation_service import recommend
                with SessionLocal() as seen_db:
                    seen_handles = [row[0] for row in seen_db.query(WhatsAppConversationMessage.product_handle).filter(
                        WhatsAppConversationMessage.phone_number == sender,
                        WhatsAppConversationMessage.direction == "outbound",
                        WhatsAppConversationMessage.product_handle.is_not(None),
                    ).order_by(WhatsAppConversationMessage.id.desc()).limit(100)]
                recommendation = recommend(response_snapshot, text_body, routing_context, seen_handles=seen_handles)
                reply = recommendation.reply
                automatic_delivery = recommendation.products
                # This turn is handled. Do not let the later legacy catalog /
                # text chain overwrite its clarification or verified selection.
                raise StopIteration
            elif is_product_image_request(text_body):
                # Reconstruct the last result intent, then fetch Shopify again;
                # assistant prose is never treated as current product data.
                if bicycle_stage == "results" and preference and (age is not None or prior_result_size):
                    if prior_result_size:
                        size = prior_result_size
                    else:
                        with SessionLocal() as config_db:
                            size, _ = configured_bicycle_size(config_db, age)
                    collection_config = bicycle_collection(preference, size)
                    try:
                        result = (search_bicycles_by_collection(preference, size, limit=10)
                                  if collection_config else None)
                        products = available_bicycle_matches(
                            result["products"] if result and result.get("collection") else [],
                            preference, limit=3,
                        )
                    except ShopifyCatalogError:
                        products = None
                else:
                    prior_query = next((
                        item["message_text"] for item in reversed(context)
                        if item["direction"] == "inbound"
                        and not is_product_image_request(item["message_text"])
                        and needs_product_catalog(item["message_text"])
                    ), None)
                    try:
                        products = search_products(prior_query, limit=3) if prior_query else []
                    except ShopifyCatalogError:
                        products = None
                if products is None:
                    reply = SHOPIFY_FALLBACK_REPLY
                elif products:
                    reply = "Here are the latest product pictures from our live catalogue:"
                    product_image_delivery = products[:3]
                else:
                    reply = ("I couldn't find recent matching Shopify products to show. "
                             "Please tell me which product or category you would like pictures of.")
            elif new_bicycle_request:
                preference, age, bicycle_stage = None, None, None
            elif explicit_preference and (explicit_age is not None or direct_size):
                # A self-contained demographic/size request replaces a completed
                # recommendation and must not be handled as "show more".
                preference, age, bicycle_stage = None, None, None
            elif (is_bicycle_request(text_body) and explicit_preference
                  and explicit_age is None and not direct_size and not result_follow_up):
                # "I want a bicycle for a boy" is a new request, not a request
                # to apply the old child's age to a different child.
                age = None
            preference = explicit_preference or preference
            age = explicit_age if explicit_age is not None else age
            if direct_size and explicit_preference:
                age = explicit_age  # retain only age stated in this same message

            if bicycle_related and asks_about_fit(text_body):
                reply = ("Age provides only a starting point for bicycle sizing; it cannot "
                         "guarantee the fit. The child's height and inseam can help confirm "
                         "the best size.")
            elif bicycle_related and not direct_size and preference is None:
                reply = "Yes, we do 🚲 Is the bicycle for a boy or a girl?"
                _set_bicycle_workflow(sender, AWAITING_BICYCLE_GENDER, age=age if image_reply_language else None)
            elif bicycle_related and not direct_size and age is None:
                pronoun = "he" if preference == "boy" else "she"
                reply = f"Great. How old is {pronoun}?"
                _set_bicycle_workflow(sender, AWAITING_BICYCLE_AGE, gender=preference)
            elif bicycle_related and preference and (age is not None or direct_size):
                if direct_size:
                    size = int(direct_size)
                else:
                    with SessionLocal() as config_db:
                        size, _ = configured_bicycle_size(config_db, age)
                collection_config = bicycle_collection(preference, size)
                if collection_config is None:
                    reply = (f"A {size}-inch bicycle is an age-based starting recommendation, "
                             f"but we do not have a verified {preference} {size}-inch collection. "
                             "I won't substitute another size or category. Would you like our "
                             "team to help confirm a suitable catalogue option?")
                    products_result = None
                else:
                    products_result = True
                search_query = text_body if (direct_size or bicycle_stage == "results") else ""
                try:
                    result = (search_bicycles_by_collection(preference, size, search_query, limit=10)
                              if products_result else None)
                except ShopifyCatalogError:
                    logger.warning("Live Shopify catalogue unavailable message_id=%s", message_id)
                    reply = SHOPIFY_FALLBACK_REPLY
                else:
                    if result is None:
                        products = []
                    elif result["collection"] is None:
                        reply = (f"I couldn't verify the {preference}s size {size}-inch Shopify "
                                 "collection, so I won't send potentially mismatched bicycles. "
                                 "Our team can check this category for you.")
                        products = []
                    else:
                        products = result["products"]
                    if automatic_enabled:
                        from product_recommendation_service import eligible_catalog
                        products = eligible_catalog(products)
                    matches = available_bicycle_matches(
                        products, preference, limit=(response_snapshot["global"]["maximum_products"]
                            if automatic_enabled else 5 if bicycle_stage == "results" else 3),
                        cheapest="cheaper" in text_body.casefold(),
                    )
                    if bicycle_stage == "results":
                        old_text = " ".join(item["message_text"] for item in context).casefold()
                        unseen = [product for product in matches
                                  if str(product.get("url") or product.get("title", "")).casefold()
                                  not in old_text]
                        matches = unseen or matches
                    intro = ((f"For a {age}-year-old {preference}, a {size}-inch bicycle is "
                              "usually a good starting point. 🚲") if age is not None else
                             f"🚲 {preference.title()}s Size {size}\"")
                    if matches and has_available_variant(matches):
                        matches = [product for product in matches
                                   if has_available_variant([product])]
                        intro += "\nHere are some available options from our live Shopify collection:"
                        bicycle_delivery = (intro, matches[:response_snapshot["global"]["maximum_products"]]
                                            if automatic_enabled else matches[:3])
                        reply = intro
                        _set_bicycle_workflow(sender, SHOWING_PRODUCTS, gender=preference,
                                              age=age, size=size)
                    elif result and result.get("collection") and products:
                        reply = (intro + f"\n\nWe have {size}-inch {preference}s bicycles listed, "
                                 "but the matching options are currently shown as unavailable "
                                 "in our live catalogue.")
                    elif result and result.get("collection"):
                        reply = (format_bicycle_results(age, preference, size, matches)
                                 if age is not None else
                                 f"I couldn't find matching available bicycles in the verified "
                                 f"{preference}s size {size}-inch collection right now.")
            elif needs_product_catalog(text_body, routing_context):
                prior_inbound = next((item["message_text"] for item in reversed(routing_context)
                                      if item["direction"] == "inbound"), "")
                # Prior context is useful only for true follow-ups. Adding it to a
                # complete request introduces unrelated mandatory Shopify terms.
                search_query = text_body
                if not parse_search_intent(text_body)["terms"] and prior_inbound:
                    search_query = f"{prior_inbound} {text_body}"
                try:
                    catalog_results = search_products(search_query)
                except ShopifyCatalogError:
                    logger.warning("Live Shopify catalogue unavailable message_id=%s", message_id)
                    reply = SHOPIFY_FALLBACK_REPLY
                else:
                    reply = _generate_with_learning(
                        sender, text_body, profile_name, routing_context, catalog_results
                    )
            else:
                reply = _generate_with_learning(sender, text_body, profile_name, routing_context)
        except StopIteration:
            pass
        except Exception:
            logger.exception("Unexpected AI integration failure message_id=%s", message_id)
            reply = FALLBACK_REPLY
        response_kind = (response_kind if response_kind == "product_reply" else
                         "fallback" if reply in (FALLBACK_REPLY, SHOPIFY_FALLBACK_REPLY) else "ai")
        logger.info("WhatsApp reply path=%s message_id=%s", response_kind, message_id)

    if bicycle_delivery:
        if image_reply_language and not _image_can_reply(sender):
            return
        intro, products = bicycle_delivery
        if automatic_enabled:
            from product_recommendation_service import eligible_catalog
            automatic_delivery = []
            for product in eligible_catalog(products):
                variant = product["variants"][0]
                automatic_delivery.append({**product, "selected_variant_id": variant["id"]})
            reply = intro
            bicycle_delivery = None
    if automatic_delivery is not None:
        # The generator's prose is not an action: only the server's allowlisted
        # selections may reach the attachment transport.
        from automatic_product_delivery import can_deliver
        if can_deliver(SessionLocal, sender):
            reply_id = _send_text_with_id(sender, reply)
            _store_conversation_message(sender, "outbound", reply, whatsapp_message_id=_real_message_id(reply_id),
                                        customer_name=profile_name, response_kind="ai")
            if automatic_delivery:
                from automatic_product_delivery import deliver
                deliver(SessionLocal, sender, message_id, automatic_delivery, resolve_inbox_product,
                    lambda phone, image, body: _send_ai_image(phone, image, body, return_outcome=True))
        return
    if bicycle_delivery:
        intro, products = bicycle_delivery
        if image_reply_language:
            with SessionLocal() as db:
                snapshot, _ = get_snapshot(db)
            products = products[:snapshot["global"]["maximum_products"]]
        if image_reply_language in {"si", "mixed"}:
            intro = _image_copy("bicycle_options", image_reply_language)
        sent = _send_text_with_id(sender, intro)
        _store_conversation_message(sender, "outbound", intro, customer_name=profile_name, whatsapp_message_id=_real_message_id(sent),
                                    response_kind="image_bicycle" if image_reply_language else "bicycle")
        for product in products:
            if image_reply_language and not _image_can_reply(sender):
                return
            product_text = format_bicycle_product(product)
            if image_reply_language and not snapshot["global"].get("send_product_images", True):
                product = {**product, "featured_image_verified": False}
            product_message_id = _send_product_message(sender, product, product_text)
            _store_conversation_message(sender, "outbound", product_text, whatsapp_message_id=product_message_id,
                                        customer_name=profile_name, response_kind="bicycle_product")
        follow_up = (_image_copy("more", image_reply_language) if image_reply_language else
                     "Would you like more options, or to filter by colour, brand or budget?")
        if image_reply_language and not _image_can_reply(sender):
            return
        follow_up_id = _send_text_with_id(sender, follow_up)
        _store_conversation_message(sender, "outbound", follow_up, whatsapp_message_id=_real_message_id(follow_up_id),
                                    customer_name=profile_name, response_kind="image_bicycle" if image_reply_language else "bicycle")
        logger.info("WhatsApp bicycle results sent count=%s message_id=%s",
                    len(products), message_id)
        return
    if product_image_delivery:
        reply_id = _send_text_with_id(sender, reply)
        _store_conversation_message(sender, "outbound", reply, whatsapp_message_id=_real_message_id(reply_id), customer_name=profile_name,
                                    response_kind="product_images")
        for product in product_image_delivery:
            product_text = format_product(product)
            product_message_id = _send_product_message(sender, product, product_text)
            _store_conversation_message(sender, "outbound", product_text, whatsapp_message_id=product_message_id,
                                        customer_name=profile_name,
                                        response_kind="product_image")
        logger.info("WhatsApp product images sent count=%s message_id=%s",
                    len(product_image_delivery), message_id)
        return
    if image_reply_language and response_kind != "handover" and not _image_can_reply(sender):
        return
    if image_reply_language in {"si", "mixed"}:
        if "boy or a girl" in reply:
            reply = _image_copy("gender", image_reply_language)
        elif "How old is" in reply or "child's age" in reply:
            reply = _image_copy("age", image_reply_language)
    sent = _send_text_with_id(sender, reply)
    logger.info("WhatsApp outbound result=%s message_id=%s", sent, message_id)
    _store_conversation_message(
        sender, "outbound", reply, customer_name=profile_name, whatsapp_message_id=_real_message_id(sent),
        response_kind="image_bicycle" if image_reply_language and response_kind != "handover" else response_kind
    )
    with SessionLocal() as db:
        payment_ready = db.query(WhatsAppOrderIntent.id).filter(
            WhatsAppOrderIntent.customer_whatsapp_phone == sender,
            WhatsAppOrderIntent.status == OrderIntentStatus.READY_FOR_PAYMENT_HANDOVER.value,
        ).first()
    if payment_ready:
        _set_conversation_mode(sender, "HUMAN")


def _image_copy(key: str, language: str) -> str:
    english = {
        "same": "This appears to be a bicycle. Are you looking for this same bicycle or a similar option?",
        "gender": "Is the bicycle for a boy or a girl?",
        "age": "How old is the child?",
        "options": "I couldn't confirm an exact match from the image. Here are related options verified in our live Shopify catalogue:",
        "none": "I couldn't confirm an exact match or available alternatives in our live catalogue. Could you share the product name or a clearer image?",
        "bicycle_options": "Here are verified options from the requested Shopify bicycle collection. Age is only a starting point for fit.",
        "more": "Would you like more options, or to filter by colour, brand or budget?",
        "handover": "Thank you. I'll hand this request to our team for assistance.",
    }
    sinhala = {
        "same": "මෙය බයිසිකලයක් වගේ පෙනෙනවා. ඔබට මේ බයිසිකලයමද, නැත්නම් මේ වගේ එකක්ද අවශ්‍ය?",
        "gender": "බයිසිකලය පිරිමි දරුවෙකුටද ගැහැණු දරුවෙකුටද?",
        "age": "දරුවාගේ වයස කීයද?",
        "options": "පින්තූරයේ භාණ්ඩයම බව තහවුරු කළ නොහැකියි. අපගේ Shopify නාමාවලියෙන් තහවුරු කළ සමාන විකල්ප මෙන්න:",
        "none": "පින්තූරයේ භාණ්ඩයට නිශ්චිත ගැළපීමක් හෝ ලබාගත හැකි විකල්පයක් තහවුරු කරගන්න බැරි වුණා. භාණ්ඩයේ නම හෝ පැහැදිලි පින්තූරයක් එවන්න පුළුවන්ද?",
        "bicycle_options": "මෙන්න අපගේ Shopify එකතුවෙන් තහවුරු කළ, ඉල්ලා ඇති ප්‍රමාණයේ බයිසිකල් විකල්ප. වයස අනුව ප්‍රමාණය ආරම්භක යෝජනාවක් පමණයි.",
        "more": "තවත් විකල්ප හෝ පාට, වෙළඳ නාමය, මිල අනුව සෙවීමක් අවශ්‍යද?",
        "handover": "ස්තුතියි. ඔබට සහාය වීමට අපගේ කණ්ඩායමට මෙම ඉල්ලීම භාර දෙන්නම්.",
    }
    return (sinhala if language in {"si", "mixed"} else english)[key]


def _image_match_preference(text: str) -> bool:
    return bool(re.search(r"\b(same|similar|wage|meka)\b|මේකම|මේ වගේ|එකම|සමාන", text, re.I))


def _image_can_reply(sender: str) -> bool:
    with SessionLocal() as db:
        conversation = _conversation_for_phone(db, sender)
        snapshot, _ = get_snapshot(db)
        return bool(conversation and conversation.mode == "AI" and vision_settings(snapshot)["enabled"])


def _send_image_reply(sender: str, reply: str, profile_name: str | None, kind: str = "image_ai") -> None:
    try:
        if not _image_can_reply(sender):
            return
        sent = _send_text_with_id(sender, reply[:1200])
        if sent:
            _store_conversation_message(sender, "outbound", reply[:1200], customer_name=profile_name, response_kind=kind, whatsapp_message_id=_real_message_id(sent))
    except Exception:
        logger.warning("Image reply delivery unavailable")


@global_ai_control.automatic_job(lambda: SessionLocal)
@private_image_processing()
def _reply_to_image_message(sender: str, message_id: str, profile_name: str | None) -> None:
    """At most one background task per committed Meta delivery; no vision retries."""
    language = "en"
    options = None
    responded = False
    try:
        with SessionLocal() as db:
            conversation = _conversation_for_phone(db, sender)
            if not conversation or conversation.mode == "HUMAN":
                return
            snapshot, _ = get_snapshot(db)
            options = vision_settings(snapshot)
            message = db.query(WhatsAppConversationMessage).filter_by(
                phone_number=sender, whatsapp_message_id=message_id, direction="inbound").first()
            attachment = (db.query(WhatsAppMessageAttachment).filter_by(message_id=message.id, media_type="image").first()
                          if message else None)
            caption = (attachment.caption or "") if attachment else ""
            language = image_language(caption)
            if not snapshot["global"].get("reply_in_customer_language", True):
                language = "en"
            media_id = attachment.media_id if attachment else None
            known_size = attachment.file_size_bytes if attachment else None
            known_mime = attachment.mime_type if attachment else None
            history = db.query(WhatsAppConversationMessage).filter(
                WhatsAppConversationMessage.phone_number == sender,
                WhatsAppConversationMessage.id < message.id if message else False,
            ).order_by(WhatsAppConversationMessage.id.desc()).limit(4).all()
            context = [{"direction": item.direction, "message_text": item.message_text} for item in reversed(history)]
            if snapshot["global"].get("reply_in_customer_language", True) and not caption.strip():
                language = image_language(" ".join(item["message_text"] for item in context if item["direction"] == "inbound"))
            active_checkout = db.query(WhatsAppOrderIntent.id).filter(
                WhatsAppOrderIntent.customer_whatsapp_phone == sender,
                WhatsAppOrderIntent.status.in_([OrderIntentStatus.AWAITING_SERVICE_DECISION.value,
                                               OrderIntentStatus.COLLECTING_DELIVERY_DETAILS.value])).first()
            gender = detect_bicycle_preference(caption) or conversation.bicycle_gender
            age = extract_child_age(caption) or conversation.bicycle_age
        if not options["enabled"]:
            _send_unsupported_reply(sender, profile_name)
            return
        fallback = options["fallback_si" if language in {"si", "mixed"} else "fallback_en"]
        if requests_human_handover(caption):
            _send_image_reply(sender, _image_copy("handover", language), profile_name, "handover")
            if _image_can_reply(sender):
                _set_conversation_mode(sender, "HUMAN")
            return
        if (not media_id or active_checkout or not settings.OPENAI_API_KEY or not settings.META_APP_SECRET
                or (known_size is not None and known_size > options["max_image_bytes"])
                or (known_mime and known_mime not in {"image/jpeg", "image/png", "image/webp"})):
            _send_image_reply(sender, fallback, profile_name, "image_fallback")
            return
        if not _image_can_reply(sender):
            return
        content, mime = download_whatsapp_attachment(media_id, "image", max_bytes=options["max_image_bytes"],
                                                     timeout_seconds=options["timeout_seconds"])
        if not _image_can_reply(sender):
            return
        observation = inspect_customer_image(content, mime, caption, context, snapshot, options)
        del content
        if not _image_can_reply(sender):
            return
        if observation:
            language = image_language(caption, observation["language"]) if snapshot["global"].get("reply_in_customer_language", True) else "en"
        fallback = options["fallback_si" if language in {"si", "mixed"} else "fallback_en"]
        if not observation or observation["confidence"] == "low" or observation["intent"] == "unclear":
            _send_image_reply(sender, fallback, profile_name, "image_fallback")
            return
        if observation["intent"] in {"human", "sensitive"}:
            _send_image_reply(sender, _image_copy("handover", language), profile_name, "handover")
            if _image_can_reply(sender):
                _set_conversation_mode(sender, "HUMAN")
            return
        if observation["category"] == "bicycle":
            if not _image_match_preference(caption):
                _set_bicycle_workflow(sender, AWAITING_IMAGE_BICYCLE_MATCH, gender=gender, age=age)
                _send_image_reply(sender, _image_copy("same", language), profile_name, "image_bicycle")
            else:
                _set_bicycle_workflow(sender, None)
                request_text = "bicycle" + (f" for a {gender}" if gender else "") + (f" {age} years old" if age else "")
                responded = True
                _reply_to_text_message(sender, message_id, request_text, profile_name, image_reply_language=language)
            return
        query = " ".join(observation["search_terms"]) or observation["category"]
        if observation["category"] in {"other", "unclear"} and not observation["search_terms"]:
            _send_image_reply(sender, fallback, profile_name, "image_fallback")
            return
        maximum = min(max(snapshot["global"]["maximum_products"], 1), 5)
        products = search_products(query, limit=maximum)
        products = [p for p in products if not _product_is_bicycle(p) and has_available_variant([p])][:maximum]
        if not products and query != observation["category"] and observation["category"] not in {"other", "unclear"}:
            products = [p for p in search_products(observation["category"], limit=maximum)
                        if not _product_is_bicycle(p) and has_available_variant([p])][:maximum]
        products = [{**p, "variants": [v for v in p["variants"] if v.get("available")]} for p in products]
        responded = True
        _send_image_reply(sender, _image_copy("options" if products else "none", language), profile_name)
        for product in products:
            if not _image_can_reply(sender):
                return
            product_text = format_product(product)
            if snapshot["global"].get("send_product_images", True):
                product_message_id = _send_product_message(sender, product, product_text)
                _store_conversation_message(sender, "outbound", product_text, customer_name=profile_name, response_kind="image_product", whatsapp_message_id=product_message_id)
            else:
                _send_image_reply(sender, product_text, profile_name, "image_product")
    except Exception:
        # Never include SDK exceptions, URLs, image bytes, caption, phone or OCR.
        logger.warning("Image request could not be completed")
        if options and options["enabled"] and not responded:
            _send_image_reply(sender, options["fallback_si" if language in {"si", "mixed"} else "fallback_en"],
                              profile_name, "image_fallback")


@global_ai_control.automatic_job(lambda: SessionLocal, message_index=2)
def _send_unsupported_reply(sender: str, profile_name: str | None, message_id: str | None = None) -> None:
    sent = _send_text_with_id(sender, UNSUPPORTED_MESSAGE_REPLY)
    logger.info("WhatsApp unsupported-message outbound result=%s", sent)
    _store_conversation_message(
        sender,
        "outbound",
        UNSUPPORTED_MESSAGE_REPLY,
        customer_name=profile_name,
        response_kind="unsupported",
        whatsapp_message_id=_real_message_id(sent),
    )


def _enqueue_ai_reply(tasks, callback, message_id, sender, *args):
    if global_ai_control.message_job(SessionLocal, message_id, sender) is not None:
        tasks.add_task(callback, sender, *args)


# ---------------------- Meta WhatsApp Webhook ----------------------
@app.get("/webhook")
def verify_meta_webhook(
    mode: str | None = Query(default=None, alias="hub.mode"),
    verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    if (
        mode == "subscribe"
        and verify_token == settings.META_VERIFY_TOKEN
        and challenge is not None
    ):
        return Response(content=challenge, media_type="text/plain", status_code=200)
    raise HTTPException(status_code=403, detail="Webhook verification failed")


@app.post("/webhook")
async def receive_meta_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    if settings.META_APP_SECRET:
        supplied_signature = request.headers.get("X-Hub-Signature-256", "")
        expected_signature = "sha256=" + hmac.new(
            settings.META_APP_SECRET.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            logger.warning("Rejected WhatsApp webhook with an invalid signature")
            raise HTTPException(status_code=403, detail="Invalid webhook signature")
    else:
        logger.warning("META_APP_SECRET is not configured; webhook signature was not verified")

    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("Received a Meta webhook request with invalid JSON")
        return {"status": "ok"}

    if not isinstance(payload, dict):
        logger.warning("Ignored WhatsApp webhook whose JSON root is not an object")
        return {"status": "ok"}

    entries = payload.get("entry")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        for change in changes if isinstance(changes, list) else []:
            if not isinstance(change, dict) or change.get("field") not in (None, "messages"):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue

            account_metadata=value.get('metadata') if isinstance(value.get('metadata'),dict) else {}
            referral_account={'waba_id':entry.get('id'),'phone_id':account_metadata.get('phone_number_id')}
            contacts = value.get("contacts")
            profile_names = {
                contact.get("wa_id"): contact.get("profile", {}).get("name")
                for contact in (contacts if isinstance(contacts, list) else [])
                if isinstance(contact, dict) and isinstance(contact.get("profile"), dict)
            }
            deliveries = value.get("statuses", [])
            for delivery in deliveries if isinstance(deliveries, list) else []:
                if not isinstance(delivery, dict):
                    continue
                outbound_id, delivery_status = delivery.get("id"), delivery.get("status")
                if (not isinstance(outbound_id, str)
                        or delivery_status not in {"sent", "delivered", "read", "failed"}):
                    continue
                with SessionLocal() as db:
                    if group_whatsapp_gateway.enabled() and group_whatsapp_gateway.handle_status(db,delivery,account_metadata.get("phone_number_id")):
                        continue
                    # Reminder delivery evidence stays active with send gates OFF.
                    reminder_callback=delivery.get('biz_opaque_callback_data')
                    from payment_reminder_models import PaymentReminderOperation
                    is_payment=(isinstance(reminder_callback,str) and reminder_callback.startswith('payment-reminder:')) or (__import__('sqlalchemy').inspect(db.connection()).has_table('payment_reminder_operations') and db.query(PaymentReminderOperation.id).filter_by(provider_id=outbound_id).first() is not None)
                    if is_payment:
                        if settings.META_APP_SECRET and __import__('sqlalchemy').inspect(db.connection()).has_table('payment_reminder_operations'):
                            import payment_reminder_responses
                            metadata=value.get('metadata') if isinstance(value.get('metadata'),dict) else {}
                            try:reminder_when=datetime.utcfromtimestamp(int(delivery.get('timestamp')))
                            except (TypeError,ValueError,OSError,OverflowError):reminder_when=datetime.utcnow()
                            payment_reminder_responses.delivery(db,outbound_id,delivery_status,reminder_when,reminder_callback,metadata.get('phone_number_id'),entry.get('id'),delivery.get('recipient_id'));db.commit()
                        continue
                    courier_callback=delivery.get('biz_opaque_callback_data')
                    is_courier=(isinstance(courier_callback,str) and courier_callback.startswith('courier:')) or db.query(WhatsAppConversationMessage.id).filter_by(whatsapp_message_id=outbound_id,response_kind='courier_dispatch').first() is not None
                    if is_courier:
                        # Courier evidence has stricter account/recipient binding and
                        # monotonic progression; do not apply generic status writes.
                        if settings.COURIER_DISPATCH_ENABLED and settings.META_APP_SECRET:
                            import courier_service
                            metadata=value.get('metadata') if isinstance(value.get('metadata'),dict) else {}
                            try:courier_when=datetime.utcfromtimestamp(int(delivery.get('timestamp')))
                            except (TypeError,ValueError,OSError,OverflowError):courier_when=datetime.utcnow()
                            try:
                                courier_service.webhook(db,outbound_id,delivery_status,courier_when,delivery.get('errors'),courier_callback,verified=True,phone_id=metadata.get('phone_number_id'),waba_id=entry.get('id'),recipient=delivery.get('recipient_id'))
                                db.commit()
                            except SQLAlchemyError:
                                db.rollback();logger.warning('Courier status persistence unavailable')
                                raise HTTPException(503,'Courier delivery status persistence unavailable') from None
                        continue
                    db.query(WhatsAppConversationMessage).filter_by(
                        whatsapp_message_id=outbound_id
                    ).filter(or_(WhatsAppConversationMessage.response_kind.is_(None),WhatsAppConversationMessage.response_kind!='courier_dispatch')).update({"send_status": delivery_status})
                    import marketing_consent_service
                    marketing_consent_service.delivery(db,outbound_id,delivery_status)
                    import crm_analytics_tracking
                    try:delivery_time=datetime.utcfromtimestamp(int(delivery.get('timestamp')))
                    except (TypeError,ValueError,OSError,OverflowError):delivery_time=datetime.utcnow()
                    crm_analytics_tracking.delivery(db,outbound_id,delivery_status,delivery_time)
                    import media_delivery_status
                    media_delivery = media_delivery_status.record(db, outbound_id, delivery_status, delivery.get('errors'), delivery_time)
                    if media_delivery and media_delivery.status == 'failed':
                        logger.warning('Staff media delivery failed meta_code=%s meta_subcode=%s', media_delivery.error_code, media_delivery.error_subcode)
                    from models import SavedVoiceSend
                    errors = delivery.get("errors")
                    code = errors[0].get("code") if isinstance(errors,list) and errors and isinstance(errors[0],dict) else None
                    code = code if type(code) is int else None
                    updated = db.query(SavedVoiceSend).filter_by(whatsapp_message_id=outbound_id).update({
                        "delivery_status":delivery_status,"delivery_error_code":code})
                    if updated:
                        logger.info("Saved voice delivery status=%s error_code=%s",delivery_status,code)
                        for staff_attempt in db.query(SavedVoiceSend).filter_by(whatsapp_message_id=outbound_id).with_for_update().all():
                            trace=dict(staff_attempt.audio_trace or {})
                            if trace.get('staff_audio_profile')=='variant_c_ordinary':
                                from voice_delivery_errors import errors as safe_delivery_errors
                                trace['delivery']={'status':delivery_status,'errors':safe_delivery_errors(errors)}
                                if delivery_status=='failed':trace['delivery_failure']=trace['delivery']
                                staff_attempt.audio_trace=trace
                    for voice_attempt in db.query(WhatsAppManualSend).filter_by(
                            whatsapp_message_id=outbound_id, message_text="Voice message").all():
                        if voice_attempt.audio_trace:
                            evidence=dict(voice_attempt.audio_trace)
                            evidence["delivery"]={"status":delivery_status,"error_code":code}
                            if evidence.get('staff_audio_profile')=='variant_c_ordinary':
                                from voice_delivery_errors import errors as safe_delivery_errors
                                evidence['delivery']['errors']=safe_delivery_errors(errors)
                                if delivery_status=='failed':evidence['delivery_failure']=evidence['delivery']
                            voice_attempt.audio_trace=evidence
                    from models import VoicePlaybackVariant
                    callback=delivery.get('biz_opaque_callback_data')
                    if isinstance(callback,str) and re.fullmatch(r'exact-control:[0-9a-f]{32}',callback):
                        pending=db.query(VoicePlaybackVariant).filter_by(run_id=callback.split(':',1)[1],variant='P').with_for_update().one_or_none()
                        if (pending and pending.status=='SENDING' and not pending.whatsapp_message_id
                                and (pending.audio_trace or {}).get('exact_byte_control')):
                            pending.whatsapp_message_id=outbound_id
                            db.flush()
                    for diagnostic_variant in db.query(VoicePlaybackVariant).filter_by(whatsapp_message_id=outbound_id).with_for_update().all():
                        diagnostic_variant.delivery_status=delivery_status
                        diagnostic_variant.delivery_error_code=code
                        trace=dict(diagnostic_variant.audio_trace or {})
                        if trace.get('exact_byte_control'):
                            from voice_delivery_errors import errors as safe_delivery_errors
                            event={"status":delivery_status,"errors":safe_delivery_errors(errors)}
                            events=list(trace.get('delivery_events',[]))
                            if event not in events:events.append(event)
                            trace['delivery_events']=events[-16:]
                            if delivery_status=='failed':trace['delivery_failure']=event
                            diagnostic_variant.audio_trace=trace
                    db.commit()
            messages = value.get("messages", [])
            if not isinstance(messages, list):
                continue
            for message in messages:
                if not isinstance(message, dict):
                    continue
                message_id = message.get("id")
                sender = message.get("from")
                message_type = message.get("type")
                if not all(isinstance(item, str) and item for item in (message_id, sender, message_type)):
                    logger.warning("Ignored malformed WhatsApp message object")
                    continue

                if group_whatsapp_gateway.enabled():
                    # SLIS is routed before retail persistence, AI, media or orders.
                    if await run_in_threadpool(group_whatsapp_gateway.handle_inbound,message,account_metadata.get("phone_number_id")):
                        continue
                try:
                    received_at = datetime.utcfromtimestamp(int(message.get("timestamp")))
                except (TypeError, ValueError, OSError, OverflowError):
                    received_at = datetime.utcnow()

                record = ProcessedWhatsAppMessage(
                    message_id=message_id,
                    sender_phone=sender,
                    message_type=message_type,
                    received_at=received_at,
                    processed_at=datetime.utcnow(),
                    ai_reply_generation=global_ai_control.admission(SessionLocal),
                )
                referral_metadata = extract_referral(message)
                reply_id = extract_reply_id(message)
                profile_name = profile_names.get(sender)
                profile_name = profile_name[:255] if isinstance(profile_name, str) else None
                interactive=message.get('interactive')
                button=interactive.get('button_reply') if isinstance(interactive,dict) and interactive.get('type')=='button_reply' else None
                reply_type=interactive.get('type') if isinstance(interactive,dict) else None
                question_reply=interactive.get(reply_type) if isinstance(reply_type,str) and reply_type in {'button_reply','list_reply'} else None
                if message_type=='interactive' and isinstance(interactive,dict) and interactive.get('type')=='nfm_reply':
                    if len(message_id)>255 or len(sender)>50:continue
                    if not settings.META_APP_SECRET:raise HTTPException(503,'Secure Flow replies require signature verification')
                    metadata=value.get('metadata') if isinstance(value.get('metadata'),dict) else {}
                    if metadata.get('phone_number_id')!=settings.META_WHATSAPP_PHONE_NUMBER_ID:continue
                    nfm=interactive.get('nfm_reply');nfm=nfm if isinstance(nfm,dict) else {}
                    result=_store_conversation_message(sender,'inbound','Payment Flow response',customer_name=profile_name,whatsapp_message_id=message_id,reply_to_whatsapp_message_id=reply_id,response_kind='payment_flow_reply',created_at=received_at,processed_record=record,payment_flow_data={'response_json':nfm.get('response_json'),'phone_id':metadata.get('phone_number_id'),'waba_id':entry.get('id'),'verified':True})
                    if result=='failed':raise HTTPException(503,'Payment Flow response persistence unavailable')
                    continue
                # Carousel quick replies may be delivered as the top-level
                # button/payload callback rather than interactive.button_reply.
                # Reserve this alternate format for our opaque bicycle tokens.
                if message_type=='button':
                    quick=message.get('button')
                    payload=quick.get('payload') if isinstance(quick,dict) else None
                    if isinstance(payload,str) and re.fullmatch(r'ppb:[0-9a-f]{32}:[0-9]{1,2}',payload):
                        if not settings.META_APP_SECRET:
                            raise HTTPException(503,'Secure carousel replies require webhook signature verification')
                        title=quick.get('text')
                        if not isinstance(title,str) or not 1<=len(title)<=100:continue
                        result=_store_conversation_message(sender,'inbound',title,customer_name=profile_name,
                            whatsapp_message_id=message_id,reply_to_whatsapp_message_id=reply_id,
                            response_kind='question_card_reply',created_at=received_at,processed_record=record,question_button_id=payload)
                        if result=='failed':raise HTTPException(503,'Carousel response registration unavailable')
                        continue
                if message_type=='interactive' and isinstance(question_reply,dict) and isinstance(question_reply.get('id'),str) and question_reply['id'].startswith(('ppq:','ppb:')):
                    if not settings.META_APP_SECRET:
                        raise HTTPException(503,'Secure question replies require webhook signature verification')
                    title=question_reply.get('title')
                    if not isinstance(title,str) or not 1<=len(title)<=100 or len(question_reply['id'])>200:continue
                    result=_store_conversation_message(sender,'inbound',title,customer_name=profile_name,
                        whatsapp_message_id=message_id,reply_to_whatsapp_message_id=reply_id,
                        response_kind='question_list' if reply_type=='list_reply' else 'question_reply',created_at=received_at,processed_record=record,question_button_id=question_reply['id'])
                    if result=='failed':raise HTTPException(503,'Customer question response registration unavailable')
                    continue
                if message_type=='interactive' and isinstance(button,dict) and isinstance(button.get('id'),str) and button['id'].startswith('ppmc:'):
                    if not settings.META_APP_SECRET:
                        raise HTTPException(503,'Secure consent button processing requires webhook signature verification')
                    title=button.get('title')
                    if not isinstance(title,str) or not title or len(title)>100 or len(button['id'])>200:
                        continue
                    result=_store_conversation_message(sender,'inbound',title,customer_name=profile_name,
                        whatsapp_message_id=message_id,reply_to_whatsapp_message_id=reply_id,
                        response_kind='consent_button',created_at=received_at,processed_record=record,consent_button_id=button['id'])
                    if result=='failed':raise HTTPException(503,'Consent response registration unavailable')
                    continue
                if message_type in INCOMING_MEDIA_TYPES:
                    metadata = _incoming_media_metadata(message)
                    # Keep audio's legacy fields for the existing authenticated
                    # playback path; other media never enters that audio path.
                    is_audio = message_type == "audio"
                    with private_image_processing() if message_type == "image" or "referral" in message else nullcontext():
                        result = _store_conversation_message(
                            sender, "inbound", "Voice message" if is_audio else f"{message_type.title()} message",
                            customer_name=profile_name, whatsapp_message_id=message_id,
                            response_kind="customer_audio" if is_audio else "customer_media",
                            media_id=metadata["media_id"] if is_audio and metadata else None,
                            media_mime_type=metadata.get("mime_type") if is_audio and metadata else None,
                            created_at=received_at, attachment_metadata=metadata,
                            referral_metadata=referral_metadata, referral_account=referral_account, reply_to_whatsapp_message_id=reply_id, processed_record=record,
                        )
                    if result == "failed":
                        raise HTTPException(status_code=503, detail="Media metadata registration unavailable")
                    if result in {"duplicate", "stored_delivery"}:
                        continue
                    with SessionLocal() as db:
                        conversation = _conversation_for_phone(db, sender)
                        human_owned = bool(conversation and conversation.mode == "HUMAN")
                    if not human_owned:
                        if message_type == "image":
                            _enqueue_ai_reply(background_tasks, _reply_to_image_message, message_id, sender, message_id, profile_name)
                        else:
                            _enqueue_ai_reply(background_tasks, _send_unsupported_reply, message_id, sender, profile_name, message_id)
                    continue
                text_body = None
                if message_type == "text" and isinstance(message.get("text"), dict):
                    text_body = message["text"].get("body")
                cleaned_body = text_body.strip()[:2_000] if isinstance(text_body, str) else ""
                if (message_type == "text" and cleaned_body) or referral_metadata is not None:
                    with private_image_processing() if "referral" in message else nullcontext():
                        result = _store_conversation_message(
                            sender, "inbound", cleaned_body or f"{message_type.title()} message",
                            customer_name=profile_name, whatsapp_message_id=message_id,
                            created_at=received_at, referral_metadata=referral_metadata, referral_account=referral_account,
                            reply_to_whatsapp_message_id=reply_id, processed_record=record,
                        )
                    if result in {"duplicate", "stored_delivery"}:
                        continue
                    if result == "failed":
                        raise HTTPException(status_code=503, detail="Message registration unavailable")
                else:
                    # Preserve receipt-only handling for empty/malformed text
                    # and unsupported message types without usable referrals.
                    with SessionLocal() as db:
                        try:
                            db.add(record)
                            db.commit()
                        except IntegrityError:
                            db.rollback()
                            continue
                        except SQLAlchemyError:
                            db.rollback()
                            logger.error("Could not record WhatsApp message")
                            raise HTTPException(status_code=503, detail="Message registration unavailable") from None
                context_message_id = reply_id
                logger.info("WhatsApp inbound message processed")
                if message_type == "text" and isinstance(text_body, str):
                    if not cleaned_body:
                        logger.info("Ignored empty WhatsApp text message message_id=%s", message_id)
                        continue
                    _enqueue_ai_reply(
                        background_tasks, _reply_to_text_message, message_id,
                        sender,
                        message_id,
                        cleaned_body,
                        profile_name,
                        context_message_id,
                    )
                elif message_type in {
                    "location", "contacts", "reaction", "interactive",
                }:
                    with SessionLocal() as db:
                        conversation = _conversation_for_phone(db, sender)
                        human_owned = bool(conversation and conversation.mode == "HUMAN")
                    if not human_owned:
                        _enqueue_ai_reply(background_tasks, _send_unsupported_reply, message_id, sender, profile_name, message_id)

    return {"status": "ok"}


def _generate_lead_no(db: Session, dt: date | None = None) -> str:
    dt = dt or date.today()
    year = dt.year
    prefix = f"LD-{year}-"
    latest = (
        db.query(Lead)
        .filter(Lead.lead_no.like(f"{prefix}%"))
        .order_by(Lead.id.desc())
        .first()
    )
    if latest and latest.lead_no:
        try:
            seq = int(latest.lead_no.split("-")[-1]) + 1
        except ValueError:
            seq = 1
    else:
        seq = 1
    return f"{prefix}{seq:05d}"


def _is_safe_next(next_url: str) -> bool:
    try:
        u = urlparse(next_url)
        return (not u.netloc) and next_url.startswith("/") and not next_url.startswith('//') and '\\' not in next_url
    except Exception:
        return False

def require_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    if uid:
        user = db.get(User, uid)
        if user and user.is_active and request.session.get('auth_version',0)==(user.session_version or 0):
            staff_access.enforce(user,request.url.path)
            conversation_access.enforce_path(db,user,request.url.path,request.query_params,request.method)
            from external_sales_access import enforce_path as enforce_external_path
            enforce_external_path(db,user,request.url.path)
            request.state.current_user=user
            return user
        request.session.clear()
    raise HTTPException(
        status_code=303,
        headers={"Location": f"{LOGIN_PATH}?next={quote(request.url.path)}"}
    )


SALES_ORDER_PERMISSIONS = {
    "ADMIN": {"create", "edit", "transition", "approve_discount", "verify_payment", "sync_shopify_payment", "fulfill_operate", "fulfill_admin",
              "record_payment_claim", "dispatch", "cancel", "refund", "post_accounting", "sync_shopify"},
    "SALES_MANAGER": {"create", "edit", "transition", "approve_discount", "fulfill_operate",
                      "record_payment_claim", "dispatch", "cancel"},
    "SALES_AGENT": {"create", "edit", "record_payment_claim"},
    "STAFF": set(),
}
SHOPIFY_SYNC_LABELS = {"NOT_SYNCED": "Not Synced", "SYNCING": "Syncing", "SYNCED": "Synced",
                       "SYNC_FAILED": "Failed", "RECONCILIATION_REQUIRED": "Needs Reconciliation"}


def _require_sales_orders_enabled() -> None:
    if not settings.SALES_ORDERS_ENABLED:
        raise HTTPException(status_code=404, detail="Sales Orders is disabled")


def _require_sales_permission(user: User, permission: str) -> None:
    if permission not in staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS):
        raise HTTPException(status_code=403, detail="You are not authorized for this sales-order action")


def _csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not isinstance(token, str) or len(token) < 32:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def _require_csrf(request: Request) -> None:
    supplied = request.headers.get("X-CSRF-Token", "")
    expected = request.session.get("csrf_token", "")
    if not supplied or not expected or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def _sales_payload_has_discount(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    values = [payload.get("order_discount", 0)]
    values.extend(line.get("discount_amount", 0) for line in payload.get("lines", [])
                  if isinstance(line, dict))
    try:
        return any(Decimal(str(value or 0)) != 0 for value in values)
    except Exception:
        return True


def _bot_page_context(request: Request, db: Session, active: str, **extra) -> dict:
    config = ensure_configuration(db)
    draft, _ = get_snapshot(db, draft=True)
    live, version = get_snapshot(db)
    draft["vision"] = vision_settings(draft)
    live["vision"] = vision_settings(live)
    draft.setdefault("guided_flows", [])
    live.setdefault("guided_flows", [])
    draft.setdefault("ad_replies", [])
    live.setdefault("ad_replies", [])
    if active in {"catalog", "policies", "faqs"}:
        product_entries = [entry for bucket in ("knowledge", "policies", "faqs")
                           for entry in draft.get(bucket, [])
                           if entry.get("scope") == "PRODUCT" and entry.get("scope_reference")]
        try:
            current_products = resolve_products_for_management(
                [str(entry["scope_reference"]) for entry in product_entries])
        except ShopifyCatalogError:
            logger.warning("Could not refresh saved product titles for Bot Management")
            current_products = {}
        for entry in product_entries:
            current = current_products.get(str(entry["scope_reference"]))
            if current and current.get("title"):
                entry["scope_reference_title"] = current["title"]
    errors, warnings = validate_snapshot(draft)
    versions = db.query(BotConfigurationVersion).order_by(
        BotConfigurationVersion.version.desc()).limit(20).all()
    audits = db.query(BotAuditEvent).order_by(BotAuditEvent.created_at.desc()).limit(10).all()
    cached_collections = db.query(ShopifyCollectionReference).filter_by(active=True).order_by(
        ShopifyCollectionReference.title).all()
    last_refresh = db.query(func.max(ShopifyCollectionReference.refreshed_at)).scalar()
    context = {
        "request": request, "page_title": "AI Bot Management", "active": active,
        "config": config, "draft": draft, "live": live, "version": version,
        "global_ai": global_ai_control.display_state(db), "global_ai_csrf": _csrf_token(request),
        "errors": errors, "warnings": warnings, "versions": versions, "audits": audits,
        "guardrails": HARD_GUARDRAILS, "collection_options": cached_collections,
        "last_shopify_refresh": last_refresh,
        "suggested_change_summary": draft_change_summary(config.published_snapshot or {}, config.draft_snapshot or {}),
        "simulation_csrf_token": _csrf_token(request) if active == "test" else None,
    }
    if active == "ads":
        from ad_campaign_service import EXAMPLE
        selected = request.query_params.get("ad_id", "")
        context["ad_editor"] = next((rule for rule in draft["ad_replies"] if rule.get("source_id") == selected), dict(EXAMPLE))
        context["ad_csrf"] = _csrf_token(request)
    context.update(extra)
    return context

# ---------------------- Startup ----------------------
@app.on_event("startup")
def startup():
    inspector = inspect(engine)
    if not inspector.has_table("users"):
        Base.metadata.create_all(bind=engine)
    else:
        Base.metadata.create_all(bind=engine)

    upgrade_database()
    import build_info
    voice_trace.record("runtime", {**build_info.runtime(),"normalization_version":NORMALIZATION_VERSION,
        "process_instance":voice_trace.INSTANCE})

    ensure_item_sku_column()
    ensure_whatsapp_inbox_columns()
    init_db()

    with SessionLocal() as db:
        crm_auth_security.ensure_admin(db, settings.ADMIN_PASSWORD, production=production_environment())

    _start_customer_question_worker()
    _start_staff_notification_worker()
    _start_collection_queue_worker()


def ensure_item_sku_column():
    inspector = inspect(engine)
    item_columns = {col["name"] for col in inspector.get_columns("items")}

    if "sku" not in item_columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE items ADD COLUMN sku VARCHAR"))

    with SessionLocal() as db:
        existing_skus = {
            sku for (sku,) in db.query(Item.sku).filter(Item.sku.isnot(None), Item.sku != "").all()
        }
        missing_items = (
            db.query(Item)
            .filter(Item.sku.is_(None) | (Item.sku == ""))
            .order_by(Item.id)
            .all()
        )

        for item in missing_items:
            base_sku = f"ITEM-{item.id:04d}"
            candidate = base_sku
            suffix = 1
            while candidate in existing_skus:
                suffix += 1
                candidate = f"{base_sku}-{suffix}"
            item.sku = candidate
            existing_skus.add(candidate)

        if missing_items:
            db.commit()

    if settings.DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_items_sku ON items (sku)"))


def ensure_whatsapp_inbox_columns():
    """Backward-compatible additions for installations managed by create_all."""
    inspector = inspect(engine)
    if not inspector.has_table("whatsapp_conversation_messages"):
        return
    columns = {column["name"] for column in inspector.get_columns("whatsapp_conversation_messages")}
    statements = []
    if "send_status" not in columns:
        statements.append("ALTER TABLE whatsapp_conversation_messages ADD COLUMN send_status VARCHAR(20)")
    if "sent_by" not in columns:
        statements.append("ALTER TABLE whatsapp_conversation_messages ADD COLUMN sent_by VARCHAR(100)")
    if "media_id" not in columns:
        statements.append("ALTER TABLE whatsapp_conversation_messages ADD COLUMN media_id VARCHAR(255)")
    if "media_mime_type" not in columns:
        statements.append("ALTER TABLE whatsapp_conversation_messages ADD COLUMN media_mime_type VARCHAR(100)")
    if "media_duration_seconds" not in columns:
        statements.append("ALTER TABLE whatsapp_conversation_messages ADD COLUMN media_duration_seconds FLOAT")
    for name, sql_type in (
        ("shopify_product_reference", "VARCHAR(255)"),
        ("shopify_variant_reference", "VARCHAR(255)"),
        ("product_handle", "VARCHAR(255)"), ("product_title", "VARCHAR(500)"),
        ("variant_title", "VARCHAR(500)"), ("product_sku", "VARCHAR(255)"),
        ("product_price", "NUMERIC(14, 2)"), ("product_currency", "VARCHAR(8)"),
        ("product_image_url", "TEXT"), ("product_url", "TEXT"),
    ):
        if name not in columns:
            statements.append(f"ALTER TABLE whatsapp_conversation_messages ADD COLUMN {name} {sql_type}")
    conversation_columns = {
        column["name"] for column in inspector.get_columns("whatsapp_conversations")
    } if inspector.has_table("whatsapp_conversations") else set()
    for name, sql_type in (
        ("active_product_category", "VARCHAR(50)"),
        ("workflow_state", "VARCHAR(50)"),
        ("bicycle_gender", "VARCHAR(10)"),
        ("bicycle_age", "INTEGER"),
        ("bicycle_size", "INTEGER"),
    ):
        if name not in conversation_columns:
            statements.append(f"ALTER TABLE whatsapp_conversations ADD COLUMN {name} {sql_type}")
    if statements:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

# ---------------------- Auth Routes ----------------------
@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str | None = "/"):
    return templates.TemplateResponse("login.html", {"request": request, "next": next})

@app.post("/login")
def login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/dashboard"),
    db: Session = Depends(get_db),
):
    request.session.clear()
    # Validate redirect targets on both success and error.
    if not _is_safe_next(next):
        next = "/"
    user = db.query(User).filter(User.username == username).first() if len(username) <= 100 else None
    user_id = user.id if user else None
    retry_after = crm_auth_security.reserve_login_attempt(db, user_id)
    if retry_after:
        return templates.TemplateResponse(
            "login.html", {"request": request, "next": next, "login_throttled": True},
            status_code=429, headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )
    if crm_auth_security.verify_login_password(user, password):
        # Capture the credential's session version before subsequent commits.
        # A concurrent password reset must not authenticate an old password
        # into a session carrying the new version.
        auth_version = user.session_version or 0
        authenticated_username = user.username
        crm_auth_security.clear_login_attempts(db, user_id)
        from staff_notification_routes import revoke_browser
        revoke_browser(db, request)
        request.session["uid"] = user_id
        request.session['auth_version'] = auth_version
        request.session["user"] = {"username": authenticated_username}
        next=staff_access.login_destination(user,next)
        return RedirectResponse(next, status_code=303)
    return RedirectResponse(f"{LOGIN_PATH}?error=Invalid&next={quote(next)}", status_code=303)

@app.get("/logout")
def logout(request: Request):
    from staff_notification_routes import revoke_browser
    with SessionLocal() as db:
        revoke_browser(db, request)
    request.session.clear()
    return RedirectResponse(LOGIN_PATH, status_code=303)

# ---------------------- Protected Pages ----------------------
@app.get("/", response_class=HTMLResponse)
def root(request: Request,user: User=Depends(require_user)):
    return RedirectResponse(staff_access.landing(user),status_code=303)

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    today = datetime.now(ZoneInfo('Asia/Colombo')).date()
    start_month = today.replace(day=1)

    # Journal-backed net movements include debit balances in POS contra-revenue.
    totals = income_statement_totals(db, start_month, today)
    revenue = totals["total_income"]
    expenses = totals["total_expenses"]
    profit = totals["net_profit"]

    cash_acc = db.query(Account).filter(Account.name.in_(["Cash on Hand", "Bank - Current Account"])).all()
    cash_balance = 0.0
    for acc in cash_acc:
        dr = db.query(func.coalesce(func.sum(JournalLine.debit), 0)).filter(JournalLine.account_id == acc.id).scalar() or 0
        cr = db.query(func.coalesce(func.sum(JournalLine.credit), 0)).filter(JournalLine.account_id == acc.id).scalar() or 0
        cash_balance += float(dr) - float(cr)

    return templates.TemplateResponse("dashboard.html", {
        "request": request, "currency": settings.CURRENCY,
        "revenue": revenue, "expenses": expenses, "profit": profit,
        "cash_balance": cash_balance
    })

@app.get("/accounts", response_class=HTMLResponse)
def list_accounts(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    accounts = db.query(Account).order_by(Account.code).all()
    return templates.TemplateResponse("accounts.html", {"request": request, "accounts": accounts})

@app.post("/accounts")
def create_account(
    code: str = Form(...),
    name: str = Form(...),
    type: str = Form(...),
    subtype: str = Form(""),
    description: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user)
):
    acc = Account(
        code=code.strip(),
        name=name.strip(),
        type=type.strip().upper(),
        subtype=subtype.strip(),
        description=description.strip()
    )
    db.add(acc)
    db.commit()
    return RedirectResponse("/accounts", status_code=303)

# ---------------------- Customers ----------------------
@app.get("/customers", response_class=HTMLResponse)
def list_customers(request: Request, q:str='',offset:int=0, db: Session = Depends(get_db), user: User = Depends(require_user)):
    if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer management access required')
    if offset<0 or offset>100000:raise HTTPException(422,'Invalid customer page')
    return templates.TemplateResponse('customer_lifecycle.html',{'request':request,'user':user,'page_title':'Customer Management','csrf_token':_csrf_token(request),'workspace_default':'customers','initial_q':q,'initial_page':offset//20+1},headers={'Cache-Control':'private, no-store'})

@app.post('/customers')
def create_customer(request:Request,name:str=Form(...),email:str=Form(''),phone:str=Form(''),csrf_token:str=Form(''),registration_key:str=Form(''),db:Session=Depends(get_db),user:User=Depends(require_user)):
    if not staff_access.allowed(user,'customers'):raise HTTPException(403,'Customer management access required')
    if not csrf_token or not hmac.compare_digest(csrf_token,request.session.get('csrf_token','')):raise HTTPException(403,'Invalid CSRF token')
    import customer_registration as registration
    try:registration.register(db,user,name,phone,'CUSTOMER_MANAGEMENT',registration_key,email)
    except HTTPException as exc:
        if exc.status_code==409:db.commit()
        raise
    db.commit();return RedirectResponse('/customers',status_code=303)

@app.post('/customers/{cust_id}/delete')
def delete_customer(cust_id:int,request:Request,csrf_token:str=Form(''),db:Session=Depends(get_db),user:User=Depends(require_user)):
    if user.role!='ADMIN':raise HTTPException(403,'Administrator review required')
    if not csrf_token or not hmac.compare_digest(csrf_token,request.session.get('csrf_token','')):raise HTTPException(403,'Invalid CSRF token')
    # Operational identities are retained; deletion is not a substitute for review.
    raise HTTPException(409,'Customer identities and history are preserved. Use authorized identity review instead of deletion.')

# ---------------------- Suppliers ----------------------
@app.get("/suppliers", response_class=HTMLResponse)
def list_suppliers(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    suppliers = db.query(Supplier).order_by(Supplier.name).all()
    return templates.TemplateResponse("suppliers.html", {"request": request, "suppliers": suppliers})

@app.post("/suppliers")
def create_supplier(name: str = Form(...), email: str = Form(""), phone: str = Form(""), db: Session = Depends(get_db), user: User = Depends(require_user)):
    s = Supplier(name=name.strip(), email=email.strip(), phone=phone.strip())
    db.add(s)
    db.commit()
    return RedirectResponse("/suppliers", status_code=303)

@app.post("/suppliers/{sup_id}/delete")
def delete_supplier(sup_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    s = db.get(Supplier, sup_id)
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found")
    from purchasing_models import PurchaseRecord
    if db.query(PurchaseRecord).filter_by(supplier_id=sup_id).first():
        raise HTTPException(409,"Supplier has purchasing history; archive it in Purchasing instead")
    db.delete(s)
    db.commit()
    return RedirectResponse("/suppliers", status_code=303)

# ---------------------- Items ----------------------
@app.get("/items", response_class=HTMLResponse)
def list_items(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    items = db.query(Item).order_by(Item.sku, Item.name).all()
    return templates.TemplateResponse("items.html", {"request": request, "items": items})

@app.post("/items")
def create_item(
    name: str = Form(...),
    sku: str = Form(...),
    unit: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    i = Item(name=name.strip(), sku=sku.strip(), unit=unit.strip())
    db.add(i)
    db.commit()
    return RedirectResponse("/items", status_code=303)

@app.post("/items/{item_id}/delete")
def delete_item(item_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    i = db.get(Item, item_id)
    if not i:
        raise HTTPException(status_code=404, detail="Item not found")
    db.delete(i)
    db.commit()
    return RedirectResponse("/items", status_code=303)


# ---------------------- CRM ----------------------
PAYMENT_REQUIRED_STATUS = OrderIntentStatus.READY_FOR_PAYMENT_HANDOVER.value


def _payment_required_phones(db: Session) -> set[str]:
    return {
        _normalize_whatsapp_phone(phone) for (phone,) in db.query(
            WhatsAppOrderIntent.customer_whatsapp_phone
        ).filter(WhatsAppOrderIntent.status == PAYMENT_REQUIRED_STATUS).distinct().all()
    }


def _inbox_utc_timestamp(value: datetime | None) -> str | None:
    """Legacy naive database timestamps represent UTC, never browser local time."""
    if value is None:
        return None
    aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    return aware.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _inbox_lead_status(lead) -> dict:
    if lead is None:return {"lead_id":None,"lead_status":None,"lead_status_label":"Not organized"}
    value=lead.status
    return {"lead_id":lead.id,"lead_status":value,
            "lead_status_label":LEAD_STATUS_LABELS.get(value,value.replace("_"," ") if value else "Status not set")}


def _conversation_payload(db: Session, conversation: WhatsAppConversation,
                          payment_phones: set[str] | None = None,
                          latest_messages: dict[str, WhatsAppConversationMessage] | None = None,
                          linked_leads: dict | None = None, owner_users: dict | None = None, manual_marks: dict | None = None) -> dict:
    latest = (latest_messages or {}).get(conversation.phone_number)
    if latest_messages is None:
        latest = db.query(WhatsAppConversationMessage).filter(
            WhatsAppConversationMessage.phone_number == conversation.phone_number
        ).order_by(WhatsAppConversationMessage.created_at.desc()).first()
    payment_phones = payment_phones if payment_phones is not None else _payment_required_phones(db)
    linked=(linked_leads.get(conversation.id) if linked_leads is not None else
            db.query(Lead.id,Lead.status).filter_by(whatsapp_conversation_id=conversation.id).one_or_none())
    return {
        **_inbox_lead_status(linked),
        "manual_unread": (manual_marks if manual_marks is not None else manual_unread.snapshots(db,[conversation.id])).get(conversation.id,[]),
        "id": conversation.id,
        'owner':conversation_access.owner_data(db,conversation,owner_users),
        'assignment_version':conversation.assignment_version,
        **(conversation_access.permissions(db,db.info['inbox_user'],conversation) if db.info.get('inbox_user') else {}),
        "phone_number": conversation.phone_number,
        "customer_name": conversation.customer_name or "WhatsApp customer",
        "mode": conversation.mode,
        "unread_count": conversation.unread_count or 0,
        "last_message_at": _inbox_utc_timestamp(conversation.last_message_at),
        "latest_message": latest.message_text[:120] if latest else "",
        "payment_required": conversation.phone_number in payment_phones,
    }


@app.get("/crm/whatsapp", response_class=HTMLResponse)
def whatsapp_inbox(request: Request, conversation: int | None = None, edit_order: int | None = None,
                   db: Session = Depends(get_db), user: User = Depends(require_user)):
    _csrf_token(request)  # Persist the session token before inbox polling begins.
    unread = conversation_access.unread(db,user)
    return templates.TemplateResponse("whatsapp_inbox.html", {
        "request": request, "history_flags": history_flags(), "initial_conversation_id": conversation, "unread_whatsapp": unread,
        "page_title": "WhatsApp Inbox", "user": user, "edit_order_id": edit_order,
        'assignment_csrf':_csrf_token(request),
        'inbox_filter_statuses':[(value,LEAD_STATUS_LABELS.get(value,value.replace('_',' '))) for value in LEAD_STATUSES],
        "global_ai": global_ai_control.display_state(db),
        "sales_orders_enabled": settings.SALES_ORDERS_ENABLED,
        "can_create_sales_order": settings.SALES_ORDERS_ENABLED and
            "create" in staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS),
        "can_approve_sales_discount": "approve_discount" in
            staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS),
    }, headers={"Cache-Control": "private, no-store"})


@app.get("/crm/whatsapp/api/conversations")
def whatsapp_conversations(response: Response, search: str = "", filter: str = "all", limit: int = 50,
                           mailbox: str | None = None, reply_queue: str = "all", offset: int = Query(0,ge=0),
                           marked_unread: bool = False, unread: bool = False, mode: str | None = None, payment_required: bool = False,
                           owner_id: int | None = Query(None,ge=1), lead_status: str | None = None,
                           db: Session = Depends(get_db), user: User = Depends(require_user)):
    response.headers["Cache-Control"] = "private, no-store"
    query = conversation_access.scope(db.query(WhatsAppConversation),user)
    mailbox=mailbox or ('all' if user.role=='ADMIN' else 'mine')
    if mailbox not in {'mine','shared','unassigned','all','accessible'}:raise HTTPException(422,'Choose Mine, Shared with me, Unassigned or All')
    if user.role!='ADMIN' and mailbox not in {'mine','shared','accessible'}:raise HTTPException(403,'Staff can only access their assigned or explicitly shared inbox')
    if mailbox=='mine':query=query.filter(WhatsAppConversation.assigned_to_user_id==user.id)
    elif mailbox=='shared':
        from models import ConversationShare
        query=query.filter(ConversationShare.__table__.select().with_only_columns(ConversationShare.id).where(conversation_access.shared(user)).exists(),or_(WhatsAppConversation.assigned_to_user_id.is_(None),WhatsAppConversation.assigned_to_user_id!=user.id))
    elif mailbox=='unassigned':query=query.filter(WhatsAppConversation.assigned_to_user_id.is_(None))
    if owner_id is not None:
        if user.role!='ADMIN':raise HTTPException(403,'Only administrators can filter by assigned staff')
        target=db.get(User,owner_id)
        if not target or not target.is_active or target.role not in {'ADMIN','STAFF','SALES_AGENT','SALES_MANAGER'} or not staff_access.allowed(target,'whatsapp'):
            raise HTTPException(422,'Choose an active account with WhatsApp Inbox access')
        query=query.filter(WhatsAppConversation.assigned_to_user_id==owner_id)
    if lead_status is not None:
        if lead_status=='UNORGANIZED':
            query=query.filter(~db.query(Lead.id).filter(Lead.whatsapp_conversation_id==WhatsAppConversation.id).exists())
        elif lead_status in LEAD_STATUSES:
            query=query.filter(db.query(Lead.id).filter(Lead.whatsapp_conversation_id==WhatsAppConversation.id,Lead.status==lead_status).exists())
        else:raise HTTPException(422,'Choose an existing lead status or Unorganized')
    if mode is not None:
        if mode not in {'AI','HUMAN'}:raise HTTPException(422,'Choose AI or HUMAN mode')
        query=query.filter(WhatsAppConversation.mode==mode)
    if marked_unread:
        from models import ConversationManualUnread
        query=query.filter(db.query(ConversationManualUnread.conversation_id).filter(ConversationManualUnread.conversation_id==WhatsAppConversation.id).exists())
    if unread:query=query.filter(WhatsAppConversation.unread_count>0)
    term = search.strip()
    if term:
        name_match = WhatsAppConversation.customer_name.ilike(f"%{term}%")
        phone_term = _normalize_whatsapp_phone(term)
        query = query.filter(or_(name_match, WhatsAppConversation.phone_number.ilike(f"%{phone_term}%"))
                             if phone_term else name_match)
    payment_phones = _payment_required_phones(db)
    if payment_required:query=query.filter(WhatsAppConversation.phone_number.in_(payment_phones or {"__none__"}))
    value = filter.casefold()
    if value == "unread":
        query = query.filter(WhatsAppConversation.unread_count > 0)
    elif value in {"ai", "human"}:
        query = query.filter(WhatsAppConversation.mode == value.upper())
    elif value == "payment":
        query = query.filter(WhatsAppConversation.phone_number.in_(payment_phones or {"__none__"}))
    if reply_queue not in {'all','needs_reply','waiting_customer','follow_up_later','followups_due','resolved','window_expired'}:
        raise HTTPException(422,'Choose All replies, Needs our reply or Waiting for customer')
    from models import ConversationWorkState as Work
    import conversation_work_service
    pending, outgoing = inbox_reply_queue.summary(db)
    query = query.outerjoin(Work,Work.conversation_id==WhatsAppConversation.id).outerjoin(pending,pending.c.phone == WhatsAppConversation.phone_number).outerjoin(
        outgoing,outgoing.c.phone == WhatsAppConversation.phone_number)
    if reply_queue == 'needs_reply':query = query.filter(pending.c.waiting_since.isnot(None))
    elif reply_queue == 'waiting_customer':query = query.filter(pending.c.waiting_since.is_(None),outgoing.c.replies > 0,or_(Work.status.is_(None),Work.status=='NEEDS_REPLY'))
    elif reply_queue == 'follow_up_later':query=query.filter(Work.status=='FOLLOW_UP_LATER')
    elif reply_queue == 'followups_due':query=query.filter(Work.status=='FOLLOW_UP_LATER',Work.due_at<=datetime.utcnow())
    elif reply_queue == 'resolved':query=query.filter(Work.status=='RESOLVED')
    elif reply_queue == 'window_expired':
        latest_inbound=db.query(func.max(WhatsAppConversationMessage.created_at)).filter(WhatsAppConversationMessage.phone_number==WhatsAppConversation.phone_number,WhatsAppConversationMessage.direction=='inbound').correlate(WhatsAppConversation).scalar_subquery()
        latest=func.coalesce(WhatsAppConversation.last_customer_message_at,latest_inbound)
        query=query.filter(or_(latest.is_(None),latest<=datetime.utcnow()-timedelta(hours=24),latest>datetime.utcnow()))
    page_size=min(max(limit,1),100)
    queue_rows = query.add_columns(pending.c.waiting_since,outgoing.c.replies).order_by(
        *([pending.c.waiting_since.desc()] if reply_queue == 'needs_reply' else []),
        WhatsAppConversation.last_message_at.desc(), WhatsAppConversation.id.desc()).limit(
        page_size+1
    ).offset(offset).all()
    has_more=len(queue_rows)>page_size
    queue_rows=queue_rows[:page_size]
    rows = [row[0] for row in queue_rows]
    queue_payloads = {row.id:inbox_reply_queue.payload(since,replies) for row,since,replies in queue_rows}
    phones = [row.phone_number for row in rows]
    recent_messages = db.query(WhatsAppConversationMessage).filter(
        WhatsAppConversationMessage.phone_number.in_(phones or {"__none__"})
    ).order_by(WhatsAppConversationMessage.created_at.desc()).limit(1000).all()
    latest_messages = {}
    for message in recent_messages:
        latest_messages.setdefault(message.phone_number, message)
    unread_total = conversation_access.unread(db,user)
    manual_marks=manual_unread.snapshots(db,[row.id for row in rows])
    work_states=conversation_work_service.snapshots(db,rows)
    owner_users=conversation_access.owners(db,rows)
    import customer_lifecycle_views
    lifecycle_summaries=customer_lifecycle_views.summaries(db,rows)
    linked_leads={row.whatsapp_conversation_id:row for row in db.query(Lead.id,Lead.status,Lead.whatsapp_conversation_id).filter(Lead.whatsapp_conversation_id.in_([item.id for item in rows] or [-1])).all()}
    return {"conversations": [{**_conversation_payload(db, row, payment_phones, latest_messages, linked_leads,owner_users,manual_marks), **queue_payloads[row.id],"work":work_states[row.id],**lifecycle_summaries.get(row.id,{})} for row in rows],
            "unread_total": unread_total,"has_more":has_more,"next_offset":offset+len(rows) if has_more else None}


def _get_conversation(db: Session, conversation_id: int) -> WhatsAppConversation:
    if db.info.get('inbox_user') is not None:return conversation_access.require_visible(db,db.info['inbox_user'],conversation_id)
    conversation = db.get(WhatsAppConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


def _referral_preview_tag(url: str) -> str:
    # A stable cache-buster, not authorization. Never return the stored CDN URL.
    return hmac.new(settings.SECRET_KEY.encode(), url.encode(), hashlib.sha256).hexdigest()[:24]


@app.get("/crm/whatsapp/api/conversations/{conversation_id}/details")
def whatsapp_conversation_details(conversation_id: int, response: Response,
                                  db: Session = Depends(get_db), user: User = Depends(require_user)):
    from learning_routes import authorize
    from conversation_details_service import conversation_details
    authorize(user)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return {"conversation": conversation_details(db, _get_conversation(db, conversation_id))}


@app.get('/crm/whatsapp/api/conversations/{conversation_id}/customer-panel')
def whatsapp_customer_panel(conversation_id:int,response:Response,db:Session=Depends(get_db),user:User=Depends(require_user)):
    import inbox_customer_panel
    response.headers['Cache-Control']='private, no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return {'viewer_id':user.id,**inbox_customer_panel.snapshot(db,user,conversation_access.require_visible(db,user,conversation_id))}


@app.get("/crm/whatsapp/api/conversations/{conversation_id}/history-search")
def whatsapp_history_search(conversation_id: int, request: Request, response: Response,
                            media: str = "", before: str | None = None, limit: int = 25,
                            db: Session = Depends(get_db), user: User = Depends(require_user)):
    response.headers["Cache-Control"] = "private, no-store"
    conversation = conversation_access.require_visible(db, user, conversation_id)
    # Keep private search text out of URLs, referrers and access logs.
    term = request.headers.get("X-History-Query", "")
    flags = history_flags()
    if (media and not flags["media"]) or ((term or not media) and not flags["search"]):
        raise HTTPException(404, "History feature unavailable")
    result = Window(db, conversation).search(term, media, before, limit)
    return {"viewer_id": user.id, **result}


@app.get("/crm/whatsapp/api/conversations/{conversation_id}")
def whatsapp_conversation_detail(conversation_id: int, response: Response, limit: int = 100,
                                 around_message_id: int | None = None, before: str | None = None,
                                 after: str | None = None, on_date: str | None = None,
                                 include_total: bool = False,
                                 db: Session = Depends(get_db), user: User = Depends(require_user)):
    response.headers["Cache-Control"] = "private, no-store"
    conversation = conversation_access.require_visible(db, user, conversation_id)
    flags = history_flags()
    if ((before is not None or after is not None or include_total) and not flags["pagination"]
            or on_date is not None and not flags["date"]):
        raise HTTPException(404, "History feature unavailable")
    window = Window(db, conversation)
    messages, history = window.page(limit, before, after, around_message_id, on_date)
    if include_total:
        history["total"] = window.query.count()
    referrals_by_message = {}
    inbound_ids = [message.id for message in messages if message.direction == "inbound"]
    if inbound_ids:
        # Click IDs are never loaded. Creative references stay server-side and
        # only a scoped application URL can enter inbox serialization.
        referrals = db.query(
            WhatsAppMessageReferral.id, WhatsAppMessageReferral.message_id, WhatsAppMessageReferral.headline,
            WhatsAppMessageReferral.body, WhatsAppMessageReferral.source_type,
            WhatsAppMessageReferral.source_url, WhatsAppMessageReferral.media_type,
            WhatsAppMessageReferral.image_url, WhatsAppMessageReferral.thumbnail_url,
        ).filter(WhatsAppMessageReferral.message_id.in_(inbound_ids)).all()
        for row in referrals:
            public = public_referral(row._mapping)
            candidate = preview_candidate(row._mapping)
            if candidate:
                url, kind = candidate
                public = public or {}
                public['preview_url'] = (f'/crm/whatsapp/api/conversations/{conversation.id}/messages/{row.message_id}'
                                         f'/referrals/{row.id}/preview?v={_referral_preview_tag(url)}')
                public['preview_kind'] = kind
            referrals_by_message[row.message_id] = public
    attachments_by_message = {}
    if messages:
        attachments = db.query(WhatsAppMessageAttachment).filter(
            WhatsAppMessageAttachment.message_id.in_([message.id for message in messages])
        ).order_by(WhatsAppMessageAttachment.id).all()
        for attachment in attachments:
            attachments_by_message.setdefault(attachment.message_id, []).append({
                "id": attachment.id, "type": attachment.media_type,
                "mime_type": attachment.mime_type, "filename": attachment.filename,
                "caption": attachment.caption, "size_bytes": attachment.file_size_bytes,
                "duration_seconds": attachment.duration_seconds,
                "url": (f"/crm/whatsapp/api/conversations/{conversation.id}/messages/"
                        f"{attachment.message_id}/attachments/{attachment.id}/media"),
            })
    order = db.query(WhatsAppOrderIntent).filter(
        WhatsAppOrderIntent.customer_whatsapp_phone == conversation.phone_number
    ).order_by(WhatsAppOrderIntent.updated_at.desc(), WhatsAppOrderIntent.id.desc()).first()
    sales_order = None
    sales_order_count = 0
    if settings.SALES_ORDERS_ENABLED:
        sales_order_query = db.query(SalesOrder).options(selectinload(SalesOrder.lines)).filter(
            SalesOrder.crm_conversation_id == conversation.id
        )
        sales_order_count = sales_order_query.count()
        sales_order = sales_order_query.order_by(
            SalesOrder.updated_at.desc(), SalesOrder.id.desc()
        ).first()
    replies_by_message = reply_previews(db, conversation, messages)
    from whatsapp_carousel_selection import selected_carousel_replies
    replies_by_message.update(selected_carousel_replies(db, conversation, messages))
    buttons_by_provider = interactive_previews(db, conversation, messages)
    from whatsapp_carousel_preview import carousel_previews
    carousels = carousel_previews(db, conversation, messages)
    from payment_reminder_service import inbox_template_previews
    reminder_templates = inbox_template_previews(db, conversation, messages)
    from media_delivery_status import MediaDeliveryStatus, failure as media_failure
    media_failures = {r.message_id: media_failure(r) for r in db.query(MediaDeliveryStatus).filter(
        MediaDeliveryStatus.message_id.in_([m.id for m in messages]), MediaDeliveryStatus.status == 'failed').all()}
    def voice_player(row):
        if not row.media_id or not flags["media"]:
            return bool(row.media_id)
        if attachments_by_message.get(row.id):
            return any(a["type"] == "audio" for a in attachments_by_message[row.id])
        mime = (row.media_mime_type or "").lower()
        return mime.startswith("audio/") or (
            not mime.startswith(("image/", "video/", "application/", "text/")) and row.response_kind in VOICE)

    message_data = [{
        **({"cursor": window.cursor(item)} if flags["pagination"] else {}), "id": item.id,
        "direction": item.direction, "text": item.message_text,
        "source": item.response_kind or ("customer" if item.direction == "inbound" else "ai"),
        "status": item.send_status or ("received" if item.direction == "inbound" else "sent"),
        "delivery_failure": media_failures.get(item.id) if item.send_status == "failed" else None,
        "timestamp": _inbox_utc_timestamp(item.created_at),
        "message_type": "audio" if voice_player(item) else "text",
        "duration_seconds": item.media_duration_seconds,
        "media_url": (f"/crm/whatsapp/api/conversations/{conversation.id}/messages/{item.id}/media"
                      if voice_player(item) else None),
        "attachments": attachments_by_message.get(item.id, []),
        "referral": referrals_by_message.get(item.id),
        "reply_context": replies_by_message.get(item.id),
        "interactive_buttons": buttons_by_provider.get(item.whatsapp_message_id, []),
        "carousel": carousels.get(item.id),
        "template_preview": reminder_templates.get(item.whatsapp_message_id),
        "can_reply": item.phone_number == conversation.phone_number and bool(item.whatsapp_message_id and item.whatsapp_message_id.strip()),
        "product": ({"title": item.product_title, "variant": item.variant_title,
                     "sku": item.product_sku, "price": float(item.product_price),
                     "currency": item.product_currency or "LKR", "image": item.product_image_url,
                     "url": item.product_url} if item.product_title and item.product_price is not None
                    else None),
    } for item in reversed(messages)]
    order_data = None if order is None else {
        "product_title": order.product_title, "variant_title": order.variant_title,
        "product_image_url": order.product_image_url, "product_url": order.product_url,
        "product_price": float(order.product_price), "service_charge": float(order.initial_service_charge),
        "delivery_charge": float(order.delivery_charge), "total": float(order.final_total),
        "status": order.status, "payment_required": order.status == PAYMENT_REQUIRED_STATUS,
        "bicycle_gender": order.bicycle_gender, "bicycle_age": order.bicycle_age,
        "bicycle_size": order.bicycle_size, "contact_person_name": order.contact_person_name,
        "delivery_address": order.delivery_address, "primary_phone": order.primary_phone,
        "alternative_phone": order.alternative_phone,
    }
    sales_order_data = None if sales_order is None else {
        "id": sales_order.id,
        "internal_order_number": sales_order.internal_order_number,
        "order_status": sales_order.order_status,
        "payment_status": sales_order.payment_status,
        "shopify_sync_status": sales_order.shopify_sync_status,
        "shopify_order_name": sales_order.shopify_order_name,
        "shopify_lifecycle_status": sales_order.shopify_lifecycle_status,
        "grand_total": float(sales_order.grand_total),
        "currency": sales_order.currency,
        "product_count": len(sales_order.lines),
        "conversation_order_count": sales_order_count,
        "view_url": f"/crm/sales-orders/{sales_order.id}",
        "edit_url": (f"/crm/whatsapp?conversation={conversation.id}&edit_order={sales_order.id}"
                     if sales_order.order_status == "DRAFT"
                     and "edit" in staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS) else None),
    }
    import conversation_work_service
    from bicycle_live_cart import snapshot as live_bicycle_cart
    return {"live_bicycle_cart":live_bicycle_cart(db,conversation,user),"viewer_id":user.id,"conversation": {**_conversation_payload(db, conversation),"work":conversation_work_service.snapshots(db,[conversation])[conversation.id],
                             "phone_country": phone_country(conversation.phone_number)}, "messages": message_data,
                             **({"history": history} if flags["pagination"] or on_date is not None
                                or (around_message_id is not None and any(flags.values())) else {}),
            "courier_enabled":settings.COURIER_DISPATCH_ENABLED,"order": order_data, "sales_order": sales_order_data}


@app.get('/crm/whatsapp/api/conversations/{conversation_id}/messages/{message_id}/referrals/{referral_id}/preview')
def whatsapp_referral_preview(conversation_id: int, message_id: int, referral_id: int, v: str | None = None,
                             db: Session = Depends(get_db), user: User = Depends(require_user)):
    headers = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
               'Content-Security-Policy': "sandbox; default-src 'none'", 'Referrer-Policy': 'no-referrer'}
    conversation = _get_conversation(db, conversation_id)
    row = db.query(WhatsAppMessageReferral.media_type, WhatsAppMessageReferral.image_url,
                   WhatsAppMessageReferral.thumbnail_url).join(
        WhatsAppConversationMessage, WhatsAppMessageReferral.message_id == WhatsAppConversationMessage.id
    ).filter(WhatsAppMessageReferral.id == referral_id, WhatsAppConversationMessage.id == message_id,
             history_identity.scope(db, conversation),
             WhatsAppConversationMessage.direction == 'inbound').one_or_none()
    candidate = preview_candidate(row._mapping) if row else None
    if not candidate or (v is not None and v != _referral_preview_tag(candidate[0])):
        return JSONResponse({'detail': 'Advertisement preview unavailable'}, status_code=404, headers=headers)
    last_status = 410
    for alternative in preview_candidates(row._mapping):
        try:
            content = get_preview(alternative[0], (user.id, conversation_id, message_id, referral_id))
            break
        except PreviewError as error:
            last_status = error.status_code
            # Do not amplify busy/rate-limited requests. Both URLs pass the same
            # host, address, byte, MIME and scoped authorization controls.
            if error.status_code == 429:
                return JSONResponse({'detail': 'Advertisement preview unavailable'}, status_code=429, headers=headers)
    else:
        return JSONResponse({'detail': 'Advertisement preview unavailable'}, status_code=last_status, headers=headers)
    headers['Content-Disposition'] = 'inline; filename="advertisement-preview.png"'
    return Response(content, media_type='image/png', headers=headers)


@app.get("/crm/whatsapp/api/conversations/{conversation_id}/messages/{message_id}/attachments/{attachment_id}/media")
def whatsapp_attachment_media(conversation_id: int, message_id: int, attachment_id: int, request: Request,
                              db: Session = Depends(get_db), user: User = Depends(require_user)):
    if settings.WHATSAPP_MEDIA_ARCHIVE_ENABLED and settings.WHATSAPP_MEDIA_ARCHIVE_PLAYBACK_ENABLED:
        conversation_access.require_visible(db, user, conversation_id)
    conversation = _get_conversation(db, conversation_id)
    attachment = db.query(WhatsAppMessageAttachment).join(
        WhatsAppConversationMessage, WhatsAppMessageAttachment.message_id == WhatsAppConversationMessage.id
    ).filter(
        WhatsAppMessageAttachment.id == attachment_id,
        WhatsAppConversationMessage.id == message_id,
        history_identity.scope(db, conversation),
    ).one_or_none()
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": "sandbox; default-src 'none'", "Referrer-Policy": "no-referrer"}
    import media_archive
    parent = db.get(WhatsAppConversationMessage, message_id)
    if parent.response_kind == "courier_dispatch":
        from courier_models import CourierSend, CourierImage
        import courier_service
        attempt = db.query(CourierSend).filter_by(message_id=message_id).one_or_none()
        if not attempt:
            raise HTTPException(404, "Courier image unavailable")
        courier_service.load(db, user, attempt.slip_id)
    try:
        archived = media_archive.playback(db, message_id, attachment.media_id, attachment.media_type)
        if archived:
            content, mime = archived
        else:
            try:
                if parent.response_kind == "courier_dispatch":
                    image = db.get(CourierImage, attempt.snapshot["image_id"])
                    if not image:
                        raise HTTPException(404, "Courier image unavailable")
                    content, mime = image.raw, image.mime
                elif parent.response_kind in {"automation_image", "payment_image"}:
                    if parent.response_kind == "automation_image":
                        from question_uploaded_images import image_for_message
                    else:
                        from question_payment_followup import image_for_message
                    content, mime = image_for_message(db, conversation_id, parent.whatsapp_message_id)
                else:
                    with private_image_processing():
                        content, mime = download_whatsapp_attachment(attachment.media_id, attachment.media_type)
            except HTTPException as exc:
                if not media_archive.playback_enabled() or exc.status_code not in (404, 409, 503):
                    raise
                with private_image_processing():
                    content, mime = download_whatsapp_attachment(attachment.media_id, attachment.media_type)
    except AttachmentMediaError as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)
    filename = attachment.filename or f"whatsapp-{attachment.media_type}"
    filename = filename.replace("\\", "/").split("/")[-1]
    filename = "".join(c for c in filename if ord(c) >= 32 and ord(c) != 127)[:255] or "attachment"
    disposition = "attachment" if attachment.media_type == "document" else "inline"
    headers["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{quote(filename, safe='')}"
    size = len(content)
    headers["Accept-Ranges"] = "bytes"
    requested_range = request.headers.get("range")
    if requested_range:
        try:
            if not requested_range.startswith("bytes=") or "," in requested_range:
                raise ValueError
            start_text, end_text = requested_range[6:].split("-", 1)
            if start_text:
                if not start_text.isdigit() or (end_text and not end_text.isdigit()):
                    raise ValueError
                start = int(start_text)
                end = min(int(end_text), size - 1) if end_text else size - 1
            else:
                if not end_text.isdigit() or int(end_text) <= 0:
                    raise ValueError
                start, end = max(size - int(end_text), 0), size - 1
            if start < 0 or start >= size or end < start:
                raise ValueError
        except ValueError:
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(content[start:end + 1], status_code=206, media_type=mime, headers=headers)
    return Response(content, media_type=mime, headers=headers)


@app.get("/crm/whatsapp/api/conversations/{conversation_id}/messages/{message_id}/media")
def whatsapp_message_media(conversation_id: int, message_id: int, request: Request,
                           db: Session = Depends(get_db), user: User = Depends(require_user)):
    if settings.WHATSAPP_MEDIA_ARCHIVE_ENABLED and settings.WHATSAPP_MEDIA_ARCHIVE_PLAYBACK_ENABLED:
        conversation_access.require_visible(db, user, conversation_id)
    conversation = _get_conversation(db, conversation_id)
    message = db.query(WhatsAppConversationMessage).filter(
        WhatsAppConversationMessage.id == message_id, history_identity.scope(db, conversation)
    ).one_or_none()
    if message is None or not message.media_id:
        raise HTTPException(status_code=404, detail="Audio message not found")
    import media_archive
    if message.response_kind == "staff_saved_voice":
        quick_messages.authorize(user)
    if message.response_kind == "monara_voice":
        from outbound_media_service import authorize
        from monara_models import MonaraSend
        authorize(user)
        conversation_access.require_visible(db, user, conversation_id)
        attempt = db.query(MonaraSend).filter_by(conversation_id=conversation_id,
                                                 message_id=message_id, status="SENT").one_or_none()
        if not attempt:
            raise HTTPException(404, "Voice not found")
    archived = media_archive.playback(db, message_id, message.media_id, "audio")
    if archived:
        from saved_voice_routes import audio_response
        return audio_response(*archived, request, filename="voice")
    try:
        if message.response_kind in {'question_voice','payment_voice'}:
            from question_greasing_service import playback
            from saved_voice_routes import audio_response
            return audio_response(playback(db,conversation_id,message.whatsapp_message_id),'audio/ogg',request)
        if message.response_kind == "monara_voice":
            import monara_service as monara
            from saved_voice_routes import audio_response
            return audio_response(monara.playback(db,user,conversation_id,message_id),'audio/ogg',request)
        if message.response_kind == "staff_saved_voice":
            from models import SavedVoice, SavedVoiceSend
            from saved_voice_service import read_audio, _read_file
            from saved_voice_routes import audio_response
            attempt=db.query(SavedVoiceSend).filter_by(conversation_id=conversation_id,message_id=message_id).one_or_none()
            snapshot=(attempt.audio_trace or {}).get('staff_output_snapshot') if attempt else None
            if snapshot:
                raw=_read_file(snapshot['storage_name'])
                if voice_trace.fingerprint(raw)!={k:snapshot.get(k) for k in ('sha256','size_bytes')}:
                    raise HTTPException(409,'Sent audio snapshot failed integrity validation')
                return audio_response(raw,'audio/ogg',request)
            voice = db.query(SavedVoice).join(SavedVoiceSend, SavedVoiceSend.voice_id == SavedVoice.id).filter(
                SavedVoiceSend.conversation_id == conversation_id, SavedVoiceSend.message_id == message_id).one_or_none()
            if voice is not None:
                return audio_response(read_audio(voice), "audio/ogg", request)
    except HTTPException as exc:
        if not media_archive.playback_enabled() or exc.status_code not in (404, 409, 410, 422, 503):
            raise
    with private_image_processing():
        if media_archive.playback_enabled():
            try:
                downloaded = download_whatsapp_attachment(message.media_id, "audio")
            except AttachmentMediaError as exc:
                raise HTTPException(exc.status_code, "Voice recording unavailable") from None
        else:
            downloaded = download_whatsapp_media(message.media_id)
    if downloaded is None:
        raise HTTPException(status_code=502, detail="Audio is temporarily unavailable")
    content, mime_type = downloaded
    safe_mime = mime_type if mime_type.startswith("audio/") else "audio/ogg"
    size = len(content)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300",
               "X-Content-Type-Options": "nosniff"}
    requested_range = request.headers.get("range", "")
    if requested_range.startswith("bytes=") and "," not in requested_range:
        try:
            start_text, end_text = requested_range[6:].split("-", 1)
            if start_text:
                start = int(start_text)
                end = min(int(end_text), size - 1) if end_text else size - 1
            else:
                suffix = int(end_text)
                start, end = max(size - suffix, 0), size - 1
            if start < 0 or start >= size or end < start:
                raise ValueError
        except (ValueError, TypeError):
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        partial = content[start:end + 1]
        headers.update({"Content-Range": f"bytes {start}-{end}/{size}",
                        "Content-Length": str(len(partial))})
        return Response(content=partial, status_code=206, media_type=safe_mime, headers=headers)
    headers["Content-Length"] = str(size)
    return Response(content=content, media_type=safe_mime, headers=headers)


app.include_router(manual_unread.build_router(get_db,require_user,_require_csrf))


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/read")
def whatsapp_mark_read(conversation_id: int, db: Session = Depends(get_db),
                       user: User = Depends(require_user)):
    conversation = _get_conversation(db, conversation_id)
    if user.role=='ADMIN' or conversation.assigned_to_user_id==user.id:
        conversation.unread_count = 0
        db.commit()
    return {"ok": True}


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/takeover")
def whatsapp_takeover(conversation_id: int, db: Session = Depends(get_db),
                      user: User = Depends(require_user)):
    import ad_flow_service
    ad_flow_service.lock(db)
    conversation = _get_conversation(db, conversation_id)
    ad_flow_service.stop(db,conversation,user.username,retain_bicycle=True)
    conversation.mode = "HUMAN"
    conversation.taken_over_at = datetime.utcnow()
    conversation.taken_over_by = user.username
    db.commit()
    return {"ok": True, "mode": "HUMAN"}


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/return-to-ai")
def whatsapp_return_to_ai(conversation_id: int, db: Session = Depends(get_db),
                          user: User = Depends(require_user)):
    conversation = _get_conversation(db, conversation_id)
    conversation.mode = "AI"
    conversation.returned_to_ai_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "mode": "AI"}


_outbound_media_slots = threading.BoundedSemaphore(2)


@app.get("/crm/whatsapp/api/media-policy")
def whatsapp_media_policy(request: Request, response: Response, user: User = Depends(require_user)):
    outbound_media.authorize(user)
    response.headers["Cache-Control"] = "private, no-store"
    return {**outbound_media.policy(), "csrf_token": _csrf_token(request), "staff_id": user.id}


@app.get("/crm/whatsapp/api/conversations/{conversation_id}/media-sends/{key}")
def whatsapp_media_send_status(conversation_id: int, key: str, response: Response,
                               db: Session = Depends(get_db), user: User = Depends(require_user)):
    outbound_media.authorize(user)
    _get_conversation(db, conversation_id)
    row = outbound_media.scoped_attempt(db, key, conversation_id, user.id)
    if not row:
        raise HTTPException(404, "Attachment send not found")
    response.headers["Cache-Control"] = "private, no-store"
    return outbound_media.public_attempt(row, db)


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/send-media")
async def whatsapp_send_media(conversation_id: int, request: Request,
                              db: Session = Depends(get_db), user: User = Depends(require_user)):
    outbound_media.authorize(user)
    _require_csrf(request)
    conversation = _get_conversation(db, conversation_id)
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,100}", key):
        raise HTTPException(400, "A valid Idempotency-Key is required")
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
        raise HTTPException(415, "Use a multipart attachment upload")
    if not _outbound_media_slots.acquire(blocking=False):
        raise HTTPException(429, "Attachment service is busy. Try again shortly.")
    form = None
    try:
        maximum = max(outbound_media.upload_limit(kind) for kind in ("image", "video", "document")) + 65536
        body = bytearray()
        # Bound the entire multipart request, including uploads with no Content-Length.
        async with asyncio.timeout(120):
            async for chunk in request.stream():
                if len(body) + len(chunk) > maximum:
                    raise HTTPException(413, "Attachment request exceeds the size limit")
                body.extend(chunk)
        request._body = bytes(body)
        from multipart.exceptions import MultipartParseError
        try:
            with private_image_processing():
                form = await request.form(max_files=1, max_fields=1)
        except MultipartParseError:
            raise HTTPException(400, 'Malformed attachment upload. Select the file again.') from None
        if len(form.multi_items()) > 2 or set(form) - {"file", "caption"}:
            raise HTTPException(422, "Send one file and an optional caption")
        upload = form.get("file")
        caption = form.get("caption", "")
        if not isinstance(upload, StarletteUploadFile) or not isinstance(caption, str):
            raise HTTPException(422, "Select one attachment")
        raw = await upload.read(maximum)
        source_size = len(raw)
        raw, data = await run_in_threadpool(outbound_media.prepare_file, raw, upload.filename, caption)
        with private_image_processing():
            result = await run_in_threadpool(outbound_media.perform_send, db, conversation, user, key, raw, data)
        result['optimization'] = {'original_bytes': source_size, 'sent_bytes': len(raw), 'filename': data['filename']}
        if result.get('upload_failure'):
            failure = result['upload_failure']
            logger.warning('WhatsApp staff upload failed reason=%s http_status=%s meta_code=%s meta_subcode=%s',
                failure['reason'], failure['http_status'], failure['meta_code'], failure['meta_error_subcode'])
        return JSONResponse(result, headers={"Cache-Control": "private, no-store"})
    except TimeoutError:
        raise HTTPException(408, "Attachment upload timed out") from None
    except outbound_media.ValidationUnavailable:
        return JSONResponse({"ok": False, "status": "VALIDATION_UNAVAILABLE", "retry_safe": True,
            "error": "Attachment validation is temporarily unavailable. No message was sent. Try again later."},
            status_code=503, headers={"Cache-Control": "private, no-store"})
    except SQLAlchemyError:
        db.rollback()
        # A remote send may have completed. The durable claim blocks retransmission.
        return JSONResponse({"ok": False, "status": "OUTCOME_UNCERTAIN", "retry_safe": False},
                            status_code=503, headers={"Cache-Control": "private, no-store"})
    finally:
        if form is not None:
            await form.close()
        _outbound_media_slots.release()


@app.get("/crm/whatsapp/api/quick-messages")
def whatsapp_quick_messages(request: Request, response: Response, q: str = Query("", max_length=100),
        category: str = Query("", max_length=80), language: str = Query("", pattern="^(en|si)?$"),
        offset: int = Query(0, ge=0, le=10000), db: Session = Depends(get_db), user: User = Depends(require_user)):
    quick_messages.authorize(user)
    response.headers["Cache-Control"] = "private, no-store"
    return {**quick_messages.listing(db,q,category,language,offset=offset),"csrf_token":_csrf_token(request)}


@app.get("/crm/quick-messages", response_class=HTMLResponse)
def quick_message_management(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    quick_messages.authorize(user,manage=True)
    return templates.TemplateResponse("quick_messages.html", {"request":request,"user":user,
        "page_title":"Quick Messages","csrf_token":_csrf_token(request)}, headers={"Cache-Control":"private, no-store"})


@app.get("/crm/quick-messages/api")
def quick_message_admin_list(request: Request, response: Response, q: str = Query("",max_length=100),
        category: str = Query("",max_length=80), language: str = Query("",pattern="^(en|si)?$"),
        status: str = Query("",pattern="^(active|inactive)?$"), offset: int = Query(0,ge=0,le=10000),
        db: Session = Depends(get_db),user: User = Depends(require_user)):
    quick_messages.authorize(user,manage=True)
    response.headers["Cache-Control"]="private, no-store"
    return {**quick_messages.listing(db,q,category,language,status,manage=True,offset=offset),"csrf_token":_csrf_token(request)}


@app.post("/crm/quick-messages/api")
@app.put("/crm/quick-messages/api/{quick_message_id}")
async def quick_message_write(request: Request, quick_message_id: int | None = None,
        db: Session = Depends(get_db), user: User = Depends(require_user)):
    quick_messages.authorize(user,manage=True)
    _require_csrf(request)
    # Bound JSON before parsing, including chunked requests.
    body=bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            if len(body)+len(chunk)>16384:raise HTTPException(413,"Quick Message request is too large")
            body.extend(chunk)
    try:values=quick_messages.validate(json.loads(body))
    except (ValueError,UnicodeError):raise HTTPException(400,"Invalid JSON") from None
    row=db.get(WhatsAppQuickMessage,quick_message_id) if quick_message_id is not None else None
    if quick_message_id is not None and row is None:raise HTTPException(404,"Quick Message not found")
    if row is None:
        row=WhatsAppQuickMessage(created_by=user.username)
        db.add(row)
    for key,value in values.items():setattr(row,key,value)
    row.updated_by=user.username
    try:db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"Shortcut is already in use") from None
    return JSONResponse({"message":quick_messages.serialize(row)},headers={"Cache-Control":"private, no-store"})


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/send")
async def whatsapp_manual_send(conversation_id: int, request: Request,
                               db: Session = Depends(get_db), user: User = Depends(require_user)):
    conversation = _get_conversation(db, conversation_id)
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid request")
    body = payload.get("message") if isinstance(payload, dict) else None
    key = request.headers.get("Idempotency-Key", "").strip()
    if not isinstance(body, str) or not body.strip() or len(body.strip()) > 2000:
        raise HTTPException(status_code=422, detail="Message must contain 1–2000 characters")
    if not key or len(key) > 100:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key is required")
    reply_to_id=payload.get('reply_to_message_id')
    reply_reference=None
    if reply_to_id is not None:
        _require_csrf(request)
        if type(reply_to_id) is not int or reply_to_id<1:raise HTTPException(422,'Choose a valid message to reply to.')
        original=db.query(WhatsAppConversationMessage).filter_by(id=reply_to_id,phone_number=conversation.phone_number).one_or_none()
        from whatsapp_reply_service import extract_reply_id
        reply_reference=extract_reply_id({'context':{'id':original.whatsapp_message_id}}) if original else None
        if not reply_reference:raise HTTPException(404,'Original message is unavailable for reply. Cancel the quote or choose another message.')
        if db.query(WhatsAppConversationMessage.id).filter_by(phone_number=conversation.phone_number,whatsapp_message_id=reply_reference).count()!=1:
            raise HTTPException(409,'Original message reference is ambiguous. Choose another message.')
    marketing_request_id=payload.get('marketing_request_id')
    if reply_reference and marketing_request_id is not None:raise HTTPException(422,'Consent requests must be sent separately from quoted replies.')
    marketing_request=None
    if marketing_request_id is not None:
        _require_csrf(request)
        if type(marketing_request_id) is not int or marketing_request_id<1:raise HTTPException(422,'Invalid consent request reference')
    quick_message_id = payload.get("quick_message_id")
    if quick_message_id is not None:
        quick_messages.authorize(user)
        _require_csrf(request)
        if type(quick_message_id) is not int or quick_message_id < 1:
            raise HTTPException(422,"Invalid Quick Message reference")
    existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
    if existing:
        if (existing.conversation_id != conversation.id or existing.sent_by != user.username
                or existing.message_text != body.strip() or existing.quick_message_id != quick_message_id
                or existing.reply_to_whatsapp_message_id != reply_reference):
            raise HTTPException(409,"Idempotency key belongs to another request")
        return JSONResponse({"ok": existing.status == "SENT", "status": existing.status},
                            status_code=200 if existing.status == "SENT" else 409)
    quick_messages.require_reply_window(db,conversation)
    if marketing_request_id is not None:
        import marketing_consent_service
        marketing_request=marketing_consent_service.validate_request_send(db,user,conversation,marketing_request_id,key,body.strip())
    if quick_message_id is not None:
        quick_message=db.get(WhatsAppQuickMessage,quick_message_id)
        if quick_message is None or not quick_message.active:
            raise HTTPException(409,"Quick Message is inactive or unavailable; choose an active reply")
    import marketing_consent_buttons as consent_buttons
    prepared_buttons=consent_buttons.configuration(db,marketing_request) if marketing_request is not None else None
    if prepared_buttons and not settings.META_APP_SECRET:raise HTTPException(409,'Secure consent buttons require Meta webhook signature verification.')
    attempt = WhatsAppManualSend(idempotency_key=key, conversation_id=conversation.id,
                                message_text=body.strip(), sent_by=user.username,quick_message_id=quick_message_id,reply_to_whatsapp_message_id=reply_reference)
    db.add(attempt)
    if marketing_request is not None:marketing_consent_service.start_request(db,marketing_request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return JSONResponse({"ok": False, "status": "PROCESSING"}, status_code=409)
    try:
        conversation_access.require_owned(db,user,conversation.id)
        if prepared_buttons:
            result=send_whatsapp_consent_buttons(conversation.phone_number,body.strip(),prepared_buttons)
        else:result = send_whatsapp_text(conversation.phone_number, body.strip(), return_message_id=True, **({"reply_to_message_id":reply_reference} if reply_reference else {}))
    except TypeError:
        if prepared_buttons or reply_reference:result=None
        else:result = send_whatsapp_text(conversation.phone_number, body.strip())
    if not result:
        attempt.status = "FAILED"
        if marketing_request is not None:marketing_consent_service.finish_request(db,marketing_request,None,outcome='UNKNOWN')
        db.commit()
        return JSONResponse({"ok": False, "error": "Meta could not send this message."}, status_code=502)
    if (quick_message_id is not None or marketing_request_id is not None or reply_reference is not None) and (not isinstance(result,str) or not result.strip()):
        if marketing_request is not None:
            marketing_consent_service.finish_request(db,marketing_request,None)
            db.commit()
        return JSONResponse({"ok":False,"status":"PROCESSING","error":"Text send outcome is unconfirmed. Check the conversation before retrying."},status_code=503)
    message_id = result if isinstance(result, str) else None
    attempt.status = "SENT"
    attempt.whatsapp_message_id = message_id
    db.add(WhatsAppConversationMessage(phone_number=conversation.phone_number, direction="outbound",
        message_text=body.strip(), whatsapp_message_id=message_id, reply_to_whatsapp_message_id=reply_reference, response_kind="staff",
        send_status="sent", sent_by=user.username,analytics_category="consent" if marketing_request is not None else "quick_messages" if quick_message_id is not None else "text"))
    if marketing_request is not None:
        db.flush()
        marketing_consent_service.finish_request(db,marketing_request,message_id)
    conversation.last_message_at = datetime.utcnow()
    if quick_message_id is not None:
        db.query(WhatsAppQuickMessage).filter_by(id=quick_message_id).update(
            {"usage_count":WhatsAppQuickMessage.usage_count+1},synchronize_session=False)
    try:db.commit()
    except SQLAlchemyError:
        db.rollback()
        return JSONResponse({"ok":False,"status":"PROCESSING","error":"Text send outcome is unconfirmed. Check the conversation before retrying."},status_code=503)
    return {"ok": True, "status": "SENT"}


@app.get("/crm/whatsapp/api/products")
def whatsapp_product_search(q: str = Query("", max_length=100),
                            limit: int = Query(20, ge=1, le=25),
                            cursor: str | None = Query(None, max_length=500,
                                                       pattern=r"^[A-Za-z0-9_+=/.-]+$"),
                            user: User = Depends(require_user)):
    """Authenticated, paginated live Shopify catalogue search for support staff."""
    try:
        return search_products_for_inbox(q, limit, cursor)
    except ShopifyCatalogError:
        logger.warning("Shopify inbox product search unavailable")
        raise HTTPException(503, "Shopify product search is temporarily unavailable") from None


from product_card_service import caption as _staff_product_caption, message as _product_card_message


def _record_staff_product(db, conversation, user, product, attempt, message_id):
    """Shared persistence for single-product and collection image sends."""
    attempt.status, attempt.whatsapp_message_id = "SENT", message_id
    db.add(_product_card_message(conversation.phone_number,product,message_id,actor=user.username))
    if message_id and not db.query(WhatsAppOutboundProductMessage).filter_by(
            whatsapp_message_id=message_id).first():
        db.add(WhatsAppOutboundProductMessage(
            whatsapp_message_id=message_id, customer_phone=conversation.phone_number,
            shopify_product_handle=product["handle"], product_title=product["title"],
        ))
    conversation.last_message_at = datetime.utcnow()
    db.commit()


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/send-product")
async def whatsapp_manual_product_send(conversation_id: int, request: Request,
                                       db: Session = Depends(get_db),
                                       user: User = Depends(require_user)):
    conversation = _get_conversation(db, conversation_id)
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid request")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid request")
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 100:
        raise HTTPException(400, "A valid Idempotency-Key is required")
    existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
    if existing:
        return JSONResponse({"ok": existing.status == "SENT", "status": existing.status},
                            status_code=200 if existing.status == "SENT" else 409)
    if (not conversation.last_customer_message_at
            or datetime.utcnow() - conversation.last_customer_message_at > timedelta(hours=24)):
        raise HTTPException(409, "The 24-hour customer service window is closed. Ask the customer to message again before sending this product.")
    try:
        product = resolve_inbox_product(payload.get("product_id"), payload.get("variant_id"))
    except ShopifyCatalogError:
        raise HTTPException(503, "Shopify product verification is temporarily unavailable") from None
    if product is None:
        raise HTTPException(422, "This product or variant is unavailable. Refresh the catalogue and choose again.")
    caption = _staff_product_caption(product)
    attempt = WhatsAppManualSend(idempotency_key=key, conversation_id=conversation.id,
                                message_text=caption, sent_by=user.username)
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return JSONResponse({"ok": False, "status": "PROCESSING"}, status_code=409)
    try:
        conversation_access.require_owned(db,user,conversation.id)
        result = send_whatsapp_image(conversation.phone_number, product["image"], caption,
                                     return_message_id=True)
    except Exception as exc:
        logger.warning("Staff product send failed error_type=%s", type(exc).__name__)
        result = None
    if not result:
        attempt.status = "FAILED"
        db.commit()
        return JSONResponse({"ok": False, "error": "Meta could not send this product image. Verify the image and customer service window."}, status_code=502)
    message_id = result if isinstance(result, str) else None
    _record_staff_product(db, conversation, user, product, attempt, message_id)
    return {"ok": True, "status": "SENT"}


@app.post("/crm/whatsapp/api/conversations/{conversation_id}/send-audio")
async def whatsapp_manual_audio_send(
    conversation_id: int,
    request: Request,
    audio: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    conversation = _get_conversation(db, conversation_id)
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 100:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key is required")
    existing = db.query(WhatsAppManualSend).filter_by(idempotency_key=key).one_or_none()
    if existing:
        return JSONResponse({"ok": existing.status == "SENT", "status": existing.status},
                            status_code=200 if existing.status == "SENT" else 409)

    content_type = audio.content_type or ""
    raw = await audio.read(MAX_AUDIO_BYTES + 1)
    await audio.close()
    trace=voice_trace.new("browser_recording")
    try:
        with voice_trace.capture(trace):
            staged=stage_browser_voice(raw,content_type)
            voice_note, duration = normalize_voice_audio(staged,'audio/ogg' if ffmpeg_encoder_enabled() else content_type)
    except VoiceAudioError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if ffmpeg_encoder_enabled():trace['staff_audio_profile']='variant_c_ordinary'
    trace["normalization_version"]=NORMALIZATION_VERSION
    trace["stages"]["browser_upload"]=voice_trace.fingerprint(raw)
    trace["stages"]["normalized_memory"]=voice_trace.fingerprint(voice_note)
    trace["persistent_audio_storage"]="not_used_by_this_route"
    attempt = WhatsAppManualSend(
        idempotency_key=key, conversation_id=conversation.id,
        message_text="Voice message", sent_by=user.username,audio_trace=voice_trace.snapshot(trace),
    )
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return JSONResponse({"ok": False, "status": "PROCESSING"}, status_code=409)

    trace["attempt_id"]=attempt.id
    try:
        with voice_trace.capture(trace):
            conversation_access.require_owned(db,user,conversation.id)
            media_id = upload_whatsapp_audio(voice_note)
    except Exception:
        media_id = None
    trace["returned_media_id"]=media_id if isinstance(media_id,str) else None
    attempt.audio_trace=voice_trace.snapshot(trace)
    if not media_id:
        attempt.status = "FAILED"
        db.commit()
        return JSONResponse({"ok": False, "error": "Meta could not upload this voice message."}, status_code=502)
    db.commit()  # Preserve the upload evidence before the existing send call.
    try:
        with voice_trace.capture(trace):
            conversation_access.require_owned(db,user,conversation.id)
            outbound_id = send_whatsapp_audio(conversation.phone_number, media_id, voice=not ffmpeg_encoder_enabled())
    except Exception:
        outbound_id = None
    trace["returned_whatsapp_message_id"]=outbound_id if isinstance(outbound_id,str) else None
    attempt.audio_trace=voice_trace.snapshot(trace)
    if not outbound_id:
        attempt.status = "FAILED"
        db.commit()
        return JSONResponse({"ok": False, "error": "Meta could not send this voice message."}, status_code=502)

    attempt.status = "SENT"
    attempt.whatsapp_message_id = outbound_id
    db.add(WhatsAppConversationMessage(
        phone_number=conversation.phone_number, direction="outbound",
        _archive_bytes=voice_note, message_text="Voice message", whatsapp_message_id=outbound_id,
        response_kind="staff_audio", send_status="sent", sent_by=user.username,
        media_id=media_id, media_mime_type="audio/ogg",
        media_duration_seconds=duration,
    ))
    conversation.last_message_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "status": "SENT", "duration_seconds": duration}


@app.get("/crm/orders", response_class=HTMLResponse)
def crm_orders(request: Request, status_filter: str = "active", db: Session = Depends(get_db),
               user: User = Depends(require_user)):
    query = db.query(WhatsAppOrderIntent)
    if status_filter == "payment": query = query.filter(WhatsAppOrderIntent.status == PAYMENT_REQUIRED_STATUS)
    elif status_filter == "cancelled": query = query.filter(WhatsAppOrderIntent.status == "CANCELLED")
    elif status_filter == "handed": query = query.filter(WhatsAppOrderIntent.status == "HANDED_TO_TEAM")
    elif status_filter == "active": query = query.filter(WhatsAppOrderIntent.status.notin_(["CANCELLED", "HANDED_TO_TEAM"]))
    orders = query.order_by(WhatsAppOrderIntent.updated_at.desc()).limit(200).all()
    return templates.TemplateResponse("crm_orders.html", {"request": request, "orders": orders,
        "status_filter": status_filter, "page_title": "Orders / Sales Intents", "user": user})


@app.get("/crm/sales-orders", response_class=HTMLResponse)
def sales_orders_page(request: Request, q: str = "", status_filter: str = "", sync_status: str = "",
                      date_from: date | None = None,
                      date_to: date | None = None, sort: str = "newest", page: int = 1,
                      db: Session = Depends(get_db), user: User = Depends(require_user)):
    _require_sales_orders_enabled()
    from external_sales_access import orders as external_order_scope
    query = external_order_scope(db.query(SalesOrder).options(selectinload(SalesOrder.lines)),user)
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(or_(SalesOrder.internal_order_number.ilike(term),
                                 SalesOrder.customer_name.ilike(term), SalesOrder.whatsapp_phone.ilike(term),
                                 SalesOrder.shopify_order_name.ilike(term)))
    if status_filter: query = query.filter(SalesOrder.order_status == status_filter.upper())
    if sync_status: query = query.filter(SalesOrder.shopify_sync_status == sync_status.upper())
    if date_from: query = query.filter(SalesOrder.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to: query = query.filter(SalesOrder.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    total = query.count(); page_size = 25; page = max(page, 1)
    order_by = SalesOrder.grand_total.desc() if sort == "total_desc" else (
        SalesOrder.grand_total.asc() if sort == "total_asc" else (
            SalesOrder.created_at.asc() if sort == "oldest" else SalesOrder.created_at.desc()))
    orders = query.order_by(order_by, SalesOrder.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return templates.TemplateResponse("sales_orders.html", {"request": request, "page_title": "Sales Orders",
        "orders": orders, "q": q, "status_filter": status_filter, "sync_status": sync_status,
        "date_from": date_from,
        "date_to": date_to, "sort": sort, "page": page, "page_size": page_size, "total": total,
        "statuses": sorted(ORDER_STATUSES),
        "sync_statuses": ["NOT_SYNCED", "SYNCING", "SYNCED", "SYNC_FAILED", "RECONCILIATION_REQUIRED"],
        "sync_labels": SHOPIFY_SYNC_LABELS,
        "user": user})


@app.get("/crm/sales-orders/{order_id}", response_class=HTMLResponse)
def sales_order_detail_page(order_id: int, request: Request, db: Session = Depends(get_db),
                            user: User = Depends(require_user)):
    _require_sales_orders_enabled()
    order = db.query(SalesOrder).options(selectinload(SalesOrder.lines)).filter_by(id=order_id).one_or_none()
    if not order: raise HTTPException(404, "Sales order not found")
    history = db.query(SalesOrderStatusHistory).filter_by(sales_order_id=order.id).order_by(
        SalesOrderStatusHistory.created_at.desc()).all()
    can_edit = ("edit" in staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS)
                and order.order_status == "DRAFT" and not order.shopify_draft_order_id)
    can_sync = (settings.SHOPIFY_ORDER_SYNC_ENABLED
                and "sync_shopify" in staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS))
    can_create_sync = (can_sync and not order.shopify_draft_order_id
                       and order.order_status in ELIGIBLE_ORDER_STATUSES
                       and order.shopify_sync_status in {"NOT_SYNCED", "SYNC_FAILED"})
    can_reconcile_sync = (can_sync and not order.shopify_draft_order_id
                          and order.shopify_sync_status == "RECONCILIATION_REQUIRED")
    sync_events = db.query(ShopifySyncEvent).filter_by(sales_order_id=order.id).order_by(
        ShopifySyncEvent.created_at.desc(), ShopifySyncEvent.id.desc()).limit(20).all()
    payments = db.query(SalesPayment).filter_by(sales_order_id=order.id).order_by(
        SalesPayment.created_at.desc(), SalesPayment.id.desc()).all()
    payment_audit = db.query(SalesPaymentAuditEvent).filter_by(sales_order_id=order.id).order_by(
        SalesPaymentAuditEvent.created_at.desc(), SalesPaymentAuditEvent.id.desc()).limit(50).all()
    payment_permissions = staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS)
    from sales_order_delivery_location import can_edit as can_edit_location
    payment_enabled = settings.SALES_PAYMENT_TRACKING_ENABLED
    payment_sync_operations = db.query(ShopifyPaymentSyncOperation).filter_by(
        sales_order_id=order.id).order_by(ShopifyPaymentSyncOperation.created_at.desc()).limit(10).all()
    fulfillments = db.query(SalesFulfillment).filter_by(sales_order_id=order.id).order_by(
        SalesFulfillment.created_at.desc()).all()
    fulfillment_details = {row.fulfillment_id: row for row in db.query(SalesDeliveryDetail).filter(
        SalesDeliveryDetail.fulfillment_id.in_([item.id for item in fulfillments] or [-1])).all()}
    fulfillment_events = db.query(SalesFulfillmentEvent).filter(
        SalesFulfillmentEvent.fulfillment_id.in_([item.id for item in fulfillments] or [-1])).order_by(
        SalesFulfillmentEvent.created_at.desc()).limit(50).all()
    fulfillment_operations = {row.fulfillment_id: row for row in db.query(ShopifyFulfillmentOperation).filter(
        ShopifyFulfillmentOperation.fulfillment_id.in_([item.id for item in fulfillments] or [-1])).order_by(
        ShopifyFulfillmentOperation.created_at).all()}
    return templates.TemplateResponse("sales_order_detail.html", {"request": request,
        "page_title": order.internal_order_number, "order": order, "history": history,
        "customer_country":__import__("order_recipient").customer_country(order.whatsapp_phone), "can_edit": can_edit, "can_edit_delivery_location": can_edit_location(db,user,order,payment_permissions), "can_sync": can_sync, "can_create_sync": can_create_sync,
        "can_reconcile_sync": can_reconcile_sync,
        "sync_label": SHOPIFY_SYNC_LABELS.get(
            order.shopify_sync_status, order.shopify_sync_status.replace("_", " ").title()),
        "csrf_token": _csrf_token(request),
        "shopify_admin_url": shopify_admin_draft_url(order, settings.SHOPIFY_SHOP),
        "shopify_order_admin_url": shopify_admin_order_url(order, settings.SHOPIFY_SHOP),
        "can_reconcile_lifecycle": (settings.SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED
                                    and can_sync and bool(order.shopify_draft_order_id)),
        "payments": payments, "payment_audit": payment_audit,
        "payment_methods": sorted(PAYMENT_METHODS),
        "outstanding_balance": max(Decimal("0.00"), Decimal(str(order.grand_total)) -
                                   Decimal(str(order.amount_paid))),
        "can_record_payment": (payment_enabled and "record_payment_claim" in payment_permissions),
        "can_verify_payment": (payment_enabled and "verify_payment" in payment_permissions),
        "can_refresh_shopify_payment": (payment_enabled and can_sync and bool(order.shopify_order_id)),
        "can_sync_shopify_payment": (settings.SHOPIFY_PAYMENT_SYNC_ENABLED
            and settings.SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED and payment_enabled
            and "sync_shopify_payment" in payment_permissions and bool(order.shopify_order_id)),
        "payment_sync_operations": payment_sync_operations,
        "fulfillments": fulfillments, "fulfillment_details": fulfillment_details,
        "fulfillment_events": fulfillment_events, "fulfillment_operations": fulfillment_operations,
        "can_operate_fulfillment": (settings.SALES_FULFILLMENT_ENABLED and "fulfill_operate" in payment_permissions),
        "can_prompt_delivery": (settings.SALES_FULFILLMENT_ENABLED and settings.SALES_DELIVERY_TRACKING_ENABLED and {"fulfill_operate","dispatch"}<=payment_permissions and bool(order.crm_conversation_id)),
        "can_admin_fulfillment": (settings.SALES_FULFILLMENT_ENABLED and "fulfill_admin" in payment_permissions),
        "can_sync_fulfillment": (settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED and "fulfill_admin" in payment_permissions),
        "sync_events": sync_events, "user": user})


def _sales_order_payload(order: SalesOrder) -> dict:
    from loyalty_service import public_order
    return {
        'loyalty':public_order(order),
        "id": order.id, "internal_order_number": order.internal_order_number,
        "unidentified_reason":order.unidentified_reason, "customer_id":order.customer_id, "customer_name": order.customer_name, "whatsapp_phone": order.whatsapp_phone,
        "alternative_phone": order.alternative_phone,
        "delivery_contact_person": order.delivery_contact_person,
        **{key:getattr(order,key) for key in ("delivery_phone","delivery_alternative_phone","delivery_country","delivery_notes","delivery_method")},
        "customer_country":__import__("order_recipient").customer_country(order.whatsapp_phone),
        "delivery_address": order.delivery_address, "city": order.city,
        "district": order.district, "postal_code": order.postal_code,
        "customer_notes": order.customer_notes, "notes": order.notes,
        "order_status": order.order_status, "payment_status": order.payment_status,
        "fulfillment_status": order.fulfillment_status,
        "shopify_sync_status": order.shopify_sync_status,
        "shopify_draft_order_id": order.shopify_draft_order_id,
        "shopify_draft_order_name": order.shopify_draft_order_name,
        "shopify_order_id": order.shopify_order_id, "shopify_order_name": order.shopify_order_name,
        "shopify_lifecycle_status": order.shopify_lifecycle_status,
        "shopify_lifecycle_synced_at": (order.shopify_lifecycle_synced_at.isoformat()
                                        if order.shopify_lifecycle_synced_at else None),
        "shopify_lifecycle_error": order.shopify_lifecycle_error,
        "shopify_financial_status": order.shopify_financial_status,
        "shopify_payment_reconciliation_status": order.shopify_payment_reconciliation_status,
        "shopify_payment_reconciliation_warning": order.shopify_payment_reconciliation_warning,
        "shopify_sync_updated_at": (order.shopify_sync_updated_at.isoformat()
                                    if order.shopify_sync_updated_at else None),
        "shopify_sync_error": order.shopify_sync_error,
        "subtotal": str(order.subtotal), "discount_total": str(order.discount_total),
        "shipping_total": str(order.shipping_total), "service_total": str(order.service_total), "tax_total": str(order.tax_total),
        "grand_total": str(order.grand_total), "amount_paid": str(order.amount_paid),
        "currency": order.currency,
        "created_by": order.created_by, "created_at": order.created_at.isoformat(), "updated_at":order.updated_at.isoformat(),
        "crm_conversation_id": order.crm_conversation_id,
        "lines": [{"id": line.id, "shopify_product_id": line.shopify_product_id,
                   "shopify_variant_id": line.shopify_variant_id, "sku": line.sku,
                   "product_name": line.product_name_snapshot,
                   "variant_name": line.variant_name_snapshot, "quantity": str(line.quantity),
                   "product_image_url": line.product_image_url, "product_url": line.product_url,
                   "unit_price": str(line.unit_price), "discount_amount": str(line.discount_amount),
                   "tax_amount": str(line.tax_amount), "line_total": str(line.line_total)}
                  for line in order.lines],
    }


def _verify_sales_order_products(payload: object) -> dict:
    """Replace all client product snapshots and prices with current Shopify values."""
    if not isinstance(payload, dict) or not isinstance(payload.get("lines"), list):
        raise SalesOrderValidationError("A valid order with line items is required")
    verified = dict(payload)
    verified_lines = []
    for raw in payload["lines"]:
        if not isinstance(raw, dict):
            raise SalesOrderValidationError("Every order line must be valid")
        try:
            product = resolve_inbox_product(raw.get("shopify_product_id"), raw.get("shopify_variant_id"))
        except ShopifyCatalogError:
            raise HTTPException(503, "Shopify product verification is temporarily unavailable") from None
        if product is None:
            raise SalesOrderValidationError("A selected Shopify product or variant is no longer available")
        verified_lines.append({
            "shopify_product_id": product["id"], "shopify_variant_id": product["variant_id"],
            "sku": product.get("sku"), "product_name": product["title"],
            "variant_name": product.get("variant_title"), "unit_price": str(product["price"]), "currency":product.get("currency"),
            "product_image_url": product.get("image"), "product_url": product.get("url"),
            "quantity": raw.get("quantity"), "discount_amount": raw.get("discount_amount", 0),
            "tax_amount": raw.get("tax_amount", 0), "inventory_item_id": raw.get("inventory_item_id"),
        })
    verified["lines"] = verified_lines
    return verified


@app.get("/api/sales-orders")
def list_sales_orders(conversation_id: int | None = None, q: str = Query("", max_length=100),
                      status_filter: str = Query("", max_length=40), limit: int = Query(25, ge=1, le=100),
                      offset: int = Query(0, ge=0), db: Session = Depends(get_db),
                      user: User = Depends(require_user)):
    _require_sales_orders_enabled()
    from external_sales_access import orders as external_order_scope
    query = external_order_scope(db.query(SalesOrder).options(selectinload(SalesOrder.lines)),user)
    if conversation_id is not None: query = query.filter(SalesOrder.crm_conversation_id == conversation_id)
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(or_(SalesOrder.internal_order_number.ilike(term),
                                 SalesOrder.customer_name.ilike(term), SalesOrder.whatsapp_phone.ilike(term)))
    if status_filter: query = query.filter(SalesOrder.order_status == status_filter.upper())
    total = query.count()
    rows = query.order_by(SalesOrder.created_at.desc(), SalesOrder.id.desc()).offset(offset).limit(limit).all()
    return {"orders": [_sales_order_payload(row) for row in rows], "total": total,
            "limit": limit, "offset": offset}


@app.get("/api/sales-orders/config")
def sales_order_config(user: User = Depends(require_user)):
    return {"sales_orders_enabled": settings.SALES_ORDERS_ENABLED,
            "shopify_order_sync_enabled": settings.SHOPIFY_ORDER_SYNC_ENABLED,
            "sales_payment_tracking_enabled": settings.SALES_PAYMENT_TRACKING_ENABLED,
            "sales_accounting_auto_post_enabled": settings.SALES_ACCOUNTING_AUTO_POST_ENABLED,
            "role": user.role or "STAFF"}


@app.get("/api/sales-orders/csrf")
def sales_order_csrf(request: Request, user: User = Depends(require_user)):
    _require_sales_orders_enabled()
    return {"csrf_token": _csrf_token(request)}


@app.get("/api/sales-orders/{order_id}")
def get_sales_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    _require_sales_orders_enabled()
    order = db.query(SalesOrder).options(selectinload(SalesOrder.lines)).filter_by(id=order_id).one_or_none()
    if not order: raise HTTPException(404, "Sales order not found")
    return {"order": _sales_order_payload(order)}


@app.post("/api/sales-orders", status_code=201)
async def create_sales_order(request: Request, db: Session = Depends(get_db),
                             user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_sales_permission(user, "create"); _require_csrf(request)
    key = request.headers.get("Idempotency-Key", "").strip()
    if key.startswith("external:"):raise HTTPException(422,"Use the authorized External Sales workspace")
    try: payload = await request.json()
    except ValueError: raise HTTPException(400, "Invalid JSON") from None
    if _sales_payload_has_discount(payload):
        _require_sales_permission(user, "approve_discount")
    pipeline_opportunity = None
    if key.startswith('pipeline-order:') and not request.headers.get('X-Sales-Pipeline-Opportunity'):raise HTTPException(422,'Pipeline order keys require an authorized opportunity')
    if request.headers.get('X-Sales-Pipeline-Opportunity'):
        import sales_pipeline as pipeline
        from sales_pipeline_models import SalesOpportunity,SalesPipelineEvent
        pipeline.authorize(user)
        raw=request.headers['X-Sales-Pipeline-Opportunity']
        if not raw.isdigit() or not 0<int(raw)<=2147483647:raise HTTPException(422,'Invalid pipeline opportunity')
        pipeline_opportunity=pipeline.scope(db,user).filter(SalesOpportunity.id==int(raw)).one_or_none()
        if not pipeline_opportunity:raise HTTPException(404,'Opportunity not found')
        db.query(WhatsAppConversation).filter_by(id=pipeline_opportunity.conversation_id).with_for_update().one()
        conversation=conversation_access.require_visible(db,user,pipeline_opportunity.conversation_id)
        pipeline.manageable(db,user,conversation)
        db.refresh(pipeline_opportunity,with_for_update=True)
        if not pipeline_opportunity.active_conversation_id or payload.get('crm_conversation_id')!=conversation.id:raise HTTPException(409,'Current opportunity/conversation identity changed')
        if pipeline_opportunity.independent and pipeline_opportunity.customer_id is not None and payload.get('customer_id')!=pipeline_opportunity.customer_id:raise HTTPException(409,'Selected opportunity purchaser differs; review the registered customer before creating an order')
        key='pipeline-order:'+str(pipeline_opportunity.id)
        if pipeline_opportunity.order_id:
            existing_order=db.get(SalesOrder,pipeline_opportunity.order_id)
            if not existing_order or existing_order.crm_conversation_id!=conversation.id:raise HTTPException(409,'Existing order identity requires review')
            return JSONResponse({'created':False,'order':_sales_order_payload(existing_order)},status_code=200)
        if request.headers.get('X-Sales-Pipeline-Version')!=str(pipeline_opportunity.version):raise HTTPException(409,'Sales commitment changed; refresh before creating an order')
    try:
        existing = db.query(SalesOrder).filter_by(idempotency_key=key).one_or_none() if key else None
        if existing and pipeline_opportunity is not None:raise HTTPException(409,'Pipeline order identity requires review; do not create another draft')
        if existing:
            order, created = existing, False
        else:
            payload = _verify_sales_order_products(payload)
            from loyalty_service import prepare_order
            payload=prepare_order(db,payload,actor=user.username)
            order, created = create_draft(db, payload, user.username, key,commit=pipeline_opportunity is None)
            if pipeline_opportunity is not None:
                previous=dict(pipeline_opportunity.data)
                pipeline_opportunity.order_id=order.id
                pipeline_opportunity.data={**previous,'order_id':order.id}
                pipeline_opportunity.version+=1
                db.add(SalesPipelineEvent(opportunity_id=pipeline_opportunity.id,actor_id=user.id,previous=previous,current=pipeline_opportunity.data,key='draft:'+key))
                pipeline.schedule(db,pipeline_opportunity,conversation)
                db.commit()
    except SalesOrderValidationError as exc:
        raise HTTPException(422, str(exc)) from None
    return JSONResponse({"created": created, "order": _sales_order_payload(order)},
                        status_code=201 if created else 200)


@app.put("/api/sales-orders/{order_id}")
async def update_sales_order(order_id: int, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_sales_permission(user, "edit"); _require_csrf(request)
    order = db.get(SalesOrder, order_id)
    if not order: raise HTTPException(404, "Sales order not found")
    try: payload = await request.json()
    except ValueError: raise HTTPException(400, "Invalid JSON") from None
    from external_sales_access import order as external_attribution
    if external_attribution(db,user,order_id) and payload.get("customer_id")!=order.customer_id:raise HTTPException(409,"Preserve the external purchaser; use administrator identity review")
    if _sales_payload_has_discount(payload):
        _require_sales_permission(user, "approve_discount")
    try:
        payload = _verify_sales_order_products(payload)
        from loyalty_service import prepare_order
        payload=prepare_order(db,payload,order,user.username)
        order = update_draft(db, order, payload, user.username)
    except SalesOrderValidationError as exc: raise HTTPException(422, str(exc)) from None
    return {"order": _sales_order_payload(order)}


@app.post("/api/sales-orders/{order_id}/transition")
async def transition_sales_order(order_id: int, request: Request, db: Session = Depends(get_db),
                                 user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_sales_permission(user, "transition"); _require_csrf(request)
    order = db.get(SalesOrder, order_id)
    if not order: raise HTTPException(404, "Sales order not found")
    try: payload = await request.json()
    except ValueError: raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(payload, dict): raise HTTPException(400, "Invalid request")
    from loyalty_models import LoyaltyPricing
    if order.sales_channel!='POS' and db.get(LoyaltyPricing,order.id) and payload.get('status')=='CONFIRMED':
        import loyalty_service
        loyalty_service.config(db,True)
        order=db.query(SalesOrder).filter_by(id=order.id).populate_existing().with_for_update().one()
        current=_verify_sales_order_products({'lines':[{'shopify_product_id':l.shopify_product_id,'shopify_variant_id':l.shopify_variant_id,'quantity':str(l.quantity)} for l in order.lines]})
        loyalty_service.freeze_order(db,order,current['lines'],user.username)
    try: order = transition_order(db, order, payload.get("status"), user.username, payload.get("reason"))
    except InvalidOrderTransition as exc: raise HTTPException(409, str(exc)) from None
    return {"order": _sales_order_payload(order)}


def _require_shopify_order_sync_enabled() -> None:
    if not settings.SHOPIFY_ORDER_SYNC_ENABLED:
        raise HTTPException(status_code=404, detail="Shopify order synchronization is disabled")


def _require_payment_tracking_enabled() -> None:
    if not settings.SALES_PAYMENT_TRACKING_ENABLED:
        raise HTTPException(status_code=404, detail="Sales payment tracking is disabled")


def _require_shopify_payment_sync_enabled() -> None:
    if not (settings.SALES_PAYMENT_TRACKING_ENABLED
            and settings.SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED
            and settings.SHOPIFY_PAYMENT_SYNC_ENABLED):
        raise HTTPException(status_code=404, detail="Shopify payment synchronization is disabled")


def _payment_payload(payment: SalesPayment) -> dict:
    return {
        "id": payment.id, "sales_order_id": payment.sales_order_id,
        "payment_method": payment.payment_method, "payment_reference": payment.payment_reference,
        "payment_category": PAYMENT_CATEGORIES.get(payment.payment_method),
        "amount": str(payment.amount), "currency": payment.currency,
        "received_amount": str(payment.actual_received),
        "excess_amount": str(payment.excess_amount),
        "excess_status": ("HELD_FOR_REVIEW" if payment.verification_status == "VERIFIED" else "UNVERIFIED" if payment.verification_status == "PENDING" else "REJECTED") if payment.excess_amount > 0 else None,
        "excess_reason": payment.excess_reason,
        "payment_date": payment.payment_date.isoformat(),
        "verification_status": payment.verification_status,
        "claimed_by": payment.claimed_by,
        "claimed_at": payment.claimed_at.isoformat() if payment.claimed_at else None,
        "verified_by": payment.verified_by,
        "verified_at": payment.verified_at.isoformat() if payment.verified_at else None,
        "rejected_by": payment.rejected_by,
        "rejected_at": payment.rejected_at.isoformat() if payment.rejected_at else None,
        "rejection_reason": payment.rejection_reason,
        "accounting_posted": payment.accounting_entry_id is not None,
        "notes": payment.notes,
    }


@app.post("/api/sales-orders/{order_id}/shopify-draft")
async def create_sales_order_shopify_draft(order_id: int, request: Request,
                                            db: Session = Depends(get_db),
                                            user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_order_sync_enabled()
    _require_sales_permission(user, "sync_shopify"); _require_csrf(request)
    try: payload = await request.json()
    except ValueError: raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(payload, dict) or payload.get("confirmation") != "CREATE SHOPIFY DRAFT":
        raise HTTPException(422, "Explicit Shopify Draft Order confirmation is required")
    order = db.query(SalesOrder).options(selectinload(SalesOrder.lines)).filter_by(id=order_id).one_or_none()
    if not order: raise HTTPException(404, "Sales order not found")
    try:
        order, created = create_shopify_draft(db, order, user.username)
    except ShopifyDraftSyncError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"created": created, "order": _sales_order_payload(order)}


@app.post("/api/sales-orders/{order_id}/shopify-refresh")
def refresh_sales_order_shopify_draft(order_id: int, request: Request,
                                       db: Session = Depends(get_db),
                                       user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_order_sync_enabled()
    _require_sales_permission(user, "sync_shopify"); _require_csrf(request)
    order = db.query(SalesOrder).options(selectinload(SalesOrder.lines)).filter_by(id=order_id).one_or_none()
    if not order: raise HTTPException(404, "Sales order not found")
    try: order = refresh_shopify_draft(db, order, user.username)
    except ShopifyDraftSyncError as exc: raise HTTPException(exc.status_code, str(exc)) from None
    return {"order": _sales_order_payload(order)}


@app.post("/api/sales-orders/{order_id}/shopify-lifecycle-reconcile")
def reconcile_sales_order_shopify_lifecycle(order_id: int, request: Request,
                                             db: Session = Depends(get_db),
                                             user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_order_sync_enabled()
    if not settings.SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED:
        raise HTTPException(status_code=404, detail="Shopify order lifecycle synchronization is disabled")
    _require_sales_permission(user, "sync_shopify"); _require_csrf(request)
    order = db.get(SalesOrder, order_id)
    if not order:
        raise HTTPException(404, "Sales order not found")
    try:
        order = reconcile_order(db, order, user.username)
    except ShopifyLifecycleError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"order": _sales_order_payload(order)}


@app.get("/api/sales-orders/{order_id}/payments")
def list_sales_order_payments(order_id: int, db: Session = Depends(get_db),
                              user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_payment_tracking_enabled()
    order = db.get(SalesOrder, order_id)
    if not order:
        raise HTTPException(404, "Sales order not found")
    payments = db.query(SalesPayment).filter_by(sales_order_id=order_id).order_by(
        SalesPayment.created_at.desc(), SalesPayment.id.desc()).all()
    return {"payments": [_payment_payload(payment) for payment in payments],
            "amount_paid": str(order.amount_paid),
            "outstanding_balance": str(max(Decimal("0.00"), Decimal(str(order.grand_total)) -
                                           Decimal(str(order.amount_paid)))),
            "payment_status": order.payment_status}


@app.post("/api/sales-orders/{order_id}/payment-claims")
async def create_sales_order_payment_claim(order_id: int, request: Request,
                                           db: Session = Depends(get_db),
                                           user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_payment_tracking_enabled()
    _require_sales_permission(user, "record_payment_claim"); _require_csrf(request)
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid JSON") from None
    try:
        payment, created = record_payment_claim(
            db, order_id, payload, user.username, request.headers.get("Idempotency-Key", ""))
    except PaymentValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return JSONResponse({"created": created, "payment": _payment_payload(payment)},
                        status_code=201 if created else 200)


@app.post("/api/sales-orders/{order_id}/payments/{payment_id}/verify")
def verify_sales_order_payment(order_id: int, payment_id: int, request: Request,
                               db: Session = Depends(get_db),
                               user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_payment_tracking_enabled()
    _require_sales_permission(user, "verify_payment"); _require_csrf(request)
    try:
        payment, changed = decide_payment(
            db, order_id, payment_id, approve=True, actor=user.username,
            idempotency_key=request.headers.get("Idempotency-Key", ""))
    except PaymentValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"changed": changed, "payment": _payment_payload(payment)}


@app.post("/api/sales-orders/{order_id}/payments/{payment_id}/reject")
async def reject_sales_order_payment(order_id: int, payment_id: int, request: Request,
                                     db: Session = Depends(get_db),
                                     user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_payment_tracking_enabled()
    _require_sales_permission(user, "verify_payment"); _require_csrf(request)
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid JSON") from None
    try:
        payment, changed = decide_payment(
            db, order_id, payment_id, approve=False, actor=user.username,
            idempotency_key=request.headers.get("Idempotency-Key", ""),
            reason=payload.get("reason") if isinstance(payload, dict) else None)
    except PaymentValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"changed": changed, "payment": _payment_payload(payment)}


@app.post("/api/sales-orders/{order_id}/shopify-payment-refresh")
def refresh_sales_order_shopify_payment(order_id: int, request: Request,
                                        db: Session = Depends(get_db),
                                        user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_payment_tracking_enabled()
    _require_shopify_order_sync_enabled(); _require_sales_permission(user, "sync_shopify")
    _require_csrf(request)
    order = db.get(SalesOrder, order_id)
    if not order:
        raise HTTPException(404, "Sales order not found")
    try:
        order = refresh_shopify_payment_status(db, order)
    except PaymentValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"order": _sales_order_payload(order),
            "shopify_financial_status": order.shopify_financial_status,
            "reconciliation_status": order.shopify_payment_reconciliation_status,
            "warning": order.shopify_payment_reconciliation_warning}


def _payment_sync_payload(operation: ShopifyPaymentSyncOperation) -> dict:
    return {"operation_id": operation.operation_id, "status": operation.status,
            "mutation_name": operation.mutation_name, "intended_amount": str(operation.intended_amount),
            "currency": operation.currency, "shopify_order_id": operation.shopify_order_id,
            "preflight_financial_status": operation.preflight_financial_status,
            "preflight_shopify_outstanding": str(operation.preflight_shopify_outstanding),
            "preflight_expires_at": operation.preflight_expires_at.isoformat(),
            "shopify_transaction_id": operation.shopify_transaction_id,
            "error_summary": operation.error_summary,
            "approved_by": operation.approved_by,
            "completed_at": operation.completed_at.isoformat() if operation.completed_at else None}


@app.post("/api/sales-orders/{order_id}/shopify-payment-sync/preflight")
def preflight_shopify_payment_sync(order_id: int, request: Request, db: Session = Depends(get_db),
                                   user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_payment_sync_enabled()
    _require_sales_permission(user, "sync_shopify_payment"); _require_csrf(request)
    try:
        operation = create_preflight(db, order_id, user.username,
                                     request.headers.get("Idempotency-Key", ""))
    except ShopifyPaymentSyncError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"operation": _payment_sync_payload(operation)}


@app.post("/api/sales-orders/{order_id}/shopify-payment-sync/{operation_id}/execute")
async def execute_shopify_payment_sync(order_id: int, operation_id: str, request: Request,
                                       db: Session = Depends(get_db), user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_payment_sync_enabled()
    _require_sales_permission(user, "sync_shopify_payment"); _require_csrf(request)
    try: payload = await request.json()
    except ValueError: raise HTTPException(400, "Invalid JSON") from None
    try:
        operation = execute_operation(db, order_id, operation_id, user.username,
                                      payload.get("confirmation") if isinstance(payload, dict) else "")
    except ShopifyPaymentSyncError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    return {"operation": _payment_sync_payload(operation)}


@app.post("/api/sales-orders/{order_id}/shopify-payment-sync/{operation_id}/recover")
def recover_shopify_payment_sync(order_id: int, operation_id: str, request: Request,
                                 db: Session = Depends(get_db), user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_shopify_payment_sync_enabled()
    _require_sales_permission(user, "sync_shopify_payment"); _require_csrf(request)
    try: operation = recover_operation(db, order_id, operation_id, user.username)
    except ShopifyPaymentSyncError as exc: raise HTTPException(exc.status_code, str(exc)) from None
    return {"operation": _payment_sync_payload(operation)}


def _require_fulfillment_enabled():
    if not settings.SALES_FULFILLMENT_ENABLED: raise HTTPException(404, "Sales fulfillment is disabled")


@app.get("/crm/fulfillments", response_class=HTMLResponse)
def fulfillment_dashboard(request: Request, status_filter: str = "", courier: str = "",
                          q: str = "", db: Session = Depends(get_db), user: User = Depends(require_user)):
    _require_sales_orders_enabled(); _require_fulfillment_enabled()
    query=db.query(SalesFulfillment,SalesOrder,SalesDeliveryDetail).join(
        SalesOrder,SalesOrder.id==SalesFulfillment.sales_order_id).outerjoin(
        SalesDeliveryDetail,SalesDeliveryDetail.fulfillment_id==SalesFulfillment.id)
    from external_sales_access import orders as external_order_scope
    query=query.filter(SalesFulfillment.sales_order_id.in_(external_order_scope(db.query(SalesOrder.id),user)))
    if status_filter:query=query.filter(SalesFulfillment.status==status_filter)
    if courier:query=query.filter(SalesDeliveryDetail.courier_name.ilike(f"%{courier[:100]}%"))
    if q:query=query.filter(or_(SalesOrder.internal_order_number.ilike(f"%{q[:100]}%"),SalesOrder.customer_name.ilike(f"%{q[:100]}%")))
    rows=query.order_by(SalesFulfillment.updated_at.desc()).limit(200).all()
    return templates.TemplateResponse("fulfillments.html",{"request":request,"page_title":"Fulfillments",
        "rows":rows,"status_filter":status_filter,"courier":courier,"q":q,"user":user})


@app.post("/api/sales-orders/{order_id}/fulfillments")
async def create_order_fulfillment(order_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_sales_orders_enabled();_require_fulfillment_enabled();_require_sales_permission(user,"fulfill_operate");_require_csrf(request)
    try:payload=await request.json()
    except ValueError:payload={}
    try:result=create_full_fulfillment(db,order_id,user.username,request.headers.get("Idempotency-Key",""),(payload or {}).get("assigned_staff"))
    except FulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"id":result.id,"reference":result.fulfillment_reference,"status":result.status,"version":result.version}


@app.post("/api/fulfillments/{fulfillment_id}/transition")
async def fulfillment_transition(fulfillment_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_fulfillment_enabled();_require_sales_permission(user,"fulfill_operate");_require_csrf(request)
    try:payload=await request.json()
    except ValueError:raise HTTPException(400,"Invalid JSON") from None
    try:result=transition_fulfillment(db,fulfillment_id,str(payload.get("status") or ""),user.username,
        request.headers.get("Idempotency-Key",""),payload.get("reason"),payload.get("version"),user.role=="ADMIN")
    except FulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"id":result.id,"status":result.status,"version":result.version}


@app.post("/api/fulfillments/{fulfillment_id}/delivery")
async def fulfillment_delivery(fulfillment_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_fulfillment_enabled()
    if not settings.SALES_DELIVERY_TRACKING_ENABLED:raise HTTPException(404,"Sales delivery tracking is disabled")
    _require_sales_permission(user,"fulfill_operate");_require_csrf(request)
    try:payload=await request.json()
    except ValueError:raise HTTPException(400,"Invalid JSON") from None
    try:detail=update_delivery(db,fulfillment_id,payload,user.username,request.headers.get("Idempotency-Key",""))
    except FulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"delivery_method":detail.delivery_method,"tracking_number":detail.tracking_number}


@app.post("/api/fulfillments/{fulfillment_id}/shopify/preflight")
def fulfillment_shopify_preflight(fulfillment_id:int,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_fulfillment_enabled()
    if not settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED:raise HTTPException(404,"Shopify fulfillment synchronization is disabled")
    _require_sales_permission(user,"fulfill_admin");_require_csrf(request)
    try:op=create_fulfillment_preflight(db,fulfillment_id,user.username,request.headers.get("Idempotency-Key",""))
    except ShopifyFulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"operation_id":op.operation_id,"status":op.status,
        "fulfillment_id":op.fulfillment_id,"shopify_order_id":op.shopify_order_id,
        "preflight_expires_at":op.preflight_expires_at.isoformat()+"Z",
        "preflight":json.loads(op.preflight_json)}


@app.post("/api/fulfillments/{fulfillment_id}/shopify/{operation_id}/execute")
async def fulfillment_shopify_execute(fulfillment_id:int,operation_id:str,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_fulfillment_enabled()
    if not settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED:raise HTTPException(404,"Shopify fulfillment synchronization is disabled")
    _require_sales_permission(user,"fulfill_admin");_require_csrf(request)
    payload=await request.json()
    try:op=execute_shopify_fulfillment(db,fulfillment_id,operation_id,user.username,payload.get("confirmation") or "")
    except ShopifyFulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"operation_id":op.operation_id,"status":op.status,"shopify_fulfillment_id":op.shopify_fulfillment_id}


@app.post("/api/fulfillments/{fulfillment_id}/shopify/{operation_id}/reconcile")
def fulfillment_shopify_reconcile(fulfillment_id:int,operation_id:str,request:Request,db:Session=Depends(get_db),user:User=Depends(require_user)):
    _require_fulfillment_enabled()
    if not settings.SHOPIFY_FULFILLMENT_SYNC_ENABLED:raise HTTPException(404,"Shopify fulfillment synchronization is disabled")
    _require_sales_permission(user,"fulfill_admin");_require_csrf(request)
    try:op=reconcile_shopify_fulfillment(db,fulfillment_id,operation_id,user.username)
    except ShopifyFulfillmentError as exc:raise HTTPException(exc.status_code,str(exc)) from None
    return {"operation_id":op.operation_id,"status":op.status,"shopify_fulfillment_id":op.shopify_fulfillment_id}


from learning_routes import build_router as build_learning_router
app.include_router(build_learning_router(get_db,require_user,_require_csrf,_csrf_token))


from voice_playback_routes import build_router as build_voice_playback_router
app.include_router(build_voice_playback_router(get_db, require_user, _csrf_token, templates))


@app.get("/crm/bot-management", response_class=HTMLResponse)
@app.get("/crm/bot-management/{section}", response_class=HTMLResponse)
def bot_management(request: Request, section: str = "overview", db: Session = Depends(get_db),
                   user: User = Depends(require_user)):
    if section == "voice-diagnostics":
        if user.role != "ADMIN":raise HTTPException(403,"Administrator access required")
        from voice_production_diagnostics import runtime_report, attempt_report, recent_attempts, lookup_saved_message
        route=request.query_params.get("route","saved")
        if route not in {"saved","browser"}:raise HTTPException(422,"Choose saved or browser route")
        attempt_id=request.query_params.get("attempt_id")
        if attempt_id is not None and (not attempt_id.isdigit() or len(attempt_id)>10 or int(attempt_id)<1):
            raise HTTPException(422,"Use a positive internal attempt ID")
        message_id=request.query_params.get("message_id")
        recording_id=request.query_params.get("recording_id")
        for value in (message_id,recording_id):
            if value is not None and (not value.isdigit() or len(value)>10 or int(value)<1):raise HTTPException(422,"Use positive internal IDs")
        if message_id and (attempt_id or route!='saved'):raise HTTPException(422,"Use message lookup for saved route without attempt ID")
        report=lookup_saved_message(db,int(message_id),int(recording_id) if recording_id else None) if message_id else attempt_report(db,route,int(attempt_id)) if attempt_id else None
        return templates.TemplateResponse("voice_diagnostics.html",{"request":request,"user":user,
            "page_title":"Voice delivery diagnostics","runtime_json":json.dumps(runtime_report(db,context="web"),indent=2,default=str),
            "trace_json":json.dumps(report,indent=2,default=str) if report else None,
            "recent_json":json.dumps(recent_attempts(db),indent=2,default=str),
            "diagnostic_csrf":_csrf_token(request),"selected_attempt":report if report and report.get("attempt_id") else None},headers={"Cache-Control":"private, no-store"})
    if section == "learning":
        from learning_routes import authorize
        authorize(user)
        return templates.TemplateResponse("learning_center.html", {"request":request,"user":user,
            "active":"learning","page_title":"AI Learning Center"},headers={"Cache-Control":"private, no-store"})
    allowed = {"overview", "instructions", "policies", "catalog", "rules", "faqs", "test", "versions", "ads", "settings"}
    if section not in allowed:
        raise HTTPException(status_code=404)
    if section == "ads":
        quick_messages.authorize(user, manage=True)
    collections, catalog_error = [], None
    if section == "catalog":
        query = str(request.query_params.get("q", "")).strip()
        collection_query = db.query(ShopifyCollectionReference).filter_by(active=True)
        if query:
            collection_query = collection_query.filter(or_(
                ShopifyCollectionReference.title.ilike(f"%{query}%"),
                ShopifyCollectionReference.handle.ilike(f"%{query}%")))
        collections = collection_query.order_by(ShopifyCollectionReference.title).limit(100).all()
    return templates.TemplateResponse("bot_management.html", _bot_page_context(
        request, db, section, collections=collections, catalog_error=catalog_error, user=user),
        headers={"Cache-Control":"private, no-store"})


@app.post("/crm/bot-management/voice-diagnostics/meta", response_class=HTMLResponse)
def inspect_owner_voice_media(request: Request, route: str = Form(...), attempt_id: int = Form(...,ge=1),
                              owner_confirm: bool = Form(False), csrf_token: str = Form(...),
                              db: Session = Depends(get_db), user: User = Depends(require_user)):
    if user.role != "ADMIN":raise HTTPException(403,"Administrator access required")
    expected=request.session.get("csrf_token","")
    if not expected or not hmac.compare_digest(csrf_token,expected):raise HTTPException(403,"Invalid CSRF token")
    if not owner_confirm:raise HTTPException(400,"Confirm this is the owner-authorized test media")
    if route not in {"saved","browser"}:raise HTTPException(422,"Choose saved or browser route")
    from voice_production_diagnostics import runtime_report, attempt_report, recent_attempts, retrieve_meta, expected_upload, same_fingerprints
    report=attempt_report(db,route,attempt_id)
    if report.get("error"):raise HTTPException(404,"Voice attempt not found")
    report["meta_retrieval"]=retrieve_meta(report.get("meta_media_id"),expected_upload(report))
    current=report.get("current_stored_bytes");download=report["meta_retrieval"].get("downloaded")
    report["current_saved_file_matches_downloaded_meta_media"]=same_fingerprints(current,download)
    return templates.TemplateResponse("voice_diagnostics.html",{"request":request,"user":user,
        "page_title":"Voice delivery diagnostics","runtime_json":json.dumps(runtime_report(db,context="web"),indent=2,default=str),
        "trace_json":json.dumps(report,indent=2,default=str),"recent_json":json.dumps(recent_attempts(db),indent=2,default=str),
        "diagnostic_csrf":_csrf_token(request),"selected_attempt":report},headers={"Cache-Control":"private, no-store"})


@app.get("/crm/whatsapp/api/global-ai-state")
def global_ai_state(response: Response, db: Session = Depends(get_db), user: User = Depends(require_user)):
    response.headers["Cache-Control"] = "private, no-store"
    value = global_ai_control.display_state(db)
    if not value["available"]:
        response.status_code = 503
    return value


@app.post("/crm/bot-management/global-ai")
def set_global_ai(request: Request, enabled: bool = Form(False),
                  expected_generation: int = Form(...), confirm: str = Form(...),
                  csrf_token: str = Form(...), db: Session = Depends(get_db),
                  user: User = Depends(require_user)):
    if user.role != "ADMIN":
        raise HTTPException(403, "Only administrators can change global AI auto replies")
    expected_token = request.session.get("csrf_token", "")
    if not expected_token or not hmac.compare_digest(csrf_token, expected_token):
        raise HTTPException(403, "Invalid CSRF token")
    if confirm != "CONFIRM" or expected_generation < 0:
        raise HTTPException(400, "Type CONFIRM to change the global AI state")
    try:
        global_ai_control.change(db, enabled=enabled, expected_generation=expected_generation, actor=user.username)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "Global AI state could not be confirmed. Reload Settings to check the state.") from None
    return RedirectResponse("/crm/bot-management/settings", status_code=303)


@app.post("/crm/bot-management/settings")
def bot_save_settings(
    request: Request, instructions: str = Form(...), maximum_products: int = Form(...),
    reply_in_customer_language: bool = Form(False), ask_one_question: bool = Form(False),
    moderate_emojis: bool = Form(False), concise: bool = Form(False),
    send_product_images: bool = Form(False), automatic_product_attachments: bool = Form(False),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    snapshot, _ = get_snapshot(db, draft=True)
    snapshot["global"].update({
        "instructions": instructions.strip(), "maximum_products": maximum_products,
        "reply_in_customer_language": reply_in_customer_language,
        "ask_one_question": ask_one_question, "moderate_emojis": moderate_emojis,
        "concise": concise, "send_product_images": send_product_images,
        "automatic_product_attachments": automatic_product_attachments,
    })
    save_draft(db, snapshot, user.username, "Updated response settings and global instructions")
    return RedirectResponse("/crm/bot-management/instructions", status_code=303)


@app.post("/crm/bot-management/ad-reply")
def bot_save_ad_reply(request: Request, source_id: str = Form(...), title: str = Form(...),
    first_reply: str = Form(...), contents: str = Form(...), pack_price: str = Form(...),
    delivery_price: str = Form(...), expires_on: str = Form(...), enabled: bool = Form(False),
    csrf_token: str = Form(""), db: Session = Depends(get_db), user: User = Depends(require_user)):
    quick_messages.authorize(user, manage=True)
    expected = request.session.get("csrf_token", "")
    if not csrf_token or not expected or not hmac.compare_digest(csrf_token, expected):
        raise HTTPException(403, "Invalid CSRF token")
    from ad_campaign_service import validate_rules
    rule = {"source_id": source_id.strip(), "title": title.strip(), "first_reply": first_reply.strip(),
        "contents": contents.strip(), "pack_price": pack_price.strip(), "delivery_price": delivery_price.strip(),
        "expires_on": expires_on.strip(), "enabled": enabled}
    errors = validate_rules([rule])
    if errors: raise HTTPException(422, " ".join(errors))
    rule["pack_price"] = str(Decimal(rule["pack_price"]).quantize(Decimal("0.01")))
    rule["delivery_price"] = str(Decimal(rule["delivery_price"]).quantize(Decimal("0.01")))
    snapshot, _ = get_snapshot(db, draft=True)
    snapshot["ad_replies"] = [item for item in snapshot.get("ad_replies", []) if item.get("source_id") != rule["source_id"]] + [rule]
    errors = validate_rules(snapshot["ad_replies"])
    if errors: raise HTTPException(422, " ".join(errors))
    save_draft(db, snapshot, user.username, f"Updated ad reply: {rule['source_id']}")
    return RedirectResponse("/crm/bot-management/ads?ad_id=" + rule["source_id"], status_code=303)


@app.post("/crm/bot-management/vision")
def bot_save_vision(
    enabled: bool = Form(False), model: str = Form("gpt-4.1-mini"),
    max_image_bytes: int = Form(4 * 1024 * 1024), timeout_seconds: int = Form(12),
    fallback_en: str = Form(...), fallback_si: str = Form(...),
    db: Session = Depends(get_db), user: User = Depends(require_user),
):
    snapshot, _ = get_snapshot(db, draft=True)
    snapshot["vision"] = {"enabled": enabled, "model": model, "max_image_bytes": max_image_bytes,
                          "timeout_seconds": timeout_seconds, "fallback_en": fallback_en.strip(), "fallback_si": fallback_si.strip()}
    errors, _ = validate_snapshot(snapshot)
    if errors:
        raise HTTPException(status_code=422, detail=" ".join(errors))
    save_draft(db, snapshot, user.username, "Updated draft image understanding settings")
    return RedirectResponse("/crm/bot-management/instructions", status_code=303)


@app.post("/crm/bot-management/bicycle")
async def bot_save_bicycle(request: Request, db: Session = Depends(get_db),
                            user: User = Depends(require_user)):
    form = await request.form()
    snapshot, _ = get_snapshot(db, draft=True)
    rules = []
    for index in range(4):
        end_value = str(form.get(f"age_to_{index}", "")).strip()
        rules.append({"from": int(form[f"age_from_{index}"]),
                      "to": int(end_value) if end_value else None,
                      "size": int(form[f"size_{index}"]),
                      "enabled": form.get(f"enabled_{index}") == "on"})
    charges = {str(size): str(Decimal(str(form[f"charge_{size}"])).quantize(Decimal("0.01")))
               for size in (12, 16, 20, 26)}
    snapshot["bicycle"]["age_rules"] = rules
    snapshot["bicycle"]["service_charges"] = charges
    snapshot["bicycle"]["free_islandwide_delivery"] = form.get("free_delivery") == "on"
    snapshot["delivery"]["minimum_working_days"] = int(form["delivery_min"])
    snapshot["delivery"]["maximum_working_days"] = int(form["delivery_max"])
    save_draft(db, snapshot, user.username, "Updated bicycle, service and delivery rules")
    return RedirectResponse("/crm/bot-management/rules", status_code=303)


@app.post("/crm/bot-management/entry")
def bot_add_entry(
    kind: str = Form(...), scope: str = Form(...), scope_reference: str = Form(""),
    title: str = Form(...), topic: str = Form(""), content: str = Form(...),
    tags: str = Form(""), db: Session = Depends(get_db), user: User = Depends(require_user),
):
    kind = kind.upper()
    scope = scope.upper()
    if kind not in {"KNOWLEDGE", "POLICY", "FAQ"} or scope not in {"GLOBAL", "COLLECTION", "PRODUCT"}:
        raise HTTPException(400, "Invalid entry type or scope")
    if not title.strip() or not content.strip() or len(content) > 10000:
        raise HTTPException(400, "Title and approved content are required")
    reference = scope_reference.strip()
    if scope == "GLOBAL" and reference:
        raise HTTPException(400, "Global content must not select a Shopify item")
    if scope == "COLLECTION":
        valid = db.query(ShopifyCollectionReference).filter_by(handle=reference, active=True).first()
        if not valid: raise HTTPException(400, "Select a valid Shopify collection")
    if scope == "PRODUCT":
        try:
            valid_product = get_product_by_handle(reference) if reference else None
        except ShopifyCatalogError:
            raise HTTPException(503, "Shopify product validation is temporarily unavailable") from None
        if not valid_product:
            raise HTTPException(400, "Select a valid Shopify product")
    snapshot, _ = get_snapshot(db, draft=True)
    bucket = {"KNOWLEDGE": "knowledge", "POLICY": "policies", "FAQ": "faqs"}[kind]
    entries = snapshot.setdefault(bucket, [])
    entries.append({"id": max([int(item.get("id", 0)) for item in entries] + [0]) + 1,
                    "title": title.strip(), "topic": topic.strip(), "content": content.strip(),
                    "scope": scope, "scope_reference": reference,
                    "scope_reference_title": (valid_product.get("title")
                                              if scope == "PRODUCT" else None),
                    "tags": tags.strip(), "enabled": True, "archived": False,
                    "updated_at": datetime.utcnow().isoformat()})
    save_draft(db, snapshot, user.username, f"Added draft {kind.lower()}: {title.strip()}")
    return RedirectResponse(f"/crm/bot-management/{'faqs' if kind == 'FAQ' else 'policies' if kind == 'POLICY' else 'catalog'}", status_code=303)


@app.post("/crm/bot-management/publish")
def bot_publish(confirm: str = Form(""), change_summary: str = Form(""),
                db: Session = Depends(get_db), user: User = Depends(require_user)):
    if confirm != "PUBLISH":
        raise HTTPException(400, "Explicit publish confirmation is required")
    draft, _ = get_snapshot(db, draft=True)
    active_collections = {row.handle for row in db.query(ShopifyCollectionReference).filter_by(
        active=True).all()}
    for bucket in ("knowledge", "policies", "faqs"):
        for entry in draft.get(bucket, []):
            if entry.get("scope") == "COLLECTION" and entry.get("scope_reference") not in active_collections:
                raise HTTPException(400, f"{entry.get('title', 'Entry')} selects a Shopify collection that no longer exists")
            if entry.get("scope") == "PRODUCT":
                try: valid_product = get_product_by_handle(str(entry.get("scope_reference") or ""))
                except ShopifyCatalogError: raise HTTPException(503, "Shopify validation is temporarily unavailable") from None
                if not valid_product:
                    raise HTTPException(400, f"{entry.get('title', 'Entry')} selects a Shopify product that no longer exists")
    for flow in draft.get("guided_flows", []):
        if flow.get("collection_reference") not in active_collections:
            raise HTTPException(400, "A guided flow collection no longer exists in Shopify")
        for rule in flow.get("rules", []):
            action = rule.get("action", {})
            if action.get("type") == "CHOOSE_COLLECTION" and action.get("collection_reference") not in active_collections:
                raise HTTPException(400, f"Rule {rule.get('name', '')} has no valid Shopify target collection")
    try:
        publish_bot_config(db, user.username, change_summary)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return RedirectResponse("/crm/bot-management/versions", status_code=303)


@app.post("/crm/bot-management/versions/{version}/restore")
def bot_restore(version: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    try:
        restore_as_draft(db, version, user.username)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return RedirectResponse("/crm/bot-management/versions", status_code=303)


@app.post("/crm/bot-management/test", response_class=HTMLResponse)
def bot_test(request: Request, message: str = Form(...), mode: str = Form("live"),
             db: Session = Depends(get_db), user: User = Depends(require_user)):
    draft = mode == "draft"
    snapshot, version = get_snapshot(db, draft=draft)
    preference = detect_bicycle_preference(message)
    age = extract_child_age(message)
    trace = {"category": "Bicycles" if is_bicycle_request(message) else "General",
             "mode": "DRAFT" if draft else "LIVE", "version": version,
             "gender": preference, "age": age, "size": None, "matched_rule": None}
    if trace["category"] == "Bicycles" and age is not None:
        try:
            size, _ = configured_bicycle_size(db, age, draft=draft)
            trace["size"] = size
            trace["matched_rule"] = next((rule for rule in snapshot["bicycle"]["age_rules"]
                                           if rule.get("enabled") and age >= rule["from"] and
                                           (rule.get("to") is None or age <= rule["to"])), None)
            response = f"For a {age}-year-old, a {size}-inch bicycle is an age-based starting point."
        except ValueError:
            response = "No approved bicycle recommendation rule covers that age."
    else:
        response = "Simulation identified a general enquiry. No external message or business record was created."
    return templates.TemplateResponse("bot_management.html", _bot_page_context(
        request, db, "test", user=user, simulation={"message": message, "response": response, "trace": trace}))


@app.post("/crm/bot-management/catalog/refresh")
def bot_refresh_catalog(db: Session = Depends(get_db), user: User = Depends(require_user)):
    # Read-only Shopify discovery. The catalogue remains in Shopify and is not duplicated.
    try:
        collections = discover_collections()
        now = datetime.utcnow()
        seen = set()
        for collection in collections:
            if not collection.get("id") or not collection.get("handle"): continue
            seen.add(collection["id"])
            cached = db.query(ShopifyCollectionReference).filter_by(
                shopify_id=collection["id"]).one_or_none()
            if cached is None:
                cached = ShopifyCollectionReference(shopify_id=collection["id"],
                    handle=collection["handle"], title=collection["title"] or collection["handle"])
                db.add(cached)
            cached.handle = collection["handle"]
            cached.title = collection.get("title") or collection["handle"]
            cached.product_count, cached.active = collection.get("product_count"), True
            cached.last_seen_at = cached.refreshed_at = now
        if seen:
            db.query(ShopifyCollectionReference).filter(
                ShopifyCollectionReference.shopify_id.notin_(seen)).update(
                    {ShopifyCollectionReference.active: False}, synchronize_session=False)
        summary = f"Read-only Shopify collection discovery found {len(collections)} collections"
    except ShopifyCatalogError:
        summary = "Shopify collection discovery was unavailable; no catalogue data changed"
    db.add(BotAuditEvent(action="SHOPIFY_REFRESH", summary=summary, actor=user.username))
    db.commit()
    return RedirectResponse("/crm/bot-management/catalog", status_code=303)


@app.get("/crm/bot-management/api/products")
def bot_product_search(q: str = Query("", max_length=100),
                       limit: int = Query(20, ge=1, le=25),
                       cursor: str | None = Query(None, max_length=500,
                                                  pattern=r"^[A-Za-z0-9_+=/.-]+$"),
                       user: User = Depends(require_user)):
    """Authenticated, bounded proxy for the reusable Shopify product picker."""
    try:
        result = search_products_for_management(q, limit, cursor)
    except ShopifyCatalogError:
        logger.warning("Shopify management product search unavailable")
        raise HTTPException(503, "Shopify product search is temporarily unavailable") from None
    allowed = ("title", "handle", "vendor", "product_type", "featured_image", "status")
    return {"products": [{key: product.get(key) for key in allowed}
                         for product in result["products"]],
            "next_cursor": result.get("next_cursor"),
            "has_next_page": result.get("has_next_page", False)}


@app.get("/crm/bot-management/catalog/collection/{handle}", response_class=HTMLResponse)
def bot_collection_workspace(request: Request, handle: str, tab: str = "overview", q: str = "",
                             db: Session = Depends(get_db), user: User = Depends(require_user)):
    collection = db.query(ShopifyCollectionReference).filter_by(handle=handle, active=True).one_or_none()
    if not collection: raise HTTPException(404, "Shopify collection was not found")
    if tab not in {"overview", "knowledge", "guided", "rules", "faqs", "products", "test"}:
        raise HTTPException(404)
    products, error = [], None
    if tab == "products":
        try: products = products_for_collection(collection.shopify_id, q, 20)
        except ShopifyCatalogError: error = "Shopify products are temporarily unavailable."
    return templates.TemplateResponse("bot_collection.html", _bot_page_context(
        request, db, "catalog", collection=collection, workspace_tab=tab,
        products=products, catalog_error=error, user=user))


@app.post("/crm/bot-management/catalog/collection/{handle}/question")
async def bot_add_guided_question(handle: str, request: Request, db: Session = Depends(get_db),
                                  user: User = Depends(require_user)):
    collection = db.query(ShopifyCollectionReference).filter_by(handle=handle, active=True).first()
    if not collection: raise HTTPException(404, "Shopify collection was not found")
    form = await request.form()
    key = str(form.get("key", "")).strip().lower()
    answer_type = str(form.get("answer_type", "")).upper()
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,49}", key):
        raise HTTPException(400, "Question key must use lowercase letters, numbers or underscores")
    if answer_type not in {"CHOICE", "NUMBER", "YES_NO", "TEXT"}:
        raise HTTPException(400, "Invalid answer type")
    choices = [x.strip() for x in str(form.get("choices", "")).split(",") if x.strip()]
    if answer_type == "CHOICE" and len(choices) < 2:
        raise HTTPException(400, "Choice questions require at least two choices")
    snapshot, _ = get_snapshot(db, draft=True)
    flows = snapshot.setdefault("guided_flows", [])
    flow = next((x for x in flows if x.get("collection_reference") == handle), None)
    if flow is None:
        flow = {"collection_reference": handle, "enabled": True, "questions": [], "rules": []}
        flows.append(flow)
    if any(q.get("key") == key for q in flow["questions"]):
        raise HTTPException(400, "Question key already exists")
    flow["questions"].append({"label": str(form.get("label", "")).strip()[:100], "key": key,
        "text": str(form.get("text", "")).strip()[:1000],
        "text_si": str(form.get("text_si", "")).strip()[:1000], "answer_type": answer_type,
        "choices": choices, "required": form.get("required") == "on",
        "display_order": int(form.get("display_order", len(flow["questions"]) + 1)), "enabled": True})
    flow["questions"].sort(key=lambda q: q["display_order"])
    save_draft(db, snapshot, user.username, f"Added guided question to {collection.title}")
    return RedirectResponse(f"/crm/bot-management/catalog/collection/{handle}?tab=guided", 303)


@app.post("/crm/bot-management/catalog/collection/{handle}/rule")
async def bot_add_guided_rule(handle: str, request: Request, db: Session = Depends(get_db),
                              user: User = Depends(require_user)):
    collection = db.query(ShopifyCollectionReference).filter_by(handle=handle, active=True).first()
    if not collection: raise HTTPException(404, "Shopify collection was not found")
    form = await request.form()
    operator, action_type = str(form.get("operator", "")).upper(), str(form.get("action_type", "")).upper()
    if operator not in {"EQUALS", "BETWEEN", "CONTAINS"} or action_type not in {
            "SET_ATTRIBUTE", "CHOOSE_COLLECTION", "PRODUCT_FILTER", "SET_VALUE", "ASK_NEXT", "NO_MATCH"}:
        raise HTTPException(400, "Unsupported rule condition or action")
    target = str(form.get("target_collection", "")).strip()
    if action_type == "CHOOSE_COLLECTION" and not db.query(ShopifyCollectionReference).filter_by(
            handle=target, active=True).first():
        raise HTTPException(400, "Select a valid Shopify target collection")
    snapshot, _ = get_snapshot(db, draft=True)
    flow = next((x for x in snapshot.setdefault("guided_flows", [])
                 if x.get("collection_reference") == handle), None)
    if not flow: raise HTTPException(400, "Create a guided question before adding rules")
    if str(form.get("key", "")) not in {q["key"] for q in flow["questions"]}:
        raise HTTPException(400, "Select an existing guided question")
    flow["rules"].append({"name": str(form.get("name", "Recommendation rule")).strip()[:150],
        "conditions": [{"key": form["key"], "operator": operator, "value": str(form.get("value", ""))[:200],
                        "value_to": str(form.get("value_to", ""))[:200]}],
        "action": {"type": action_type, "key": str(form.get("action_key", ""))[:100],
                   "value": str(form.get("action_value", ""))[:200], "collection_reference": target},
        "enabled": True})
    save_draft(db, snapshot, user.username, f"Added recommendation rule to {collection.title}")
    return RedirectResponse(f"/crm/bot-management/catalog/collection/{handle}?tab=rules", 303)


@app.get("/crm", response_class=HTMLResponse)
def crm_dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    import crm_dashboard_service
    return templates.TemplateResponse('crm_dashboard.html',{'request':request,'user':user,'page_title':'CRM Dashboard',
        'dashboard_presets':crm_dashboard_service.PRESETS,'dashboard_sources':crm_dashboard_service.SOURCES,
        'dashboard_whatsapp':staff_access.allowed(user,'whatsapp'),'dashboard_leads':staff_access.allowed(user,'leads')},headers={'Cache-Control':'private, no-store'})


from crm_whatsapp_leads import build_router as build_whatsapp_leads_router
app.include_router(build_whatsapp_leads_router(get_db,require_user,_require_csrf,_csrf_token,LEAD_STATUSES,_referral_preview_tag,_normalize_whatsapp_phone,status_labels=LEAD_STATUS_LABELS))


@app.get("/crm/leads", response_class=HTMLResponse)
def crm_leads(
    request: Request,
    query: str = "",
    range_type: str = "this_week",
    date_from: str = "",
    date_to: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    _csrf_token(request)
    lead_query = db.query(Lead)
    today = date.today()

    selected_range = (range_type or "this_week").strip().lower()
    start_date = today - timedelta(days=today.weekday())
    end_date = today

    if selected_range == "today":
        start_date = today
        end_date = today
    elif selected_range == "yesterday":
        start_date = today - timedelta(days=1)
        end_date = today - timedelta(days=1)
    elif selected_range == "day_before_yesterday":
        start_date = today - timedelta(days=2)
        end_date = today - timedelta(days=2)
    elif selected_range == "this_month":
        start_date = today.replace(day=1)
    elif selected_range == "last_week":
        current_week_start = today - timedelta(days=today.weekday())
        start_date = current_week_start - timedelta(days=7)
        end_date = current_week_start - timedelta(days=1)
    elif selected_range == "last_month":
        first_day_this_month = today.replace(day=1)
        end_date = first_day_this_month - timedelta(days=1)
        start_date = end_date.replace(day=1)
    elif selected_range == "this_year":
        start_date = date(today.year, 1, 1)
    elif selected_range == "last_year":
        start_date = date(today.year - 1, 1, 1)
        end_date = date(today.year - 1, 12, 31)
    elif selected_range == "this_quarter":
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        start_date = date(today.year, quarter_start_month, 1)
    elif selected_range == "last_quarter":
        current_quarter = (today.month - 1) // 3 + 1
        if current_quarter == 1:
            last_quarter_year = today.year - 1
            last_quarter_start_month = 10
        else:
            last_quarter_year = today.year
            last_quarter_start_month = (current_quarter - 2) * 3 + 1
        start_date = date(last_quarter_year, last_quarter_start_month, 1)
        if last_quarter_start_month == 10:
            end_date = date(last_quarter_year, 12, 31)
        else:
            next_quarter_start = date(last_quarter_year, last_quarter_start_month + 3, 1)
            end_date = next_quarter_start - timedelta(days=1)
    elif selected_range == "custom":
        parsed_from = None
        parsed_to = None
        try:
            parsed_from = datetime.strptime(date_from, "%Y-%m-%d").date() if date_from else None
        except ValueError:
            parsed_from = None
        try:
            parsed_to = datetime.strptime(date_to, "%Y-%m-%d").date() if date_to else None
        except ValueError:
            parsed_to = None

        if parsed_from and parsed_to:
            start_date, end_date = sorted([parsed_from, parsed_to])
        elif parsed_from:
            start_date, end_date = parsed_from, today
        elif parsed_to:
            start_date, end_date = parsed_to, parsed_to
    else:
        selected_range = "this_week"

    lead_query = lead_query.filter(func.date(Lead.created_at).between(start_date, end_date))

    search_query = (query or "").strip()
    if search_query:
        query_filter = f"%{search_query}%"
        lead_query = lead_query.filter(
            or_(
                Lead.customer_name.ilike(query_filter),
                Lead.mobile.ilike(query_filter),
                Lead.city.ilike(query_filter),
                Lead.product_interest.ilike(query_filter),
                Lead.lead_no.ilike(query_filter),
                Lead.assigned_to.ilike(query_filter),
                Lead.notes.ilike(query_filter),
            )
        )

    leads = lead_query.order_by(Lead.created_at.desc(), Lead.id.desc()).all()
    crm_users = db.query(CRMUser).order_by(CRMUser.name).all()
    return templates.TemplateResponse(
        "crm_leads.html",
        {
            "request": request,
            "leads": leads,
            "statuses": LEAD_STATUSES,
            "status_labels": LEAD_STATUS_LABELS,
            "crm_users": crm_users,
            "query": search_query,
            "range_type": selected_range,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


@app.post("/crm/leads")
def crm_create_lead(
    customer_name: str = Form(...),
    mobile: str = Form(...),
    city: str = Form(""),
    product_interest: str = Form(""),
    status: str = Form("NEW"),
    assigned_to: str = Form(""),
    new_assignee: str = Form(""),
    notes: str = Form(""),
    next_followup: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    selected_assigned_to = assigned_to.strip()
    new_assignee_name = new_assignee.strip()

    if new_assignee_name:
        existing_user = db.query(CRMUser).filter(func.lower(CRMUser.name) == new_assignee_name.lower()).first()
        if not existing_user:
            db.add(CRMUser(name=new_assignee_name))
        selected_assigned_to = new_assignee_name
    elif selected_assigned_to == "__new__":
        selected_assigned_to = ""

    lead = Lead(
        lead_no=_generate_lead_no(db),
        customer_name=customer_name.strip(),
        mobile=mobile.strip(),
        city=city.strip(),
        product_interest=product_interest.strip(),
        status=status if status in LEAD_STATUSES else "NEW",
        assigned_to=selected_assigned_to,
        notes=notes.strip(),
        next_followup=datetime.strptime(next_followup, "%Y-%m-%d").date() if next_followup else None,
    )
    db.add(lead)
    db.commit()
    return RedirectResponse("/crm/leads?view=saved", status_code=303)


@app.get("/crm/leads/{lead_id}", response_class=HTMLResponse)
def crm_lead_view(lead_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    notes = db.query(LeadNote).filter(LeadNote.lead_id == lead_id).order_by(LeadNote.created_at.desc()).all()
    tasks = db.query(LeadTask).filter(LeadTask.lead_id == lead_id).order_by(LeadTask.task_date.desc(), LeadTask.id.desc()).all()

    return templates.TemplateResponse("crm_lead_view.html", {
        "request": request, "lead": lead, "notes": notes, "tasks": tasks, "statuses": LEAD_STATUSES, "status_labels": LEAD_STATUS_LABELS
    })


@app.post("/crm/leads/{lead_id}/note")
def crm_add_note(lead_id: int, note: str = Form(...), db: Session = Depends(get_db), user: User = Depends(require_user)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    db.add(LeadNote(lead_id=lead_id, note=note.strip()))
    db.commit()
    return RedirectResponse(f"/crm/leads/{lead_id}", status_code=303)


@app.post("/crm/leads/{lead_id}/followup")
def crm_add_followup(
    lead_id: int,
    task_date: str = Form(...),
    status: str = Form("PENDING"),
    note: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    parsed_date = datetime.strptime(task_date, "%Y-%m-%d").date()
    task = LeadTask(lead_id=lead_id, task_date=parsed_date, status=status.strip().upper(), note=note.strip())
    lead.next_followup = parsed_date
    if status in LEAD_STATUSES:
        lead.status = status
    db.add(task)
    db.commit()
    return RedirectResponse(f"/crm/leads/{lead_id}", status_code=303)


# ---------------------- Entries ----------------------
@app.get("/entries", response_class=HTMLResponse)
def list_entries(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    entries = db.query(JournalEntry).order_by(JournalEntry.date.desc(), JournalEntry.id.desc()).limit(200).all()
    accounts = db.query(Account).order_by(Account.code).all()
    customers = db.query(Customer).order_by(Customer.name).all()
    suppliers = db.query(Supplier).order_by(Supplier.name).all()
    items = db.query(Item).order_by(Item.name).all()
    return templates.TemplateResponse(
        "entries.html",
        {
            "request": request,
            "entries": entries,
            "accounts": accounts,
            "customers": customers,
            "suppliers": suppliers,
            "items": items,
            "currency": settings.CURRENCY,
        },
    )

@app.post("/entries")
def create_entry(
    date_str: str = Form(...),
    memo: str = Form(""),
    accounts: list[int] = Form(...),
    descriptions: list[str] = Form(...),
    debits: list[str] = Form(...),
    credits: list[str] = Form(...),
    party_types: list[str] = Form(...),
    party_ids: list[str] = Form(...),
    qtys: list[str] = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    dt = datetime.strptime(date_str, "%Y-%m-%d").date()
    entry = JournalEntry(date=dt, memo=memo)
    db.add(entry)
    db.flush()

    total_debit = 0.0
    total_credit = 0.0
    for a, d, dr, cr, pt, pid, q in zip(accounts, descriptions, debits, credits, party_types, party_ids, qtys):
        dr_amt = float(dr or 0)
        cr_amt = float(cr or 0)
        total_debit += dr_amt
        total_credit += cr_amt

        line = JournalLine(
            entry_id=entry.id,
            account_id=int(a),
            description=d.strip() if d else "",
            debit=dr_amt,
            credit=cr_amt,
            party_type=pt or None,
            party_id=int(pid) if pid else None,
            qty=float(q or 0)
        )
        db.add(line)

    if round(total_debit, 2) != round(total_credit, 2):
        db.rollback()
        return RedirectResponse("/entries?error=Not%20balanced", status_code=303)

    db.commit()
    return RedirectResponse("/entries", status_code=303)

@app.post("/entries/{entry_id}/delete")
@app.get("/entries/{entry_id}/delete", include_in_schema=False)
def delete_entry(entry_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    entry = db.get(JournalEntry, entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    db.delete(entry)
    db.commit()
    return RedirectResponse(url="/entries", status_code=status.HTTP_303_SEE_OTHER)

# ---------------------- Reports ----------------------
# (Trial Balance, Income Statement, Balance Sheet remain same as your version)
@app.get("/reports/trial-balance", response_class=HTMLResponse)
def trial_balance(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    from datetime import datetime as dt
    start_dt = dt.strptime(start, "%Y-%m-%d").date() if start else None
    end_dt = dt.strptime(end, "%Y-%m-%d").date() if end else None

    accounts = db.query(Account).order_by(Account.code).all()
    rows = []
    total_debit = 0.0
    total_credit = 0.0

    for acc in accounts:
        dr = db.query(func.coalesce(func.sum(JournalLine.debit), 0)).join(JournalEntry).filter(JournalLine.account_id == acc.id)
        cr = db.query(func.coalesce(func.sum(JournalLine.credit), 0)).join(JournalEntry).filter(JournalLine.account_id == acc.id)
        if start_dt:
            dr = dr.filter(JournalEntry.date >= start_dt)
            cr = cr.filter(JournalEntry.date >= start_dt)
        if end_dt:
            dr = dr.filter(JournalEntry.date <= end_dt)
            cr = cr.filter(JournalEntry.date <= end_dt)
        dr_amt = float(dr.scalar() or 0)
        cr_amt = float(cr.scalar() or 0)
        bal = dr_amt - cr_amt
        debit = bal if bal > 0 else 0.0
        credit = -bal if bal < 0 else 0.0
        total_debit += debit
        total_credit += credit
        rows.append({"code": acc.code, "name": acc.name, "debit": debit, "credit": credit})

    return templates.TemplateResponse(
        "trial_balance.html",
        {
            "request": request,
            "rows": rows,
            "total_debit": total_debit,
            "total_credit": total_credit,
            "currency": settings.CURRENCY,
            "start": start,
            "end": end,
        },
    )

@app.get("/reports/income-statement", response_class=HTMLResponse)
def income_statement(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    from datetime import datetime as dt

    if start and end:
        try:
            start_dt = dt.strptime(start, "%Y-%m-%d").date()
            end_dt = dt.strptime(end, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(422, "Invalid income-statement date") from None
        if end_dt < start_dt:
            raise HTTPException(422, "End date must not precede start date")
        totals = income_statement_totals(db, start_dt, end_dt)
    else:
        totals = {key: Decimal("0.00") for key in (
            "gross_sales", "sales_discounts", "sales_returns", "net_sales",
            "cogs", "gross_profit", "other_income", "other_exp",
            "total_income", "total_expenses", "net_profit",
        )}

    return templates.TemplateResponse(
        "income_statement.html",
        {"request": request, "currency": settings.CURRENCY,
         "start": start, "end": end, **totals},
    )

# ---------------------- Balance Sheet ----------------------
@app.get("/reports/balance-sheet", response_class=HTMLResponse)
def balance_sheet(request: Request, as_of: str | None = None, db: Session = Depends(get_db), user: User = Depends(require_user)):
    from datetime import datetime as dt

    if not as_of:
        return templates.TemplateResponse("balance_sheet.html", {
            "request": request, "currency": settings.CURRENCY, "as_of": None,
            "assets_current": [], "assets_non_current": [],
            "liab_current": [], "liab_non_current": [],
            "equity_capital": [], "retained_earnings": 0,
            "assets_total": 0, "liab_total": 0,
            "equity_total": 0, "liab_equity_total": 0
        })

    as_of_dt = dt.strptime(as_of, "%Y-%m-%d").date()

    def account_balance(acc: Account):
        dr = db.query(func.coalesce(func.sum(JournalLine.debit), 0))\
            .filter(JournalLine.account_id == acc.id).join(JournalEntry).filter(JournalEntry.date <= as_of_dt).scalar() or 0
        cr = db.query(func.coalesce(func.sum(JournalLine.credit), 0))\
            .filter(JournalLine.account_id == acc.id).join(JournalEntry).filter(JournalEntry.date <= as_of_dt).scalar() or 0
        if acc.type in {"ASSET", "EXPENSE"}:
            return float(dr) - float(cr)
        return float(cr) - float(dr)

    accounts = db.query(Account).all()

    assets_current, assets_non_current = [], []
    liab_current, liab_non_current = [], []
    equity_capital = []
    retained_earnings = 0

    for acc in accounts:
        bal = account_balance(acc)
        if abs(bal) < 0.01:
            continue
        if acc.type == "ASSET":
            if acc.subtype == "CURRENT_ASSET":
                assets_current.append((acc.name, bal))
            elif acc.subtype == "NON_CURRENT_ASSET":
                assets_non_current.append((acc.name, bal))
        elif acc.type == "LIABILITY":
            if acc.subtype == "CURRENT_LIABILITY":
                liab_current.append((acc.name, bal))
            elif acc.subtype == "NON_CURRENT_LIABILITY":
                liab_non_current.append((acc.name, bal))
        elif acc.type == "EQUITY":
            if acc.subtype == "CAPITAL":
                equity_capital.append((acc.name, bal))
            elif acc.subtype == "RETAINED_EARNINGS":
                retained_earnings += bal
        elif acc.type == "INCOME":
            retained_earnings += bal
        elif acc.type == "EXPENSE":
            retained_earnings -= bal

    assets_total = sum(b for _, b in assets_current + assets_non_current)
    liab_total = sum(b for _, b in liab_current + liab_non_current)
    eq_cap_total = sum(b for _, b in equity_capital)

    equity_total = eq_cap_total + retained_earnings
    liab_equity_total = liab_total + equity_total

    return templates.TemplateResponse("balance_sheet.html", {
        "request": request, "currency": settings.CURRENCY, "as_of": as_of,
        "assets_current": assets_current, "assets_non_current": assets_non_current,
        "liab_current": liab_current, "liab_non_current": liab_non_current,
        "equity_capital": equity_capital, "retained_earnings": retained_earnings,
        "assets_total": assets_total, "liab_total": liab_total,
        "equity_total": equity_total, "liab_equity_total": liab_equity_total
    })


from shopify_collection_routes import build_router as build_shopify_collection_router
app.include_router(build_shopify_collection_router(
    get_db, require_user, _require_csrf, _csrf_token,
    lambda pid, vid, client: resolve_inbox_product(pid, vid, catalog_client=client),
    lambda phone, image, body: send_whatsapp_image(phone, image, body, return_outcome=True),
    _staff_product_caption, _record_staff_product,
))


from bot_simulation_routes import build_router as build_bot_simulation_router
app.include_router(build_bot_simulation_router(get_db, require_user, _require_csrf, needs_product_catalog))

from saved_voice_routes import build_router as build_saved_voice_router
app.include_router(build_saved_voice_router(get_db, require_user, _require_csrf, _csrf_token, templates,
    _get_conversation, lambda raw: upload_whatsapp_audio(raw),
    lambda phone, media: send_whatsapp_audio(phone, media, voice=not ffmpeg_encoder_enabled(), return_outcome=True)))


from staff_routes import build_router as build_staff_router
app.include_router(build_staff_router(get_db,require_user,_csrf_token,templates))
app.include_router(group_whatsapp_gateway.build_router(get_db,require_user,templates))

from conversation_assignment_routes import build_router as build_assignment_router
app.include_router(build_assignment_router(get_db,require_user,_require_csrf))

from conversation_collaboration_routes import build_router as build_collaboration_router
app.include_router(build_collaboration_router(get_db,require_user,_require_csrf))

# Register additive, transactional marketing identity hooks after models load.
import marketing_identity
from marketing_consent_routes import build_router as build_marketing_router
app.include_router(build_marketing_router(get_db,require_user,_require_csrf,_csrf_token,templates))

import crm_analytics_tracking

from crm_dashboard_routes import build_router as build_dashboard_router
app.include_router(build_dashboard_router(get_db,require_user,templates,LEAD_STATUSES,LEAD_STATUS_LABELS))

from conversation_work_routes import build_router as build_work_router
app.include_router(build_work_router(get_db,require_user,_require_csrf,_csrf_token))


_question_worker_stop = None
_question_worker_thread = None


def _start_customer_question_worker():
    global _question_worker_stop, _question_worker_thread
    import threading
    import customer_questions
    if _question_worker_thread is not None and _question_worker_thread.is_alive():return
    _question_worker_stop=threading.Event()
    _question_worker_thread=threading.Thread(target=customer_questions.worker,args=(SessionLocal,_question_worker_stop),daemon=True,name='customer-questions')
    _question_worker_thread.start()


@app.on_event('shutdown')
def _stop_customer_question_worker():
    if _question_worker_stop is not None:_question_worker_stop.set()
    if _question_worker_thread is not None:_question_worker_thread.join(timeout=12)


from customer_question_routes import build_router as build_customer_question_router
app.include_router(build_customer_question_router(get_db,require_user,_require_csrf,_csrf_token,templates))


from prompt_xpress_delivery import build_router as prompt_xpress_router
app.include_router(prompt_xpress_router(get_db,require_user,_require_csrf))


from sales_order_delivery_location import build_router as delivery_location_router
from customer_question_routes import QuestionRoute
app.include_router(delivery_location_router(get_db,require_user,_require_csrf,QuestionRoute))

from meta_ads_routes import build_router as build_meta_ads_router
app.include_router(build_meta_ads_router(get_db,require_user,_require_csrf,_csrf_token,templates))

from ad_assignment_routes import build_router as build_ad_assignment_router
app.include_router(build_ad_assignment_router(get_db,require_user,_require_csrf,_csrf_token,templates))

from ad_flow_routes import build_router as build_ad_flow_router
app.include_router(build_ad_flow_router(get_db,require_user,_require_csrf,_csrf_token,templates))


from staff_notification_routes import build_router as build_staff_notification_router
app.include_router(build_staff_notification_router(get_db, require_user, _require_csrf, _csrf_token, templates))
_notification_stop = None
_notification_thread = None


def _start_staff_notification_worker():
    global _notification_stop, _notification_thread
    import threading
    import staff_notifications
    if _notification_thread is not None and _notification_thread.is_alive():
        return
    _notification_stop = threading.Event()
    _notification_thread = threading.Thread(target=staff_notifications.worker, args=(SessionLocal, _notification_stop),
        daemon=True, name='staff-notifications')
    _notification_thread.start()


@app.on_event('shutdown')
def _stop_staff_notification_worker():
    if _notification_stop is not None:
        _notification_stop.set()
    if _notification_thread is not None:
        _notification_thread.join(timeout=12)


_collection_queue_stop = None
_collection_queue_thread = None


def _start_collection_queue_worker():
    global _collection_queue_stop, _collection_queue_thread
    import threading
    import collection_send_queue
    if _collection_queue_thread is not None and _collection_queue_thread.is_alive():
        return
    _collection_queue_stop = threading.Event()
    _collection_queue_thread = threading.Thread(target=collection_send_queue.worker,
        args=(SessionLocal, _collection_queue_stop), daemon=True, name='collection-sends')
    _collection_queue_thread.start()


@app.on_event('shutdown')
def _stop_collection_queue_worker():
    if _collection_queue_stop is not None: _collection_queue_stop.set()
    if _collection_queue_thread is not None: _collection_queue_thread.join(timeout=12)


# Retail worker: independent operation gates; inventory writes additionally remain source-blocked.
from retail_routes import build_router as build_retail_router
from hardware_routes import build_router as build_hardware_router
app.include_router(build_hardware_router(get_db,require_user,_require_csrf))
from pos_routes import build_router as build_pos_router
app.include_router(build_pos_router(get_db,require_user,_require_csrf,_csrf_token,templates))
from purchasing_routes import build_router as build_purchasing_router
app.include_router(build_purchasing_router(get_db,require_user,_require_csrf,_csrf_token,templates))
from inventory_routes import build_router as build_inventory_router
app.include_router(build_inventory_router(get_db,require_user,_require_csrf,_csrf_token,templates))
app.include_router(build_retail_router(get_db,require_user,_require_csrf,_csrf_token,templates))
_retail_stop=threading.Event()
_retail_thread=None

@app.on_event('startup')
def _start_retail_worker():
    global _retail_thread
    if not (settings.RETAIL_ENABLED or settings.POS_ENABLED or settings.POS_LOCAL_PRINT_ENABLED or settings.RETAIL_HARDWARE_LABEL_PRINT_ENABLED):return
    import retail_worker
    _retail_stop.clear()
    _retail_thread=threading.Thread(target=retail_worker.worker,args=(SessionLocal,_retail_stop),daemon=True,name='retail-jobs')
    _retail_thread.start()

@app.on_event('shutdown')
def _stop_retail_worker():
    _retail_stop.set()
    if _retail_thread:_retail_thread.join(timeout=2)


# Loyalty management is local-only and disabled by its database programme switch.
def _loyalty_crm_access(user,write=False):
    _require_sales_orders_enabled()
    if not staff_access.allowed(user,'sales_orders'):raise HTTPException(403,'Sales Orders access required')
    if write and not {'create','edit'} & staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS):raise HTTPException(403,'CRM order editing permission required')

from loyalty_routes import build_router as build_loyalty_router
app.include_router(build_loyalty_router(get_db,require_user,_require_csrf,_csrf_token,templates,_verify_sales_order_products,_loyalty_crm_access))

@app.post('/api/sales-orders/identity/country')
async def order_customer_country(request:Request,user=Depends(require_user)):
    _require_sales_orders_enabled();_require_csrf(request)
    if not {'create','edit'} & staff_access.sales_permissions(user,SALES_ORDER_PERMISSIONS):raise HTTPException(403,'Order editing permission required')
    try:value=await request.json()
    except ValueError:raise HTTPException(422,'Invalid request') from None
    if not isinstance(value,dict) or not isinstance(value.get('phone'),str) or len(value['phone'])>64:raise HTTPException(422,'Invalid customer phone')
    from order_recipient import customer_country
    return JSONResponse({'country':customer_country(value['phone'])},headers={'Cache-Control':'private, no-store'})

@app.get('/crm/order-entry',response_class=HTMLResponse)
def manual_sales_entry(request:Request,user=Depends(require_user)):
    _require_sales_orders_enabled();_require_sales_permission(user,'create')
    return templates.TemplateResponse('manual_sales_order.html',{'request':request,'user':user,'page_title':'Create sales order','csrf_token':_csrf_token(request)},headers={'Cache-Control':'private, no-store'})

@app.get('/api/sales-orders/catalog/search')
def manual_order_catalog(q:str='',user=Depends(require_user)):
    _require_sales_orders_enabled();_require_sales_permission(user,'create')
    if len(q)>200:raise HTTPException(422,'Search is too long')
    try:return search_products_for_inbox(q)
    except ShopifyCatalogError:raise HTTPException(503,"Shopify catalogue is unavailable") from None

from customer_registration_routes import build_router as build_customer_registration_router
app.include_router(build_customer_registration_router(get_db,require_user,_require_csrf))

from sales_pipeline_routes import build_router as build_sales_pipeline_router
app.include_router(build_sales_pipeline_router(get_db,require_user,_require_csrf,_csrf_token,templates))

templates.env.globals['sales_pipeline_enabled'] = lambda: settings.SALES_PIPELINE_ENABLED

# Manual Monara jobs are independent of Global AI automatic reply admission.
from monara_routes import build_router as build_monara_router
app.include_router(build_monara_router(get_db, require_user, _require_csrf, _csrf_token, templates,
    lambda: SessionLocal, lambda raw: upload_whatsapp_audio(raw),
    lambda recipient, media: send_whatsapp_audio(recipient, media, voice=False, return_outcome=True)))

from customer_lifecycle_routes import build_router as build_customer_lifecycle_router
app.include_router(build_customer_lifecycle_router(get_db,require_user,_require_csrf,_csrf_token,templates))
templates.env.globals["customer_lifecycle_enabled"]=lambda: settings.CUSTOMER_LIFECYCLE_ENABLED
templates.env.globals["multiple_opportunities_enabled"]=lambda: settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED

from courier_routes import build_router as build_courier_router
app.include_router(build_courier_router(get_db,require_user,_require_csrf,_csrf_token,templates))

from external_sales_routes import build_router as external_sales_router
app.include_router(external_sales_router(get_db,require_user,_require_csrf,_csrf_token,templates))

from payment_reminder_routes import build_router as build_payment_reminder_router
app.include_router(build_payment_reminder_router(get_db,require_user,_require_csrf,_csrf_token,templates))

import meta_intelligence_events  # default-off local transactional hooks
from meta_intelligence_routes import build_router as build_meta_intelligence_router
app.include_router(build_meta_intelligence_router(get_db,require_user,_require_csrf,_csrf_token,templates))
from meta_customer_permission_routes import build as build_customer_permission_router
app.include_router(build_customer_permission_router(get_db,require_user,_require_csrf,_csrf_token))

_meta_intelligence_stop=threading.Event()
_meta_intelligence_thread=None
@app.on_event('startup')
def _start_meta_intelligence_worker():
    global _meta_intelligence_thread
    if not ((settings.META_AD_ATTRIBUTION_ENABLED and settings.META_CONVERSIONS_API_ENABLED and settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED)
            or (settings.META_MARKETING_API_ENABLED and settings.META_AD_INSIGHTS_SYNC_ENABLED)):return
    import meta_intelligence_worker
    _meta_intelligence_stop.clear()
    _meta_intelligence_thread=threading.Thread(target=meta_intelligence_worker.worker,args=(SessionLocal,_meta_intelligence_stop),daemon=True,name='meta-intelligence')
    _meta_intelligence_thread.start()
@app.on_event('shutdown')
def _stop_meta_intelligence_worker():
    _meta_intelligence_stop.set()
    if _meta_intelligence_thread:_meta_intelligence_thread.join(timeout=2)

from crm_invoice_routes import build_router as build_crm_invoice_router
app.include_router(build_crm_invoice_router(get_db,require_user,_require_csrf,_csrf_token,templates))
