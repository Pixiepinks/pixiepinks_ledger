"""Real staff Inbox UI with mocked transports; desktop/mobile synthetic captures."""
from pathlib import Path
from urllib.parse import urlsplit
import shutil
import pytest
from settings import settings
import bicycle_flow_reliability as flow
import customer_questions as q
from models import WhatsAppConversation as C
from test_saved_voices import voices
from test_whatsapp_quick_messages import inbox
from test_greasing_followup import greasing
from test_question_delivery_details import collecting,begin,text
from test_bicycle_flow_reliability import answer,at_phone


@pytest.mark.parametrize('width',[1440,390])
@pytest.mark.parametrize('upgraded',[False,True])
def test_staff_contact_review_desktop_mobile(collecting,monkeypatch,width,upgraded):
    api=pytest.importorskip('playwright.sync_api');binary=shutil.which('chromium')
    if not binary:pytest.skip('Chromium unavailable')
    for flag in flow.FLAGS.values():monkeypatch.setattr(settings,flag,upgraded)
    c=collecting;v=c[0][0]
    with v.sessions() as db:
        convo=db.get(C,v.ids[0]);convo.phone_number='971501234567';convo.customer_name='Synthetic Overseas Purchaser';db.commit()
    at_phone(c);answer(c,'0771234567,0712345678')
    with api.sync_playwright() as runtime:
        browser=runtime.chromium.launch(executable_path=binary,headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':width,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def serve(route):
            req=route.request;url=urlsplit(req.url)
            if url.hostname!='bicycle.test':route.fulfill(status=200,body='');return
            response=v.client.request(req.method,url.path+('?' +url.query if url.query else ''),content=req.post_data_buffer,
                headers={k:val for k,val in req.headers.items() if k in {'content-type','x-csrf-token','range'}},follow_redirects=False)
            route.fulfill(status=response.status_code,body=response.content,headers={k:val for k,val in response.headers.items() if k not in {'content-length','content-encoding','set-cookie'}})
        page.route('**/*',serve)
        try:
            page.goto(f'https://bicycle.test/crm/whatsapp?conversation={v.ids[0]}');page.wait_for_load_state('networkidle')
            if width<700:
                if not page.locator('#mobile-chat-plus').is_visible():page.locator(f'.conversation-row[data-conversation-id="{v.ids[0]}"]').click()
                page.locator('#mobile-chat-plus').click()
            page.get_by_role('button',name='Customer questions',exact=True).click()
            page.locator('.question-content pre').wait_for()
            if upgraded:
                assert 'Purchaser: Synthetic Overseas Purchaser' in page.locator('.question-content').inner_text()
                assert 'Contacts awaiting purpose confirmation: +94771234567, +94712345678' in page.locator('.question-content').inner_text()
            assert not errors and page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            directory=Path(__file__).resolve().parents[1]/'docs/bicycle-flow/screenshots';directory.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(directory/f'{"after" if upgraded else "before"}-{width}.png'),full_page=True)
        finally:browser.close()
