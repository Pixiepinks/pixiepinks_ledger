import json
import socket
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import database
from history_identity import key
from models import Customer, WhatsAppConversation as Chat, WhatsAppConversationMessage as M
from scripts.validate_whatsapp_history_readonly import readonly, run
from settings import settings
from test_conversation_history import seed
from test_whatsapp_quick_messages import inbox


def toggle(monkeypatch, name, enabled=True):
    monkeypatch.setattr(settings, "WHATSAPP_HISTORY_" + name + "_ENABLED", enabled)


def test_independent_rollout(inbox, monkeypatch):
    client, factory, ids, *_ = inbox
    keys = seed(factory, ids[0], 102)
    url = f"/crm/whatsapp/api/conversations/{ids[0]}"
    for name in ("PAGINATION", "SEARCH", "MEDIA_FILTER", "DATE_NAVIGATION", "IDENTITY_MAPPING"):
        assert type(settings).model_fields["WHATSAPP_HISTORY_" + name + "_ENABLED"].default is False
        toggle(monkeypatch, name, False)
    page = client.get(url).json()
    assert "history" not in page and len(page["messages"]) == 100 and "cursor" not in page["messages"][0]
    assert 'id="history-open"' not in client.get("/crm/whatsapp").text
    assert client.get(url + f"?around_message_id={keys[0]}").json()["messages"][0]["id"] == keys[0]
    for suffix in ("?before=x", "?after=x", "?include_total=true", "?on_date=2026-09-15",
                   "/history-search", "/history-search?media=audio"):
        assert client.get(url + suffix).status_code == 404
    toggle(monkeypatch, "PAGINATION")
    assert client.get(url + "?include_total=true").json()["history"]["total"] == 102
    assert "total" not in client.get(url).json()["history"]
    toggle(monkeypatch, "PAGINATION", False)
    toggle(monkeypatch, "DATE_NAVIGATION")
    assert client.get(url + "?on_date=2026-09-15").json()["history"]["target_id"] == keys[0]
    toggle(monkeypatch, "DATE_NAVIGATION", False)
    toggle(monkeypatch, "SEARCH")
    headers = {"X-History-Query": "History"}
    assert client.get(url + "/history-search", headers=headers).json()["results"]
    assert client.get(url + "/history-search?media=image", headers=headers).status_code == 404
    toggle(monkeypatch, "SEARCH", False)
    toggle(monkeypatch, "MEDIA_FILTER")
    assert client.get(url + "/history-search?media=image", headers=headers).status_code == 404
    assert client.get(url + "/history-search?media=image").status_code == 200


def test_identity(inbox, monkeypatch):
    client, factory, ids, _, login, _ = inbox
    assert key("+1 (202) 555-0123") == key("12025550123")
    assert key("077-001-2301") == key("+94 77 0012301") == "94770012301"
    assert key("0094-77-0012301") == "94770012301"
    assert key("0770012301ext") is None
    url = f"/crm/whatsapp/api/conversations/{ids[0]}"
    alias = "077 001-2301"
    with factory() as db:
        db.add(M(phone_number=alias, direction="inbound", message_text="alias"))
        db.commit()
    assert not client.get(url).json()["messages"]
    toggle(monkeypatch, "IDENTITY_MAPPING")
    toggle(monkeypatch, "SEARCH")
    login("quick-staff")
    assert len(client.get(url).json()["messages"]) == 1
    lookup = lambda: client.get(url + "/history-search", headers={"X-History-Query": "alias"}).json()["results"]
    assert lookup()
    with factory() as db:
        db.add_all([Customer(name="test", phone=alias), Customer(name="test", phone="+94770012301")])
        db.commit()
    assert not lookup()
    assert run(database.engine)["customer_identity_conflicts"] == 1
    with factory() as db:
        db.query(Customer).filter_by(phone=alias).update({"phone": None, "normalized_mobile": None})
        hidden = Chat(phone_number=alias, assigned_to_user_id=db.get(Chat, ids[1]).assigned_to_user_id)
        db.add(hidden)
        db.commit()
        hidden_id = hidden.id
    assert not lookup() and not client.get(url).json()["messages"]
    assert client.get(f"/crm/whatsapp/api/conversations/{hidden_id}").status_code in (403, 404)
    assert run(database.engine)["normalization_ambiguities"] == 1


def test_generic_media(inbox, monkeypatch):
    client, factory, ids, *_ = inbox
    keys = seed(factory, ids[0], 5)
    toggle(monkeypatch, "MEDIA_FILTER")
    with factory() as db:
        for mid, mime in zip(keys, ("audio/ogg", "image/png", "video/mp4", "application/pdf", None)):
            row = db.get(M, mid)
            row.media_id = str(mid)
            row.media_mime_type = mime
        db.commit()
    for mid, kind in zip(keys, ("audio", "image", "video", "document")):
        response = client.get(f"/crm/whatsapp/api/conversations/{ids[0]}/history-search?media={kind}")
        assert [m["id"] for m in response.json()["results"]] == [mid]


def test_diagnostic_and_migration(inbox, monkeypatch):
    _, factory, ids, *_ = inbox
    seed(factory, ids[0], 1001)
    bind = database.engine
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.downgrade(cfg, "20261214_72")
    assert not run(bind)["pagination_index_ready"]
    command.upgrade(cfg, "20261215_73")
    with bind.connect() as conn:
        with pytest.raises(OperationalError, match="readonly"):
            with readonly(conn) as db:
                db.execute(text("DELETE FROM whatsapp_conversation_messages"))
        conn.invalidate()
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("network access"))
    data = run(bind)
    assert data["pagination_index_ready"] and data["migration_revision"] == "20261215_73"
    assert data["total_messages"] == data["largest_conversation"] == 1001
    assert data["conversations_over_1000"] == 1
    assert data["database_writes"] == data["external_api_requests"] == 0
    assert "History line" not in json.dumps(data, default=str) and "9477" not in str(data["flags"])
