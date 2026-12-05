from pathlib import Path
import re
import pytest
from playwright.sync_api import expect
from test_meta_phase2 import configured,system,reminder,inbox
from test_payment_reminder_frontend_browser import browser
from settings import settings
from meta_phase2_models import MetaFxRate

@pytest.mark.parametrize('width',[1440,768,390])
def test_official_csv_mapping_requires_review_and_rejects_wrong_series(configured,monkeypatch,width):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');page.locator('[data-tab=settings]').click()
        expect(page.get_by_role('heading',name='Official CBSL CSV · preferred reviewed fallback')).to_be_visible()
        panel=page.locator('#mi-cbsl-adapter');text=page.get_by_role('textbox',name='Official CBSL CSV text')
        text.fill('Publication,USD Mid\n2026-11-06,310.1234\n2026-11-09,311.2345\n')
        page.get_by_role('button',name='Read CBSL CSV column names').click()
        page.get_by_label('CBSL publication-date column',exact=True).select_option('Publication')
        page.get_by_label('CBSL USD/LKR spot-mid column',exact=True).select_option('USD Mid')
        page.get_by_label('I verified this file contains daily USD/LKR indicative spot midpoints, not buying/selling, monthly or index data.',exact=True).check()
        page.get_by_role('button',name='Preview mapped CBSL dates and rates').click()
        expect(panel).to_contain_text('2026-11-06');expect(panel).to_contain_text('NOT_SERVER_VERIFIED');expect(page.locator('#mi-notification')).to_contain_text('No rates saved')
        with v.sessions() as db:assert db.query(MetaFxRate).count()==0
        page.get_by_role('button',name='Use mapped CSV in reviewed FX import').click()
        target=page.get_by_role('textbox',name='Historical FX CSV',exact=True);expect(target).to_have_value(re.compile(r'.*submitted CSV SHA256.*',re.S))
        page.get_by_role('button',name='Preview historical FX CSV',exact=True).click();page.get_by_label('I reviewed the actual source and every effective date.',exact=True).check()
        page.get_by_role('button',name='Confirm reviewed FX import',exact=True).click();expect(page.locator('#mi-notification')).to_contain_text('Historical FX versions saved')
        text=page.get_by_role('textbox',name='Official CBSL CSV text');text.fill('Date,USD Buying,USD Selling\n2026-11-06,310,320\n')
        page.get_by_role('button',name='Read CBSL CSV column names').click();expect(page.locator('#mi-notification')).to_contain_text('not the daily spot midpoint export')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors
        page.evaluate("()=>{const n=document.createElement('strong');n.textContent='SYNTHETIC CSV MAPPING TEST · NOT A VERIFIED CBSL EXPORT';n.style.cssText='position:fixed;top:0;right:0;background:#fff3ca;font-size:10px;z-index:99999';document.body.append(n)}")
        out=Path('docs/cbsl-official-fx/screenshots');out.mkdir(exist_ok=True,parents=True);page.screenshot(path=str(out/f'settings-{width}.png'),full_page=True)
    with v.sessions() as db:assert db.query(MetaFxRate).count()==2
    assert not settings.META_FX_AUTO_SYNC_ENABLED and not v.sends
