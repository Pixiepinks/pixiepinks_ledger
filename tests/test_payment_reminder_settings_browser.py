"""Guided administrator configuration in real Chromium; all provider reads mocked."""
from pathlib import Path
import copy
import pytest
from playwright.sync_api import expect
from test_payment_reminder_flow import inbox,reminder
from test_payment_reminder_discovery import discovered,config,FLOW_ID
from test_loyalty_browser import browser
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderOperation as Operation
from settings import settings
import payment_reminder_meta as meta
OUT=Path('docs/screenshots/payment-reminder-configuration')

def capture(page,name,width):OUT.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=True)

@pytest.mark.parametrize('width',[412,768,1366])
def test_guided_discovery_review_save_and_separate_verification(discovered,monkeypatch,width):
    v,c=discovered
    for flag in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED']:monkeypatch.setattr(settings,flag,False)
    with v.sessions() as db:
        p=db.get(Policy,1);p.data=copy.deepcopy(meta.DEFAULT);p.verification={};db.commit();version=p.version;old=copy.deepcopy(p.data);evidence=copy.deepcopy(p.verification)
    with browser(v,width) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.')
        page.locator('[data-tab=settings]').click();expect(page.locator('#pr-verification')).to_contain_text('Cached verification');expect(page.locator('#pr-save-guided')).to_be_disabled()
        assert not page.locator('#pr-advanced').evaluate('(el)=>el.open');capture(page,'guided-settings',width)
        page.locator('#pr-waba').fill(c['waba_id']);page.locator('#pr-flow').fill(FLOW_ID);page.locator('#pr-discovery-form button').click();expect(page.locator('#pr-discovery-state')).to_contain_text('Retrieved proposal only');expect(page.locator('#pr-verify')).to_be_disabled()
        expect(page.locator('#pr-exact-preview')).to_contain_text('Synthetic exact whitespace');expect(page.locator('#pr-exact-preview')).to_contain_text('QUESTION_ONE');expect(page.locator('#pr-exact-preview')).to_contain_text('screen_0______0')
        assert [page.locator('#pr-response-mappings select').nth(i).input_value() for i in range(3)]==['WILL_PAY','LATER','NOT_REQUIRED']
        expect(page.locator('#pr-response-mappings')).to_contain_text('0_ගෙවීම_කරන්නම්');capture(page,'retrieved-mappings',width)
        with v.sessions() as db:
            p=db.get(Policy,1);assert p.version==version and p.data==old and p.verification==evidence
            assert db.query(Operation).count()==0
        # Native + application validation requires explicit review; no save from discovery.
        assert not [x for x in calls if x==('POST','/api/payment-reminders/settings')]
        page.locator('#pr-config-reviewed').check();page.locator('#pr-reference').select_option('SHOPIFY_DRAFT');expect(page.locator('#pr-config-reviewed')).not_to_be_checked();page.locator('#pr-reference').select_option('CRM')
        page.locator('#pr-config-reviewed').check();page.locator('#pr-save-guided').click();expect(page.locator('#pr-discovery-state')).to_contain_text('Reviewed configuration saved')
        with v.sessions() as db:
            p=db.get(Policy,1);assert p.version==version+1 and not p.verification and not p.data['enabled'] and not p.data['allow_draft_confirmation']
        capture(page,'saved-unverified',width)
        page.locator('#pr-verify').click();expect(page.locator('#pr-discovery-state')).to_contain_text('Fresh verification succeeded');expect(page.locator('#pr-config-status')).to_contain_text('PUBLISHED');capture(page,'verified-policy-off',width)
        with v.sessions() as db:
            p=db.get(Policy,1);assert meta.current(p.data,p.verification) and not p.data['enabled'] and db.query(Operation).count()==0
        assert not v.sends and not errors,errors
        overflow=page.evaluate("[...document.querySelectorAll('#payment-reminders *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).map(e=>({id:e.id,tag:e.tagName,right:e.getBoundingClientRect().right})).slice(0,15)")
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),overflow


def test_candidate_changes_discard_proposal_and_advanced_fields_remain(discovered):
    v,c=discovered
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/payment-reminders');expect(page.locator('#pr-state')).to_contain_text('Ready.');page.locator('[data-tab=settings]').click();expect(page.locator('#pr-verification')).to_contain_text('Cached verification')
        page.locator('#pr-waba').fill(c['waba_id']);page.locator('#pr-flow').fill(FLOW_ID);page.locator('#pr-discovery-form button').click();expect(page.locator('#pr-discovery-state')).to_contain_text('Retrieved proposal only');expect(page.locator('#pr-verify')).to_be_disabled()
        page.locator('#pr-config-reviewed').check();page.locator('#pr-flow').fill('999');expect(page.locator('#pr-save-guided')).to_be_disabled();expect(page.locator('#pr-config-reviewed')).not_to_be_checked()
        page.locator('#pr-advanced summary').click();expect(page.locator('#pr-config')).to_be_visible();assert '"recipient_interval_seconds": 10' in page.locator('#pr-config').input_value()
        assert not errors and not v.sends
