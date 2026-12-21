"""Durable archive queue. No network calls during ingestion."""
import hashlib
import time
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import inspect, update

from database import SessionLocal
from media_archive_models import MediaArchive as Job
from media_archive_storage import LIMIT, PrivateS3, verified
from settings import settings

MAX_ATTEMPTS = 7


def sources():
    if not settings.WHATSAPP_MEDIA_ARCHIVE_ENABLED:
        return []
    return [name for name in ("incoming", "outgoing", "monara")
            if getattr(settings, "WHATSAPP_MEDIA_ARCHIVE_" + name.upper() + "_ENABLED")]


def enqueue(connection, message, media_id, category, mime, raw):
    source = ("monara" if message.response_kind == "monara_voice" else
              "incoming" if message.direction == "inbound" else "outgoing")
    if source not in sources():
        return
    connection.execute(Job.__table__.insert().values(
        message_id=message.id, media_id=media_id, category=category,
        direction=message.direction, source=source, created_at=message.created_at,
        mime=mime, staged=raw))


def claim(sessions, now):
    # SKIP LOCKED on PostgreSQL. The conditional update also fences concurrent
    # SQLite readers and workers resuming after an expired lease.
    with sessions() as db:
        due = (Job.status.in_(("PENDING", "RETRY_SCHEDULED", "PROCESSING")),
               Job.source.in_(sources()), Job.restricted_at.is_(None), Job.due_at <= now)
        row = db.query(Job.id, Job.attempts).filter(*due).order_by(
            Job.due_at, Job.id).with_for_update(skip_locked=True).first()
        if not row:
            return None
        token = uuid4().hex
        job_id, count = row
        if count >= MAX_ATTEMPTS:
            db.execute(update(Job).where(Job.id == job_id, *due).values(
                status="FAILED", failure="LEASE_EXHAUSTED", lease=None, due_at=None))
            db.commit()
            return None
        changed = db.execute(update(Job).where(Job.id == job_id, Job.attempts == count, *due)
                             .values(status="PROCESSING", lease=token, attempts=count + 1,
                                     last_attempt_at=now, due_at=now + timedelta(minutes=5)))
        db.commit()
        return (job_id, token) if changed.rowcount == 1 else None


def save(sessions, identity, **values):
    with sessions() as db:
        result = db.execute(update(Job).where(Job.id == identity[0], Job.lease == identity[1],
                                               Job.status == "PROCESSING", Job.restricted_at.is_(None)).values(**values))
        db.commit()
        return result.rowcount == 1


def validate(raw, mime, category):
    from whatsapp_service import ATTACHMENT_MIME_TYPES, _attachment_signature_matches
    mime = (mime or "").split(";")[0].strip().lower()
    if category == "video" and mime in {"video/webm", "video/quicktime"}:
        if not raw or len(raw) > LIMIT or not (raw.startswith(b"\x1aE\xdf\xa3") if mime == "video/webm"
                                               else raw[4:8] in (b"ftyp", b"moov", b"mdat")):
            raise ValueError("Invalid video")
        return mime
    if not raw or len(raw) > LIMIT or mime not in ATTACHMENT_MIME_TYPES.get(category, ()):
        raise ValueError("Invalid format")
    if not _attachment_signature_matches(raw, mime):
        raise ValueError("Invalid signature")
    signatures = {"audio/ogg": (b"OggS",), "audio/amr": (b"#!AMR",),
                  "audio/aac": (b"\xff\xf1", b"\xff\xf9", b"ADIF"),
                  "audio/mpeg": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
                  "audio/wav": (b"RIFF",)}
    if mime in signatures and not raw.startswith(signatures[mime]):
        raise ValueError("Invalid audio signature")
    return mime


def process_one(sessions=SessionLocal, storage=PrivateS3, now=None):
    from image_understanding_service import private_image_processing
    from whatsapp_service import download_whatsapp_attachment, AttachmentMediaError
    now = now or datetime.utcnow()
    identity = claim(sessions, now)
    if not identity:
        return False
    with sessions() as db:
        job = db.query(Job).filter_by(id=identity[0], lease=identity[1]).one_or_none()
        if not job:
            return False
        raw = job.staged
        db.expunge(job)
    reason = "STORAGE"
    unavailable = 0
    try:
        # Recover from a crash between verified upload and database commit
        # even if the original provider object has since expired.
        if job.sha256:
            store = storage()
            try:
                verified(store, job.object_key, job.size_bytes, job.sha256)
            except Exception:
                pass
            else:
                return complete(sessions, identity)
        mime = job.mime
        if raw is None:
            reason = "PROVIDER"
            with private_image_processing():
                raw, mime = download_whatsapp_attachment(job.media_id, job.category)
        reason = "VALIDATION"
        mime = validate(raw, mime, job.category)
        digest = hashlib.sha256(raw).hexdigest()
        if job.sha256 and digest != job.sha256:
            raise ValueError("Source changed")
        reason = "STORAGE"
        if not save(sessions, identity, mime=mime, size_bytes=len(raw), sha256=digest,
                    staged=raw):
            return False
        if not job.sha256:
            store = storage()
        key = job.object_key
        if getattr(store, "railway", False):
            # Persist a fresh candidate under the lease *before* its one PUT.
            # PROCESSING keys are invisible to playback. A new owner can verify
            # this candidate after a crash but must never write to it again.
            key = store.candidate()
            if not save(sessions, identity, object_key=key, provider="railway"):
                return False
        store.put(key, raw, mime)
        reason = "VERIFICATION"
        verified(store, key, len(raw), digest)
    except Exception as exc:
        if isinstance(exc, AttachmentMediaError) and exc.status_code == 410:
            unavailable = job.unavailable_count + 1
        status = "RETRY_SCHEDULED"
        if unavailable >= 3:
            status = "PROVIDER_UNAVAILABLE"
        elif job.attempts >= MAX_ATTEMPTS:
            status = "FAILED"
        due = now + timedelta(seconds=30 * 2 ** (job.attempts - 1))
        return save(sessions, identity, lease=None, status=status, failure=reason,
                    unavailable_count=unavailable, due_at=due if status == "RETRY_SCHEDULED" else None)
    return complete(sessions, identity)


def complete(sessions, identity):
    return save(sessions, identity, status="ARCHIVED", staged=None, failure=None,
                due_at=None, lease=None, archived_at=datetime.utcnow())


def playback_enabled():
    return settings.WHATSAPP_MEDIA_ARCHIVE_ENABLED and settings.WHATSAPP_MEDIA_ARCHIVE_PLAYBACK_ENABLED


def playback(db, message_id, media_id, category):
    # Privacy restrictions survive a flag rollback. Pre-migration installs
    # have no archive table or restrictions.
    if not playback_enabled() and not inspect(db.connection()).has_table(Job.__tablename__):
        return None
    job = db.query(Job).filter_by(message_id=message_id, media_id=media_id).one_or_none()
    if job and job.restricted_at:
        from fastapi import HTTPException
        raise HTTPException(404, "Media unavailable")
    if playback_enabled() and job and job.category == category and job.status == "ARCHIVED":
        try:
            raw = verified(PrivateS3(), job.object_key, job.size_bytes, job.sha256)
            return raw, validate(raw, job.mime, category)
        except Exception:
            return None


def process_queues(sessions=SessionLocal):
    """One pass per isolated queue; neither queue can starve the other."""
    import sys
    worked=False
    try:worked=process_one(sessions)
    except Exception:print("Archive worker iteration failed",file=sys.stderr,flush=True)
    try:
        from crm_invoice_storage import process_one as invoice_archive
        worked=invoice_archive(sessions) or worked
    except Exception:print("Invoice archive iteration failed",file=sys.stderr,flush=True)
    return worked


def run():
    import sys
    if sys.argv[1:] in (["--check-storage"], ["--check-config"]):
        from scripts.validate_media_storage import main
        raise SystemExit(main(["--connect"] if sys.argv[1] == "--check-storage" else []))
    if sys.argv[1:] or (not sources() and not (settings.CRM_INVOICE_ENABLED and settings.CRM_INVOICE_ARCHIVE_ENABLED)) or settings.WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED:
        raise SystemExit("Invalid worker flags or arguments")
    from media_archive_config import resolve
    try:
        cfg = resolve(vars(settings))
        if cfg.provider == "railway" and not settings.DATABASE_URL.startswith(
                ("postgresql://", "postgresql+psycopg2://", "postgres://")):
            raise ValueError("Railway requires PostgreSQL")
    except Exception:
        raise SystemExit("Archive configuration invalid") from None
    while True:
        if not process_queues():time.sleep(3)


if __name__ == "__main__":
    run()
