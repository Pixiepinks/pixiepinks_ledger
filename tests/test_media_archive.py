"""Synthetic storage only. Real CRM routes use disposable SQLite."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit, parse_qs

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import media_archive as archive
import monara_service
import whatsapp_service
from media_archive_models import MediaArchive as Job
from media_archive_storage import PrivateS3
from models import (Base, User, WhatsAppConversation as Conversation,
                    WhatsAppConversationMessage as Message, WhatsAppMessageAttachment as Attachment)
from monara_models import MonaraJob
from scripts.validate_whatsapp_archive_readonly import archive_assessment, snapshot
from settings import settings
from test_monara import rendered, setup, send, ready
from test_whatsapp_quick_messages import inbox
from test_whatsapp_reply_context import replies, deliver

AUDIO = b"OggSsynthetic"


class Store:
    def __init__(self):
        self.files = {}
        self.puts = 0

    def put(self, key, raw, mime):
        self.puts += 1
        self.files.setdefault(key, raw)

    def read(self, key):
        return self.files[key]


@pytest.fixture
def enabled(monkeypatch):
    store = Store()
    for field in type(settings).model_fields:
        if field.startswith("WHATSAPP_MEDIA_ARCHIVE_"):
            assert type(settings).model_fields[field].default is False
            monkeypatch.setattr(settings, field, "BACKFILL" not in field)
    monkeypatch.setattr(archive, "PrivateS3", lambda: store)
    return store


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "jobs.db"))
    for table in (Message, Attachment, Job):
        table.__table__.create(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


def voice(db, raw=AUDIO):
    message = Message(direction="outbound", phone_number="synthetic", message_text="private",
                      response_kind="staff_audio", media_id="private-provider", media_mime_type="audio/ogg",
                      _archive_bytes=raw)
    db.add(message)
    db.flush()
    return message.id


def test_disabled(sessions, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_ENABLED", False)
    with sessions() as db:
        voice(db)
        db.commit()
        assert db.query(Job).count() == 0


def test_atomic_concurrent_restart_and_stale_completion(enabled, sessions):
    with sessions() as db:
        voice(db)
        db.rollback()
        assert not db.query(Job).count()
        voice(db)
        db.commit()
    now = datetime.utcnow()
    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(lambda _: archive.claim(sessions, now), range(2)))
    assert claims.count(None) == 1
    old = next(c for c in claims if c)
    assert not archive.process_one(sessions, lambda: enabled, now)
    assert archive.process_one(sessions, lambda: enabled, now + timedelta(minutes=6))
    assert not archive.save(sessions, old, status="FAILED")
    with sessions() as db:
        job = db.query(Job).one()
        assert job.attempts == 2 and job.status == "ARCHIVED" and job.staged is None
        assert job.sha256 == sha256(AUDIO).hexdigest() and enabled.puts == 1
        assert "private" not in job.object_key
        assert archive.playback(db, job.message_id, job.media_id, "audio")[0] == AUDIO
        enabled.files[job.object_key] = b"corrupt"
        assert archive.playback(db, job.message_id, job.media_id, "audio") is None


@pytest.mark.parametrize("kind,mime,data", [
    ("image", "image/jpeg", b"\xff\xd8\xffsynthetic"),
    ("video", "video/mp4", b"0000ftypdemo"),
    ("document", "application/pdf", b"%PDF-synthetic"),
    ("sticker", "image/webp", b"RIFF0000WEBP"),
])
def test_media_retry_and_recovery_assessment(enabled, sessions, tmp_path, monkeypatch, kind, mime, data):
    with sessions() as db:
        m = Message(phone_number="test", direction="inbound", message_text="private")
        db.add(m)
        db.flush()
        db.add(Attachment(message_id=m.id, media_id="provider", media_type=kind))
        db.commit()
    calls = []

    def download(mid, category):
        calls.append(category)
        if len(calls) == 1:
            raise whatsapp_service.AttachmentMediaError(410, "private signed URL")
        return data, mime

    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", download)
    now = datetime.utcnow()
    assert archive.process_one(sessions, lambda: enabled, now)
    with sessions() as db:
        row = db.query(Job).one()
        assert row.status == "RETRY_SCHEDULED" and row.failure == "PROVIDER"
    assert not archive.process_one(sessions, lambda: enabled, now)
    assert archive.process_one(sessions, lambda: enabled, now + timedelta(minutes=1))
    assert calls == [kind, kind]
    with snapshot("sqlite:///" + str(tmp_path / "jobs.db")) as cur:
        report = archive_assessment(cur)
        assert report["archive_coverage_percent"] == 100
        assert report["archived_bytes"] == len(data)
        assert report["archive_objects_independently_checked"] == 0


def test_repeated_provider_unavailability(enabled, sessions, monkeypatch):
    with sessions() as db:
        voice(db, None)
        db.commit()
    def gone(*args):
        raise whatsapp_service.AttachmentMediaError(410, "sensitive")
    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", gone)
    now = datetime.utcnow()
    for i in range(3):
        assert archive.process_one(sessions, lambda: enabled, now + timedelta(hours=i))
    with sessions() as db:
        job = db.query(Job).one()
        assert job.status == "PROVIDER_UNAVAILABLE" and job.media_id == "private-provider"


def test_failed_upload_and_checksum_crash(enabled, sessions, monkeypatch):
    with sessions() as db:
        voice(db)
        db.commit()
    now = datetime.utcnow()
    with monkeypatch.context() as mp:
        mp.setattr(enabled, "put", lambda *args: 1 / 0)
        archive.process_one(sessions, lambda: enabled, now)
    with sessions() as db:
        row = db.query(Job).one()
        assert row.failure == "STORAGE" and row.staged == AUDIO
    with monkeypatch.context() as mp:
        mp.setattr(enabled, "read", lambda key: b"wrong")
        archive.process_one(sessions, lambda: enabled, now + timedelta(hours=1))
    with sessions() as db:
        assert db.query(Job).one().failure == "VERIFICATION"
    archive.process_one(sessions, lambda: enabled, now + timedelta(hours=2))
    assert enabled.puts == 1
    with sessions() as db:
        assert db.query(Job).one().status == "ARCHIVED"


def test_duplicate_webhook_range_and_revocation(enabled, replies, monkeypatch):
    client, sessions, ids, *_ = replies
    for _ in range(2):
        assert deliver(client, monkeypatch, "audio").status_code == 200
    with sessions() as db:
        mid = db.query(Job).one().message_id
        assert db.query(Attachment).filter_by(message_id=mid).count() == 1
    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", lambda *a: (AUDIO, "audio/ogg"))
    assert archive.process_one(sessions, lambda: enabled)
    monkeypatch.setattr(main, "download_whatsapp_media", lambda *a: pytest.fail("unexpected remote playback"))
    path = f"/crm/whatsapp/api/conversations/{ids[0]}/messages/{mid}/media"
    result = client.get(path, headers={"range": "bytes=1-3"})
    assert result.status_code == 206 and result.content == AUDIO[1:4]
    replies[4]("quick-agent")
    assert client.get(path).status_code in (403, 404)


def test_generated_cleanup_waits_for_verification(enabled, setup):
    v = setup
    jid = ready(v)
    assert send(v, jid)["status"] == "SENT"
    with v.sessions() as db:
        job = db.get(MonaraJob, jid)
        job.expires_at = datetime.utcnow() - timedelta(days=1)
        db.commit()
        assert monara_service.maintain(db, db.get(User, v.uid))["expired"] == 0
        db.commit()
        assert job.ogg
    assert archive.process_one(v.sessions, lambda: enabled)
    with v.sessions() as db:
        assert monara_service.maintain(db, db.get(User, v.uid))["expired"] == 1
        db.commit()
        row = db.query(Job).one()
        assert not db.get(MonaraJob, jid).ogg and row.status == "ARCHIVED"
        url = f"/crm/whatsapp/api/conversations/{v.ids[0]}/messages/{row.message_id}/media"
    assert v.client.get(url).content == v.rendered["ogg"]


def test_s3_privacy_and_signature(monkeypatch):
    import boto3
    from botocore.stub import Stubber
    client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="synthetic",
                          aws_secret_access_key="synthetic", config=boto3.session.Config(signature_version="s3v4"))
    monkeypatch.setattr(boto3, "client", lambda *args, **kw: client)
    for field in ("BUCKET", "REGION", "ACCESS_KEY", "SECRET_KEY"):
        monkeypatch.setattr(settings, "MEDIA_ARCHIVE_" + field, "synthetic")
    block = dict(BlockPublicAcls=True, IgnorePublicAcls=True, BlockPublicPolicy=True, RestrictPublicBuckets=True)
    with Stubber(client) as stub:
        stub.add_response("get_public_access_block", {"PublicAccessBlockConfiguration": {}})
        with pytest.raises(ValueError):
            PrivateS3()
        stub.add_response("get_public_access_block", {"PublicAccessBlockConfiguration": block})
        store = PrivateS3()
        key = "wa/v1/" + "a" * 32
        url = urlsplit(store.signed_read(key))
        assert url.scheme == "https" and parse_qs(url.query)["X-Amz-Expires"] == ["60"]
        with pytest.raises(ValueError):
            store.signed_read("../outside")
        stub.add_response("put_object", {}, dict(Bucket="synthetic", Key=key, Body=AUDIO,
                          ContentType="audio/ogg", ServerSideEncryption="AES256", IfNoneMatch="*"))
        store.put(key, AUDIO, "audio/ogg")


def test_actual_expired_cdn_urls_do_not_mark_provider_unavailable(enabled, sessions, monkeypatch):
    import httpx
    calls = []
    with sessions() as db:
        voice(db, None)
        db.commit()
    original = httpx.Client
    monkeypatch.setattr(settings, "META_WHATSAPP_ACCESS_TOKEN", "synthetic")

    def handler(request):
        if request.url.host == "graph.facebook.com":
            calls.append("resolve")
            return httpx.Response(200, json={"url": f"https://lookaside.fbsbx.com/{len(calls)}",
                                            "mime_type": "audio/ogg; codecs=opus"})
        if len(calls) < 4:
            return httpx.Response(410)
        return httpx.Response(200, content=AUDIO, headers={"Content-Type": "audio/ogg"})

    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    now = datetime.utcnow()
    for i in range(4):
        assert archive.process_one(sessions, lambda: enabled, now + timedelta(hours=i))
    with sessions() as db:
        assert db.query(Job).one().status == "ARCHIVED" and len(calls) == 4


def test_flags_and_invalid_content(enabled, sessions, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_OUTGOING_ENABLED", False)
    with sessions() as db:
        voice(db)
        db.commit()
        assert not db.query(Job).count()
        monkeypatch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_OUTGOING_ENABLED", True)
        voice(db, b"<html>")
        db.commit()
    for i in range(archive.MAX_ATTEMPTS):
        archive.process_one(sessions, lambda: enabled, datetime.utcnow() + timedelta(hours=i))
    with sessions() as db:
        job = db.query(Job).one()
        assert job.status == "FAILED" and job.failure == "VALIDATION"
        assert not enabled.puts and not job.archived_at
        assert not archive.process_one(sessions, lambda: enabled, datetime.utcnow() + timedelta(days=5))


def test_storage_outage_stages_provider_bytes(enabled, sessions, monkeypatch):
    with sessions() as db:
        voice(db, None)
        db.commit()
    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", lambda *a: (AUDIO, "audio/ogg"))
    assert archive.process_one(sessions, lambda: 1 / 0)
    with sessions() as db:
        assert db.query(Job).one().staged == AUDIO
    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", lambda *a: pytest.fail("redownload"))
    archive.process_one(sessions, lambda: enabled, datetime.utcnow() + timedelta(hours=1))
    with sessions() as db:
        assert db.query(Job).one().status == "ARCHIVED"


def test_compliance_restriction_blocks_fallback_even_on_flag_rollback(enabled, sessions, monkeypatch):
    from fastapi import HTTPException
    with sessions() as db:
        mid = voice(db)
        job = db.query(Job).one()
        job.restricted_at = datetime.utcnow()
        db.commit()
        assert not archive.process_one(sessions, lambda: enabled)
        for state in (True, False):
            monkeypatch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_ENABLED", state)
            with pytest.raises(HTTPException) as error:
                archive.playback(db, mid, job.media_id, "audio")
            assert error.value.status_code == 404


def test_additive_migration_and_non_destructive_rollback(tmp_path, enabled, monkeypatch):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect

    engine = create_engine("sqlite:///" + str(tmp_path / "migration.db"))
    Message.__table__.create(engine)
    db_factory = sessionmaker(bind=engine)
    with db_factory() as db:
        with monkeypatch.context() as patch:
            patch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_ENABLED", False)
            original = voice(db)
            db.commit()
            assert archive.playback(db, original, "private-provider", "audio") is None
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20261214_72_whatsapp_media_archive.py"
    spec = spec_from_file_location("archive_migration", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as connection:
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        migration.upgrade()
        assert inspect(connection).has_table(Job.__tablename__)
    with db_factory() as db:
        assert db.query(Job).count() == 0
        assert db.get(Message, original).media_id == "private-provider"
        voice(db)
        db.commit()
    with engine.begin() as connection:
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.downgrade()
    with db_factory() as db:
        assert db.query(Job).one().staged == AUDIO
        assert db.query(Message).count() == 2
    engine.dispose()


def test_staff_recording_archives_sent_payload_and_falls_back(enabled, inbox, monkeypatch):
    client, factory, ids, *_ = inbox
    monkeypatch.setattr(main, "normalize_voice_audio", lambda *args: (AUDIO, 1.0))
    monkeypatch.setattr(main, "upload_whatsapp_audio", lambda raw: "staff-media")
    monkeypatch.setattr(main, "send_whatsapp_audio", lambda *args, **kwargs: "synthetic-send")
    path = f"/crm/whatsapp/api/conversations/{ids[0]}"
    for _ in range(2):
        response = client.post(path + "/send-audio", files={"audio": ("test.webm", b"raw", "audio/webm")},
                               headers={"Idempotency-Key": "one-recording"})
        assert response.status_code == 200
    with factory() as db:
        job = db.query(Job).one()
        assert job.staged == AUDIO and job.source == "outgoing"
        url = f"{path}/messages/{job.message_id}/media"
    assert archive.process_one(factory, lambda: enabled)
    assert client.get(url).content == AUDIO
    enabled.files.clear()
    monkeypatch.setattr(main, "download_whatsapp_attachment", lambda *args: (AUDIO, "audio/ogg"))
    assert client.get(url).content == AUDIO


def test_legacy_and_audio_attachment_count_once(enabled, sessions, tmp_path, monkeypatch):
    with sessions() as db:
        mid = voice(db)
        db.add(Attachment(message_id=mid, media_id="private-provider", media_type="audio"))
        monkeypatch.setattr(settings, "WHATSAPP_MEDIA_ARCHIVE_ENABLED", False)
        voice(db)
        db.commit()
    with snapshot("sqlite:///" + str(tmp_path / "jobs.db")) as cur:
        result = archive_assessment(cur)
        assert result["archive_eligible"] == 2
        assert result["archive_states"]["LEGACY_UNVERIFIED"] == 1
        assert result["archive_states"]["PENDING"] == 1
