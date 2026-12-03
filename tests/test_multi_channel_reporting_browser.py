"""Responsive synthetic dashboards; simulated widths are not actual Android acceptance."""
from pathlib import Path
import subprocess
from jinja2 import ChoiceLoader,DictLoader
import pytest
from playwright.sync_api import expect
from test_multi_channel_reporting_refinement import reporting,external,loyalty,inbox
from test_loyalty_browser import browser
from settings import settings

FOLDER=Path('docs/images/reporting-phase21')
BASE_COMMIT='a06a37254bc2ea6c32220e67d3630cbdd367132a'
def original(path):return subprocess.check_output(['git','show',BASE_COMMIT+':'+path]).decode()
def shot(page,name):FOLDER.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(FOLDER/name),full_page=True)

@pytest.mark.parametrize('width',[1366,768,412])
def test_dashboard_scope_charts_tables_filters_and_screenshots(reporting,monkeypatch,width):
    v=reporting;monkeypatch.setattr(settings,'SALES_TARGETS_ENABLED',False)
    # Capture the actual previous interface against precisely the same local dataset and scope.
    import main
    loader=main.templates.env.loader
    try:
        main.templates.env.loader=ChoiceLoader([DictLoader({'external_sales.html':original('templates/external_sales.html')}),loader]);main.templates.env.cache.clear()
        with browser(v,width) as (page,errors,calls):
            page.route('**/static/external_sales.js*',lambda r:r.fulfill(status=200,body=original('static/external_sales.js'),content_type='application/javascript'))
            page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready');shot(page,f'{width}-before-admin.png');v.login('quick-staff');page.goto('https://loyalty.test/crm/external-sales?tab=performance');expect(page.locator('#external-state')).to_contain_text('Ready');shot(page,f'{width}-before-personal.png');v.login('quick-admin');assert not errors
    finally:main.templates.env.loader=loader;main.templates.env.cache.clear()
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        expect(page.locator('#report-scope')).to_contain_text('All Business Channels')
        expect(page.locator('#report-kpis>.metric')).to_have_count(8)
        expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 262,540.00')
        expect(page.locator('[data-metric=verified_collections] strong')).to_have_text('Rs. 262,540.00')
        expect(page.locator('#report-channel-table')).to_contain_text('Showroom POS')
        expect(page.locator('#report-channel-table')).to_contain_text('WhatsApp Business')
        assert not page.locator('#report-targets').count()
        expect(page.locator('#report-export')).to_be_visible();assert 'period=month' in page.locator('#report-export').get_attribute('href')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        shot(page,f'{width}-after-admin.png')
        for selector,suffix in [('#report-staff','staff'),('#report-accounts','accounts'),('#report-fulfillment','fulfillment')]:
            page.locator(selector).scroll_into_view_if_needed();shot(page,f'{width}-{suffix}.png')
        page.locator('#report-definitions summary').click();shot(page,f'{width}-definitions.png')
        page.get_by_text('Unavailable Financial Information',exact=True).click();shot(page,f'{width}-unavailable.png')
        page.locator('#report-advanced summary').click();shot(page,f'{width}-advanced-filters.png')
        page.locator('#external-report-channel').select_option('POS');page.get_by_role('button',name='Apply Filters',exact=True).click()
        expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 1,750.00')
        chart=page.locator('.report-bar[data-channel=POS]');expect(chart).to_have_attribute('data-value','1750.00')
        page.locator('#report-chart-metric').select_option('confirmed_orders');expect(chart).to_have_attribute('data-value','5')
        page.get_by_role('button',name='Clear Sales Channel',exact=True).click();expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 262,540.00')
        page.locator('[name=period]').select_option('custom');page.locator('[name=start]').fill('2020-01-01');page.locator('[name=end]').fill('2020-01-01');page.get_by_role('button',name='Apply Filters',exact=True).click()
        expect(page.locator('#report-feedback')).to_contain_text('No matching');expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 0.00');shot(page,f'{width}-empty.png')
        expect(page.locator('#report-channel-table')).to_contain_text('Not applicable')
        page.get_by_role('button',name='Reset Filters',exact=True).click();expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 262,540.00')
        assert not errors and not v.sends
    v.login('quick-staff')
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=performance');expect(page.locator('#external-state')).to_contain_text('Ready')
        expect(page.locator('#report-scope')).to_contain_text('My Performance')
        expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 1,750.00')
        expect(page.locator('#report-export')).to_be_hidden();expect(page.locator('#report-staff')).not_to_contain_text('quick-admin')
        shot(page,f'{width}-personal-performance.png');assert not errors


def test_formatting_sorting_and_failed_filter_state(reporting):
    v=reporting
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        assert page.evaluate("PixieSalesReports.money('1750')")=='Rs. 1,750.00'
        assert page.evaluate("PixieSalesReports.money(null)")=='Unavailable'
        page.locator('#report-staff-sort').select_option('name')
        expect(page.locator('#report-staff tbody tr').first).to_contain_text('quick-admin')
        page.locator('#report-staff-sort').select_option('confirmed_value')
        expect(page.locator('#report-staff tbody tr').first).to_contain_text('quick-admin')
        page.locator('[name=period]').select_option('custom');page.locator('[name=start]').fill('2020-01-02');page.locator('[name=end]').fill('2020-01-01');page.get_by_role('button',name='Apply Filters',exact=True).click()
        expect(page.locator('#report-feedback')).to_contain_text('Report range');expect(page.locator('#report-content')).to_be_hidden();expect(page.locator('#report-export')).to_be_hidden()
        page.get_by_role('button',name='Reset Filters',exact=True).click();expect(page.locator('#report-content')).to_be_visible()
        assert not errors


def test_dynamic_zero_channel_chart_reconciliation_and_no_extra_requests(reporting):
    from external_sales_models import SalesChannelAccount
    v=reporting
    with v.sessions() as db:
        db.add(SalesChannelAccount(code='FUTURE_CHANNEL',name='Synthetic Future Account',account_identifier='future-channel',enabled=True));db.commit()
    data=v.client.get('/api/external-sales/report?period=month').json()
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        expect(page.locator('#report-channel-table')).to_contain_text('Future Channel')
        expect(page.locator('.report-bar[data-channel=FUTURE_CHANNEL]')).to_have_attribute('data-value','0')
        count=sum(path=='/api/external-sales/report' for method,path in calls)
        for metric in ['confirmed_value','verified_collections','confirmed_orders','outstanding']:
            page.locator('#report-chart-metric').select_option(metric)
            for row in data['channels']:
                expect(page.locator('.report-bar[data-channel='+row['group']+']')).to_have_attribute('data-value',str(row[metric]))
        assert sum(path=='/api/external-sales/report' for method,path in calls)==count
        page.locator('#report-staff-sort').select_option('name');assert sum(path=='/api/external-sales/report' for method,path in calls)==count
        assert not errors


def test_older_report_response_cannot_replace_new_filter_results(reporting):
    import copy
    v=reporting;newest=v.client.get('/api/external-sales/report?period=month&channel=POS').json();old=v.client.get('/api/external-sales/report?period=month').json()
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        page.evaluate("""() => {const original=window.fetch;window.reportsHeld=[];window.fetch=(url,options)=>String(url).startsWith('/api/external-sales/report?')?new Promise(resolve=>reportsHeld.push(resolve)):original(url,options);window.releaseReport=(i,data)=>reportsHeld[i]({ok:true,json:async()=>data});}""")
        page.get_by_role('button',name='Apply Filters',exact=True).click();page.wait_for_function('reportsHeld.length===1')
        page.locator('#report-advanced summary').click();page.locator('#external-report-channel').select_option('POS');page.get_by_role('button',name='Apply Filters',exact=True).click();page.wait_for_function('reportsHeld.length===2')
        page.evaluate('([i,data])=>releaseReport(i,data)',[1,newest]);expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 1,750.00')
        page.evaluate('([i,data])=>releaseReport(i,data)',[0,old]);expect(page.locator('[data-metric=confirmed_value] strong')).to_have_text('Rs. 1,750.00')
        assert 'channel=POS' in page.locator('#report-export').get_attribute('href')
        assert not errors


def test_targets_only_when_enabled_and_unknown_opportunity_estimates(reporting,monkeypatch):
    from test_external_sales import call
    from sales_pipeline import today
    v=reporting;op=call(v,'/opportunities',{'channel_id':v.channel,'customer_id':v.cid,'product':'Synthetic unknown estimate'}).json()
    result=call(v,'/opportunities/'+str(op['id']),{'version':0,'stage':'FUTURE','purchase_date':str(today()),'precision':'EXACT'});assert result.status_code==200,result.text
    target=call(v,'/targets',{'scope':'BUSINESS','scope_id':0,'period':'MONTHLY','start':'2026-12-01','end':'2026-12-31','metric':'confirmed_value','amount':'50000','reason':'Synthetic future target readiness'});assert target.status_code==200,target.text
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/external-sales?tab=reports');expect(page.locator('#external-state')).to_contain_text('Ready')
        expect(page.locator('#report-targets')).to_contain_text('Rs. 50,000.00')
        expect(page.locator('#report-targets')).to_contain_text('2026-12-01 – 2026-12-31')
        expect(page.locator('[data-metric=future_estimated]')).to_contain_text('1 commitments have unknown values')
        monkeypatch.setattr(settings,'SALES_TARGETS_ENABLED',False);page.reload();expect(page.locator('#external-state')).to_contain_text('Ready');assert not page.locator('#report-targets').count()
        assert not errors
