/* Browser-only speech. No message bodies, customer details in storage, or TTS requests. */
(() => {
  'use strict';
  function quiet(p, now = Date.now()) {
    if (!p.quiet) return false;
    try {
      const parts = new Intl.DateTimeFormat('en-GB', {timeZone:p.timezone, hour:'2-digit', minute:'2-digit', hourCycle:'h23'}).formatToParts(now);
      const time = parts.find(x=>x.type==='hour').value + ':' + parts.find(x=>x.type==='minute').value;
      return p.quiet_start === p.quiet_end || (p.quiet_start < p.quiet_end ? time >= p.quiet_start && time < p.quiet_end : time >= p.quiet_start || time < p.quiet_end);
    } catch (_) { return true; } // Invalid local timezone must not break quiet hours.
  }
  function words(p, event, count, local) {
    const who = local && p.customer && event.customer;
    const staff = local && p.preferred_name ? p.preferred_name + ', ' : '';
    const ad = local && p.advertisement && event.advertisement;
    if (p.language === 'si') return staff + (who || 'හඳුනා නොගත් පාරිභෝගිකයෙකු') + ' වෙතින් ඔබට ' +
      (count === 1 ? 'නව පණිවිඩයක්' : `නව පණිවිඩ ${count}ක්`) + ' ලැබී ඇත' + (ad ? ', ' + ad + ' දැන්වීම සම්බන්ධයෙන්' : '') + '.';
    return staff + (count === 1 ? 'you have a new message' : `you have ${count} new messages`) +
      (local && p.customer ? ' from ' + (who || 'an unidentified customer') : '') + (ad ? ', regarding ' + ad : '') + '.';
  }
  // Small injectable queue used by the application and speech-mocked regression tests.
  function createEngine({speak, verify, prefs, suppressed = () => false, now = Date.now, delay = setTimeout, clear = clearTimeout}) {
    let queue = [], groups = new Map(), seen = new Set(), busy = false, stopped = false, generation = 0;
    async function drain() {
      if (busy || stopped || !queue.length) return;
      busy = true; const job = queue.shift(), epoch = generation;
      try {
        const event = await verify(job.event.id), p = prefs();
        if (epoch === generation && !stopped && p.enabled && !quiet(p, now()) && event && !suppressed(event.conversation_id) && now() - job.at <= 60000) {
          await speak(event, job.count);
        }
      } catch (_) { /* Revalidation failure drops this announcement, never retries it. */ }
      finally { busy = false; drain(); }
    }
    function enqueue(event, count) {
      if (queue.length >= 10) queue.shift();
      queue.push({event, count, at:now()}); drain();
    }
    function ingest(events) {
      const p = prefs();
      for (const e of events) {
        if (stopped || seen.has(e.message_id)) continue;
        seen.add(e.message_id); if (seen.size > 500) seen.delete(seen.values().next().value);
        if (!p.enabled || quiet(p, now()) || suppressed(e.conversation_id) || now() - Date.parse(e.created_at) > 60000) continue;
        let g = groups.get(e.conversation_id);
        if (!g) {
          if (groups.size >= 100) continue;
          g = {event:e, count:0, timer:null}; groups.set(e.conversation_id, g);
          enqueue(e, 1);
          g.timer = delay(() => {
            groups.delete(e.conversation_id);
            if (g.count && prefs().subsequent) enqueue(g.event, g.count);
          }, p.grouping_seconds * 1000);
        } else { g.count++; g.event=e; }
      }
    }
    function stop() {
      stopped=true; generation++; queue=[]; groups.forEach(g=>clear(g.timer)); groups.clear();
    }
    return {ingest, stop, size:()=>queue.length};
  }
  window.PixieVoice = {createEngine, words, quiet};
  const button = document.getElementById('smart-voice-toggle');
  if (!button) return;
  const form = document.getElementById('smart-voice-preferences');
  const status = document.getElementById('smart-voice-status');
  const supported = !!(window.speechSynthesis && window.SpeechSynthesisUtterance && navigator.locks);
  let data, csrf='', activated=false, leader=false, requesting=false, release, engine, cursor=0, lastPoll=0, polling=false, cancelSpeech, formDirty=false;
  let scope='', key='', failed=false, testPlaying=false;
  const tab = crypto.randomUUID(), synth=window.speechSynthesis;
  const read = k => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const write = (k,v) => { localStorage.setItem(k,v); };
  const storageOK = () => { try { write('pixie-voice-check','1'); localStorage.removeItem('pixie-voice-check'); return true; } catch (_) { return false; } };
  const p = () => data?.preferences || {};
  function info(text) { if (status) status.textContent=text; button.title=text; }
  function render() {
    button.hidden=!data?.enabled;
    button.textContent = !supported || !chooseVoice() ? '🔈' : activated && p().enabled && !muted() && !failed ? '🔊' : '🔇';
    button.setAttribute('aria-pressed', String(activated && p().enabled && !muted()));
    if (!data?.enabled) info('Smart voice is disabled by the administrator. Ordinary notifications remain available.');
    else if (!supported || !storageOK()) info('Automatic voice unavailable: speech, HTTPS tab coordination and browser storage are required. Ordinary notifications continue.');
    else if (failed) info('Speech unavailable. Tap the speaker to activate again. Ordinary notifications continue.');
    else if (!p().enabled) info('Voice disabled in your preferences. Open Voice settings to enable.');
    else if (!chooseVoice()) info('No compatible system voice. Install a voice or choose another language; ordinary notifications continue.');
    else if (muted()) info('Voice muted. Tap speaker to activate in this tab.');
    else if (!activated) info('Tap speaker to activate voice in this tab.');
    else if (quiet(p())) info('Quiet hours: voice paused.');
    else info(leader ? 'Voice active in this tab while the browser runs.' : 'Voice activated; another active CRM tab may be speaking.');
  }
  function muted() { return !key || read(key+':mute')==='1'; }
  async function api(path='', body) {
    const response=await fetch('/crm/notifications/api/voice'+path, {credentials:'same-origin', cache:'no-store', redirect:'error',
      ...(body===undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf}, body:JSON.stringify(body)})});
    if (!response.ok) throw new Error('Voice request failed ('+response.status+').');
    return response.json();
  }
  function chooseVoice(settings=p()) {
    const voices=synth?.getVoices() || [], matching=voices.filter(v=>v.lang?.toLowerCase().split('-')[0]===settings.language);
    return matching.find(v=>v.voiceURI===settings.voice) || matching.find(v=>v.localService===true && /samantha|zira|hazel|susan|female/i.test(v.name)) ||
      matching.find(v=>v.localService===true) || matching[0];
  }
  function voices() {
    if (!form) return;
    const select=form.elements.voice, previous=select.value || p().voice;
    select.replaceChildren(new Option('Automatic: prefer local voice',''));
    (synth?.getVoices() || []).filter(v=>v.lang?.toLowerCase().split('-')[0]===form.elements.language.value).forEach(v=>
      select.add(new Option(v.name + ' · ' + v.lang + (v.localService===true?' · on device':' · remote/unknown service'),v.voiceURI)));
    select.value=previous; if (select.selectedIndex<0) select.value='';
    disclosure();
  }
  function disclosure() {
    const target=document.getElementById('smart-voice-disclosure'); if (!target) return;
    const v=chooseVoice({...p(),language:form.elements.language.value,voice:form.elements.voice.value});
    target.textContent=!v?'No compatible voice available. Install a system voice or choose another language.':v.localService===true?
      'This voice is reported as on-device by your browser. Only announcement names are spoken.':
      'This voice may use a remote browser speech service. Only generic alerts will be spoken; staff, customer and advertisement names are excluded.';
  }
  function fill() {
    if (!form || formDirty) return;
    Object.entries(p()).forEach(([k,v])=>{ const input=form.elements[k]; if(input) { if(input.type==='checkbox')input.checked=v; else input.value=v; } });
    voices();
  }
  function view() {
    if (!key) return;
    const root=document.querySelector('[data-active-conversation]');
    const chat=document.getElementById('chat');
    const cid=document.visibilityState==='visible' && document.hasFocus() && root && chat && !chat.hidden && chat.getClientRects().length && (innerWidth>768 || root.classList.contains('chat-open')) ? Number(root.dataset.activeConversation) : 0;
    try { write(key+':view:'+tab,JSON.stringify({cid,at:Date.now()})); } catch (_) { halt(); }
  }
  function suppressed(cid) {
    if (!p().suppress_open) return false;
    try {
      for(let i=0;i<localStorage.length;i++) {
        const k=localStorage.key(i); if(!k?.startsWith(key+':view:')) continue;
        const v=JSON.parse(read(k)); if(v?.cid===cid && Date.now()-v.at<7000)return true;
      }
    } catch (_) { return true; }
    return false;
  }
  function cancel() { synth?.cancel(); cancelSpeech?.(); cancelSpeech=null; }
  function halt() { engine?.stop(); engine=null; cancel(); release?.(); release=null; leader=false; }
  function speak(event,count,settings=p(),test=false) {
    const v=chooseVoice(settings);
    if (!v) { info('No compatible system voice. Install a voice or select another language.'); return Promise.resolve(); }
    return new Promise(resolve=>{
      const u=new SpeechSynthesisUtterance(words(settings,event,count,v.localService===true));
      u.voice=v; u.lang=v.lang; u.volume=settings.volume; u.rate=settings.rate; u.pitch=settings.pitch;
      let timer; const done=()=>{ clearTimeout(timer); cancelSpeech=null; resolve(); };
      cancelSpeech=done; u.onend=done;
      u.onerror=()=>{failed=true;done();halt();render();};
      timer=setTimeout(()=>{failed=true;done();halt();render();},20000);
      if (!test && (!leader || muted() || !activated || quiet(settings))) { done();return; }
      synth.speak(u);
    });
  }
  async function acquire() {
    if(requesting || leader || !activated || failed || !supported || !data?.enabled || !p().enabled || muted() || quiet(p())) return;
    requesting=true;
    try {
      await navigator.locks.request('pixie-voice:'+scope,{ifAvailable:true},async lock=>{
        if(!lock || !activated || muted())return;
        leader=true;
        // Never announce catch-up when taking ownership after reload/close/sleep.
        const latest=await api();
        if(!latest.enabled || !latest.preferences.enabled || latest.scope!==scope || !activated || muted()) {leader=false;return;}
        cursor=latest.cursor; write(key+':cursor',String(cursor)); lastPoll=Date.now();
        engine=createEngine({speak,verify:id=>api('/event/'+id),prefs:p,suppressed}); render();
        await new Promise(resolve=>{release=resolve;});
      });
    } catch (_) {halt();}
    finally {requesting=false;leader=false;}
  }
  async function refresh() {
    if(polling)return; polling=true;
    try {
      const stale=lastPoll && Date.now()-lastPoll>45000;
      if(stale) {engine?.stop();engine=null;cancel();}
      const result=await api(leader && !stale?'?after='+cursor:'');
      if(scope && result.scope!==scope) {activated=false;halt();}
      data=result; csrf=result.csrf_token; scope=result.scope; key='pixie-voice:'+scope;
      if(!result.enabled || !p().enabled || muted() || quiet(p())) halt();
      view();
      if(leader) {
        cursor=Math.max(cursor,result.cursor,Number(read(key+':cursor'))||0);
        write(key+':cursor',String(cursor));
        if(stale)engine=createEngine({speak,verify:id=>api('/event/'+id),prefs:p,suppressed});
        else engine?.ingest(result.events);
      }
      lastPoll=Date.now(); fill(); view(); render(); acquire();
    } catch (_) {activated=false;halt();info('Voice disconnected. Refresh and activate again. Ordinary notifications continue.');}
    finally {polling=false;}
  }
  button.addEventListener('click',()=>{
    if(!data?.enabled || !supported)return;
    if(!p().enabled) {location.assign('/crm/notifications#smart-voice-preferences');return;}
    if((activated && !muted()) || testPlaying) {write(key+':mute','1');activated=false;testPlaying=false;halt();render();return;}
    // Explicit tab-specific gesture. A short empty utterance unlocks supported engines.
    synth.cancel(); const unlock=new SpeechSynthesisUtterance('');synth.speak(unlock);
    activated=true;failed=false;write(key+':mute','0');refresh();
  });
  form?.addEventListener('input',()=>{formDirty=true;});
  form?.elements.language.addEventListener('change',voices);
  form?.elements.voice.addEventListener('change',disclosure);
  form?.addEventListener('submit',async event=>{
    event.preventDefault();const body={};
    Object.keys(p()).forEach(k=>{const input=form.elements[k];body[k]=input.type==='checkbox'?input.checked:input.type==='range'||input.type==='number'?Number(input.value):input.value;});
    try {await api('/preferences',body);formDirty=false;halt();await refresh();info('Voice preferences saved. Tap the speaker to activate this tab.');}
    catch(error){info(error.message);}
  });
  document.getElementById('smart-voice-test')?.addEventListener('click',async()=>{
    if(!data?.enabled || !p().enabled || !supported) {info('Save enabled voice preferences first.');return;}
    if(!chooseVoice()){render();return;}
    halt();failed=false;testPlaying=true; synth.cancel();
    await speak({customer:'an example customer',advertisement:''},1,p(),true);
    if(!testPlaying)return;
    testPlaying=false;if(failed){render();return;}activated=true;write(key+':mute','0');await refresh();
  });
  window.addEventListener('storage',event=>{if(key && event.key===key+':mute' && event.newValue==='1'){activated=false;testPlaying=false;halt();render();}});
  window.addEventListener('pagehide',()=>{activated=false;testPlaying=false;halt();try{localStorage.removeItem(key+':view:'+tab);}catch(_){}});
  document.querySelectorAll('a[href="/logout"],form[action="/logout"]').forEach(el=>el.addEventListener(el.tagName==='FORM'?'submit':'click',()=>{activated=false;testPlaying=false;halt();}));
  document.getElementById('inbox')?.addEventListener('inbox-conversation',()=>requestAnimationFrame(view));
  document.getElementById('back-list')?.addEventListener('click',()=>requestAnimationFrame(view));
  window.addEventListener('focus',view);document.addEventListener('visibilitychange',()=>{view();refresh();});window.addEventListener('online',refresh);
  navigator.serviceWorker?.addEventListener('message',event=>{if(event.data?.type==='STAFF_NOTIFICATION')refresh();});
  if(synth)synth.addEventListener('voiceschanged',voices);
  setInterval(view,2500);setInterval(refresh,5000);refresh();
})();
