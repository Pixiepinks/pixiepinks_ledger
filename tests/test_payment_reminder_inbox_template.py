import copy
from pathlib import Path
import pytest
from test_payment_reminder_flow import inbox, reminder, sent, Operation, Policy, C
from test_payment_reminder_frontend_browser import browser
from playwright.sync_api import expect


def prepared(v):
    import payment_reminder_meta as meta
    with v.sessions() as db:
        policy=db.get(Policy,1)
        config=copy.deepcopy(policy.data)
        config['components'] += [
            {'type':'HEADER','text':'Payment reminder'},
            {'type':'FOOTER','text':'PixiePinks customer care'}]
        policy.data=config
        # Synthetic verification result for the synthetic extended template.
        verification=copy.deepcopy(policy.verification)
        verification['config_hash']=meta.fingerprint(config)
        policy.verification=verification
        db.commit()
    sent(v)
    with v.sessions() as db:
        db.get(Policy,1).data={}
        db.commit()


def test_exact_historical_preview_and_no_secrets(reminder):
    v=reminder;prepared(v)
    r=v.client.get(f'/crm/whatsapp/api/conversations/{v.conversation}')
    assert r.status_code==200
    message=next(m for m in r.json()['messages'] if m['source']=='payment_reminder')
    assert message['template_preview']=={'header':['Payment reminder'],'footer':['PixiePinks customer care'],'buttons':['තහවුරු කරන්න']}
    assert 'SYNTHETIC-REMINDER-ORDER' in message['text']
    assert 'ppr:' not in r.text and 'nonce' not in r.text and 'flow_token' not in r.text
    with v.sessions() as db:
        db.get(C,v.conversation).phone_number='unrelated';db.commit()
    from payment_reminder_service import inbox_template_previews
    from models import WhatsAppConversationMessage
    with v.sessions() as db:
        assert inbox_template_previews(db,db.get(C,v.conversation),db.query(WhatsAppConversationMessage).all()) == {}
    assert not v.sends


@pytest.mark.parametrize('width',[1366,412])
def test_template_display_browser(reminder,width):
    v=reminder;prepared(v)
    with browser(v,width) as (page, errors, calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.conversation))
        preview=page.get_by_label('Customer Flow button preview')
        expect(preview).to_contain_text('තහවුරු කරන්න')
        expect(page.get_by_text('Payment reminder',exact=True)).to_be_visible()
        expect(page.get_by_text('PixiePinks customer care',exact=True)).to_be_visible()
        assert preview.locator('button,a').count()==0
        expect(page.locator('.message.outbound .message-meta').last).to_contain_text('Staff')
        path=Path('docs/screenshots/payment-reminder-inbox');path.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(path/f'template-{width}.png'),full_page=True)
    assert not v.sends
