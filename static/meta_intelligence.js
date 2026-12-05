(()=>{'use strict';
const root=document.getElementById('meta-intelligence');if(!root)return;
const host=document.getElementById('mi-content'),state=document.getElementById('mi-state'),form=document.getElementById('mi-filters');
let feedback='',activeSubmission=null;
let tab='overview',offset=0,generation=0,grouping='campaign';
const node=(tag,value,cls)=>{const n=document.createElement(tag);if(value!==undefined)n.textContent=String(value);if(cls)n.className=cls;return n;};
const shown=v=>v===null||v===undefined?'Unavailable':String(v);
function money(v,currency='LKR'){
 if(v===null||v===undefined||!/^\d+(?:\.\d+)?$/.test(String(v)))return 'Unavailable';
 const [whole,fraction='']=String(v).split('.');const cents=BigInt(whole)*100n+BigInt((fraction+'00').slice(0,2))+(Number(fraction[2]||0)>=5?1n:0n);
 return currency+' '+(cents/100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g,',')+'.'+(cents%100n).toString().padStart(2,'0');
}
function notice(message){let box=document.getElementById('mi-notification');if(!box){box=node('p');box.id='mi-notification';box.setAttribute('role','status');box.setAttribute('aria-live','polite');root.append(box)}box.textContent=message}
function settle(f,message){notice(message);if(!f)return;f.dataset.pending='false';f.querySelectorAll('button[type=submit],button:not([type])').forEach(b=>b.disabled=false);const n=f.querySelector('.mi-feedback');if(n)n.textContent=message}
function failure(error){state.textContent=error.message;settle(activeSubmission,error.message);activeSubmission=null}
async function api(path,body){
 const current=body?activeSubmission:null;if(body)activeSubmission=null;
 try{
  const r=await fetch('/api/meta-intelligence/'+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json','X-CSRF-Token':root.dataset.csrf}:{},body:body?JSON.stringify(body):undefined});
  const d=await r.json();if(!r.ok){const message=typeof d.detail==='string'?d.detail:'Request unavailable';if(current)current.querySelectorAll('input').forEach(i=>{if(message.toLowerCase().startsWith(i.name.replaceAll('_',' '))||(i.name==='reference'&&message.toLowerCase().includes('reference')))i.setAttribute('aria-invalid','true')});throw Error(message)}
  if(body){feedback=d.status==='BUSY'?'Another verification is running. No evidence was recorded.':d.status==='UNVERIFIED'?'Verification failed. Review the saved sanitized stage details.':'Saved successfully. Current values and evidence are refreshed.';settle(current,feedback)}return d;
 }catch(error){settle(current,error.message);throw error}
}

host.addEventListener('submit',e=>{const f=e.target;if(f.dataset.readonly==='true')return;if(f.dataset.pending==='true'){e.preventDefault();e.stopImmediatePropagation();return}f.dataset.pending='true';activeSubmission=f;f.querySelectorAll('button[type=submit],button:not([type])').forEach(b=>b.disabled=true);let status=f.querySelector('.mi-feedback');if(!status){status=node('p',undefined,'mi-feedback');status.setAttribute('role','status');status.setAttribute('aria-live','polite');f.append(status)}status.textContent='Saving…';notice('Saving…');state.textContent='Saving…'},true);
function card(title,children,open=false){const d=node('details',undefined,'mi-card');d.open=open;d.append(node('summary',title),...children);return d}
function colombo(value){return value?new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Colombo',dateStyle:'medium',timeStyle:'short'}).format(new Date(value))+' Asia/Colombo':'Unavailable'}

function table(rows,columns){
 const wrapper=node('div',undefined,'mi-table'),table=node('table'),header=node('tr');for(const [title]of columns)header.append(node('th',title));table.append(header);
 for(const row of rows){const tr=node('tr');for(const [,key]of columns)tr.append(node('td',shown(row[key])));table.append(tr)}
 wrapper.append(table);if(!rows.length)wrapper.append(node('p','No retained evidence for this selection.'));return wrapper;
}
function chart(title,days,keys){
 if(typeof keys==='string')keys=[keys];
 const box=node('section',undefined,'mi-chart');box.append(node('h3',title));
 const values=days.flatMap(d=>keys.map(k=>d[k])).filter(v=>v!==null&&v!==undefined).map(Number).filter(Number.isFinite);
 if(!values.length){box.append(node('p','Unavailable — no cached evidence.'));return box;}
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 500 150');svg.setAttribute('role','img');svg.setAttribute('aria-label',title);
 const maximum=Math.max(...values,1),colors=['#b81970','#007f68'];
 for(const [series,key]of keys.entries()){
  let path='',last=-2;
  days.forEach((d,i)=>{if(d[key]===null||d[key]===undefined||!Number.isFinite(Number(d[key])))return;const x=10+i*480/Math.max(days.length-1,1),y=140-Number(d[key])/maximum*125;path+=(last===i-1?' L':' M')+x+' '+y;last=i;
   const point=document.createElementNS(svg.namespaceURI,'circle');for(const [k,v]of Object.entries({cx:x,cy:y,r:3,fill:colors[series]}))point.setAttribute(k,String(v));svg.append(point);
  });
  const line=document.createElementNS(svg.namespaceURI,'path');line.setAttribute('d',path);line.setAttribute('stroke',colors[series]);line.setAttribute('stroke-width','3');line.setAttribute('fill','none');svg.append(line);
 }
 const axis=document.createElementNS(svg.namespaceURI,'text');axis.setAttribute('x','10');axis.setAttribute('y','12');axis.setAttribute('font-size','10');axis.textContent='Scale: 0–'+maximum.toFixed(2);svg.append(axis);
 box.append(svg,node('small',keys.join(' / ')+' · Missing dates remain gaps.'));box.append(node('small',(days[0]?.date||'')+' through '+(days.at(-1)?.date||'')+' · '+title));return box;
}
function bars(title,rows){
 const box=node('section',undefined,'mi-chart');box.append(node('h3',title));
 const valid=rows.filter(r=>r.value!==null&&r.value!==undefined&&Number.isFinite(Number(r.value)));
 if(!valid.length){box.append(node('p','Insufficient observed data for this comparison.'));return box;}
 const maximum=Math.max(...valid.map(r=>Number(r.value)),1);
 for(const row of valid){const label=node('div',row.name+' · '+shown(row.value),'mi-bar-label'),track=node('div',undefined,'mi-bar-track'),fill=node('div',undefined,'mi-bar-fill');fill.style.width=Number(row.value)/maximum*100+'%';track.append(fill);box.append(label,track)}return box;
}
function field(parent,label,name,value='',type='text'){
 const wrapper=node('label',label),input=node('input');input.name=name;input.type=type;input.value=value??'';input.maxLength=1000;wrapper.append(input);parent.append(wrapper);return input;
}
function reviewedForm(title,fields,action,transform=x=>x){
 const section=node('section',undefined,'mi-review'),f=node('form',undefined,'mi-settings');section.append(node('h3',title));
 for(const [label,key,value,type]of fields)field(f,label,key,value,type||'text');
 const approval=node('input');approval.type='checkbox';approval.required=true;const label=node('label','I reviewed the actual evidence and its effective date/identity.');label.prepend(approval);f.append(label,node('button','Save reviewed evidence'));
 f.onsubmit=async e=>{e.preventDefault();try{await api('phase2/'+action,transform(Object.fromEntries(new FormData(f))));await load()}catch(error){failure(error)}};section.append(f);return section;
}
async function settingsView(d){
 const f=node('form',undefined,'mi-settings');
 const assets=['app_id','business_id','waba_id','phone_id','account_id','dataset_id','page_id','api_number'];
 for(const key of assets){const input=field(f,key==='api_number'?'WhatsApp API Number':key.replaceAll('_',' ').replace(/\bid\b/g,'ID'),key,d.configuration[key]||'');input.pattern=key==='api_number'?'\\+[1-9][0-9]{7,14}':'[0-9]{1,40}';const copy=node('button','Copy '+key.replaceAll('_',' '));copy.type='button';copy.onclick=()=>navigator.clipboard.writeText(input.value).catch(()=>{state.textContent='Copy unavailable; select the field value.'});input.parentElement.append(copy)}
 for(const [key,value]of [['minimum_paid_orders',30],['minimum_inquiries',100],['strong_roas',3]])field(f,key.replaceAll('_',' '),key,d.configuration.thresholds?.[key]??value,'number');
 f.append(node('p','Dedicated CAPI token: '+(d.credentials_present?'Configured':'Not configured')+' · CAPI '+d.capi_graph_version+' · Marketing '+d.marketing_graph_version));
 f.append(node('p','Live ready: '+(d.live_ready?'YES':'NO')+' · '+d.blockers.join(' · ')),node('button','Save reviewed asset identifiers'));
 f.onsubmit=async e=>{e.preventDefault();try{const values=Object.fromEntries(new FormData(f)),configuration=Object.fromEntries(assets.map(k=>[k,values[k]]));configuration.thresholds=Object.fromEntries(['minimum_paid_orders','minimum_inquiries','strong_roas'].map(k=>[k,values[k]]));await api('settings',{version:d.policy_version,configuration});await load();state.textContent='Configuration saved successfully. Asset identifiers and API Number are persisted.'}catch(error){failure(error)}};
 host.append(f,node('p','Feature gates: '+Object.entries(d.flags).map(([k,v])=>k+'='+v).join(' · ')),node('h3','Activation readiness'));
 const badges=node('div',undefined,'mi-readiness');for(const [label,key]of [['Configured','configured'],['API verified','api_verified'],['Test ready','test_ready'],['Live ready','live_ready'],['Live enabled','live_enabled']])badges.append(node('span',label+': '+(d[key]?'Yes':'No')));host.append(badges);
 host.append(node('p','Last API verification: '+shown(d.last_api_verification)+' · Credential expiry: '+d.credential_expiry),node('p','Events Manager and purchase optimization require separate administrator evidence. Retention cleanup is operator-deferred.'));
 host.append(node('h3','WhatsApp verification stages'),node('p','Purchase submission authorization: '+(d.verification_states?.purchase_submission_authorization||'UNTESTED')+' · Actual Purchase API acceptance: '+(d.verification_states?.purchase_api_acceptance||'UNVERIFIED')+' · Direct dataset metadata: '+(d.verification_states?.direct_dataset_metadata_status||'UNVERIFIED')),table(d.verification_states?.stages||[],[['Stage','stage'],['Required','mandatory'],['HTTP','http_status'],['Success','success'],['Meta code','meta_error_code'],['Subcode','meta_error_subcode'],['Classification','classification'],['Trace','trace_id']]));
 const phase=await api('phase2');if(!f.isConnected)return;
 host.append(node('h3','Dated USD / LKR rates'),table(phase.fx_rates,[['Effective date','date'],['LKR per USD','rate'],['Version','version'],['Source','source'],['Recorded UTC','retrieved_at']]));
 host.append(reviewedForm('Record an actual historical rate',[['Effective date','date','','date'],['LKR per USD','rate',''],['Expected current version','version','0','number'],['Approved source reference','source',''],['Review reason','reason','']],'fx',p=>({...p,version:Number(p.version)})));
 host.append(node('h3','Reviewed advertisement destinations'),table(phase.destinations,[['Account','account_id'],['Ad ID','ad_id'],['Destination','channel'],['Version','version'],['Evidence','reason']]));
 const destination=reviewedForm('Review exact advertisement destination',[['Account ID','account_id',d.configuration.account_id||''],['Advertisement ID','ad_id',''],['Destination code','channel','UNKNOWN'],['Expected version','version','0','number'],['Actual destination evidence','reason','']],'destination',p=>({...p,version:Number(p.version)}));
 const old=destination.querySelector('[name=channel]'),select=node('select');select.name='channel';for(const value of ['WHATSAPP_API','WHATSAPP_NON_API','WEBSITE','MESSENGER','INSTAGRAM_DIRECT','MIXED','UNKNOWN'])select.append(new Option(value.replaceAll('_',' '),value));old.replaceWith(select);host.append(destination);
 host.append(reviewedForm('Review purchase reporting ownership',[['Canonical order numeric ID','order_id','','number'],['Owner: CRM_WHATSAPP, SHOPIFY or BLOCKED','decision','BLOCKED'],['Expected current version','version','0','number'],['Shopify/CRM reporting evidence reference','evidence','']],'ownership',p=>({...p,order_id:Number(p.order_id),version:Number(p.version)})));
 for(const [title,kind]of [['Privacy/data sharing review','PRIVACY_DATA_SHARING'],['Dataset/ad account association review','AD_ACCOUNT_ASSOCIATION']])host.append(reviewedForm(title,[['Actual reviewed reference','reference','']],'review',p=>({...p,kind})));
 const artifact=node('form',undefined,'mi-review'),input=node('textarea');input.rows=5;input.required=true;input.setAttribute('aria-label','Signed read-only CAPI verification artifact');input.placeholder='Paste the token-free signed artifact from the read-only command';artifact.append(node('h3','Import fresh API verification evidence'),node('code','python -m scripts.verify_meta_capi_readonly --verify-capi-read'),input,node('button','Save verified artifact'));
 artifact.onsubmit=async e=>{e.preventDefault();try{await api('phase2/api-evidence',JSON.parse(input.value));await load()}catch(error){failure(error)}};host.append(artifact);
 const actions=node('div');for(const [label,path,post]of [['Read-only historical preview','backfill-preview',false],['Request advertising statistics refresh','ads-refresh',true],['Verify read-only advertising permissions','verify-ads-read',true]]){const b=node('button',label);b.type='button';b.onclick=async()=>{try{host.append(node('pre',JSON.stringify(await api(path,post?{}:undefined),null,2)))}catch(error){failure(error)}};actions.append(b)}host.append(actions);
}

async function operationalSettings(d){
 const data=await api('operations');const h=data.health;
 const section=node('section',undefined,'mi-operations');section.append(node('h2','Connection overview'));const badges=host.querySelector('.mi-readiness');if(badges)section.append(badges);
 section.append(node('p','Privacy: '+(d.privacy?.verified?'Reviewed':'Unverified')+' · Advertising account: '+(d.ad_account_association?.verified?'Reviewed':'Unverified')+' · Official contract: '+(d.official_contract_verified?'Verified':'Unverified')+' · Ownership: '+d.ownership.status));
 section.append(node('p','Last successful verification: '+colombo(h.last_success)+' · Expires: '+colombo(h.expires_at)+' · Next scheduled: '+colombo(h.next_verification)));
 section.append(card('Operational health',[node('pre',JSON.stringify(h.monitoring,null,2)),node('p',h.ownership_policy.note)]));
 if(h.alert)section.append(node('p',h.alert,'mi-notice'));
 const verify=node('button','Verify API Connection');verify.type='button';verify.onclick=async()=>{verify.disabled=true;state.textContent='Verifying read-only Meta connection and recording local evidence…';try{const result=await api('connection-verify',{});await load();state.textContent=result.status==='VERIFIED'?'API association verified. Signed evidence recorded locally; no conversions sent.':result.status==='BUSY'?'Another verification is running.':'Verification failed. Sanitized failure evidence recorded.'}catch(e){failure(e)}finally{verify.disabled=false}};section.append(verify);
 const schedule=node('form',undefined,'mi-settings');const enabled=node('input');enabled.type='checkbox';enabled.checked=h.automation.operator_enabled;const label=node('label','Enable scheduled GET-only verification (also requires deployment flag)');label.prepend(enabled);schedule.append(label);const interval=field(schedule,'Verification interval hours (6–23)','interval_hours',h.automation.interval_hours,'number');interval.min=6;interval.max=23;schedule.append(node('button','Save verification schedule'));schedule.onsubmit=async e=>{e.preventDefault();try{await api('verification-schedule',{version:d.policy_version,enabled:enabled.checked,interval_hours:Number(interval.value)});await load()}catch(e){failure(e)}};section.append(schedule,node('p','Deployment scheduling flag: '+h.automation.deployment_enabled+' · Automatic FX: blocked pending source and usage-policy verification.'));
 if(h.last_failure)section.append(table(h.last_failure.stages||[],[['Failed stage','stage'],['HTTP','http_status'],['Outcome','classification']]));
 host.prepend(section);
 const reviews=table(h.reviews,[['Review','kind'],['Saved reference','reference'],['Date UTC','reviewed_at'],['Reviewer','reviewer_id']]);section.append(card('Saved compliance evidence',[reviews]));
 const checklist=node('p','Review actual documents covering privacy notice; ad conversion sharing; lawful basis/consent where applicable; Meta Business Tools Terms and restrictions; data minimization; customer rights; access controls; retention obligations; accountable internal approval. A checkbox alone is not proof. Retention cleanup remains deferred.');section.append(card('Privacy review checklist',[checklist]));
 const ownership=node('section'),ownershipSummary=node('p');ownership.append(node('h2','Purchase ownership review'),node('p',data.ownership.scope),ownershipSummary);
 const filters=node('form',undefined,'mi-settings');filters.dataset.readonly='true';for(const [label,key]of [['Order reference','q'],['Origin channel','channel'],['Payment status','payment'],['Ownership status','owner'],['Proposed classification','classification'],['Attribution: available/unavailable','attribution'],['From (Asia/Colombo)','date_from'],['Through (Asia/Colombo)','date_to']])field(filters,label,key,'',key.startsWith('date_')?'date':'text');filters.append(node('button','Search ownership evidence'));ownership.append(filters);const list=node('div');ownership.append(list);
 function renderOrders(result){ownershipSummary.textContent=result.total+' filtered orders · '+JSON.stringify(result.counts);list.replaceChildren(table(result.rows,[['Order','reference'],['Origin','channel'],['Payment','payment_status'],['Verified receipts','verified_payment_amount'],['Shopify','shopify_order_reference'],['Owner','ownership'],['Proposed diagnostics','classification']]));for(const row of result.rows){const b=node('button','Review '+row.reference);b.onclick=()=>{const dialog=node('dialog',undefined,'mi-order-dialog');const close=node('button','Close review');close.onclick=()=>dialog.close();dialog.append(close,node('h2',row.reference),node('p',row.blocking_reason),node('p',row.recommended_action),table([row],[['Order date UTC','date'],['Origin','channel'],['Opportunity','opportunity_id'],['Shopify order','shopify_order_reference'],['Shopify draft','shopify_draft_reference'],['Source draft','source_draft_reference'],['Sync','shopify_sync_status'],['Lifecycle','shopify_lifecycle_status'],['Payment reconciliation','payment_reconciliation_status'],['Attribution available','attribution_available'],['Canonical blocker','canonical_eligibility_blocker'],['Attempt status','attempt_status']]),table(row.history,[['Decision','decision'],['Version','version'],['Evidence','reference'],['Reviewer','reviewer_id'],['UTC','date']]));const f=reviewedForm('Record factual reporting owner',[['Exact order','order_id',row.order_id,'number'],['Decision CRM_WHATSAPP / SHOPIFY / BLOCKED','decision','BLOCKED'],['Current version','version',row.version,'number'],['Actual evidence proving reporting responsibility','evidence','']],'ownership',p=>({...p,order_id:Number(p.order_id),version:Number(p.version),expected_binding:row.review_binding}));const ownershipForm=f.querySelector('form');for(const key of ['order_id','version'])ownershipForm.querySelector('[name='+key+']').readOnly=true;const decision=ownershipForm.querySelector('[name=decision]'),select=node('select');select.name='decision';for(const value of ['BLOCKED','SHOPIFY','CRM_WHATSAPP'])select.append(new Option(value==='BLOCKED'?'Blocked — insufficient evidence':value+' — factual reporting proof required',value));decision.replaceWith(select);const proof=ownershipForm.querySelector('[name=evidence]');proof.required=true;proof.minLength=30;dialog.append(f);host.append(dialog);dialog.showModal();dialog.addEventListener('close',()=>dialog.remove())};list.append(b)}if(result.total>result.rows.length){const next=node('button','Next 50 orders');next.onclick=async()=>{const p=new URLSearchParams(new FormData(filters));p.set('offset',Number(result.offset||0)+50);const d=await api('operations?'+p);renderOrders(d.ownership)};list.append(next)}}
 filters.onsubmit=async e=>{e.preventDefault();try{const result=await api('operations?'+new URLSearchParams(new FormData(filters)));renderOrders(result.ownership)}catch(e){failure(e)}};renderOrders(data.ownership);host.append(card('Purchase ownership workspace',[ownership]));
 host.append(card('Destination provenance and conflicts',[table(data.destinations.rows,[['Ad','ad_id'],['Reviewed destination','reviewed_destination'],['Observed evidence','observed_provenance'],['Proposed','proposed_destination'],['Conflict','conflict'],['Action','action']]),node('p','Creative metadata API fields remain unverified. Reviewed decisions are never overwritten automatically.')]));
 host.append(card('Referral and attribution diagnostics',[node('p',data.attribution.explanation),node('pre',JSON.stringify({...data.attribution,rows:undefined},null,2))]));
 // Group the existing forms instead of rebuilding their security-sensitive submission paths.
 const old=[...host.children].filter(n=>n!==section&&n.tagName!=='DETAILS');let group=[];let title='Meta asset configuration';
 for(const element of old){if(element.tagName==='H3'||element.querySelector?.('h3')){if(group.length)host.append(card(title,group,false));title=(element.tagName==='H3'?element.textContent:element.querySelector('h3').textContent).slice(0,80);group=[]}group.push(element)}if(group.length)host.append(card(title,group));
 // Manual signed imports remain available, but are advanced troubleshooting.
 for(const f of host.querySelectorAll('form'))if(f.querySelector('textarea[aria-label="Signed read-only CAPI verification artifact"]')){const old=f.closest('details');const advanced=card('Advanced diagnostics',[f]);if(old){for(const child of [...old.children])if(child.tagName!=='SUMMARY')advanced.append(child);old.remove()}for(const p of host.querySelectorAll('p'))if(p.textContent.startsWith('Feature gates:'))advanced.append(p);for(const detail of [...host.querySelectorAll('details')])if(detail.querySelector(':scope > summary')?.textContent==='Review purchase reporting ownership')advanced.append(detail);host.append(advanced)}

}

async function cachedChoices(){try{ const choices=await api('cached-choices');for(const [name,items]of [['campaign',choices.campaigns],['ad',choices.ads]]){const input=form.elements[name];let dl=document.getElementById('mi-'+name+'-choices');if(!dl){dl=node('datalist');dl.id='mi-'+name+'-choices';document.body.append(dl)}dl.replaceChildren(...items.map(r=>{const option=node('option');option.value=r.id;option.label=r.name;return option}));input.setAttribute('list',dl.id)}}catch(_){/* Existing ID filters remain usable if cache choices are unavailable. */}}
async function eventView(d){
 host.append(table(d.rows,[['Event','id'],['Order','reference'],['Opportunity','opportunity_reference'],['Ad','advertisement_reference'],['Type','event_type'],['Value LKR','value'],['Time','event_time'],['Eligibility','eligibility_state'],['Delivery','status'],['Attempts','attempts'],['Last attempt','last_attempt_at'],['Meta trace','meta_trace'],['Reporting owner','ownership'],['Events Manager','events_manager']]));
 for(const row of d.rows){const button=node('button','Review '+row.reference);button.onclick=async()=>{try{const detail=await api('events/'+row.id);host.append(node('pre',JSON.stringify(detail,null,2)));
  for(const action of ['recheck','retry','suppress']){const f=node('form',undefined,'mi-event-action'),reason=field(f,'Actual review reason','reason');reason.required=true;reason.minLength=10;
   if(action!=='suppress'){const label=node('label','I explicitly approve queueing this verified purchase. Live gates still apply.'),check=node('input');check.type='checkbox';check.required=true;label.prepend(check);f.append(label)}
   f.append(node('button',action));f.onsubmit=async e=>{e.preventDefault();try{await api('events/'+row.id+'/'+action,{reason:reason.value,confirmation:action==='suppress'?undefined:'QUEUE_VERIFIED_PURCHASE'});await load()}catch(error){failure(error)}};host.append(f)}
  if(['ACCEPTED_BY_API','REQUIRES_RECONCILIATION'].includes(row.status)&&detail.provider_receipts?.length){const f=node('form',undefined,'mi-event-action'),dataset=field(f,'Exact submitted dataset','dataset_id',detail.provider_receipts.at(-1).context?.dataset_id||''),reference=field(f,'Observed Events Manager reference','reference');reference.required=true;reference.minLength=30;f.append(node('button','Record Events Manager evidence'));f.onsubmit=async e=>{e.preventDefault();try{await api('events-manager/'+row.id,{dataset_id:dataset.value,reference:reference.value});await load()}catch(error){failure(error)}};host.append(f)}
  const test=node('button','Review test-event availability');test.onclick=async()=>{try{await api('test-preview/'+row.id,{})}catch(error){failure(error)}};host.append(test);
  const evidence=node('button','Review exact attribution evidence');evidence.onclick=async()=>{try{const review=await api('orders/'+row.order_id+'/attribution');if(review.frozen||!review.candidates.length){state.textContent=review.frozen?'Attempted attribution is frozen.':'No eligible signed click evidence.';return}const f=node('form'),select=node('select'),reason=field(f,'Actual reconciliation reason','reason');reason.required=true;reason.minLength=10;for(const option of review.candidates)select.append(new Option((option.headline||'Ad')+' · '+option.ad_id,option.id));f.prepend(select);f.append(node('button','Save reviewed attribution'));f.onsubmit=async e=>{e.preventDefault();try{await api('attribution/'+review.opportunity_id,{referral_id:Number(select.value),version:review.version,reason:reason.value});await load()}catch(error){failure(error)}};host.append(f)}catch(error){failure(error)}};host.append(evidence);
 }catch(error){failure(error)}};host.append(button)}
}
function reportView(d){
 if(tab==='overview'){
  const cards=node('div',undefined,'mi-kpis'),k=d.kpis;
  for(const [label,value]of [['Advertising spend USD',money(k.spend_usd,'USD')],['Advertising spend LKR',money(k.spend)],['Captured API inquiries',k.inquiries],['Qualified opportunities',k.qualified_opportunities],['Payment pending',k.payment_pending],['Verified paid orders',k.verified_paid_orders],['Attributed paid orders',k.attributed_paid_orders],['Attributed revenue',money(k.attributed_revenue)],['Tracked API spend LKR',money(k.tracked_spend_lkr)],['Cost per inquiry',money(k.cost_per_inquiry)],['Cost per qualified opportunity',money(k.cost_per_qualified_opportunity)],['Cost per paid order',money(k.cost_per_sale)],['CRM ROAS',shown(k.roas)],['Unattributed revenue',money(k.unattributed_revenue)],['API accepted',k.accepted],['Events requiring attention',k.attention],['Inquiry cohort conversion %',shown(k.conversion_rate)]]){const card=node('div',label,'mi-kpi');card.append(node('strong',shown(value)));cards.append(card)}host.append(cards);
  const charts=node('div',undefined,'mi-charts');for(const [title,key]of [['Daily advertising expenditure USD','spend_usd'],['Daily advertising expenditure LKR','spend'],['Daily attributed sales revenue','revenue'],['Daily paid orders','paid_orders'],['ROAS trend','roas'],['Cost per paid order trend','cost_per_sale']])charts.append(chart(title,d.daily,key));
  charts.append(chart('Revenue versus expenditure LKR',d.daily,['revenue','spend']));charts.append(bars('Sales conversion funnel',[{name:'Captured API inquiries',value:k.inquiries},{name:'Qualified opportunities',value:k.qualified_opportunities},{name:'Attributed paid orders',value:k.attributed_paid_orders}]));
  charts.append(bars('Top advertisements by verified revenue',d.rankings?.revenue||[]),bars('Top CRM ROAS · adequate samples only',d.rankings?.roas||[]),bars('API versus non-API expenditure USD',(d.spend_by_channel||[]).map(v=>({name:v.channel,value:v.usd}))));host.append(charts);
 }
 if(tab==='campaign'){const sub=node('button',grouping==='campaign'?'Show ad sets':'Show campaigns');sub.onclick=()=>{grouping=grouping==='campaign'?'adset':'campaign';offset=0;load()};host.append(sub);for(const r of d.rows){const b=node('button','Advertisements: '+r.name);b.onclick=()=>{form.elements.campaign.value=r.campaign_id||r.id;tab='ad';offset=0;load()};host.append(b)}}
 const reportColumns=[['Campaign/ad','name'],['ID','id'],['Effective status','status'],['Destination','destination_channel'],['CRM coverage','crm_tracking'],['Spend USD','spend_usd'],['Spend LKR','spend'],['Impressions','impressions'],['Reach','reach'],['CTR %','ctr'],['CPC LKR','cpc'],['CPM LKR','cpm'],['CRM inquiries','inquiries'],['Qualified opportunities','opportunities'],['Pending','payment_pending'],['Paid orders','paid_orders'],['Revenue LKR','revenue'],['Cost per paid order','cost_per_sale'],['CRM ROAS','roas'],['Performance','performance']];host.append(table(d.rows,reportColumns.filter(([,key])=>form.elements.display_currency.value==='USD'?key!=='spend':form.elements.display_currency.value==='LKR'?key!=='spend_usd':true)));
 host.append(node('p','Tracking coverage: '+Object.entries(d.tracking_coverage||{}).map(([k,v])=>k+': '+v).join(' · ')));
 if(d.fx?.missing_dates.length)host.append(node('p','Missing historical FX dates: '+d.fx.missing_dates.join(', '),'mi-notice'));
 for(const warning of d.warnings)host.append(node('p',warning));
 state.textContent=(d.stale?'Stale or unavailable Meta cache. ':'Cached Meta statistics. ')+`CRM dates: ${d.period.crm_timezone}; Meta dates: ${d.period.meta_timezone||'Unavailable'}. Last sync: ${d.last_success||'Never'}`;
}
async function load(){
 form.style.display=tab==='settings'?'none':'';
 const token=++generation;state.textContent='Loading cached evidence…';const p=new URLSearchParams(new FormData(form));p.delete('preset');p.set('offset',offset);p.set('level',tab==='campaign'?grouping:'ad');
 const link=document.getElementById('mi-export');link.href=tab==='events'?'/api/meta-intelligence/events-export':'/api/meta-intelligence/export?'+p;link.hidden=tab==='settings';
 document.getElementById('mi-previous').disabled=offset===0;
 try{
  const d=await api(tab==='settings'?'settings':tab==='events'?'events?offset='+offset+'&q='+encodeURIComponent(form.elements.q?.value||''):'report?'+p);if(token!==generation)return;host.replaceChildren();
  if(tab==='settings'){await settingsView(d);await operationalSettings(d);if(token===generation)state.textContent=feedback||'Configuration review only. Saving does not activate live reporting.';return}
  if(tab==='events'){await eventView(d);state.textContent='API acceptance is separate from Events Manager verification and ad attribution.'}else reportView(d);
  document.getElementById('mi-page').textContent=`${d.total?offset+1:0}–${Math.min(offset+50,d.total||0)} of ${d.total||0}`;document.getElementById('mi-next').disabled=offset+50>=(d.total||0);
 }catch(error){if(token!==generation)return;host.replaceChildren(node('p','Report unavailable. Existing CRM workflows remain available.'));failure(error)}
}
for(const b of root.querySelectorAll('[data-tab]'))b.onclick=()=>{feedback='';tab=b.dataset.tab;offset=0;root.querySelectorAll('[data-tab]').forEach(n=>n.setAttribute('aria-selected',String(n===b)));load()};root.querySelector('[data-tab]').setAttribute('aria-selected','true');
form.onsubmit=e=>{e.preventDefault();offset=0;load()};
form.elements.preset.onchange=e=>{const now=new Date(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Colombo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())+'T12:00:00Z');let start=new Date(now),end=new Date(now);const value=e.target.value;if(value==='custom')return;if(value==='yesterday'){start.setUTCDate(start.getUTCDate()-1);end=new Date(start)}else if(value==='month')start.setUTCDate(1);else if(value==='lastmonth'){start.setUTCDate(1);start.setUTCMonth(start.getUTCMonth()-1);end=new Date(start);end.setUTCMonth(end.getUTCMonth()+1);end.setUTCDate(0)}else if(value!=='today')start.setUTCDate(start.getUTCDate()-Number(value)+1);form.elements.date_from.value=start.toISOString().slice(0,10);form.elements.date_to.value=end.toISOString().slice(0,10)};
document.getElementById('mi-previous').onclick=()=>{offset=Math.max(0,offset-50);load()};document.getElementById('mi-next').onclick=()=>{offset+=50;load()};cachedChoices();load();
})();
