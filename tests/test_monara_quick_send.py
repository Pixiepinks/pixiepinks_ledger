"""Saved Monara audio search/review UX; synthetic audio and mocked transports only."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_monara import setup,rendered,inbox,ready
from test_loyalty_browser import browser
from models import User
from monara_models import MonaraJob as J
import monara_service as svc


def library(v):
    ids=[]
    for title,category,text in [('Bicycle sizes','Bicycle inquiry','Choose a wheel size'),('Payment instructions','Payment instructions','Bank deposit reference'),('Gift pack','Gift pack inquiry','A special birthday present')]:
        jid=ready(v,{'transcript':text,'language':'en','style':'friendly'});ids.append(jid)
        with v.sessions() as db:
            svc.library_save(db,db.get(User,v.uid),jid,v.ids[0],{'title':title,'category':category,'approved':True});db.commit()
    return ids


@pytest.mark.parametrize('width,height',[(1366,650),(768,800),(412,740),(360,640)])
def test_saved_voice_search_and_send_without_return_scroll(setup,monkeypatch,width,height):
    import main
    v=setup;ids=library(v);calls=[]
    monkeypatch.setattr(main,'upload_whatsapp_audio',lambda raw:'synthetic-media')
    monkeypatch.setattr(main,'send_whatsapp_audio',lambda *a,**kw:(calls.append(a) or ('SENT','wamid.quick')))
    with browser(v,width) as (page,errors,requests):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/monara?embedded=1&conversation='+str(v.ids[0]))
        expect(page.locator('#monara-library article')).to_have_count(3)
        assert page.locator('#monara-library-section').bounding_box()['y']<page.locator('#monara-compose').bounding_box()['y']
        search=page.locator('#monara-library-search');search.fill('Bicycle sizes');expect(page.locator('#monara-library article')).to_have_count(1)
        expect(page.locator('#monara-library-status')).to_contain_text('1 saved voices')
        search.fill('Bank deposit');expect(page.locator('#monara-library article strong')).to_have_text('Payment instructions')
        search.fill('Gift pack inquiry');expect(page.locator('#monara-library article strong')).to_have_text('Gift pack')
        search.fill('does not exist');expect(page.locator('#monara-library-status')).to_contain_text('No saved voices match')
        page.locator('#monara-library-clear').click();expect(page.locator('#monara-library article')).to_have_count(3)
        card=page.locator('#monara-library article').filter(has=page.locator('strong',has_text='Bicycle sizes'))
        card.get_by_role('button',name='Use approved audio').click()
        expect(page.locator('#monara-selected-title')).to_have_text('Bicycle sizes');expect(page.locator('#monara-player')).to_be_visible()
        expect(page.locator('#monara-send-recipient')).to_contain_text('To:')
        assert page.locator('#monara-send').is_disabled() and not calls
        for selector in ['#monara-player','#monara-approval','#monara-send']:
            box=page.locator(selector).bounding_box();assert box['y']>=0 and box['y']+box['height']<=height,selector
        # Search does not discard the selected preview or its controls.
        page.locator('#monara-library-search').fill('Payment');expect(page.locator('#monara-library article')).to_have_count(1)
        expect(page.locator('#monara-selected-title')).to_have_text('Bicycle sizes')
        search_box=page.locator('#monara-library-search').bounding_box();assert 0<=search_box['y']<height/2
        Path('docs/images/monara-quick-send').mkdir(parents=True,exist_ok=True)
        page.screenshot(path=f'docs/images/monara-quick-send/{width}-search-preview.png')
        y=page.evaluate('scrollY');page.locator('#monara-approval').check();page.locator('#monara-send').dblclick()
        expect(page.locator('#monara-send-status')).to_contain_text('SENT')
        assert len(calls)==1 and abs(page.evaluate('scrollY')-y)<100
        assert not [p for method,p in requests if method=='POST' and p.endswith('/generate')]
        page.screenshot(path=f'docs/images/monara-quick-send/{width}-sent.png')
        assert not errors and page.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_selecting_another_saved_voice_clears_approval(setup):
    v=setup;library(v)
    with browser(v,1366) as (page,errors,requests):
        page.goto('https://loyalty.test/crm/monara?embedded=1&conversation='+str(v.ids[0]));expect(page.locator('#monara-library article')).to_have_count(3)
        buttons=page.locator('#monara-library article').get_by_role('button',name='Use approved audio')
        buttons.nth(0).click();expect(page.locator('#monara-player')).to_be_visible();page.locator('#monara-approval').check();assert not page.locator('#monara-send').is_disabled()
        buttons.nth(1).click();expect(page.locator('#monara-selected-title')).to_have_text('Payment instructions')
        expect(page.locator('#monara-approval')).not_to_be_checked();expect(page.locator('#monara-send')).to_be_disabled()
        assert not v.sends and not errors


def test_search_late_response_does_not_replace_newer_results(setup):
    from urllib.parse import urlsplit,parse_qs
    v=setup;library(v);held=[]
    with browser(v,1366) as (page,errors,requests):
        page.goto('https://loyalty.test/crm/monara?embedded=1&conversation='+str(v.ids[0]));expect(page.locator('#monara-library article')).to_have_count(3)
        def intercept(route):
            if parse_qs(urlsplit(route.request.url).query).get('q')==['Bicycle']:held.append(route)
            else:route.fallback()
        page.route('**/crm/monara/library?**',intercept)
        page.locator('#monara-library-search').fill('Bicycle');page.wait_for_timeout(400);assert len(held)==1
        page.locator('#monara-library-search').fill('Payment');expect(page.locator('#monara-library article strong')).to_have_text('Payment instructions')
        response=v.client.get('/crm/monara/library?q=Bicycle')
        held[0].fulfill(status=200,json=response.json())
        expect(page.locator('#monara-library article strong')).to_have_text('Payment instructions')
        assert not errors and not v.sends
