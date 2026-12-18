"""One durable work item per message and provider media identity."""
from datetime import datetime
from uuid import uuid4

from sqlalchemy import (CheckConstraint, Column, DateTime, ForeignKey, Index, Integer,
                        LargeBinary, String, UniqueConstraint)
from sqlalchemy.orm import deferred

from database import Base


class MediaArchive(Base):
    __tablename__ = "whatsapp_media_archive"
    __table_args__ = (
        UniqueConstraint("message_id", "media_id", name="uq_archive_message_media"),
        Index("ix_archive_due", "status", "due_at", "id"),
        CheckConstraint("status IN ('PENDING','PROCESSING','ARCHIVED','RETRY_SCHEDULED',"
                        "'FAILED','LEGACY_UNVERIFIED','PROVIDER_UNAVAILABLE')",
                        name="ck_archive_status"),
    )
    id = Column(Integer, primary_key=True)
    message_id = Column(Integer, ForeignKey("whatsapp_conversation_messages.id",
                                           ondelete="RESTRICT"), nullable=False)
    media_id = Column(String(255), nullable=False)
    category = Column(String(30), nullable=False)
    direction = Column(String(20), nullable=False)
    source = Column(String(16), nullable=False)
    provider = Column(String(12), nullable=False, default="s3")
    object_key = Column(String(96), nullable=False, unique=True,
                        default=lambda: "wa/v1/" + uuid4().hex)
    mime = Column(String(100))
    size_bytes = Column(Integer)
    sha256 = Column(String(64))
    staged = deferred(Column(LargeBinary))
    restricted_at = Column(DateTime)
    compliance_ticket = Column(String(36))
    status = Column(String(24), nullable=False, default="PENDING")
    attempts = Column(Integer, nullable=False, default=0)
    unavailable_count = Column(Integer, nullable=False, default=0)
    due_at = Column(DateTime, default=datetime.utcnow)
    lease = Column(String(32))
    last_attempt_at = Column(DateTime)
    archived_at = Column(DateTime)
    failure = Column(String(40))
    created_at = Column(DateTime, nullable=False)
