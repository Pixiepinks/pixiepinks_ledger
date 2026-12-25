import os
import secrets
from typing import Optional

from pydantic_settings import BaseSettings
from pydantic import Field

def production_environment():
    return (any(os.getenv(name) for name in (
        "RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "RAILWAY_ENVIRONMENT",
    )) or os.getenv("APP_ENV", "").strip().lower() in {"production", "prod"})


def _local_session_key():
    # Missing production settings must fail, not fall back to a public key.
    return "" if production_environment() else secrets.token_urlsafe(48)


class Settings(BaseSettings):
    def __init__(self, **values):
        super().__init__(**values)
        if production_environment() and (len(self.SECRET_KEY) < 32 or not self.SECRET_KEY.strip()):
            raise RuntimeError("Production requires a secure SECRET_KEY of at least 32 characters")

    GROUP_SLIS_GATEWAY_ENABLED: bool = False
    GROUP_SLIS_GATEWAY_SECRET: str = Field("", repr=False)
    GROUP_SLIS_TEMPLATE_NAMES: str = ""
    GROUP_SLIS_HEADER_IMAGE_URL: str = ""
    GROUP_SLIS_PILOT_RECIPIENTS: str = ""
    GROUP_SLIS_LIVE_ENABLED: bool = False
    GROUP_SLIS_AD_IDS: str = ""

    WHATSAPP_HISTORY_PAGINATION_ENABLED: bool = False
    WHATSAPP_HISTORY_SEARCH_ENABLED: bool = False
    WHATSAPP_HISTORY_DATE_NAVIGATION_ENABLED: bool = False
    WHATSAPP_HISTORY_MEDIA_FILTER_ENABLED: bool = False
    WHATSAPP_HISTORY_IDENTITY_MAPPING_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_INCOMING_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_OUTGOING_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_MONARA_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_PLAYBACK_ENABLED: bool = False
    WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED: bool = False
    WHATSAPP_MEDIA_S3_PROVIDER: str = ""
    WHATSAPP_MEDIA_S3_ENDPOINT_URL: str = ""
    WHATSAPP_MEDIA_S3_BUCKET_NAME: str = ""
    WHATSAPP_MEDIA_S3_REGION: str = ""
    WHATSAPP_MEDIA_S3_ACCESS_KEY_ID: str = Field("", repr=False)
    WHATSAPP_MEDIA_S3_SECRET_ACCESS_KEY: str = Field("", repr=False)
    WHATSAPP_MEDIA_S3_KEY_ID: str = Field("", repr=False)
    WHATSAPP_MEDIA_S3_KEYS: str = Field("", repr=False)
    MEDIA_ARCHIVE_BUCKET: str = ""
    MEDIA_ARCHIVE_REGION: str = ""
    MEDIA_ARCHIVE_ENDPOINT: str = ""
    MEDIA_ARCHIVE_ACCESS_KEY: str = Field("", repr=False)
    MEDIA_ARCHIVE_SECRET_KEY: str = Field("", repr=False)

    META_AD_PAYMENTS_ENABLED: bool = False
    META_DEFAULT_FX_FALLBACK_ENABLED: bool = False
    META_UNIFIED_REPORTING_ENABLED: bool = False
    META_CAPI_AUTO_VERIFY_ENABLED: bool = False
    META_CAPI_AUTO_VERIFY_INTERVAL_HOURS: int = Field(12, ge=6, le=23)
    META_FX_AUTO_SYNC_ENABLED: bool = False
    META_CONVERSIONS_ACCESS_TOKEN: str = Field("", repr=False)
    META_CONVERSIONS_GRAPH_API_VERSION: str = "v27.0"

    META_AD_REFERRAL_CAPTURE_ENABLED: bool = False
    META_AD_ATTRIBUTION_ENABLED: bool = False
    META_CONVERSIONS_API_ENABLED: bool = False
    META_CONVERSIONS_LIVE_SEND_ENABLED: bool = False
    META_CONVERSIONS_ACTIVATION_ORDER_ID: int = 0
    META_CONVERSIONS_ACTIVATION_EXPIRES_AT: str = ""
    META_CONVERSIONS_AUTO_PURCHASE_ENABLED: bool = False
    META_MARKETING_API_ENABLED: bool = False
    META_AD_INSIGHTS_SYNC_ENABLED: bool = False
    META_AD_INTELLIGENCE_DASHBOARD_ENABLED: bool = False
    META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED: bool = False

    COURIER_DISPATCH_ENABLED: bool = False
    COURIER_WHATSAPP_SEND_ENABLED: bool = False
    COURIER_SHOPIFY_TRACKING_SYNC_ENABLED: bool = False
    COURIER_IMAGE_STORAGE_MAX_BYTES: int = 200_000_000

    GEMINI_API_KEY: str = Field("", repr=False)
    MONARA_TTS_ENABLED: bool = False
    MONARA_TTS_SEND_ENABLED: bool = False
    MONARA_TTS_MODEL: str = "gemini-3.8-flash-tts"
    MONARA_TTS_VOICE_ID: str = "voice_xu8nahptj1p9"
    MONARA_TTS_API_VERSION: str = "v1beta"
    MONARA_TTS_PYTHON: str = ""
    MONARA_TTS_TIMEOUT_SECONDS: int = 60
    MONARA_TTS_MAX_CHARACTERS: int = 1000
    MONARA_TTS_MAX_AUDIO_SECONDS: int = 90
    MONARA_TTS_MAX_AUDIO_BYTES: int = 5000000
    MONARA_TTS_CONCURRENCY: int = 2
    MONARA_TTS_RETENTION_DAYS: int = 7
    MONARA_TTS_STORAGE_MAX_BYTES: int = 200000000

    APP_NAME: str = "PixiePinks Ledger"

    # Read DATABASE_URL from environment (Railway sets this automatically)
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")

    # Fix for SQLAlchemy when Railway gives "postgres://"
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

    # Enable only AFTER exclusive ingress isolation and edge sanitation are verified.
    PRINT_AGENT_RAILWAY_ISOLATED_INGRESS_ENABLED: bool = False
    # Legacy exact-peer policy for other deployments with verifiable proxy IPs.
    PRINT_AGENT_TRUSTED_PROXY_IPS: str = ""
    PRINT_AGENT_PUBLIC_ORIGIN: str = ""
    # Pinned end-to-end application encryption; independent of forwarded TLS headers.
    PRINT_CONNECTOR_ENCRYPTED_ENABLED: bool = False
    PRINT_CONNECTOR_PRIVATE_KEY: str = Field("", repr=False)
    POS_LOCAL_PRINT_ENABLED: bool = False
    # Non-financial administrator acceptance workflow; never enables sale printing.
    POS_TEST_CHECKOUT_ENABLED: bool = False
    POS_REAL_SALE_PILOT_ENABLED: bool = False
    POS_DAILY_OPERATIONS_ENABLED: bool = False
    POS_CASH_DRAWER_AUTOMATION_ENABLED: bool = False
    RETAIL_HARDWARE_LABEL_PRINT_ENABLED: bool = False
    POS_ENABLED: bool = False
    POS_CHECKOUT_WRITE_ENABLED: bool = False
    POS_REFUND_WRITE_ENABLED: bool = False
    RETAIL_ENABLED: bool = False
    INVENTORY_ENABLED: bool = False
    PURCHASING_ENABLED: bool = False
    PURCHASE_INVENTORY_SYNC_ENABLED: bool = False
    SHOPIFY_INVENTORY_WRITE_ENABLED: bool = False
    SHOPIFY_PRODUCT_WRITE_ENABLED: bool = False
    RETAIL_BARCODE_SYNC_ENABLED: bool = False
    RETAIL_BARCODE_SYNC_BATCH_LIMIT: int = Field(5, ge=1, le=5)
    RETAIL_LABEL_DIR: str = "/data/retail-labels"
    RETAIL_MAX_LABELS: int = Field(5000, ge=1, le=10000)
    RETAIL_MAX_VARIANTS: int = Field(50000, ge=1500, le=100000)
    CURRENCY: str = "LKR"
    SECRET_KEY: str = Field(default_factory=_local_session_key, repr=False)
    ADMIN_PASSWORD: Optional[str] = Field(None, repr=False)
    # Local fallback only. Set META_VERIFY_TOKEN in Railway for production.
    META_VERIFY_TOKEN: str = os.getenv(
        "META_VERIFY_TOKEN", "change-this-local-meta-verify-token"
    )
    META_WHATSAPP_ACCESS_TOKEN: Optional[str] = None
    META_WHATSAPP_PHONE_NUMBER_ID: Optional[str] = None
    META_GRAPH_API_VERSION: str = "v26.0"
    WHATSAPP_OUTBOUND_IMAGE_MAX_BYTES: int = Field(5_000_000, ge=1024, le=5_000_000)
    WHATSAPP_OUTBOUND_VIDEO_MAX_BYTES: int = Field(16_000_000, ge=1024, le=16_000_000)
    WHATSAPP_OUTBOUND_MEDIA_SOURCE_MAX_BYTES: int = Field(64 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024)
    WHATSAPP_OUTBOUND_DOCUMENT_MAX_BYTES: int = Field(8 * 1024 * 1024, ge=1024, le=16_000_000)
    META_APP_SECRET: Optional[str] = None
    SAVED_VOICES_DIR: str = "/data/saved-voices"
    OPENAI_API_KEY: Optional[str] = None
    LEARNING_ENABLED: bool = False
    LEARNING_RETRIEVAL_ENABLED: bool = False
    LEARNING_PUBLICATION_ENABLED: bool = False
    LEARNING_AUTOPUBLISH_ENABLED: bool = False
    OPENAI_MODEL: str = "gpt-4.1-mini"
    SHOPIFY_SHOP: Optional[str] = None
    SHOPIFY_CLIENT_ID: Optional[str] = None
    SHOPIFY_CLIENT_SECRET: Optional[str] = None
    SHOPIFY_WEBHOOK_SECRET: Optional[str] = None
    SHOPIFY_API_VERSION: str = "2026-07"
    CUSTOMER_LIFECYCLE_ENABLED: bool = False
    MULTIPLE_SALES_OPPORTUNITIES_ENABLED: bool = False
    CUSTOMER_LIFECYCLE_REPORTING_ENABLED: bool = False
    SMART_VOICE_NOTIFICATIONS_ENABLED: bool = False
    BICYCLE_FLOW_SMART_CONTACT_ENABLED: bool = False
    BICYCLE_FLOW_FIELD_EDIT_ENABLED: bool = False
    BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED: bool = False
    BICYCLE_FLOW_VALIDATION_ENABLED: bool = False
    BICYCLE_FLOW_SMART_BROWSING_ENABLED: bool = False
    BICYCLE_FLOW_ANSWER_CORRECTION_ENABLED: bool = False
    BICYCLE_FLOW_MULTI_CART_ENABLED: bool = False
    BICYCLE_FLOW_DIRECT_SELECTION_ENABLED: bool = False
    BICYCLE_FLOW_CAROUSEL_ENABLED: bool = False
    BICYCLE_FLOW_SMART_REPLY_RECOVERY_ENABLED: bool = False
    BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED: bool = False
    CRM_INVOICE_ENABLED: bool = False
    CRM_INVOICE_AUTO_GENERATE_ENABLED: bool = False
    CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED: bool = False
    CRM_INVOICE_FINAL_ENABLED: bool = False
    CRM_INVOICE_ARCHIVE_ENABLED: bool = False
    SALES_PIPELINE_ENABLED: bool = False
    SALES_PIPELINE_REMINDERS_ENABLED: bool = False
    PAYMENT_REMINDER_FLOW_ENABLED: bool = False
    PAYMENT_REMINDER_BULK_SEND_ENABLED: bool = False
    PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED: bool = False
    EXTERNAL_SALES_ENABLED: bool = False
    MULTI_CHANNEL_REPORTING_ENABLED: bool = False
    SALES_TARGETS_ENABLED: bool = False
    SALES_ORDERS_ENABLED: bool = False
    SHOPIFY_ORDER_SYNC_ENABLED: bool = False
    SHOPIFY_ORDER_LIFECYCLE_SYNC_ENABLED: bool = False
    SALES_PAYMENT_TRACKING_ENABLED: bool = False
    SHOPIFY_PAYMENT_SYNC_ENABLED: bool = False
    SALES_FULFILLMENT_ENABLED: bool = False
    SHOPIFY_FULFILLMENT_SYNC_ENABLED: bool = False
    SALES_DELIVERY_TRACKING_ENABLED: bool = False
    SALES_ACCOUNTING_AUTO_POST_ENABLED: bool = False


settings = Settings()
