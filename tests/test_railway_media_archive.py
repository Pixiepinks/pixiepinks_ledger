"""Exercise real SigV4 request construction against an in-memory transport."""
import base64
import io
import json
import os
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
import pytest
from botocore.awsrequest import AWSResponse
from botocore.httpsession import URLLib3Session
from cryptography.exceptions import InvalidTag

import media_archive as archive
from media_archive_config import CURRENT, LEGACY, PREFIX, RAILWAY, Keyring, resolve
from media_archive_models import MediaArchive as Job
from media_archive_storage import PrivateS3
from scripts import validate_media_storage as diagnostic
from test_media_archive import AUDIO, enabled, sessions, voice
from test_whatsapp_quick_messages import inbox
from test_whatsapp_reply_context import replies, deliver
import whatsapp_service


def random_key():
    return base64.b64encode(os.urandom(32)).decode()


@pytest.fixture
def env(monkeypatch):
    for name in CURRENT + LEGACY + ("DATABASE_URL",):
        monkeypatch.delenv(name, raising=False)
    config = dict(zip(CURRENT, (RAILWAY, "opaque-synthetic", "auto", "PRIVATE_ACCESS", "PRIVATE_SECRET")))
    config.update({PREFIX + "PROVIDER": "railway", PREFIX + "KEY_ID": "first",
                   PREFIX + "KEYS": json.dumps({"first": random_key()})})
    for k, value in config.items():
        monkeypatch.setenv(k, value)
    return config


@pytest.mark.parametrize("name", CURRENT)
def test_partial_fails_closed(env, name):
    del env[name]
    with pytest.raises(ValueError):
        resolve(env)


def test_config_precedence_and_provider_selection(env):
    assert resolve(env).provider == "railway"
    legacy = dict(zip(LEGACY, [env[k] for k in CURRENT]))
    assert resolve({**env, **legacy}).bucket == "opaque-synthetic"
    for change in ({LEGACY[3]: "mixed"}, {**legacy, LEGACY[-1]: "different"},
                   {PREFIX + "PROVIDER": "unknown"}, {PREFIX + "PROVIDER": ""},
                   {CURRENT[0]: "http://t3.storageapi.dev"}, {CURRENT[0]: RAILWAY + ".invalid"},
                   {CURRENT[2]: "ap-southeast-1"}, {PREFIX + "KEYS": ""},
                   {PREFIX + "KEY_ID": "wrong"}, {PREFIX + "KEYS": '{"first":"YQ=="}'}):
        with pytest.raises(ValueError):
            resolve({**env, **change})
    assert resolve({**legacy, LEGACY[0]: "", LEGACY[2]: "us-east-1"}).provider == "aws"


def test_rotation_tamper_and_binding(env):
    ring = resolve(env).keys
    blob = ring.seal("a", AUDIO)
    assert blob != ring.seal("a", AUDIO) and AUDIO not in blob
    assert ring.open("a", blob) == AUDIO
    for name, altered in (("b", blob), ("a", blob[:-1] + bytes([blob[-1] ^ 1]))):
        with pytest.raises(InvalidTag):
            ring.open(name, altered)
    with pytest.raises(InvalidTag):
        Keyring("first", json.dumps({"first": random_key()})).open("a", blob)
    keys = json.loads(env[PREFIX + "KEYS"])
    keys["second"] = random_key()
    rotated = Keyring("second", json.dumps(keys))
    assert rotated.open("a", blob) == AUDIO
    with pytest.raises(ValueError):
        ring.open("a", rotated.seal("a", AUDIO))


class Raw(io.BytesIO):
    def stream(self, *args, **kwargs):
        yield self.read()


@pytest.fixture
def wire(monkeypatch):
    files = {}
    calls = []
    options = {"readonly": False, "anonymous": 403, "conditional": 412}

    def send(self, request):
        url = urlsplit(request.url)
        assert url.scheme == "https" and url.hostname == "opaque-synthetic.t3.storageapi.dev"
        assert b"/auto/s3/aws4_request" in request.headers["Authorization"]
        assert "x-amz-server-side-encryption" not in request.headers
        key = url.path.lstrip("/")
        calls.append((request.method, key))
        status, payload = 200, b""
        if not key:
            assert "list-type=2" in url.query
            payload = b"<ListBucketResult><IsTruncated>false</IsTruncated></ListBucketResult>"
        elif request.method == "PUT":
            if options["readonly"]:
                status = 403
            elif "If-None-Match" in request.headers and key in files and options["conditional"] != 200:
                status = options["conditional"]
            else:
                files[key] = request.body.read()
        elif request.method == "DELETE":
            del files[key]
            status = 204
        elif key not in files:
            status = 404
        elif request.method == "GET":
            payload = files[key]
        if status >= 400:
            payload = b"<Error><Code>Denied</Code></Error>"
        length = len(files[key]) if request.method == "HEAD" else len(payload)
        return AWSResponse(request.url, status, {"content-length": str(length),
                           "content-type": "application/octet-stream"}, Raw(payload))

    def anonymous(method, url, **kw):
        assert kw["trust_env"] is False and kw["follow_redirects"] is False
        assert "Authorization" not in kw and method == "GET"
        from contextlib import nullcontext
        return nullcontext(httpx.Response(options["anonymous"]))

    monkeypatch.setattr(URLLib3Session, "send", send)
    monkeypatch.setattr(httpx, "stream", anonymous)
    return files, calls, options


def test_real_sdk_virtual_encrypted_one_use(env, wire):
    store = PrivateS3(resolve(env))
    assert store.client.meta.config.retries["total_max_attempts"] == 1
    key = store.candidate()
    store.put(key, AUDIO, "audio/ogg")
    assert store.read(key) == AUDIO and AUDIO not in wire[0][key]
    with pytest.raises(ValueError):
        store.put(key, b"different", "audio/ogg")
    assert wire[1] == [("PUT", key), ("GET", key)]
    with pytest.raises(ValueError):
        store.signed_read(key)


def test_offline_and_read_only(env, wire, capsys):
    assert diagnostic.main([]) == 0
    output = capsys.readouterr().out
    assert not wire[1] and json.loads(output)["external_api_requests"] == 0
    assert all(env[k] not in output for k in (CURRENT[1], CURRENT[3], CURRENT[4], PREFIX + "KEYS"))
    wire[2]["readonly"] = True
    assert diagnostic.main(["--connect"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["authentication"] and result["anonymous_access_denied"]
    assert result["external_api_requests"] == 2 and wire[1] == [("GET", "")]
    assert diagnostic.main(["--smoke"]) == 1
    assert diagnostic.main(["--smoke", "--authorize-cleanup"]) == 1
    assert wire[1] == [("GET", "")]
    wire[2]["anonymous"] = 200
    assert diagnostic.main(["--smoke", "--authorize-write"]) == 1
    assert all(method == "GET" for method, _ in wire[1])


@pytest.mark.parametrize("code,expected", [(412, "rejected_existing"), (501, "unsupported"), (200, "ignored")])
def test_smoke_only_own_object(env, wire, code, expected, capsys):
    files, calls, options = wire
    files["wa/v1/never-touch"] = b"sentinel"
    options["conditional"] = code
    status = diagnostic.main(["--smoke", "--authorize-write", "--authorize-cleanup"])
    text = capsys.readouterr().out
    data = json.loads(text)
    assert status == int(code != 412) and data["conditional_put"] == expected
    assert data["metadata_verified"] and data["plaintext_checksum_verified"] and data["cleanup_completed"]
    assert files == {"wa/v1/never-touch": b"sentinel"}
    keys = {key for _, key in calls if key}
    assert len(keys) == 1
    key = keys.pop()
    assert key.startswith("wa-diagnostics/") and key not in text


def test_no_cleanup_by_default(env, wire, capsys):
    assert diagnostic.main(["--smoke", "--authorize-write"]) == 0
    assert len(wire[0]) == 1 and all(method != "DELETE" for method, _ in wire[1])


def test_fenced_restart_recovers_uploaded_candidate(env, wire, enabled, sessions, monkeypatch):
    with sessions() as db:
        voice(db)
        db.commit()
    factory = lambda: PrivateS3(resolve(env))
    now = datetime.utcnow()
    with monkeypatch.context() as mp:
        mp.setattr(archive, "complete", lambda *a: False)
        assert not archive.process_one(sessions, factory, now)
    with sessions() as db:
        job = db.query(Job).one()
        assert job.status == "PROCESSING"
        old = (job.id, job.lease)
    assert archive.process_one(sessions, factory, now + timedelta(minutes=6))
    assert not archive.complete(sessions, old)
    assert len([r for r in wire[1] if r[0] == "PUT"]) == 1
    with sessions() as db:
        assert db.query(Job).one().status == "ARCHIVED"


def test_new_key_after_interrupted_write(env, wire, enabled, sessions):
    with sessions() as db:
        voice(db)
        db.commit()
    now = datetime.utcnow()
    factory = lambda: PrivateS3(resolve(env))
    wire[2]["readonly"] = True
    assert archive.process_one(sessions, factory, now)
    wire[2]["readonly"] = False
    assert archive.process_one(sessions, factory, now + timedelta(minutes=1))
    writes = [key for method, key in wire[1] if method == "PUT"]
    assert len(writes) == 2 and writes[0] != writes[1]
    with sessions() as db:
        job = db.query(Job).one()
        assert job.status == "ARCHIVED" and job.object_key == writes[1]


def test_encrypted_inbox_range_and_permissions(env, wire, enabled, replies, monkeypatch):
    client, factory, ids, *_ = replies
    assert deliver(client, monkeypatch, "audio").status_code == 200
    monkeypatch.setattr(whatsapp_service, "download_whatsapp_attachment", lambda *a: (AUDIO, "audio/ogg"))
    create = lambda: PrivateS3(resolve(env))
    assert archive.process_one(factory, create)
    monkeypatch.setattr(archive, "PrivateS3", create)
    with factory() as db:
        job = db.query(Job).one()
        url = f"/crm/whatsapp/api/conversations/{ids[0]}/messages/{job.message_id}/media"
    wire[2]["readonly"] = True
    result = client.get(url, headers={"Range": "bytes=1-3"})
    assert result.status_code == 206 and result.content == AUDIO[1:4]
    replies[4]("quick-agent")
    before = len(wire[1])
    assert client.get(url).status_code in (403, 404) and len(wire[1]) == before


def test_expired_owner_cannot_publish_over_winner(env, wire, enabled, sessions, monkeypatch):
    with sessions() as db:
        voice(db)
        db.commit()
    factory = lambda: PrivateS3(resolve(env))
    now = datetime.utcnow()
    original = PrivateS3.put

    def delayed(self, key, data, mime):
        # A second process acquires the expired lease before the first PUT arrives.
        monkeypatch.setattr(PrivateS3, "put", original)
        assert archive.process_one(sessions, factory, now + timedelta(minutes=6))
        original(self, key, data, mime)

    monkeypatch.setattr(PrivateS3, "put", delayed)
    assert not archive.process_one(sessions, factory, now)
    writes = [key for op, key in wire[1] if op == "PUT"]
    assert len(set(writes)) == 2
    with sessions() as db:
        row = db.query(Job).one()
        assert row.status == "ARCHIVED" and row.object_key == writes[0]
        assert factory().read(row.object_key) == AUDIO


def test_bad_key_never_reaches_storage(env, wire, monkeypatch, capsys):
    monkeypatch.setenv(PREFIX + "KEYS", "private-malformed-json")
    assert diagnostic.main(["--smoke", "--authorize-write"]) == 1
    text = capsys.readouterr().out
    assert "private-malformed-json" not in text and "PRIVATE_SECRET" not in text
    assert not json.loads(text)["encryption_ready"] and not wire[1]


@pytest.mark.parametrize("revision", ["20261214_72", "20261215_73"])
def test_history_index_does_not_gate_archive_worker(env, monkeypatch, revision):
    from contextlib import contextmanager

    class RevisionCursor:
        def execute(self, sql):
            assert sql.startswith("SELECT version_num FROM alembic_version")

        def fetchall(self):
            return [(revision,)]

    @contextmanager
    def revision_snapshot(url):
        yield RevisionCursor()

    monkeypatch.setattr(diagnostic, "snapshot", revision_snapshot)
    env.update(DATABASE_URL="postgresql://synthetic", META_WHATSAPP_ACCESS_TOKEN="mock",
               WHATSAPP_MEDIA_ARCHIVE_ENABLED="true", WHATSAPP_MEDIA_ARCHIVE_INCOMING_ENABLED="true")
    report = {}
    diagnostic.assess(env, report)
    assert report["worker_configuration_ready"] and report["worker_sources_enabled"]
    assert not report["archive_flags"]["WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED"]
