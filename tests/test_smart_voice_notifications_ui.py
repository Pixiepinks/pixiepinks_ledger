"""Chromium speech is mocked: these checks never call a speech provider."""
import shutil
from pathlib import Path
from urllib.parse import urlsplit
import pytest
from settings import settings
from test_whatsapp_quick_messages import inbox
from test_staff_notifications import inbound

ROOT=Path(__file__).resolve().parents[1]
SPEECH='''window.voiceSpoken=[];Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{getVoices:()=>[{voiceURI:'local-en',name:'Samantha',lang:'en-US',localService:true},{voiceURI:'remote-en',name:'Remote',lang:'en-US',localService:false}],speak:u=>{if(u.text)voiceSpoken.push(u.text);queueMicrotask(()=>u.onend?.());},cancel:()=>{},addEventListener:()=>{}}});window.SpeechSynthesisUtterance=class {constructor(text){this.text=text;}};'''


@pytest.fixture
def chromium():
    api=pytest.importorskip('playwright.sync_api')
    binary=shutil.which('chromium')
    if not binary:pytest.skip('Chromium unavailable')
    with api.sync_playwright() as runtime:
        browser=runtime.chromium.launch(executable_path=binary,headless=True,args=['--no-sandbox'])
        yield browser
        browser.close()


def serve_context(browser,client,width=1280):
    context=browser.new_context(viewport={'width':width,'height':900})
    context.add_init_script(SPEECH)
    def serve(route):
        req=route.request;url=urlsplit(req.url)
        if url.hostname!='voice.test':route.fulfill(status=200,body='');return
        response=client.request(req.method,url.path+('?' + url.query if url.query else ''),content=req.post_data_buffer,
            headers={k:v for k,v in req.headers.items() if k in {'content-type','x-csrf-token'}})
        route.fulfill(status=response.status_code,body=response.content,headers={k:v for k,v in response.headers.items() if k in {'content-type','cache-control'}})
    context.route('**/*',serve)
    return context


def test_queue_grouping_dedup_bounds_suppression_quiet_and_privacy(chromium):
    page=chromium.new_page();page.add_script_tag(path=str(ROOT/'static/smart_voice_notifications.js'))
    result=page.evaluate('''async()=>{
      let time=Date.now(), p={enabled:true,customer:true,advertisement:true,subsequent:true,suppress_open:true,grouping_seconds:30,language:'en',preferred_name:'Prakash'}, timers=[],spoken=[],blocked=9;
      const events=id=>({id,message_id:id,conversation_id:1,created_at:new Date(time).toISOString(),customer:'Nimal',advertisement:'Bicycle advertisement'});
      const e=PixieVoice.createEngine({speak:async(ev,n)=>spoken.push([ev.id,n]),verify:async id=>events(id),prefs:()=>p,suppressed:id=>id===blocked,now:()=>time,delay:fn=>(timers.push(fn),timers.length),clear:()=>{}});
      e.ingest([events(1),events(1)]);await new Promise(r=>setTimeout(r,0));
      e.ingest([events(2),events(3)]);await new Promise(r=>setTimeout(r,0));
      const first=spoken.slice();timers.shift()();await new Promise(r=>setTimeout(r,0));
      e.ingest([{...events(4),conversation_id:9}]);await new Promise(r=>setTimeout(r,0));
      p.quiet=true;p.timezone='UTC';p.quiet_start='00:00';p.quiet_end='00:00';e.ingest([{...events(5),conversation_id:8}]);
      const q=PixieVoice.quiet(p,time);p.quiet=false;
      const remote=PixieVoice.words(p,events(1),1,false),local=PixieVoice.words(p,events(1),1,true);
      let finish;const bounded=PixieVoice.createEngine({speak:()=>new Promise(r=>finish=r),verify:async id=>events(id),prefs:()=>p});
      bounded.ingest(Array.from({length:30},(_,i)=>({...events(i+100),conversation_id:i+100})));await new Promise(r=>setTimeout(r,0));
      const size=bounded.size();bounded.stop();finish();e.stop();return {first,spoken,q,remote,local,size};
    }''')
    assert result['first']==[[1,1]] and result['spoken']==[[1,1],[3,2]]
    assert result['q'] and result['size']==10
    assert result['remote']=='you have a new message.'
    assert 'Nimal' in result['local'] and 'Bicycle advertisement' in result['local']
    page.close()


@pytest.mark.parametrize('width',[1440,390])
def test_preferences_persist_mobile_and_screenshots(inbox,monkeypatch,chromium,width):
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    client,sessions,ids,sends,login,csrf=inbox
    context=serve_context(chromium,client,width);page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('https://voice.test/crm/notifications');page.wait_for_load_state('networkidle')
    page.locator('#smart-voice-preferences input[name=enabled]').check()
    page.locator('#smart-voice-preferences input[name=preferred_name]').fill('Prakash')
    page.get_by_role('button',name='Save voice preferences',exact=True).click()
    page.wait_for_function("document.querySelector('#smart-voice-status').textContent.includes('saved')")
    page.reload();page.wait_for_load_state('networkidle')
    assert page.locator('#smart-voice-preferences input[name=enabled]').is_checked()
    assert page.locator('#smart-voice-preferences input[name=preferred_name]').input_value()=='Prakash'
    assert not page.evaluate('voiceSpoken.length') # User gesture is mandatory.
    page.locator('#smart-voice-test').click()
    page.wait_for_function('voiceSpoken.length===1')
    assert 'Prakash' in page.evaluate('voiceSpoken[0]')
    page.locator('#smart-voice-preferences select[name=voice]').select_option('remote-en')
    assert 'generic' in page.locator('#smart-voice-disclosure').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    artifacts=ROOT/'docs/screenshots/smart-voice';artifacts.mkdir(parents=True,exist_ok=True)
    page.evaluate('scrollTo(0,0)');page.screenshot(path=str(artifacts/f'preferences-{width}.png'),full_page=True)
    page.goto('https://voice.test/crm/whatsapp');page.wait_for_load_state('networkidle')
    assert page.locator('#smart-voice-toggle').is_visible()
    page.screenshot(path=str(artifacts/f'inbox-{width}.png'),full_page=True)
    assert not errors and not sends
    context.close()


def test_two_tabs_one_speaker_startup_poll_reconnect_reload_and_mute(inbox,monkeypatch,chromium):
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    client,sessions,ids,_,login,csrf=inbox;csrf=login('quick-staff')
    client.post('/crm/notifications/api/voice/preferences',json={'enabled':True},headers={'X-CSRF-Token':csrf})
    inbound(sessions,ids[0],'Old history must not be spoken')
    context=serve_context(chromium,client);one=context.new_page();two=context.new_page()
    for page in (one,two):
        page.goto('https://voice.test/crm/notifications');page.wait_for_load_state('networkidle');page.locator('#smart-voice-toggle').click()
    one.wait_for_function("document.querySelector('#smart-voice-status').textContent.includes('active in this tab')")
    assert one.evaluate('voiceSpoken.length')==two.evaluate('voiceSpoken.length')==0
    inbound(sessions,ids[0],'Private actual body')
    one.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    one.wait_for_function('voiceSpoken.length===1')
    two.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert two.evaluate('voiceSpoken.length')==0
    one.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert one.evaluate('voiceSpoken.length')==1
    two.locator('#smart-voice-toggle').click() # Mute all tabs.
    one.wait_for_function("document.querySelector('#smart-voice-toggle').getAttribute('aria-pressed')==='false'")
    one.reload();one.wait_for_load_state('networkidle')
    assert not one.evaluate('voiceSpoken.length')
    assert 'Private actual body' not in str(one.evaluate('voiceSpoken'))
    context.close()


def test_unsupported_speech_is_graceful(inbox,monkeypatch,chromium):
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    context=serve_context(chromium,inbox[0]);context.add_init_script("Object.defineProperty(window,'speechSynthesis',{configurable:true,value:undefined});window.SpeechSynthesisUtterance=undefined;")
    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('https://voice.test/crm/notifications');page.wait_for_load_state('networkidle')
    assert 'unavailable' in page.locator('#smart-voice-status').inner_text()
    assert not errors
    context.close()


def test_quiet_overnight_sinhala_missing_voice_and_cancelled_revalidation(chromium):
    page=chromium.new_page();page.add_script_tag(path=str(ROOT/'static/smart_voice_notifications.js'))
    result=page.evaluate('''async()=>{
      const p={enabled:true,quiet:true,timezone:'UTC',quiet_start:'22:00',quiet_end:'07:00',language:'si',customer:true,preferred_name:'ප්‍රකාශ්',grouping_seconds:30};
      const night=PixieVoice.quiet(p,Date.parse('2026-12-13T23:00:00Z')),day=PixieVoice.quiet(p,Date.parse('2026-12-13T12:00:00Z'));
      const sentence=PixieVoice.words(p,{customer:'නිමල්'},3,true);p.quiet=false;
      let respond,spoke=0;
      const e=PixieVoice.createEngine({speak:async()=>spoke++,verify:()=>new Promise(r=>respond=r),prefs:()=>p});
      e.ingest([{id:1,message_id:1,conversation_id:1,created_at:new Date().toISOString()}]);e.stop();respond({id:1,conversation_id:1});
      await new Promise(r=>setTimeout(r,0));return {night,day,sentence,spoke};
    }''')
    assert result['night'] is True and result['day'] is False and result['spoke']==0
    assert 'නිමල්' in result['sentence'] and '3' in result['sentence']
    page.close()


def test_speech_failure_stops_queue_without_replay(inbox,monkeypatch,chromium):
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    client,sessions,ids,_,login,csrf=inbox;csrf=login('quick-staff')
    client.post('/crm/notifications/api/voice/preferences',json={'enabled':True},headers={'X-CSRF-Token':csrf})
    context=serve_context(chromium,client)
    context.add_init_script("speechSynthesis.speak=u=>{if(u.text){voiceSpoken.push(u.text);queueMicrotask(()=>u.onerror?.());}};")
    page=context.new_page();page.goto('https://voice.test/crm/notifications');page.wait_for_load_state('networkidle')
    page.locator('#smart-voice-toggle').click()
    page.wait_for_function("document.querySelector('#smart-voice-status').textContent.includes('active in this tab')")
    inbound(sessions,ids[0]);page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("document.querySelector('#smart-voice-status').textContent.includes('Speech unavailable')")
    assert page.evaluate('voiceSpoken.length')==1
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert page.evaluate('voiceSpoken.length')==1
    context.close()


def test_missing_sinhala_voice_shows_clear_unavailable_status(inbox,monkeypatch,chromium):
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    client,_,_,_,_,csrf=inbox
    client.post('/crm/notifications/api/voice/preferences',json={'enabled':True,'language':'si'},headers={'X-CSRF-Token':csrf})
    context=serve_context(chromium,client);page=context.new_page()
    page.goto('https://voice.test/crm/notifications');page.wait_for_load_state('networkidle')
    page.locator('#smart-voice-test').click()
    assert 'No compatible system voice' in page.locator('#smart-voice-status').inner_text()
    assert not page.evaluate('voiceSpoken.length')
    context.close()


def test_actual_viewed_inbox_suppresses_only_that_conversation(inbox,monkeypatch,chromium):
    from models import WhatsAppConversation as C
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    client,sessions,ids,_,login,csrf=inbox;csrf=login('quick-staff')
    client.post('/crm/notifications/api/voice/preferences',json={'enabled':True},headers={'X-CSRF-Token':csrf})
    with sessions() as db:
        db.get(C,ids[1]).assigned_to_user_id=db.get(C,ids[0]).assigned_to_user_id;db.commit()
    context=serve_context(chromium,client);page=context.new_page()
    page.goto('https://voice.test/crm/whatsapp');page.wait_for_load_state('networkidle')
    page.locator(f'.conversation-entry[data-manual-conversation-id="{ids[0]}"] .conversation-row').click()
    page.wait_for_function('(cid)=>Number(document.querySelector("[data-active-conversation]").dataset.activeConversation)===cid',arg=ids[0])
    page.locator('#smart-voice-toggle').click()
    # Read state lives on this page only in button.title.
    page.wait_for_function("document.querySelector('#smart-voice-toggle').title.includes('active in this tab')")
    inbound(sessions,ids[0]);page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_load_state('networkidle')
    assert not page.evaluate('voiceSpoken.length')
    inbound(sessions,ids[1]);page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function('voiceSpoken.length===1')
    assert 'Quick customer' in page.evaluate('voiceSpoken[0]')
    context.close()
