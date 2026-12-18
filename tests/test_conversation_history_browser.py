"""All requests are intercepted, including media. Only synthetic CRM data."""
import os
import shutil
from urllib.parse import urlsplit

import pytest

from models import WhatsAppConversationMessage as Message
from test_conversation_history import seed, enable_history
from test_whatsapp_quick_messages import inbox


def test_history_reading_search_latest_and_switch(inbox, monkeypatch):
    enable_history(monkeypatch)
    pw = pytest.importorskip("playwright.sync_api")
    chrome = shutil.which("chromium")
    if not chrome:
        pytest.skip("Chromium unavailable")
    client, factory, ids, *_ = inbox
    keys = seed(factory, ids[0], 550)
    with factory() as db:
        first = db.get(Message, keys[0])
        first.message_text = "தமிழ் note <script>alert(1)</script>"
        audio = db.get(Message, keys[3])
        audio.media_id = "synthetic"
        audio.response_kind = "customer_audio"
        db.commit()
    errors, pages, media = [], [], []
    fail = [True]
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=chrome, headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, timezone_id="America/Denver")
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("window.setInterval=()=>0")

            def serve(route):
                request = route.request
                url = urlsplit(request.url)
                if url.hostname != "inbox.test":
                    route.fulfill(status=200, body="")
                    return
                if url.path.endswith("/media"):
                    media.append(url.path)
                    route.fulfill(status=410, body="")
                    return
                if "before=" in url.query and "history-search" not in url.path:
                    pages.append(url.query)
                    if fail and fail.pop():
                        route.fulfill(status=503, body="{}")
                        return
                response = client.request(request.method, url.path + ("?" + url.query if url.query else ""),
                                          headers={k: v for k, v in request.headers.items()
                                                   if k in ("x-history-query", "x-csrf-token", "content-type")},
                                          content=request.post_data_buffer, follow_redirects=False)
                route.fulfill(status=response.status_code, body=response.content,
                              headers={k: v for k, v in response.headers.items()
                                       if k not in ("content-encoding", "content-length", "set-cookie")})

            page.route("**/*", serve)
            page.goto(f"https://inbox.test/crm/whatsapp?conversation={ids[0]}")
            messages = page.locator("#messages")
            rows = messages.locator(".message")
            pw.expect(rows).to_have_count(100)
            anchor = rows.first
            messages.evaluate("node => node.scrollTop = 20")
            pw.expect(page.locator("#history-older")).to_have_text("Retry older messages")
            position = anchor.bounding_box()["y"]
            page.locator("#history-older").click()
            pw.expect(rows).to_have_count(175)
            pw.expect(page.locator("#history-count")).to_have_text("175 / 550")
            assert abs(rows.nth(75).bounding_box()["y"] - position) < 3 and len(pages) == 2
            for n in (250, 300):
                messages.evaluate("node => node.scrollTop = 10")
                pw.expect(rows).to_have_count(n)
            assert rows.evaluate_all("items => new Set(items.map(x => x.dataset.messageId)).size") == 300
            before = messages.evaluate("n => n.scrollTop")
            seed(factory, ids[0], 1)
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            pw.expect(page.locator("#history-latest")).to_have_text("New messages ↓")
            assert abs(messages.evaluate("n => n.scrollTop") - before) < 3
            page.locator("#history-open").click()
            page.locator("#history-query").fill("தமிழ்")
            pw.expect(page.locator("#history-results mark")).to_have_text("தமிழ்")
            assert not page.locator("#history-results script").count()
            if os.getenv("HISTORY_PREVIEW_DIR"):
                page.screenshot(path=os.path.join(os.environ["HISTORY_PREVIEW_DIR"], "desktop.png"))
            page.locator("#history-results button").first.click()
            pw.expect(rows.first).to_have_attribute("data-message-id", str(keys[0]))
            pw.expect(page.locator("#history-status")).to_have_text("Beginning of conversation")
            assert not media
            messages.evaluate("node => node.scrollTop = node.scrollHeight")
            pw.expect(rows).to_have_count(116)
            assert rows.evaluate_all("items => items.map(x => Number(x.dataset.messageId))") == keys[:116]
            page.set_viewport_size({"width": 360, "height": 780})
            page.locator("#history-open").click()
            page.locator("#history-query").fill("")
            page.locator("#history-type").select_option("audio")
            pw.expect(page.locator("#history-results")).to_contain_text("Voice")
            page.locator("#history-date").fill("2026-09-14")
            page.locator("#history-calendar button").click()
            pw.expect(page.locator("#history-feedback")).to_contain_text("No messages")
            if os.getenv("HISTORY_PREVIEW_DIR"):
                page.screenshot(path=os.path.join(os.environ["HISTORY_PREVIEW_DIR"], "mobile.png"))
            page.locator("#history-date").fill("2026-09-15")
            page.locator("#history-calendar button").click()
            pw.expect(page.locator("#history-dialog")).to_be_hidden()
            page.locator("#history-latest").click()
            pw.expect(rows).to_have_count(100)
            assert messages.evaluate("n => n.scrollHeight - n.scrollTop - n.clientHeight") < 4
            page.locator("#back-list").click()
            page.locator(f'[data-conversation-id="{ids[1]}"]').click()
            pw.expect(rows).to_have_count(0)
            # Reload the same CRM build at each stage, including flag-only rollback.
            from settings import settings
            stages = {"PAGINATION": "older", "SEARCH": "query",
                      "DATE_NAVIGATION": "date", "MEDIA_FILTER": "type"}
            for stage in [*stages, None]:
                for name in stages:
                    monkeypatch.setattr(settings, f"WHATSAPP_HISTORY_{name}_ENABLED", name == stage)
                page.goto(f"https://inbox.test/crm/whatsapp?conversation={ids[0]}")
                pw.expect(rows).to_have_count(100)
                if stage is None:
                    pw.expect(page.locator(".history-tools")).to_have_count(0)
                    break
                if stage == "PAGINATION":
                    pw.expect(page.locator("#history-open")).to_be_hidden()
                else:
                    page.locator("#history-open").click()
                for name, field in stages.items():
                    control = pw.expect(page.locator("#history-" + field))
                    if name == stage:
                        control.to_be_visible()
                    else:
                        control.to_be_hidden()
            assert not errors
        finally:
            browser.close()
