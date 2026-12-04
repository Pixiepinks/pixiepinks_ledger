from datetime import datetime
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_intelligence import system,inbox,reminder,attach,pay
from test_payment_reminder_frontend_browser import browser
from meta_ads_models import MetaAdsDaily,MetaAdsSync
from meta_intelligence_models import MetaPurchaseIntent as Intent
from models import SalesOrder
from settings import settings

OUT=Path('docs/screenshots/meta-intelligence')
def capture(page,name,width):
    OUT.mkdir(parents=True,exist_ok=True)
    page.evaluate("()=>{if(document.getElementById('synthetic-capture-watermark'))return;const p=document.createElement('strong');p.id='synthetic-capture-watermark';p.textContent='SYNTHETIC TEST DATA';p.style.cssText='position:fixed;right:4px;top:0;z-index:99999;background:#fff3ca;color:#76164e;padding:5px;font-size:11px';document.body.append(p)}")
    page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=True)

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_dashboard_tabs_states_and_scoped_sources(system,monkeypatch,width,height):
    v=system;attach(v);pay(v);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    now=datetime.utcnow()
    with v.sessions() as db:
        db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id='12345',ad_id='12345',ad_name='SYNTHETIC Bicycle Offer',campaign_id='11',campaign_name='SYNTHETIC December',adset_id='22',adset_name='SYNTHETIC Adults',report_date=now.date(),currency='LKR',spend=100,impressions=1000,reach=800,link_clicks=50,source_start=now.date(),source_stop=now.date(),synced_at=now,delivery_status='ACTIVE'))
        db.add(MetaAdsSync(account_id='act_123',currency='LKR',timezone_name='Asia/Colombo',status='SUCCESS',last_success_at=now,date_from=now.date(),date_to=now.date()));db.commit()
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height})
        page.goto('https://loyalty.test/crm/advertisement-intelligence')
        expect(page.locator('#mi-state')).to_contain_text('Meta dates:')
        expect(page.locator('.mi-kpis')).to_contain_text('3,500.00')
        expect(page.locator('.mi-kpis')).to_contain_text('LKR 100.00')
        assert '100.0,000' not in page.locator('.mi-kpis').inner_text()
        page.locator('#meta-intelligence').evaluate("e=>{const p=document.createElement('p');p.textContent='SYNTHETIC TEST DATA — NO LIVE META REQUESTS';e.prepend(p)}")
        capture(page,'executive-overview',width)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        for tab in ['campaign','ad','events','settings']:
            page.locator('[data-tab='+tab+']').click()
            if tab=='settings':expect(page.locator('.mi-settings')).to_be_visible()
            elif tab=='events':expect(page.locator('#mi-content')).to_contain_text('SYNTHETIC-REMINDER-ORDER')
            else:expect(page.locator('#mi-content')).to_contain_text('SYNTHETIC')
            capture(page,{'campaign':'campaign-performance','ad':'advertisement-performance','events':'conversion-events','settings':'integration-settings'}[tab],width)
        expect(page.locator('#mi-content')).to_contain_text('Live ready: NO')
        capture(page,'incomplete-configuration',width)
        with monkeypatch.context() as disabled:
            from meta_intelligence_service import FLAGS
            for name in FLAGS:
                if name!='META_AD_INTELLIGENCE_DASHBOARD_ENABLED':disabled.setattr(settings,name,False)
            page.locator('[data-tab=settings]').click()
            expect(page.locator('#mi-content')).to_contain_text('META_CONVERSIONS_API_ENABLED=false')
            capture(page,'disabled',width)
        def loading(route):
            capture(page,'loading',width)
            route.fallback()
        page.route('**/api/meta-intelligence/report?**',loading)
        page.locator('[data-tab=overview]').click()
        expect(page.locator('.mi-kpis')).to_be_visible()
        page.unroute('**/api/meta-intelligence/report?**',loading)
        page.locator('input[name=ad]').fill('999999');page.get_by_role('button',name='Apply filters',exact=True).click()
        expect(page.locator('#mi-content')).to_contain_text('No retained evidence');capture(page,'empty',width)
        page.route('**/api/meta-intelligence/report?**',lambda route:route.fulfill(status=503,content_type='application/json',body='{"detail":"Synthetic cache unavailable"}'))
        page.get_by_role('button',name='Apply filters',exact=True).click();expect(page.locator('#mi-state')).to_have_text('Synthetic cache unavailable');capture(page,'error',width)
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation))
        expect(page.locator('#mi-inbox-source')).to_contain_text('Synthetic bicycle advertisement')
        if not page.locator('#mi-inbox-source').is_visible():
            if width<700:page.locator('#mobile-chat-menu').click()
            page.locator('#details-action').click()
            page.locator('#conversation-details-order').click()
        expect(page.locator('#mi-inbox-source')).to_be_visible()
        page.locator('#mi-inbox-source').scroll_into_view_if_needed()
        capture(page,'inbox-referral',width)
        page.goto('https://loyalty.test/crm/sales-pipeline')
        expect(page.locator('.pl-card')).to_contain_text('SYNTHETIC December')
        capture(page,'pipeline-source',width)
        assert not errors,errors
    assert not v.sends
