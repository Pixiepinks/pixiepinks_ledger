"""Owner-run diagnostics. With no arguments, no storage client is created."""
import hashlib
import json
import logging
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from media_archive_config import resolve
from scripts.validate_whatsapp_archive_readonly import snapshot


def assess(env, report):
    flags = {}
    for suffix in ("ENABLED", "INCOMING_ENABLED", "OUTGOING_ENABLED", "MONARA_ENABLED",
                   "PLAYBACK_ENABLED", "BACKFILL_ENABLED"):
        name = "WHATSAPP_MEDIA_ARCHIVE_" + suffix
        flags[name] = env.get(name, "").lower() in {"1", "true", "on", "yes", "t", "y"}
    report.update(archive_flags=flags, migration_revision=None, worker_configuration_ready=False,
                  authentication=None, anonymous_access_denied=None, database_write_count=0,
                  external_api_requests=0, storage_writes_authorized=False)
    if env.get("DATABASE_URL"):
        try:
            with snapshot(env["DATABASE_URL"]) as cur:
                cur.execute("SELECT version_num FROM alembic_version LIMIT 2")
                rows = cur.fetchall()
                if len(rows) == 1 and re.fullmatch(r"[0-9]{8}_[0-9]+", rows[0][0]):
                    report["migration_revision"] = rows[0][0]
        except Exception:
            pass
    cfg = resolve(env, report)
    railway = cfg.provider == "railway"
    report.update(
        supported_apis=["SigV4", "ListObjectsV2", "HeadObject", "GetObject", "PutObject"],
        addressing="virtual" if railway else "sdk_default",
        encryption="AES-256-GCM" if railway else "SSE-S3",
        unsupported_apis=["AWS_SSE", "versioning", "object_lock", "public_access_block"] if railway else [],
        conditional_put="unverified",
        overwrite_strategy="one_use_candidates" if railway else "conditional_put",
        meta_configured=bool(env.get("META_WHATSAPP_ACCESS_TOKEN")),
        worker_sources_enabled=flags["WHATSAPP_MEDIA_ARCHIVE_ENABLED"] and any(
            flags[f"WHATSAPP_MEDIA_ARCHIVE_{source}_ENABLED"] for source in ("INCOMING", "OUTGOING", "MONARA")))
    report["worker_configuration_ready"] = (
        report["migration_revision"] in {"20261214_72", "20261215_73"} and report["meta_configured"]
        and (not railway or env.get("DATABASE_URL", "").startswith(
            ("postgresql://", "postgresql+psycopg2://", "postgres://")))
        and not flags["WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED"])
    return cfg


def anonymous_denied(cfg, report, key=None):
    import httpx
    # No session, cookies, credentials, shared proxies or redirects.
    url = f"https://{cfg.bucket}.t3.storageapi.dev/"
    url += key if key else "?list-type=2&max-keys=1&prefix=wa-diagnostics%2F"
    report["external_api_requests"] += 1
    with httpx.stream("GET", url, timeout=10, trust_env=False, follow_redirects=False) as response:
        return response.status_code in (401, 403)


def smoke(store, cfg, report, cleanup):
    from botocore.exceptions import ClientError
    key = "wa-diagnostics/" + uuid4().hex
    params = dict(Bucket=cfg.bucket, Key=key)
    original = os.urandom(512)
    digest = hashlib.sha256(original).digest()
    blob = cfg.keys.seal(key, original)
    uploaded = False
    report.update(storage_writes_authorized=True, cleanup_authorized=cleanup, cleanup_completed=False)
    try:
        store.client.put_object(**params, Body=blob, ContentType="application/octet-stream")
        uploaded = True
        meta = store.client.head_object(**params)
        if meta["ContentLength"] != len(blob) or meta["ContentType"] != "application/octet-stream":
            raise ValueError("Synthetic metadata mismatch")
        report["metadata_verified"] = True

        def matches():
            response = store.client.get_object(**params)
            body = response["Body"]
            try:
                raw = body.read(len(blob) + 1)
            finally:
                body.close()
            return (len(raw) == len(blob) and
                    hashlib.sha256(cfg.keys.open(key, raw)).digest() == digest)

        if not matches():
            raise ValueError("Synthetic read failed")
        report["plaintext_checksum_verified"] = True
        report["anonymous_access_denied"] = anonymous_denied(cfg, report, key)
        if not report["anonymous_access_denied"]:
            raise ValueError("Anonymous access not denied")
        # Deliberately test the provider on this run's synthetic object only.
        # Real uploads never rely on the result or reuse a candidate key.
        try:
            store.client.put_object(**params, Body=cfg.keys.seal(key, os.urandom(512)),
                                    ContentType="application/octet-stream", IfNoneMatch="*")
        except ClientError as exc:
            code = exc.response["ResponseMetadata"]["HTTPStatusCode"]
            if code == 412:
                report["conditional_put"] = "rejected_existing" if matches() else "unsafe"
            elif code in (400, 405, 501):
                report["conditional_put"] = "unsupported" if matches() else "unsafe"
            else:
                raise
        else:
            report["conditional_put"] = "ignored" if not matches() else "inconclusive"
        if report["conditional_put"] != "rejected_existing":
            raise ValueError("Conditional protection requires operator review")
    finally:
        if uploaded and cleanup:
            store.client.delete_object(**params)
            report["cleanup_completed"] = True


def main(args=None):
    args = sys.argv[1:] if args is None else args
    report = {}
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        cfg = assess(os.environ, report)
        if args not in ([], ["--connect"], ["--smoke", "--authorize-write"],
                        ["--smoke", "--authorize-write", "--authorize-cleanup"]):
            raise ValueError("Invalid authorization")
        if args:
            from media_archive_storage import PrivateS3

            def count(**kwargs):
                report["external_api_requests"] += 1

            report["authentication"] = False
            store = PrivateS3(cfg, counter=count)
            if store.railway:
                store.check()
            report["authentication"] = True
            if store.railway:
                report["anonymous_access_denied"] = anonymous_denied(cfg, report)
                if not report["anonymous_access_denied"]:
                    raise ValueError("Anonymous access not denied")
            if args[0] == "--smoke":
                if not store.railway:
                    raise ValueError("Railway only")
                smoke(store, cfg, report, "--authorize-cleanup" in args)
        report["ok"] = True
    except Exception:
        report["ok"] = False
        report["error"] = "Check configuration, authorization and reported capabilities"
    finally:
        logging.disable(previous)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
