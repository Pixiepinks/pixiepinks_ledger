"""Real Chromium with synthetic API records; no live customers or mutations."""
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from playwright.sync_api import expect
from test_customer_workspace import demo,workspace,enabled,fixture,inbox
from test_loyalty_browser import browser
from settings import settings
from models import Customer,SalesOrder,SalesPayment,JournalEntry
from sales_pipeline_models import SalesOpportunity as O

@pytest.mark.parametrize('width',[1920,1366,768,412,360])
def test_workspace_sections_profile_and_modal_screenshots(demo,width):
    v=demo;folder=Path('docs/images/customer-workspace');folder.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/customer-lifecycle');expect(page.locator('#cw-report-state')).to_contain_text('Report ready')
        expect(page.locator('#cw-kpis .cw-kpi')).to_have_count(12)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(folder/f'{width}-overview.png'),full_page=True)
        page.locator('.cw-tabs [data-tab=customers]').click();expect(page.locator('#cw-directory')).to_contain_text('Synthetic Returning Customer')
        page.screenshot(path=str(folder/f'{width}-customers.png'),full_page=True)
        page.locator('#cw-directory button').filter(has_text='Synthetic Returning Customer').click();expect(page.locator('#lc-profile')).to_contain_text('Paid Customer')
        expect(page.locator('#lc-profile')).to_contain_text('350.00')
        page.screenshot(path=str(folder/f'{width}-profile.png'),full_page=True)
        page.locator('.cw-profile-tabs button').filter(has_text='Purchase History').click();expect(page.locator('#lc-profile')).to_contain_text('Qualifying purchases')
        page.locator('[data-close=cw-profile-dialog]').click()
        for name in ['opportunities','reconciliation','settings']:
            page.locator('.cw-tabs [data-tab='+name+']').click()
            expect(page.locator('#cw-'+name)).to_be_visible()
            if name=='opportunities':expect(page.locator('#cw-op-cards')).to_contain_text('Birthday stationery pack')
            if name=='settings':expect(page.locator('#lc-policy [name=loyal_orders]')).to_have_value('5')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),name
            page.screenshot(path=str(folder/f'{width}-{name}.png'),full_page=True)
        page.locator('.cw-tabs [data-tab=customers]').click();page.locator('#cw-register-open').click()
        expect(page.locator('#cw-register-dialog')).to_be_visible()
        if width<=412:page.set_viewport_size({'width':width,'height':520})
        page.locator('#cw-register-form [name=phone]').fill('+96550098765')
        page.locator('#cw-register-form footer').scroll_into_view_if_needed()
        assert page.locator('#cw-register-form footer button').evaluate('e=>e.getBoundingClientRect().bottom<=innerHeight')
        page.screenshot(path=str(folder/f'{width}-registration.png'),full_page=True)
        page.locator('[data-close=cw-register-dialog]').click()
        page.locator('.cw-tabs [data-tab=overview]').click();expect(page.locator('#cw-report-state')).to_contain_text('Report ready')
        assert sum(path=='/api/customer-lifecycle/report' for method,path in calls)==1
        assert not [p for m,p in calls if m=='POST'],calls
        assert not errors,errors
    with v.sessions() as db:
        assert db.query(Customer).count()==db.query(SalesOrder).count()==db.query(SalesPayment).count()==1
        assert db.query(JournalEntry).count()==0 and db.query(O).count()==2


def test_registration_new_opportunity_and_identity_edit_preserve_safeguards(demo):
    v=demo
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/customers');expect(page.locator('#cw-directory')).to_contain_text('Synthetic Returning')
        page.locator('#cw-register-open').click();form=page.locator('#cw-register-form');form.locator('[name=name]').fill('Synthetic Overseas Customer');form.locator('[name=phone]').fill('+96550098765');form.locator('footer button').dblclick()
        expect(page.locator('#cw-profile-title')).to_contain_text('Synthetic Overseas Customer')
        expect(page.locator('#lc-profile')).to_contain_text('New Customer')
        page.locator('#lc-profile button').filter(has_text='＋ New Opportunity').click()
        expect(page.locator('#cw-new-customer')).to_contain_text('Synthetic Overseas Customer')
        new=page.locator('#lc-new');new.locator('[name=product]').fill('Synthetic online inquiry');new.locator('[name=channel]').select_option('ONLINE');new.locator('footer button').dblclick()
        expect(page.locator('#lc-profile')).to_contain_text('Synthetic online inquiry')
        expect(page.locator('#lc-profile a').filter(has_text='Open opportunity')).to_have_attribute('href',__import__('re').compile(r'/crm/sales-pipeline\?selected=\d+'))
        assert sum(m=='POST' and p.endswith('/opportunities') for m,p in calls)==1
        assert sum(m=='POST' and p=='/api/customer-registration/register' for m,p in calls)==1
        page.locator('[data-close=cw-profile-dialog]').click()
        row=page.locator('#cw-directory tr').filter(has_text='Synthetic Overseas Customer');row.locator('summary').click();row.get_by_role('button',name='Edit Customer',exact=True).click()
        edit=page.locator('#customer-edit-form');edit.locator('[name=name]').fill('Synthetic Overseas Updated');edit.locator('footer button').click()
        expect(page.locator('#customer-edit-dialog')).not_to_be_visible()
        expect(page.locator('#cw-directory')).to_contain_text('Synthetic Overseas Updated')
        assert not errors,errors
    with v.sessions() as db:
        c=db.query(Customer).filter_by(name='Synthetic Overseas Updated').one();assert c.phone=='+96550098765'
        assert db.query(SalesOrder).count()==db.query(SalesPayment).count()==1 and db.query(JournalEntry).count()==0


@pytest.mark.parametrize('failure',['500','network'])
def test_report_error_loading_and_retry(demo,failure):
    with browser(demo) as (page,errors,calls):
        def fail(r):
            if failure=='network':r.abort('failed')
            else:r.fulfill(status=500,content_type='application/json',body='{"detail":"Synthetic report unavailable"}')
        pattern='**/api/customer-lifecycle/report';page.route(pattern,fail)
        page.goto('https://loyalty.test/crm/customer-lifecycle');expect(page.locator('#cw-report-state')).not_to_have_text('Loading verified report…')
        expect(page.locator('#lc-report')).to_be_enabled();assert page.locator('#cw-kpis .cw-kpi').count()==0
        page.unroute(pattern,fail);page.locator('#lc-report').click();expect(page.locator('#cw-report-state')).to_contain_text('Report ready');assert not errors


def test_report_deduplication_and_profile_stale_response(demo):
    with demo.sessions() as db:
        c=Customer(name='Second Synthetic Customer',phone='94770099123');db.add(c);db.commit();cid=c.id
    with browser(demo) as (page,errors,calls):
        held=[]
        page.route('**/api/customer-lifecycle/report',lambda r:held.append(r))
        page.goto('https://loyalty.test/crm/customer-lifecycle')
        page.locator('.cw-tabs [data-tab=customers]').click();page.locator('.cw-tabs [data-tab=overview]').click()
        expect(page.locator('#lc-report')).to_be_disabled();assert len(held)==1
        response=demo.client.get('/api/customer-lifecycle/report');held[0].fulfill(status=200,content_type='application/json',body=response.text)
        expect(page.locator('#cw-report-state')).to_contain_text('Report ready')
        page.locator('.cw-tabs [data-tab=customers]').click();expect(page.locator('#cw-directory')).to_contain_text('Second Synthetic Customer')
        old=[];page.route('**/api/customer-lifecycle/customers/'+str(demo.customer_id),lambda r:old.append(r))
        page.locator('#cw-directory button').filter(has_text='Synthetic Returning Customer').click();expect(page.locator('#lc-profile')).to_contain_text('Loading')
        page.locator('[data-close=cw-profile-dialog]').click()
        page.locator('#cw-directory button').filter(has_text='Second Synthetic Customer').click();expect(page.locator('#cw-profile-title')).to_contain_text('Second Synthetic Customer')
        response=demo.client.get('/api/customer-lifecycle/customers/'+str(demo.customer_id));old[0].fulfill(status=200,content_type='application/json',body=response.text)
        page.wait_for_timeout(100);expect(page.locator('#cw-profile-title')).to_contain_text('Second Synthetic Customer');assert not errors


def test_empty_registry_and_unavailable_metrics(inbox,monkeypatch):
    for flag in ['SALES_PIPELINE_ENABLED','CUSTOMER_LIFECYCLE_ENABLED','CUSTOMER_LIFECYCLE_REPORTING_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED']:monkeypatch.setattr(settings,flag,True)
    v=SimpleNamespace(client=inbox[0])
    with browser(v,360) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/customer-lifecycle');expect(page.locator('#cw-report-state')).to_contain_text('Report ready')
        expect(page.locator('#cw-kpis')).to_contain_text('Unavailable')
        expect(page.locator('#cw-staff')).to_contain_text('No assigned or unassigned opportunities')
        page.locator('.cw-tabs [data-tab=customers]').click();expect(page.locator('#cw-directory')).to_contain_text('No matching customers')
        page.locator('.cw-tabs [data-tab=opportunities]').click();expect(page.locator('#cw-op-cards')).to_contain_text('No matching opportunities')
        page.locator('#cw-new-open').click();expect(page.locator('#lc-status')).to_contain_text('Choose an established customer')
        assert not errors


def test_staff_and_reporting_off_workspace(demo,monkeypatch):
    from models import User
    with demo.sessions() as db:
        user=db.query(User).filter_by(username='quick-agent').one();user.section_access=['customers'];db.commit()
    demo.client.post('/login',data={'username':'quick-agent','password':'password'})
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_REPORTING_ENABLED',False)
    with browser(demo,412) as (page,errors,calls):
        page.goto('https://loyalty.test/customers');expect(page.locator('#cw-directory')).to_contain_text('Synthetic Returning Customer')
        assert not page.locator('.cw-tabs [data-tab=overview]').count()
        assert not page.locator('.cw-tabs [data-tab=settings]').count()
        assert not page.locator('.cw-tabs [data-tab=reconciliation]').count()
        assert not any(p=='/api/customer-lifecycle/report' for _,p in calls)
        assert not errors


def test_multiple_disabled_keeps_history_and_hides_mutations(demo,monkeypatch):
    monkeypatch.setattr(settings,'MULTIPLE_SALES_OPPORTUNITIES_ENABLED',False)
    with browser(demo,412) as (page,errors,calls):
        page.goto('https://loyalty.test/customers');expect(page.locator('#cw-directory')).to_contain_text('Synthetic Returning Customer')
        page.locator('.cw-tabs [data-tab=opportunities]').click();expect(page.locator('#cw-op-cards')).to_contain_text('Birthday stationery pack')
        assert not page.locator('#cw-new-open').count() and not page.locator('#cw-new-dialog').count()
        page.locator('.cw-tabs [data-tab=reconciliation]').click();expect(page.locator('#cw-reconciliation')).to_contain_text('Existing opportunity history remains accessible')
        assert not page.locator('#lc-link-commit').count()
        assert not errors
