"""Real editor/save/upload routes; synthetic bytes and no WhatsApp sends."""
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright,expect
from test_question_uploaded_images import photos,questions,inbox,BASE
from test_question_payment_ui import serve
from test_whatsapp_outbound_media import png,jpeg

@pytest.mark.parametrize('width,height',[(1440,1000),(390,844)])
def test_upload_order_replace_remove_reload_and_preview(photos,width,height):
    v,d,calls,refs=photos;client=v[0]
    out=Path('docs/automation-uploaded-images/screenshots');out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox']);page=browser.new_page(viewport={'width':width,'height':height});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.route('**/*',lambda route:serve(client,route))
        page.goto('https://question.test'+BASE);step=page.locator('#question-steps > fieldset').first
        step.locator('[data-field=type]').select_option('images');picker=step.locator('.uploaded-image-picker')
        picker.get_by_label('Upload automation photographs').set_input_files([{'name':'original.png','mimeType':'image/png','buffer':png()},{'name':'original.jpg','mimeType':'image/jpeg','buffer':jpeg()}])
        expect(picker.get_by_role('status')).to_contain_text('Uploaded. Save settings')
        expect(picker.locator('article')).to_have_count(2)
        picker.locator('textarea').first.fill('Photographs of our products')
        picker.get_by_label('Caption for image 1 (optional)',exact=True).fill('Original PNG caption')
        picker.get_by_label('Caption for image 2 (optional)',exact=True).fill('Original JPEG caption')
        picker.get_by_role('button',name='Move image up',exact=True).nth(1).click()
        expect(picker.get_by_label('Caption for image 1 (optional)',exact=True)).to_have_value('Original JPEG caption')
        picker.get_by_label('Replace image 1',exact=True).set_input_files({'name':'replacement.png','mimeType':'image/png','buffer':png()})
        expect(picker.get_by_role('status')).to_contain_text('Uploaded. Save settings')
        expect(picker.get_by_label('Caption for image 1 (optional)',exact=True)).to_have_value('Original JPEG caption')
        picker.get_by_role('button',name='Remove image 2',exact=True).click();expect(picker.locator('article')).to_have_count(1)
        page.get_by_role('button',name='Save settings',exact=True).click();expect(page.locator('#question-feedback')).to_contain_text('Saved.')
        page.reload();step=page.locator('#question-steps > fieldset').first;picker=step.locator('.uploaded-image-picker')
        expect(step.locator('[data-field=type]')).to_have_value('images');expect(picker.locator('article')).to_have_count(1)
        expect(picker.get_by_label('Caption for image 1 (optional)',exact=True)).to_have_value('Original JPEG caption')
        picker.locator('img').click();expect(page.locator('dialog')).to_be_visible();page.screenshot(path=str(out/f'preview-{width}.png'),full_page=True);page.get_by_role('button',name='Close photograph',exact=True).click()
        picker.scroll_into_view_if_needed();page.screenshot(path=str(out/f'editor-{width}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        assert not errors,errors
        assert client.get(BASE+'/api').json()['definition']['steps'][0]['images']==[{'image_ref':refs[0],'caption':'Original JPEG caption'}]
        browser.close()
    assert not calls and not v[3]


def test_desktop_drop_upload(photos):
    import base64
    v,_,_,_=photos
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':900});page.route('**/*',lambda route:serve(v[0],route))
        page.goto('https://question.test'+BASE);step=page.locator('#question-steps > fieldset').first;step.locator('[data-field=type]').select_option('images')
        step.locator('.image-drop').evaluate("(el,b64)=>{const bytes=Uint8Array.from(atob(b64),c=>c.charCodeAt(0));const dt=new DataTransfer();dt.items.add(new File([bytes],'dropped.png',{type:'image/png'}));el.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt}));}",base64.b64encode(png()).decode())
        expect(step.locator('.uploaded-image-picker article')).to_have_count(1)
        expect(step.locator('.uploaded-image-picker [role=status]')).to_contain_text('Uploaded. Save settings')
        browser.close()


def test_inbox_failed_image_retry_has_exact_run_identity(photos,monkeypatch):
    from test_question_uploaded_images import start
    import customer_questions as engine
    import outbound_media_service as media
    v,d,calls,refs=photos;start(photos);engine.dispatch_one(v[1]);send=media.send_media
    monkeypatch.setattr(media,'send_media',lambda *a:('SEND_FAILED',None));engine.dispatch_one(v[1]);monkeypatch.setattr(media,'send_media',send)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.route('**/*',lambda route:serve(v[0],route))
        page.goto('https://question.test/crm/whatsapp?conversation='+str(v[2][0]));page.locator('#customer-question-button').click()
        dialog=page.locator('#customer-question-dialog');expect(dialog).to_contain_text('Meta explicitly rejected')
        with page.expect_response(lambda r:r.url.endswith('/images/retry')) as response:dialog.get_by_role('button',name='Retry failed image only',exact=True).click()
        assert response.value.status==200
        expect(dialog).to_contain_text('previously sent images will not be replayed')
        engine.dispatch_one(v[1]);assert len(calls)==2 and not errors,errors
        browser.close()
