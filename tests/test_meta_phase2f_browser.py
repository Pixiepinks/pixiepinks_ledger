from datetime import date,datetime
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_phase2 import configured,system,reminder,inbox
from test_payment_reminder_frontend_browser import browser
from test_meta_ads import seed,Daily,Sync,O,R
from settings import settings
from meta_intelligence_models import MetaPurchaseIntent

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_refined_executive_dashboard(configured,monkeypatch,width,height):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    with v.sessions() as db:
        _,oid=seed(db);db.get(O,oid).payment_status='PAID'
        for r in db.query(R):r.source_id='33'
        db.add(Daily(account_id='act_123',level='ad',entity_id='33',ad_id='33',ad_name='SYNTHETIC historical bicycle',campaign_id='11',campaign_name='SYNTHETIC campaign',report_date=date.today(),currency='USD',spend=100,impressions=1000,link_clicks=10,source_start=date.today(),source_stop=date.today(),synced_at=datetime.utcnow(),delivery_status='ACTIVE'))
        db.add(Sync(account_id='act_123',currency='USD',timezone_name='Asia/Colombo',status='SUCCESS',last_success_at=datetime.utcnow()));db.commit()
        before=db.query(MetaPurchaseIntent).count()
    out=Path('docs/meta-phase2f/screenshots');out.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence')
        expect(page.locator('#mi-content')).to_contain_text('1,000.00')
        expect(page.locator('button[data-tab=attribution]')).to_be_visible()
        expect(page.get_by_role('region',name='Primary financial indicators')).to_contain_text('Total verified CRM revenue')
        expect(page.locator('.mi-primary-kpis .mi-kpi')).to_have_count(8)
        expect(page.locator('.mi-secondary-kpis .mi-kpi')).to_have_count(9)
        expect(page.locator('.mi-primary-kpis')).to_contain_text('LKR 1,000.00')
        expect(page.locator('.mi-primary-kpis')).to_contain_text('USD 100.00')
        expect(page.locator('.mi-secondary-kpis')).to_contain_text('Missing 1 effective dates')
        expect(page.locator('.mi-primary-kpis')).to_contain_text('Unavailable')
        for tab in ['overview','campaign','ad','attribution','events','settings']:
            page.locator('[data-tab='+tab+']').click()
            if tab=='attribution':expect(page.locator('#mi-content')).to_contain_text('read-only recovery preview')
            elif tab=='settings':expect(page.get_by_role('button',name='Verify API Connection')).to_be_visible()
            elif tab=='events':expect(page.locator('#mi-state')).to_contain_text('API acceptance')
            elif tab=='overview':expect(page.locator('.mi-primary-kpis')).to_contain_text('Total verified CRM revenue')
            else:expect(page.locator('#mi-content')).to_contain_text('Financial truth is independent of CAPI')
            page.evaluate("()=>{document.documentElement.style.scrollBehavior='auto';window.scrollTo(0,0);let p=document.getElementById('synthetic-unified');if(!p){p=document.createElement('strong');p.id='synthetic-unified';p.textContent='SYNTHETIC TEST DATA';p.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff3ca';document.body.append(p)}}")
            page.screenshot(path=str(out/f'{tab}-{width}.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
    with v.sessions() as db:assert db.query(MetaPurchaseIntent).count()==before
    assert not v.sends
