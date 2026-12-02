"""Synthetic desktop/tablet/Android auto-fill acceptance; no live providers."""
from pathlib import Path
from datetime import datetime,timedelta
import pytest
from playwright.sync_api import expect
from test_courier import courier,inbox,BASE,save,post
from test_courier_autofill import delivery,another
from test_courier_browser import sample
from test_loyalty_browser import browser
from courier_models import CourierSlip as Slip,CourierImage as Picture
from models import WhatsAppConversation as C

FOLDER=Path('docs/images/courier-autofill')

def shot(page,name):
    FOLDER.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(FOLDER/name))

def open_page(page,v,query=''):
    page.goto('https://loyalty.test/crm/courier/orders/'+str(v.oid)+query)
    expect(page.locator('#courier-order')).to_contain_text('SO-SYNTHETIC')

def counts(v):
    with v.sessions() as db:return db.query(Slip).count(),db.query(Picture).count()


@pytest.mark.parametrize('width,height',[(1366,850),(768,1000),(412,915),(360,800)])
def test_autofill_capture_retained_until_explicit_save_and_preview(courier,width,height):
    v=courier;delivery(v,tracking_number='MC00000001')
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':height});open_page(page,v)
        expect(page.locator('#courier-shipment')).to_have_value(str(v.fid))
        expect(page.locator('#courier-tracking')).to_have_value('MC00000001')
        expect(page.locator('#courier-company')).to_have_value('Prompt Xpress')
        expect(page.locator('#courier-selection-state')).to_contain_text('automatically selected')
        assert counts(v)==(0,0) and not v.outbound
        page.locator('#courier-selection-state').scroll_into_view_if_needed();shot(page,f'{width}-autofill.png')
        page.locator('#courier-camera').set_input_files({'name':'camera.png','mimeType':'image/png','buffer':sample()})
        expect(page.locator('#courier-photo-state')).to_contain_text('retained locally')
        assert counts(v)==(0,0)
        page.locator('#courier-refresh').click();expect(page.locator('#courier-state')).to_contain_text('preserved')
        expect(page.locator('#courier-image')).to_be_visible();assert counts(v)==(0,0)
        page.locator('#courier-photo-state').scroll_into_view_if_needed();shot(page,f'{width}-local-photo.png')
        page.locator('#courier-save').click();expect(page.locator('#courier-state')).to_contain_text('Private slip image saved')
        assert counts(v)==(1,1)
        page.reload();expect(page.locator('#courier-selection-state')).to_contain_text('Existing courier slip loaded')
        expect(page.locator('#courier-image')).to_be_visible()
        page.locator('#courier-preview').click();expect(page.locator('#courier-preview-dialog')).to_be_visible()
        expect(page.locator('#courier-preview-method')).to_contain_text('NORMAL_IMAGE')
        expect(page.locator('#courier-preview-footer')).to_be_hidden();expect(page.locator('#courier-preview-track')).to_be_hidden()
        expect(page.locator('#courier-approved')).not_to_be_checked();expect(page.locator('#courier-send')).to_be_disabled()
        rect=page.locator('#courier-preview-close').bounding_box();assert rect['y']>=0 and rect['y']+rect['height']<=height and rect['height']>=44
        image=page.locator('#courier-preview-image').bounding_box();assert image['height']<=height*.27
        shot(page,f'{width}-normal-preview.png')
        assert not errors and not v.outbound
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')


def test_multiple_shipments_explicit_priority_and_independent_unsaved_edits(courier):
    v=courier;delivery(v,tracking_number='MC00000001');second=another(v)
    with browser(v,1366) as (page,errors,calls):
        open_page(page,v);expect(page.locator('#courier-selection-state')).to_contain_text('Multiple shipments')
        expect(page.locator('#courier-save')).to_be_disabled();expect(page.locator('#courier-shipment')).to_have_value('')
        shot(page,'1366-multiple-shipments.png')
        page.locator('#courier-shipment').select_option(str(v.fid));expect(page.locator('#courier-tracking')).to_have_value('MC00000001')
        page.locator('#courier-tracking').fill('MC00000009')
        page.locator('#courier-refresh').click();expect(page.locator('#courier-state')).to_contain_text('preserved')
        expect(page.locator('#courier-tracking')).to_have_value('MC00000009')
        page.locator('#courier-shipment').select_option(str(second));expect(page.locator('#courier-tracking')).to_have_value('MC00000002')
        page.locator('#courier-shipment').select_option(str(v.fid));expect(page.locator('#courier-tracking')).to_have_value('MC00000009')
        assert counts(v)==(0,0)
        open_page(page,v,'?fulfillment='+str(second));expect(page.locator('#courier-shipment')).to_have_value(str(second))
        expect(page.locator('#courier-selection-state')).to_contain_text('Explicit fulfillment selected')
        assert not errors


def test_conflicting_saved_slip_and_multiple_slips_require_review(courier):
    v=courier;s=save(v);delivery(v,tracking_number='MC00000002')
    with browser(v,412) as (page,errors,calls):
        open_page(page,v);expect(page.locator('#courier-conflict')).to_be_visible()
        expect(page.locator('#courier-conflict-text')).to_contain_text('MC00000001')
        expect(page.locator('#courier-conflict-text')).to_contain_text('MC00000002')
        expect(page.locator('#courier-preview')).to_be_disabled();shot(page,'412-tracking-conflict.png')
        page.locator('#courier-conflict-reviewed').check();expect(page.locator('#courier-preview')).to_be_enabled()
        page.locator('#courier-tracking').fill('MC00000003');expect(page.locator('#courier-conflict-reviewed')).not_to_be_checked()
        assert counts(v)==(1,1)
        assert not errors
    r=post(v,f'/orders/{v.oid}/slips',{'tracking':'MC00000002','fulfillment_id':v.fid});assert r.status_code==200
    with browser(v,1366) as (page,errors,calls):
        open_page(page,v);expect(page.locator('#courier-selection-state')).to_contain_text('Multiple existing slips')
        expect(page.locator('#courier-save')).to_be_disabled();expect(page.locator('#courier-preview')).to_be_disabled()
        page.locator('#courier-existing').select_option(s['id']);expect(page.locator('#courier-tracking')).to_have_value('MC00000001')
        assert counts(v)==(2,1) and not errors


def test_missing_tracking_failed_photo_upload_keeps_local_capture(courier):
    v=courier
    with browser(v,412) as (page,errors,calls):
        open_page(page,v);expect(page.locator('#courier-selection-state')).to_contain_text('requires manual entry')
        page.locator('#courier-file').set_input_files({'name':'camera.png','mimeType':'image/png','buffer':sample()})
        page.locator('#courier-tracking').fill('MC00000001')
        page.route('**/crm/courier/api/slips/*/image?version=*',lambda r:r.fulfill(status=503,json={'detail':'Synthetic upload failure'}))
        page.locator('#courier-save').click();expect(page.locator('#courier-state')).to_contain_text('Synthetic upload failure')
        expect(page.locator('#courier-photo-state')).to_contain_text('retained locally');assert counts(v)==(1,0)
        page.unroute('**/crm/courier/api/slips/*/image?version=*')
        page.locator('#courier-save').click();expect(page.locator('#courier-state')).to_contain_text('Private slip image saved')
        assert counts(v)==(1,1) and not errors


def test_closed_window_utility_preview_keeps_template_content(courier):
    v=courier;save(v)
    with v.sessions() as db:db.get(C,v.cid).last_customer_message_at=datetime.utcnow()-timedelta(days=2);db.commit()
    with browser(v,412) as (page,errors,calls):
        open_page(page,v);page.locator('#courier-preview').click()
        expect(page.locator('#courier-preview-method')).to_contain_text('UTILITY_TEMPLATE')
        expect(page.locator('#courier-preview-footer')).to_be_visible();expect(page.locator('#courier-preview-track')).to_be_visible()
        shot(page,'412-utility-preview.png');assert not v.outbound and not errors


def test_refresh_preserves_dirty_draft_but_blocks_concurrent_slip_edit(courier):
    v=courier;s=save(v)
    with browser(v,412) as (page,errors,calls):
        open_page(page,v);page.locator('#courier-tracking').fill('MC00000003')
        r=post(v,f'/slips/{s["id"]}/tracking',{'version':s['version'],'tracking':'MC00000002'});assert r.status_code==200
        page.locator('#courier-refresh').click();expect(page.locator('#courier-state')).to_contain_text('preserved')
        expect(page.locator('#courier-tracking')).to_have_value('MC00000003')
        expect(page.locator('#courier-selection-state')).to_contain_text('Saved slip changed elsewhere')
        expect(page.locator('#courier-save')).to_be_disabled()
        page.locator('#courier-existing').select_option(s['id']);expect(page.locator('#courier-tracking')).to_have_value('MC00000002')
        expect(page.locator('#courier-save')).to_be_enabled();assert not errors and not v.outbound
