"""Aggregate archive inventory. Never import application startup or media clients."""
import json
import os
import re
import sqlite3
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@contextmanager
def snapshot(url):
    if url.startswith("sqlite:///"):
        uri = Path(url[10:]).resolve(strict=True).as_uri()
        db = sqlite3.connect(uri + "?mode=ro", uri=True)
    elif url.startswith(("postgres://", "postgresql://", "postgresql+psycopg2://")):
        import psycopg2
        db = psycopg2.connect(url.replace("postgresql+psycopg2:", "postgresql:", 1),
                              connect_timeout=5)
    else:
        raise ValueError("Unsupported database")
    try:
        cur = db.cursor()
        if isinstance(db, sqlite3.Connection):
            cur.execute("PRAGMA query_only=ON")
            cur.execute("BEGIN")
        else:
            db.set_session(readonly=True, isolation_level="REPEATABLE READ")
            cur.execute("SET LOCAL statement_timeout='30s'")
            cur.execute("SET LOCAL lock_timeout='2s'")
            cur.execute("SET LOCAL TIME ZONE 'UTC'")
            cur.execute("SHOW transaction_read_only")
            if cur.fetchone()[0] != "on":
                raise RuntimeError("Read-only transaction required")
        yield cur
    finally:
        try:
            db.rollback()
        finally:
            db.close()


# Collapse multiple attachments and sends before counting messages. Keep the
# snapshot precedence used by main.whatsapp_message_media.
VOICE = """
WITH files AS (
 SELECT s.message_id, coalesce(s.audio_trace->'staff_output_snapshot'->>'storage_name',
                               v.storage_name) AS name
 FROM saved_voice_sends s LEFT JOIN saved_voices v ON v.id=s.voice_id
 JOIN whatsapp_conversations c ON c.id=s.conversation_id
 JOIN whatsapp_conversation_messages m ON m.id=s.message_id AND m.phone_number=c.phone_number
 WHERE m.response_kind='staff_saved_voice'
 UNION ALL
 SELECT m.id, i.audio_snapshot->>'storage_name'
 FROM customer_question_product_sends i JOIN customer_question_runs r ON r.id=i.run_id
 JOIN whatsapp_conversations c ON c.id=r.conversation_id
 JOIN whatsapp_conversation_messages m ON m.phone_number=c.phone_number
 AND m.whatsapp_message_id=i.provider_id
 WHERE i.position IN (-2,-200,-300) AND i.status='SENT'
 AND m.response_kind IN ('question_voice','payment_voice')
), voices AS (
 SELECT m.id, m.direction, coalesce(nullif(trim(m.media_id),''),a.media) AS media,
 f.name, j.has_blob, j.expired
 FROM whatsapp_conversation_messages m
 LEFT JOIN (SELECT message_id,max(nullif(trim(media_id),'')) media
            FROM whatsapp_message_attachments WHERE media_type='audio' GROUP BY message_id) a
 ON a.message_id=m.id
 LEFT JOIN (SELECT message_id,max(nullif(name,'')) name FROM files GROUP BY message_id) f
 ON f.message_id=m.id
 LEFT JOIN (SELECT s.message_id,max(CASE WHEN j.ogg IS NOT NULL THEN 1 ELSE 0 END) has_blob,
            max(CASE WHEN j.expires_at<=CURRENT_TIMESTAMP THEN 1 ELSE 0 END) expired
            FROM monara_sends s JOIN monara_jobs j ON j.id=s.job_id
            WHERE s.status='SENT' GROUP BY s.message_id) j
 ON j.message_id=m.id AND m.response_kind='monara_voice'
 WHERE m.response_kind IN ('customer_audio','staff_audio','staff_saved_voice',
 'monara_voice','question_voice','payment_voice') OR a.message_id IS NOT NULL
 OR m.media_mime_type LIKE 'audio/%'
)
"""


def archive_assessment(cur):
    """Phase 4 planning only. Count one identity per (message, provider ID)."""
    if isinstance(cur.connection, sqlite3.Connection):
        cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='whatsapp_media_archive'")
    else:
        cur.execute("SELECT 1 WHERE to_regclass('whatsapp_media_archive') IS NOT NULL")
    migrated = bool(cur.fetchone())
    # Keep the pre-migration path independent of the new relation.
    join = ("LEFT JOIN whatsapp_media_archive j ON j.message_id=e.id AND j.media_id=e.media"
            if migrated else "")
    status = "coalesce(j.status,'LEGACY_UNVERIFIED')" if migrated else "'LEGACY_UNVERIFIED'"
    size = "j.size_bytes" if migrated else "0"
    restriction = "j.restricted_at" if migrated else "NULL"
    cur.execute(f"""
        WITH eligible AS (
          SELECT id, media_id AS media, response_kind FROM whatsapp_conversation_messages
          WHERE nullif(trim(media_id),'') IS NOT NULL
          UNION
          SELECT m.id,a.media_id,m.response_kind FROM whatsapp_message_attachments a
          JOIN whatsapp_conversation_messages m ON m.id=a.message_id
          WHERE nullif(trim(a.media_id),'') IS NOT NULL
        ), coverage AS (
          SELECT {status} AS state, {size} AS bytes_stored, e.response_kind, {restriction} AS restricted
          FROM eligible e {join}
        )
        SELECT state,count(*),coalesce(sum(bytes_stored),0),
               count(CASE WHEN response_kind='monara_voice' THEN 1 END),count(restricted)
        FROM coverage GROUP BY state LIMIT 8
    """)
    states = {k: 0 for k in ("ARCHIVED", "PENDING", "PROCESSING", "RETRY_SCHEDULED",
                             "FAILED", "PROVIDER_UNAVAILABLE", "LEGACY_UNVERIFIED")}
    monara = monara_done = archived_bytes = restricted = 0
    for state, count, size_bytes, generated, held in cur:
        restricted += held
        if state not in states:
            raise ValueError("Unexpected archive state")
        states[state] = count
        monara += generated
        if state == "ARCHIVED":
            monara_done, archived_bytes = generated, int(size_bytes)
    eligible = sum(states.values())
    flags = {}
    for suffix in ("ENABLED", "INCOMING_ENABLED", "OUTGOING_ENABLED", "MONARA_ENABLED",
                   "PLAYBACK_ENABLED", "BACKFILL_ENABLED"):
        name = "WHATSAPP_MEDIA_ARCHIVE_" + suffix
        flags[name] = os.getenv(name, "").lower() in ("true", "1", "yes", "on", "y", "t")
    from media_archive_config import resolve
    storage = {}
    try:
        resolve(os.environ, storage)
    except Exception:
        pass
    return dict(archive_restricted=restricted, archive_table_present=migrated, archive_eligible=eligible, archive_states=states,
                archive_coverage_percent=round(100 * states["ARCHIVED"] / eligible, 2) if eligible else None,
                archived_bytes=archived_bytes, monara_eligible=monara, monara_archived=monara_done,
                monara_coverage_percent=round(100 * monara_done / monara, 2) if monara else None,
                archive_storage_provider=storage["provider"], archive_storage=storage,
                archive_flags=flags, archive_objects_independently_checked=0,
                historical_backfill_available=False)


def inventory(cur, directory=None):
    result = dict(database_write_count=0, external_api_requests=0,
                  archived_conversations=None, soft_deleted_messages=None,
                  message_retention_days=None, expired_provider_urls=None)

    def counts(sql):
        cur.execute(sql)
        result.update(zip((col[0] for col in cur.description), cur.fetchone()))

    counts("SELECT count(*) conversations FROM whatsapp_conversations")
    counts("""SELECT count(*) messages, min(m.created_at) oldest, max(m.created_at) newest,
        count(CASE WHEN direction='inbound' THEN 1 END) incoming,
        count(CASE WHEN direction='outbound' THEN 1 END) outgoing,
        count(CASE WHEN c.id IS NULL THEN 1 END) orphaned_messages
        FROM whatsapp_conversation_messages m
        LEFT JOIN whatsapp_conversations c ON c.phone_number=m.phone_number""")
    counts("""SELECT count(*) attachments,
        count(CASE WHEN m.id IS NULL THEN 1 END) orphaned_media,
        count(CASE WHEN a.media_type='image' THEN 1 END) images,
        count(CASE WHEN a.media_type='video' THEN 1 END) videos,
        count(CASE WHEN a.media_type='document' THEN 1 END) documents,
        count(CASE WHEN trim(a.media_id)<>'' AND coalesce(m.response_kind,'')
          NOT IN ('automation_image','payment_image','courier_dispatch')
          THEN 1 END) unverified_remote_attachment_refs
        FROM whatsapp_message_attachments a LEFT JOIN whatsapp_conversation_messages m
        ON m.id=a.message_id""")
    counts(VOICE + """SELECT count(*) voices, count(media) voices_with_media_id,
        count(CASE WHEN direction='inbound' THEN 1 END) incoming_voices,
        count(CASE WHEN name IS NOT NULL OR has_blob=1 THEN 1 END) voices_with_storage,
        count(CASE WHEN expired=1 THEN 1 END) expired_monara_voices,
        count(CASE WHEN media IS NOT NULL AND name IS NULL AND coalesce(has_blob,0)=0
          THEN 1 END) unverified_remote_only_voices FROM voices""")
    result["voices_without_storage"] = result["voices"] - result["voices_with_storage"]
    counts("""SELECT count(*) possible_temporary_referral_urls FROM whatsapp_message_referrals
        WHERE lower(coalesce(image_url,'') || ' ' || coalesce(video_url,'') || ' ' ||
        coalesce(thumbnail_url,'')) LIKE '%fbcdn.net/%' OR
        lower(coalesce(image_url,'') || ' ' || coalesce(video_url,'') || ' ' ||
        coalesce(thumbnail_url,'')) LIKE '%fbsbx.com/%'""")
    cur.execute("SELECT version_num FROM alembic_version ORDER BY version_num LIMIT 10")
    result["migration_revisions"] = [v if re.fullmatch(r'[0-9]{8}_[0-9]+', v)
                                     else "unknown" for v, in cur]
    cur.execute("SELECT data->>'retention_days' FROM monara_policy WHERE id=1")
    policy = cur.fetchone()
    for key, value in (("monara_policy_days", policy[0] if policy else None),
                       ("monara_cap_days", os.getenv("MONARA_TTS_RETENTION_DAYS", "7"))):
        result[key] = int(value) if re.fullmatch(r"[0-9]{1,4}", str(value)) else None

    if result["monara_policy_days"] is not None and result["monara_cap_days"] is not None:
        result["monara_effective_working_days"] = min(result["monara_policy_days"], max(1, result["monara_cap_days"]))
    checked = missing = unknown = 0
    if directory is not None:
        root = Path(directory).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Invalid volume")
        cur.execute(VOICE + "SELECT DISTINCT name FROM voices WHERE name IS NOT NULL ORDER BY name LIMIT 501")
        names = cur.fetchall()
        result["local_sample_truncated"] = len(names) > 500
        for name, in names[:500]:
            if not re.fullmatch(r"[a-f0-9]{32}\.ogg", str(name)):
                unknown += 1
                continue
            try:
                info = (root / name).lstat()
            except FileNotFoundError:
                missing += 1
            except OSError:
                unknown += 1
            else:
                if stat.S_ISREG(info.st_mode):
                    checked += 1
                else:
                    unknown += 1
    result.update(local_regular_files=checked, local_unverified=unknown,
                  confirmed_missing_local_files=missing if directory is not None else None)
    result.update(archive_assessment(cur))
    return result


def main():
    try:
        with snapshot(os.environ["DATABASE_URL"]) as cur:
            report = inventory(cur, os.getenv("ARCHIVE_VERIFIED_VOICE_DIR") or None)
        print(json.dumps(report, default=str, sort_keys=True))
    except Exception:
        print('{"error":"Archive inventory unavailable. Check connection, schema, timeout and volume."}')
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
