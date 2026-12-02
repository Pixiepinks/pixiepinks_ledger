"""Synthetic responsive courier workflow; all provider mutations mocked."""
import io
from pathlib import Path
from datetime import datetime,timedelta
import pytest
from PIL import Image,ImageDraw,ImageFont
from playwright.sync_api import expect
from test_courier import courier,inbox,BASE
from test_loyalty_browser import browser
from models import WhatsAppConversation as C
import courier_meta as meta


def sample():
    image=Image.new('RGB',(900,600),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',28)
    for i,text in enumerate(['SYNTHETIC COURIER SLIP','NOT VALID FOR SHIPPING','Prompt Xpress','Order: synthetic acceptance only','Tracking: MC00000001','No real recipient / address']):draw.text((45,40+i*55),text,fill='black',font=font)
    for i in range(110):
        if i%3:draw.rectangle((45+i*6,400,48+i*6,510),fill='black')
    out=io.BytesIO();image.save(out,'PNG');return out.getvalue()

@pytest.mark.parametrize('width,height,closed',[(1648,928,False),(1366,800,True),(768,1000,False),(412,915,True),(360,800,False)])
def test_capture_preview_rotate_send_and_history(courier,width,height,closed):
    v=courier;folder=Path('docs/images/courier');folder.mkdir(parents=True,exist_ok=True)
    if closed:
        with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});page.goto('https://loyalty.test/crm/courier/orders/'+str(v.oid)+'?fulfillment='+str(v.fid))
        expect(page.locator('#courier-order')).to_contain_text('SO-SYNTHETIC')
        expect(page.locator('#courier-shipment')).to_have_value(str(v.fid))
        assert page.locator('#courier-camera').get_attribute('capture')=='environment'
        page.locator('#courier-tracking').fill('MC00000001');page.locator('#courier-save').click();expect(page.locator('#courier-state')).to_contain_text('slip saved')
        page.locator('#courier-image-empty').scroll_into_view_if_needed();page.screenshot(path=str(folder/f'{width}-camera.png'))
        page.locator('#courier-file').set_input_files({'name':'synthetic.png','mimeType':'image/png','buffer':sample()});expect(page.locator('#courier-photo-state')).to_contain_text('retained locally');page.locator('#courier-save').click();expect(page.locator('#courier-state')).to_contain_text('Private slip image saved')
        expect(page.locator('#courier-image')).to_be_visible();page.screenshot(path=str(folder/f'{width}-image.png'))
        page.locator('[data-image-action=right]').click();expect(page.locator('#courier-state')).to_contain_text('Image updated')
        page.locator('[data-image-action=left]').click();expect(page.locator('#courier-state')).to_contain_text('Image updated')
        page.locator('#courier-preview').click();expect(page.locator('#courier-preview-dialog')).to_be_visible()
        expect(page.locator('#courier-preview-method')).to_contain_text('UTILITY_TEMPLATE' if closed else 'NORMAL_IMAGE')
        expect(page.locator('#courier-preview-recipient')).to_contain_text('MC00000001');assert page.locator('#courier-send').is_disabled() and not v.outbound
        page.screenshot(path=str(folder/f'{width}-preview.png'))
        page.locator('#courier-approved').check();page.locator('#courier-send').dblclick();expect(page.locator('#courier-send-state')).to_contain_text('SUBMITTED');assert len(v.outbound)==1
        page.screenshot(path=str(folder/f'{width}-submitted.png'))
        page.locator('#courier-preview-close').click();page.reload();expect(page.locator('#courier-send-state')).to_contain_text('SUBMITTED');assert len(v.outbound)==1
        page.locator('#courier-preview-close').click();page.locator('#courier-history').scroll_into_view_if_needed();page.screenshot(path=str(folder/f'{width}-history.png'))
        assert not errors,errors
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')


def test_three_entry_points_and_admin_settings(courier):
    v=courier;folder=Path('docs/images/courier');folder.mkdir(parents=True,exist_ok=True)
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/sales-orders/'+str(v.oid));expect(page.locator('#courier-order-history a').first).to_have_text('Send Courier Slip');page.screenshot(path=str(folder/'1366-order-entry.png'))
        page.goto('https://loyalty.test/crm/fulfillments');expect(page.get_by_role('link',name='Send Courier Slip')).to_have_count(1);page.screenshot(path=str(folder/'1366-fulfillment-entry.png'))
        page.route('**/crm/whatsapp/api/products**',lambda r:r.fulfill(status=200,json={'products':[],'has_next_page':False}))
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.cid));expect(page.locator('#order').get_by_role('link',name='Send Courier Slip')).to_be_visible();page.screenshot(path=str(folder/'1366-inbox-entry.png'))
        page.goto('https://loyalty.test/crm/courier/settings');expect(page.locator('#courier-config')).to_contain_text('_order_dispatched_courier_slip_si');expect(page.locator('#courier-config')).to_contain_text('"language": "si_LK"');expect(page.locator('#courier-metrics')).to_contain_text('Billing data unavailable');page.screenshot(path=str(folder/'1366-settings.png'))
        assert not errors,errors


def test_definitive_failure_explicit_retry_interface(courier,monkeypatch):
    from test_courier import save
    v=courier;s=save(v);monkeypatch.setattr(meta,'send',lambda p:('FAILED',None,'META_REJECTED'))
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/courier/orders/'+str(v.oid));expect(page.locator('#courier-existing option')).to_have_count(2)
        page.locator('#courier-existing').select_option(s['id']);page.locator('#courier-preview').click();page.locator('#courier-approved').check();page.locator('#courier-send').click();expect(page.locator('#courier-send-state')).to_contain_text('FAILED')
        page.screenshot(path='docs/images/courier/412-failed.png');page.locator('#courier-preview-close').click()
        page.locator('#courier-resend').check();page.locator('#courier-reason').fill('Synthetic confirmed rejection reviewed');page.locator('#courier-preview').click();expect(page.locator('#courier-preview-dialog')).to_be_visible()
        expect(page.locator('#courier-approved')).not_to_be_checked();assert not errors
        page.screenshot(path='docs/images/courier/412-retry.png')


def test_multiple_order_inbox_entry_requires_explicit_order_choice(courier):
    from test_courier import seed
    v=courier;second,fid,_=seed(v.sessions,v.cid,v.uid)
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.cid))
        button=page.locator('#order').get_by_role('link',name='Send Courier Slip — choose order');expect(button).to_be_visible();button.click()
        expect(page.get_by_role('heading',name='Choose the exact order')).to_be_visible()
        choices=page.locator('main a[href^="/crm/courier/orders/"]');expect(choices).to_have_count(2)
        assert not v.outbound
        page.locator('main a[href="/crm/courier/orders/'+str(v.oid)+'"]').click();expect(page.locator('#courier-order')).to_contain_text('SO-SYNTHETIC')
        assert page.locator('#courier').get_attribute('data-order')==str(v.oid) and not errors
        page.screenshot(path='docs/images/courier/1366-explicit-order-choice.png')


def test_readonly_staff_cannot_upload_or_send(courier):
    from test_courier import save
    from models import User
    v=courier;s=save(v)
    with v.sessions() as db:staff=db.query(User).filter_by(username='quick-staff').one();db.get(C,v.cid).assigned_to_user_id=staff.id;db.commit()
    v.login('quick-staff')
    with browser(v,412) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/courier/orders/'+str(v.oid));expect(page.locator('#courier-existing option')).to_have_count(2)
        page.locator('#courier-existing').select_option(s['id']);expect(page.locator('#courier-image')).to_be_visible()
        for selector in ['#courier-save','#courier-file','#courier-camera','#courier-preview']:
            expect(page.locator(selector)).to_be_disabled()
        assert not v.outbound and not errors
        page.screenshot(path='docs/images/courier/412-readonly.png')


def test_lost_send_response_recovered_without_another_message(courier):
    from test_courier import save
    from urllib.parse import urlsplit
    v=courier;s=save(v)
    with browser(v,412) as (page,errors,calls):
        def lose_response(route):
            path=urlsplit(route.request.url).path
            response=v.client.post(path,json={'approved':True},headers={'X-CSRF-Token':v.csrf})
            assert response.status_code==200
            route.abort()
        page.route('**/crm/courier/api/notifications/*/send',lose_response)
        page.goto('https://loyalty.test/crm/courier/orders/'+str(v.oid));expect(page.locator('#courier-existing option')).to_have_count(2)
        page.locator('#courier-existing').select_option(s['id']);page.locator('#courier-preview').click();page.locator('#courier-approved').check();page.locator('#courier-send').click()
        expect(page.locator('#courier-send-state')).to_contain_text('Failed to fetch');assert len(v.outbound)==1
        page.locator('#courier-preview-check').click();expect(page.locator('#courier-send-state')).to_contain_text('SUBMITTED');expect(page.locator('#courier-send')).to_be_disabled()
        page.reload();expect(page.locator('#courier-send-state')).to_contain_text('SUBMITTED');assert len(v.outbound)==1 and not errors
        page.screenshot(path='docs/images/courier/412-recovered-request.png')
