import json
import socket
import sqlite3

import pytest

from scripts import validate_whatsapp_archive_readonly as audit


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = tmp_path / "private.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE whatsapp_conversations(id INTEGER,phone_number TEXT);
        INSERT INTO whatsapp_conversations VALUES(1,'private-phone');
        CREATE TABLE whatsapp_conversation_messages(id INTEGER PRIMARY KEY,phone_number TEXT,
          direction TEXT,created_at TEXT,media_id TEXT,media_mime_type TEXT,
          response_kind TEXT,whatsapp_message_id TEXT,message_text TEXT);
        INSERT INTO whatsapp_conversation_messages VALUES
          (1,'private-phone','inbound','2018-01-01','private-media','audio/ogg','customer_audio','p','secret-body'),
          (2,'private-phone','outbound','2020-01-01','b',NULL,'staff_saved_voice','q',''),
          (3,'private-phone','outbound','2021-01-01','c',NULL,'staff_saved_voice','r',''),
          (4,'deleted-conversation','inbound','2022-01-01',NULL,NULL,'customer_audio','s',''),
          (5,'private-phone','outbound','2023-01-01','d',NULL,'monara_voice','t','');
        CREATE TABLE whatsapp_message_attachments(message_id,media_id,media_type);
        INSERT INTO whatsapp_message_attachments VALUES(1,'private-media','audio'),
          (999999,'x','image'),(2,'y','document'),(3,'z','video');
        CREATE TABLE whatsapp_message_referrals(image_url,thumbnail_url,video_url);
        INSERT INTO whatsapp_message_referrals VALUES('https://s.fbcdn.net/path?token=private',NULL,NULL);
        CREATE TABLE saved_voices(id,storage_name);
        INSERT INTO saved_voices VALUES(1,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.ogg');
        CREATE TABLE saved_voice_sends(message_id,voice_id,conversation_id,audio_trace);
        INSERT INTO saved_voice_sends VALUES(2,1,1,NULL),
          (3,1,1,'{"staff_output_snapshot":{"storage_name":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.ogg"}}');
        CREATE TABLE customer_question_product_sends(run_id,provider_id,status,position,audio_snapshot);
        CREATE TABLE customer_question_runs(id,conversation_id);
        CREATE TABLE monara_jobs(id,ogg,expires_at);
        INSERT INTO monara_jobs VALUES(1,X'01','2020-01-01');
        CREATE TABLE monara_sends(message_id,job_id,status);
        INSERT INTO monara_sends VALUES(5,1,'SENT');
        CREATE TABLE monara_policy(id,data);
        INSERT INTO monara_policy VALUES(1,'{"retention_days":5}');
        CREATE TABLE alembic_version(version_num);
        INSERT INTO alembic_version VALUES('20261213_71');
        """)
        db.executemany("""INSERT INTO whatsapp_conversation_messages
            (phone_number,direction,created_at) VALUES('private-phone','inbound',?)""",
                       [('2024-01-01',)] * 20000)
    db.close()
    (tmp_path / ('a' * 32 + '.ogg')).write_bytes(b'synthetic')
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(path))
    monkeypatch.delenv("ARCHIVE_VERIFIED_VOICE_DIR", raising=False)
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("network"))
    return tmp_path


def test_inventory(archive, monkeypatch, capsys):
    monkeypatch.setenv("ARCHIVE_VERIFIED_VOICE_DIR", str(archive))
    assert audit.main() == 0
    output = capsys.readouterr().out
    assert all(x not in output for x in ('private', 'secret-body', 'aaaa', 'fbcdn', 'deleted-conversation'))
    r = json.loads(output)
    assert (r['incoming'], r['outgoing'], r['conversations']) == (20002, 3, 1)
    assert (r['oldest'], r['newest']) == ('2018-01-01', '2024-01-01')
    assert (r['voices'], r['voices_with_media_id'], r['voices_without_storage']) == (5, 4, 2)
    assert r['local_regular_files'] == r['confirmed_missing_local_files'] == 1
    assert r['orphaned_messages'] == r['orphaned_media'] == 1
    assert r['images'] == r['videos'] == r['documents'] == 1
    assert r['unverified_remote_only_voices'] == r['possible_temporary_referral_urls'] == 1
    assert r['database_write_count'] == r['external_api_requests'] == 0
    assert r['expired_monara_voices'] == 1 and r['monara_policy_days'] == 5
    assert r['archived_conversations'] is r['soft_deleted_messages'] is None


def test_read_only(archive):
    with audit.snapshot("sqlite:///" + str(archive / "private.db")) as cur:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            cur.execute("DELETE FROM whatsapp_conversations")
        assert audit.inventory(cur)['confirmed_missing_local_files'] is None


def test_failure_redacts(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "sqlite:////nonexistent/private-secret")
    assert audit.main() == 1
    assert "secret" not in capsys.readouterr().out
