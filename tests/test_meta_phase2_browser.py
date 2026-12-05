from datetime import date,datetime
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_meta_phase2 import configured,system,reminder,inbox,attach,pay,CONFIG
from test_payment_reminder_frontend_browser import browser
from meta_ads_models import MetaAdsDaily,MetaAdsSync
from meta_intelligence_models import MetaIntelligencePolicy
from models import User
import meta_phase2_service as service

OUT=Path('docs/screenshots/meta-phase2')
def capture(page,name,width):
    OUT.mkdir(parents=True,exist_ok=True)
    page.evaluate("()=>{if(document.getElementById('synthetic-phase2'))return;const p=document.createElement('strong');p.id='synthetic-phase2';p.textContent='SYNTHETIC TEST DATA';p.style.cssText='position:fixed;right:4px;top:0;z-index:99999;background:#fff3ca;color:#76164e;padding:5px';document.body.append(p)}")
    page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=True)

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_usd_fx_tracking_and_readiness_workspaces(configured,monkeypatch,width,height):
    v=configured;attach(v);pay(v);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123')
    now=datetime.utcnow()
    with v.sessions() as db:
        db.add(MetaIntelligencePolicy(id=1,version=1,data=CONFIG))
        for aid,name,spend in [('12345','SYNTHETIC API bicycle','100'),('888','SYNTHETIC non-API gift','50')]:
            db.add(MetaAdsDaily(account_id='act_123',level='ad',entity_id=aid,ad_id=aid,ad_name=name,campaign_id='11',campaign_name='SYNTHETIC reviewed campaign',report_date=date.today(),currency='USD',spend=spend,impressions=1000,reach=800,link_clicks=50,source_start=date.today(),source_stop=date.today(),synced_at=now,delivery_status='ACTIVE'))
        db.add(MetaAdsSync(account_id='act_123',currency='USD',timezone_name='Asia/Colombo',status='SUCCESS',last_success_at=now,date_from=date.today(),date_to=date.today()))
        user=db.get(User,v.uid)
        service.save_destination(db,user,{'account_id':'123','ad_id':'888','channel':'WHATSAPP_NON_API','version':0,'reason':'Synthetic reviewed non-API business number destination'})
        service.save_fx(db,user,{'date':str(date.today()),'rate':'315.75','version':0,'source':'Synthetic historical rate source — not a real quote','reason':'Synthetic effective date review for UI testing'})
        db.commit()
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence')
        expect(page.locator('#mi-state')).to_contain_text('Meta dates:')
        expect(page.locator('.mi-kpis')).to_contain_text('USD 150.00');expect(page.locator('.mi-kpis')).to_contain_text('LKR 47,362.50')
        expect(page.locator('.mi-bar-track').first).to_be_visible();capture(page,'executive-overview',width)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        for tab in ['campaign','ad','events','settings']:
            page.locator('[data-tab='+tab+']').click()
            if tab=='settings':expect(page.locator('#mi-content')).to_contain_text('Dated USD / LKR rates')
            elif tab=='events':expect(page.locator('#mi-content')).to_contain_text('SYNTHETIC-REMINDER-ORDER')
            else:expect(page.locator('#mi-content')).to_contain_text('SYNTHETIC')
            capture(page,tab,width)
        expect(page.locator('#mi-content')).to_contain_text('Live ready: NO')
        assert 'dedicated-test-token' not in page.locator('body').inner_text()
        assert not errors,errors
    assert not v.sends
