from datetime import datetime, timedelta
from urllib.parse import quote

from models import WhatsAppConversation as C, WhatsAppConversationMessage as M, WhatsAppMessageAttachment as A
from test_whatsapp_quick_messages import inbox


def seed(factory, cid, count=450):
    with factory() as db:
        phone = db.get(C, cid).phone_number
        messages = [M(phone_number=phone, direction="inbound" if i % 2 else "outbound",
                      message_text=f"History line {i}", created_at=datetime(2026, 9, 15, 12))
                    for i in range(count)]
        db.add_all(messages)
        db.flush()
        ids = [m.id for m in messages]
        db.commit()
        return ids


def test_page_walk_with_ties_new_arrival_and_removed_anchor(inbox, monkeypatch):
    enable_history(monkeypatch)
    client, factory, ids, *_ = inbox
    url = f"/crm/whatsapp/api/conversations/{ids[0]}"
    assert not client.get(url).json()["history"]["has_older"]
    keys = seed(factory, ids[0], 1001)
    page = client.get(url).json()
    assert [m["id"] for m in page["messages"]] == keys[-100:]
    cursor = page["history"]["before_cursor"]
    assert client.get(url + "?before=invalid").status_code == 400
    assert client.get(f"/crm/whatsapp/api/conversations/{ids[1]}?before={cursor}").status_code == 400
    with factory() as db:
        db.delete(db.get(M, keys[-100]))
        db.commit()
    seed(factory, ids[0], 1)
    seen = []
    while cursor:
        page = client.get(url, params={"before": cursor, "limit": 900}).json()
        rows = page["messages"]
        assert 0 < len(rows) <= 200
        seen[:0] = [m["id"] for m in rows]
        cursor = page["history"]["before_cursor"]
    assert seen == keys[:-100]
    forward = client.get(url, params={"after": rows[-1]["cursor"], "limit": 20}).json()
    assert [m["id"] for m in forward["messages"]] == keys[len(rows):len(rows)+20]
    assert client.get(url, params={"after": "bad", "on_date": "2026-09-16"}).status_code == 400


def test_search_media_context_and_permissions(inbox, monkeypatch):
    enable_history(monkeypatch)
    client, factory, ids, _, login, _ = inbox
    keys = seed(factory, ids[0])
    url = f"/crm/whatsapp/api/conversations/{ids[0]}"
    with factory() as db:
        m = db.get(M, keys[0])
        m.message_text = "Monara historical සිංහල தமிழ்"
        m.response_kind = "monara_voice"
        m.media_id = "private-voice-id"
        for i, kind in enumerate(["audio", "image", "video", "document"]):
            db.add(A(message_id=keys[i], media_id=f"private-{kind}", media_type=kind,
                     caption="පැරණි படம்", filename="paper_100%.pdf" if i == 3 else None))
        db.commit()

    def search(term="", **params):
        return client.get(url + "/history-search", headers={"X-History-Query": quote(term)}, params=params)
    for term in ("සිංහල", "தமிழ்", "MONARA", "පැරණි", "படம்", "100%", "paper_"):
        response = search(term)
        assert response.status_code == 200 and response.json()["results"]
        assert "private-" not in response.text and "no-store" in response.headers["cache-control"]
    assert len(search("%").json()["results"]) == 1
    assert search("x" * 121).status_code == 400
    assert search(media="other").status_code == 400
    for i, kind in enumerate(("audio", "image", "video", "document")):
        assert [r["id"] for r in search(media=kind).json()["results"]] == [keys[i]]
    first = search("History", limit=5).json()
    second = search("History", before=first["before_cursor"], limit=5).json()
    assert [v["id"] for v in first["results"] + second["results"]] == keys[-10:][::-1]
    context = client.get(url, params={"around_message_id": keys[2]}).json()
    assert context["history"]["has_newer"] and len(context["messages"]) == 43
    assert context["messages"][0]["id"] == keys[0]
    login("quick-agent")
    assert search("History").status_code in (403, 404)
    assert client.get(url, params={"before": first["before_cursor"]}).status_code in (403, 404)


def test_colombo_midnight(inbox, monkeypatch):
    enable_history(monkeypatch)
    client, factory, ids, *_ = inbox
    keys = seed(factory, ids[0], 3)
    with factory() as db:
        for key, offset in zip(keys, [-1, 0, 86400000000]):
            db.get(M, key).created_at = datetime(2026, 9, 14, 18, 30) + timedelta(microseconds=offset)
        db.commit()
    url = f"/crm/whatsapp/api/conversations/{ids[0]}"
    for key, day in zip(keys, (14, 15, 16)):
        assert client.get(url + f"?on_date=2026-09-{day}").json()["history"]["target_id"] == key
    assert client.get(url + "?on_date=2026-09-17").json()["history"]["date_empty"]
    assert client.get(url + "?on_date=2026-09-31").status_code == 400


def enable_history(monkeypatch):
    from settings import settings
    for name in ("PAGINATION", "SEARCH", "MEDIA_FILTER", "DATE_NAVIGATION"):
        monkeypatch.setattr(settings, "WHATSAPP_HISTORY_" + name + "_ENABLED", True)
