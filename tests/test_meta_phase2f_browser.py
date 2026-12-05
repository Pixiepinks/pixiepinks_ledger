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
        expect(page.locator('.mi-primary-kpis')).to_contain_text('Needs complete FX and spend')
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


@pytest.mark.parametrize('width',[1440,768,390])
def test_search_table_preview_fallback_and_csv_review(configured,monkeypatch,width):
    import main
    from referral_preview_service import PreviewError
    from test_referral_preview_service import image_bytes
    from meta_phase2_models import MetaFxRate
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True);monkeypatch.setenv('META_ADS_ACCOUNT_ID','123');image_calls=[]
    with v.sessions() as db:
        _,oid=seed(db);db.get(O,oid).payment_status='PAID'
        refs=db.query(R).order_by(R.id).all()
        for i,ref in enumerate(refs):
            ref.source_id='33';ref.media_type='image';ref.image_url='https://scontent.example.fbcdn.net/'+('expired' if i==len(refs)-1 else 'retained')+'.jpg'
        db.add(Daily(account_id='act_123',level='ad',entity_id='33',ad_id='33',ad_name='SYNTHETIC bicycle',campaign_id='11',campaign_name='SYNTHETIC campaign',report_date=date.today(),currency='USD',spend=100,source_start=date.today(),source_stop=date.today(),synced_at=datetime.utcnow(),delivery_status='ACTIVE'));db.commit()
    def get_image(url,scope):
        image_calls.append((url,scope))
        if 'expired' in url:raise PreviewError(410)
        return image_bytes()
    monkeypatch.setattr(main,'get_preview',get_image)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');expect(page.locator('.mi-primary-kpis')).to_be_visible()
        campaign=page.locator('#mi-filters [name=campaign]');campaign.fill('SYNTHETIC');page.get_by_role('option',name='SYNTHETIC campaign · 11').click();expect(campaign).to_have_value('11')
        ad=page.locator('#mi-filters [name=ad]');ad.fill('bicycle');page.get_by_role('option',name='SYNTHETIC bicycle · 33 · ACTIVE').click();expect(ad).to_have_value('33')
        page.locator('[data-tab=ad]').click();expect(page.locator('.mi-ad-table')).to_be_visible()
        page.wait_for_function("()=>[...document.querySelectorAll('.mi-ad-table img')].some(i=>i.complete&&i.naturalWidth>0)")
        assert any('expired' in u for u,s in image_calls) and any('retained' in u for u,s in image_calls)
        assert page.locator('.mi-ad-table tbody [data-column=name]').evaluate("e=>getComputedStyle(e).position")=='sticky'
        page.locator('.mi-ad-table').evaluate('e=>e.scrollLeft=300');expect(page.locator('.mi-ad-table .mi-ad-name')).to_be_visible()
        page.get_by_text('Choose visible columns',exact=True).click();page.get_by_label('Impressions',exact=True).check();expect(page.locator('.mi-ad-table th[data-column=impressions]')).to_be_attached()
        page.locator('.mi-ad-name').click();expect(page.get_by_role('dialog')).to_contain_text('SYNTHETIC bicycle');page.get_by_role('button',name='Close advertisement details').click()
        page.locator('[data-tab=settings]').click();expect(page.get_by_role('button',name='Sync FX Rates Now',exact=True)).to_be_visible()
        csv=page.get_by_role('textbox',name='Historical FX CSV',exact=True)
        payload='date,rate,source,reason,version\n'+date.today().isoformat()+',310.5,SYNTHETIC reviewed source,SYNTHETIC actual date review,0\n'
        page.get_by_label('Upload historical FX CSV').set_input_files({'name':'synthetic.csv','mimeType':'text/csv','buffer':payload.encode()});expect(csv).to_have_value(payload)
        page.get_by_role('button',name='Preview historical FX CSV',exact=True).click();expect(page.get_by_role('button',name='Confirm reviewed FX import',exact=True)).to_be_enabled()
        with v.sessions() as db:assert db.query(MetaFxRate).count()==0
        csv.fill(payload.replace('310.5','311.5'));expect(page.get_by_role('button',name='Confirm reviewed FX import',exact=True)).to_be_disabled()
        page.get_by_role('button',name='Preview historical FX CSV',exact=True).click();page.get_by_label('I reviewed the actual source and every effective date.',exact=True).check();page.get_by_role('button',name='Confirm reviewed FX import',exact=True).click();expect(page.locator('#mi-notification')).to_contain_text('Historical FX versions saved')
        page.locator('[data-tab=overview]').click();expect(page.locator('.mi-primary-kpis')).to_contain_text('LKR 31,150.00')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors
    with v.sessions() as db:assert db.query(MetaPurchaseIntent).count()==0
    assert not v.sends
