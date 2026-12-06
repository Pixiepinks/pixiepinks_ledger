import os,json
from pathlib import Path
from datetime import timedelta
import pytest
from playwright.sync_api import expect
from test_meta_fx_period_consistency import ledger,configured,system,reminder,inbox,activity_without_period_spend,s
from test_payment_reminder_frontend_browser import browser

@pytest.mark.parametrize('width,height',[(1440,900),(768,1024),(390,844)])
def test_period_consistency_and_screenshots(ledger,width,height):
    with ledger.sessions() as db:activity_without_period_spend(db)
    out=Path('docs/meta-phase2g1/screenshots');out.mkdir(parents=True,exist_ok=True)
    with browser(ledger,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/advertisement-intelligence')
        expect(page.locator('.mi-primary-kpis')).to_contain_text('LKR 87,500.00')
        page.locator('[name=preset]').select_option('custom');page.locator('[name=date_from]').fill(str(s.today()-timedelta(days=1)));page.locator('[name=date_to]').fill(str(s.today()));page.get_by_role('button',name='Apply filters',exact=True).click()
        expect(page.locator('#mi-content')).to_contain_text('Estimated LKR 70,000.00')
        if os.getenv('CAPTURE_FX_PERIOD_BASELINE'):
            expect(page.locator('.mi-primary-kpis')).to_contain_text('Needs complete FX and spend')
        else:
            expect(page.locator('.mi-primary-kpis')).to_contain_text('LKR 70,000.00')
            expect(page.locator('.mi-primary-kpis')).not_to_contain_text('Needs complete FX and spend')
        page.evaluate("()=>{let n=document.createElement('strong');n.textContent='SYNTHETIC FX PERIOD REPRODUCTION';n.style.cssText='position:fixed;top:0;right:0;z-index:99999;background:#fff3ca;font-size:11px';document.body.append(n)}")
        page.screenshot(path=str(out/f"{'before' if os.getenv('CAPTURE_FX_PERIOD_BASELINE') else 'after'}-{width}.png"),full_page=True)
        assert not errors

        # Exercise the actual supported presets; there are no week presets.
        today=s.today();month=today.replace(day=1);last_end=month-timedelta(days=1)
        presets={'today':(today,today),'yesterday':(today-timedelta(days=1),today-timedelta(days=1)),'7':(today-timedelta(days=6),today),'14':(today-timedelta(days=13),today),'30':(today-timedelta(days=29),today),'month':(month,today),'lastmonth':(last_end.replace(day=1),last_end)}
        period_evidence=[]
        for preset,(a,b) in presets.items():
            page.locator('[name=preset]').select_option(preset)
            expect(page.locator('[name=date_from]')).to_have_value(str(a));expect(page.locator('[name=date_to]')).to_have_value(str(b))
            page.get_by_role('button',name='Apply filters',exact=True).click()
            with ledger.sessions() as db:
                from test_meta_ad_payments import report
                result=report.report(db,str(a),str(b))
            period_evidence.append({'preset':preset,'from':str(a),'through':str(b),'kpis':result['kpis'],'cost_basis':result['cost_basis'],'coverage':result['fx']['missing_dates']})
            if result['kpis']['spend'] is None:expect(page.locator('.mi-primary-kpis')).to_contain_text('Unavailable')
            else:
                amount=f"LKR {float(result['kpis']['spend']):,.2f}"
                expect(page.locator('.mi-primary-kpis')).to_contain_text(amount)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        (out.parent/f'period-verification-{width}.json').write_text(json.dumps({'classification':'SYNTHETIC_LOCAL_NOT_PRODUCTION','periods':period_evidence},indent=2)+'\n')
        assert not errors


def test_latest_report_and_finance_filter_response_wins_even_after_tab_change(ledger):
    with ledger.sessions() as db:activity_without_period_spend(db)
    with browser(ledger,1440) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');expect(page.locator('.mi-primary-kpis')).to_contain_text('87,500.00')
        page.evaluate("""()=>{window.actualFetch=fetch;window.pendingReports=[];window.fetch=(url,opts)=>String(url).includes('/unified-report?')?new Promise(resolve=>pendingReports.push({url,opts,resolve})):actualFetch(url,opts)}""")
        page.locator('[name=ad]').fill('33');page.get_by_role('button',name='Apply filters',exact=True).click();page.wait_for_function('pendingReports.length===1')
        page.locator('[name=ad]').fill('34');page.get_by_role('button',name='Apply filters',exact=True).click();page.wait_for_function('pendingReports.length===2')
        page.evaluate('async()=>pendingReports[1].resolve(await actualFetch(pendingReports[1].url,pendingReports[1].opts))');expect(page.locator('.mi-primary-kpis')).to_contain_text('20,913.62')
        page.evaluate('async()=>pendingReports[0].resolve(await actualFetch(pendingReports[0].url,pendingReports[0].opts))');expect(page.locator('.mi-primary-kpis')).to_contain_text('20,913.62')
        page.evaluate('window.fetch=actualFetch');page.locator('[data-tab=payments]').click();expect(page.get_by_role('heading',name='Payments & FX',exact=True)).to_be_visible()
        page.evaluate("""()=>{window.pendingFinance=[];window.fetch=(url,opts)=>String(url).includes('/ad-payments?')?new Promise(resolve=>pendingFinance.push({url,opts,resolve})):actualFetch(url,opts)}""")
        page.get_by_label('Payment reference or bank search',exact=True).fill('older');page.get_by_role('button',name='Filter payments',exact=True).click();page.wait_for_function('pendingFinance.length===1')
        page.get_by_label('Payment reference or bank search',exact=True).fill('newer');page.get_by_role('button',name='Filter payments',exact=True).click();page.wait_for_function('pendingFinance.length===2')
        page.evaluate('async()=>pendingFinance[1].resolve(await actualFetch(pendingFinance[1].url,pendingFinance[1].opts))');expect(page.get_by_label('Payment reference or bank search',exact=True)).to_have_value('newer')
        page.evaluate('async()=>pendingFinance[0].resolve(await actualFetch(pendingFinance[0].url,pendingFinance[0].opts))');expect(page.get_by_label('Payment reference or bank search',exact=True)).to_have_value('newer')
        page.get_by_role('button',name='Filter payments',exact=True).click();page.wait_for_function('pendingFinance.length===3')
        page.locator('[data-tab=overview]').click();expect(page.locator('.mi-primary-kpis')).to_contain_text('20,913.62')
        page.evaluate('async()=>pendingFinance[2].resolve(await actualFetch(pendingFinance[2].url,pendingFinance[2].opts))');expect(page.get_by_role('heading',name='Payments & FX',exact=True)).to_have_count(0)
        page.evaluate('window.fetch=actualFetch');page.locator('[data-tab=attribution]').click();expect(page.locator('#mi-content')).to_contain_text('Total LKR 20,913.62')
        page.evaluate("""()=>{window.pendingAttribution=[];window.fetch=(url,opts)=>String(url).includes('/sales-attribution?')?new Promise(resolve=>pendingAttribution.push({url,opts,resolve})):actualFetch(url,opts)}""")
        page.locator('#mi-content [name=ad]').fill('33');page.get_by_role('button',name='Inspect selected evidence',exact=True).click();page.wait_for_function('pendingAttribution.length===1')
        page.locator('#mi-content [name=ad]').fill('34');page.get_by_role('button',name='Inspect selected evidence',exact=True).click();page.wait_for_function('pendingAttribution.length===2')
        page.evaluate('async()=>pendingAttribution[1].resolve(await actualFetch(pendingAttribution[1].url,pendingAttribution[1].opts))');expect(page.locator('#mi-content')).to_contain_text('Total LKR 20,913.62')
        page.evaluate('async()=>pendingAttribution[0].resolve(await actualFetch(pendingAttribution[0].url,pendingAttribution[0].opts))');expect(page.locator('#mi-content')).to_contain_text('Total LKR 20,913.62')
        assert not errors


def test_tabs_filters_currency_and_finance_period_context(ledger):
    with ledger.sessions() as db:activity_without_period_spend(db)
    with browser(ledger,1440) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/advertisement-intelligence');expect(page.locator('.mi-primary-kpis')).to_contain_text('87,500.00')
        page.locator('[name=preset]').select_option('custom');a=str(s.today()-timedelta(days=1));b=str(s.today());page.locator('[name=date_from]').fill(a);page.locator('[name=date_to]').fill(b)
        page.locator('[name=campaign]').fill('11');page.get_by_role('button',name='Apply filters',exact=True).click();expect(page.locator('.mi-primary-kpis')).to_contain_text('70,000.00')
        page.locator('[data-tab=campaign]').click();expect(page.locator('#mi-content')).to_contain_text('70,000.00')
        page.locator('[data-tab=ad]').click();expect(page.locator('#mi-content')).to_contain_text('SYNTHETIC 33')
        for currency in ['USD','LKR','both']:
            page.locator('[name=display_currency]').select_option(currency);page.get_by_role('button',name='Apply filters',exact=True).click()
            if currency=='USD':expect(page.locator('[data-column=spend]')).to_have_count(0)
            elif currency=='LKR':expect(page.locator('[data-column=spend_usd]')).to_have_count(0)
            else:expect(page.locator('thead [data-column=spend]')).to_have_count(1);expect(page.locator('thead [data-column=spend_usd]')).to_have_count(1)
        page.locator('[name=ad]').fill('33');page.locator('[name=channel]').select_option('UNKNOWN');page.locator('[name=tracking]').select_option('untracked');page.get_by_role('button',name='Apply filters',exact=True).click();expect(page.locator('#mi-content')).to_contain_text('49,086.38')
        page.locator('[data-tab=attribution]').click();expect(page.locator('#mi-content')).to_contain_text('Total LKR 49,086.38')
        page.locator('[data-tab=payments]').click();expect(page.get_by_label('Payment cash-flow from',exact=True)).to_have_value(a);expect(page.locator('#mi-content').get_by_label('Through',exact=True)).to_have_value(b)
        expect(page.locator('#mi-content')).to_contain_text('LKR 70,000.00')  # Finance is explicitly account scoped.
        assert not errors
