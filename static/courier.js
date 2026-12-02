(()=>{'use strict';
const root=document.getElementById('courier');if(!root)return;
const $=id=>document.getElementById(id),oid=Number(root.dataset.order),base='/crm/courier/api';
const storage='courier-notification:'+root.dataset.user+':'+oid,drafts=new Map();
let context,slip=null,fid=null,resolved=false,newIntent=false,source='',draft={tracking:'',dirty:false,file:null,reviewToken:null},preview=null,busy=false,createAttempt=null,previewKey=null,initialized=false,objectURL=null,refreshSeq=0,staleSlip=false;
const node=(tag,value)=>{const e=document.createElement(tag);if(value!==undefined)e.textContent=value;return e};
const shipment=()=>context?.shipments.find(f=>f.id===fid),draftKey=()=>slip?'slip:'+slip.id+':'+slip.version:'shipment:'+(fid??'separate');
const token=()=>JSON.stringify([shipment()?.review,slip?.id,slip?.version,draft.tracking]);
const confirmed=()=>draft.reviewToken===token();
function conflict(){const t=shipment()?.tracking_number?.trim();return Boolean(t&&((slip&&slip.tracking.trim()!==t)||draft.tracking.trim()!==t))}
function invalidate(){preview=null;previewKey=null;$('courier-approved').checked=false}
function report(value,error=false){$('courier-state').textContent=value;$('courier-state').dataset.error=String(error)}
async function api(path,body,key,method='POST'){
 const response=await fetch(base+path,{credentials:'same-origin',cache:'no-store',...(body!==undefined?{method,headers:{'Content-Type':'application/json','X-CSRF-Token':root.dataset.csrf,'Idempotency-Key':key||crypto.randomUUID()},body:JSON.stringify(body)}:{})});
 if(response.redirected)throw Error('Please sign in again');const d=await response.json();if(!response.ok)throw Error(typeof d.detail==='string'?d.detail:'Courier action unavailable. Check the original request before retrying.');return d;
}
function review(){return {fulfillment_review:shipment()?.review||null,tracking_reviewed:conflict()&&confirmed()}}
function remember(){if(initialized)drafts.set(draftKey(),{...draft})}
function select(f,record=null,why='manual',forceNew=false){
 remember();fid=f;slip=record;resolved=true;source=why;staleSlip=false;invalidate();createAttempt=null;
 const matches=context.slips.filter(s=>s.fulfillment_id===fid);newIntent=forceNew||!matches.length;
 draft=drafts.get(draftKey())||{tracking:record?.tracking??shipment()?.tracking_number??'',dirty:false,file:null,reviewToken:null};render();
}
function selectShipment(f,why='manual',forceNew=false){
 const matches=context.slips.filter(s=>s.fulfillment_id===f);
 select(f,!forceNew&&matches.length===1?matches[0]:null,why,forceNew);
 if(!forceNew&&matches.length>1){newIntent=false;render()}
}
function controls(){
 for(const button of root.querySelectorAll('button'))button.disabled=busy;
 for(const input of root.querySelectorAll('input,select'))input.disabled=busy;
 const can=context?.can_manage,eligible=fid===null||Boolean(shipment()?.eligible),checked=!conflict()||confirmed(),ready=resolved&&eligible&&!staleSlip&&(slip||newIntent);
 $('courier-shipment').disabled=busy||!can;
 $('courier-save').disabled=busy||!can||!ready||!draft.tracking.trim()||!checked;
 $('courier-save').textContent=draft.file?'Save slip & photo':'Save slip / tracking';
 $('courier-preview').disabled=busy||!can||!ready||!slip?.image_id||draft.dirty||Boolean(draft.file)||!checked;
 $('courier-preview-check').disabled=busy||!preview;
 $('courier-send').disabled=busy||!can||!preview||preview.status!=='PREVIEWED'||!$('courier-approved').checked||!context?.sending_enabled;
 for(const b of root.querySelectorAll('[data-image-action]'))b.disabled=busy||!can||!slip?.image_id||Boolean(draft.file)||!ready||!checked;
 $('courier-dispatch').disabled=busy||!can||!slip||!checked||shipment()?.status!=='READY_TO_DISPATCH';
 if($('courier-shopify'))$('courier-shopify').disabled=busy||!can||!slip?.fulfillment_id||!checked;
 for(const id of ['courier-camera','courier-file','courier-tracking','courier-replace','courier-new'])$(id).disabled=busy||!can||!resolved||!eligible;
}
function image(){
 if(objectURL){URL.revokeObjectURL(objectURL);objectURL=null}
 const iid=slip?.image_id;
 $('courier-image-open').hidden=!iid&&!draft.file;$('courier-image-empty').hidden=Boolean(iid||draft.file);
 if(draft.file){objectURL=URL.createObjectURL(draft.file);$('courier-image').src=objectURL;$('courier-image-open').href=objectURL}
 else if(iid){$('courier-image').src=base+'/images/'+iid;$('courier-image-open').href=base+'/images/'+iid}
 else $('courier-image').removeAttribute('src');
 $('courier-photo-state').textContent=draft.file?'Photo retained locally. Review and explicitly Save to upload it privately; it is not stored yet.':iid?'Saved private courier image loaded.':'You may capture/select a photo now. It stays local until you explicitly save the slip.';
}
function indicators(){
 const f=shipment(),messages=[];
 if(source==='single')messages.push('Existing fulfillment automatically selected.');
 if(source==='explicit')messages.push('Explicit fulfillment selected.');
 if(!resolved)messages.push('Multiple shipments — selection required.');
 if(fid!==null&&!f)messages.push('Selected shipment is no longer available — refresh and choose the exact shipment.');
 if(f&&!f.eligible)messages.push(f.ineligible_reason+' — view only.');
 if(slip)messages.push('Existing courier slip loaded.');
 else if(resolved&&!newIntent)messages.push('Multiple existing slips — select the exact saved slip, or explicitly choose a new slip.');
 if(f?.tracking_number)messages.push('Tracking number retrieved from fulfillment: '+f.tracking_number+'.');
 else messages.push('Tracking number requires manual entry.');
 if(draft.dirty)messages.push('Unsaved manual tracking retained.');
 if(staleSlip)messages.push('Saved slip changed elsewhere. Your draft is retained; select the latest saved slip and review before saving.');
 $('courier-selection-state').textContent=messages.join(' ');
 $('courier-selected-shipment').textContent=f?'Selected shipment: '+f.reference+' · '+f.status.replaceAll('_',' ')+' · Revision '+f.version:'No existing fulfillment linked. Actual dispatch is not inferred from a slip or notification.';
 $('courier-fulfillment-tracking').textContent=f?'Fulfillment tracking: '+(f.tracking_number||'Not recorded')+' · Courier: '+(f.courier_company||'Prompt Xpress (default)')+' · Saved URL: '+(f.tracking_url||'Not recorded'):'';
 $('courier-conflict').hidden=!conflict();
 $('courier-conflict-text').textContent=conflict()?'Tracking information conflict — review required. Fulfillment: '+f.tracking_number+' · Saved slip: '+(slip?.tracking||'New slip')+' · Draft: '+draft.tracking+'. Neither stored record is automatically overwritten.':'';
 $('courier-conflict-reviewed').checked=confirmed();
 controls();
}
function render(){
 $('courier-shipment').replaceChildren(new Option('Choose a shipment…',''),new Option('Separate slip — no fulfillment selected','separate'),...context.shipments.map(f=>{const o=new Option(f.reference+' · '+f.status+(f.eligible?'':' · '+f.ineligible_reason),f.id);o.disabled=!f.eligible;return o}));
 $('courier-shipment').value=resolved?(fid===null?'separate':String(fid)):'';
 const matches=context.slips.filter(s=>s.fulfillment_id===fid);
 $('courier-existing').replaceChildren(new Option(matches.length&&!newIntent?'Choose a saved slip…':'New slip',''),...matches.map(s=>new Option(s.tracking+' · Saved '+s.created_at,s.id)));
 $('courier-existing').value=slip?.id||'';$('courier-tracking').value=draft.tracking;
 $('courier-company').value=shipment()?.courier_company||slip?.courier||'Prompt Xpress';
 $('courier-url').value=context.tracking_url;$('courier-track').href=context.tracking_url;
 image();indicators();
}
function history(){
 const box=$('courier-history');box.replaceChildren();
 for(const row of context.slips){
  const article=node('article'),button=node('button','Use this saved slip');button.className='secondary';button.onclick=()=>select(row.fulfillment_id,row,'saved');
  article.append(node('strong',row.courier+' · '+row.tracking),node('p','Shipment '+(row.fulfillment_id||'unlinked')+' · Saved '+row.created_at),button);
  for(const n of context.notifications.filter(n=>n.slip_id===row.id)){
   const check=node('button','Check original notification');check.className='secondary';check.onclick=()=>checkOriginal(n.id);
   article.append(node('p',n.method+' · '+n.status+' · Delivery: '+(n.delivery_status||'Not confirmed')+' · Staff '+n.actor_id+' · '+(n.sent_at||n.created_at)+' · Retry/resend count: '+n.retry_count+(n.reason?' · Reason: '+n.reason:'')+(n.error?' · '+n.error:'')),check);
  }box.append(article);
 }
 if(!context.slips.length)box.append(node('p','No saved courier slips for this exact order.'));
 $('courier-audit').replaceChildren(...context.audit.map(e=>node('p',e.at+' · Staff '+e.actor+' · '+e.action.replaceAll('_',' ')+' · '+(e.detail.before&&e.detail.after?'Tracking '+e.detail.before.tracking+' → '+e.detail.after.tracking+' · Revision '+e.detail.after.version:[e.detail.method,e.detail.status,e.detail.reason].filter(Boolean).join(' · ')))));
}
async function refresh(){
 remember();const n=++refreshSeq,first=!initialized,explicit=first&&root.dataset.fulfillment?'?fulfillment='+encodeURIComponent(root.dataset.fulfillment):'';
 const data=await api('/orders/'+oid+explicit);if(n!==refreshSeq)return;
 const previous=slip;context=data;root.dataset.csrf=data.csrf_token;
 const o=data.order;
 $('courier-order').replaceChildren(...[['Customer',o.customer],['WhatsApp',o.phone],['Order reference',o.reference],['Order status',o.status],['Dispatch status',o.dispatch_status],['Shopify order',o.shopify_order_id||'Not linked']].flatMap(([a,b])=>[node('dt',a),node('dd',b)]));
 $('courier-products').replaceChildren(...o.products.map(p=>node('li',p.name+' · '+p.variant+' × '+p.quantity)));
 $('courier-window').textContent=data.method==='NORMAL_IMAGE'?'24-hour service window: OPEN · Normal Image':'24-hour service window: CLOSED · Approved Utility Template required';
 $('courier-verification').textContent=data.verification.verified?'Meta account/template verified at '+data.verification.checked_at+' UTC. Rechecked before sending.':'Meta account/template not verified. Live sending remains blocked.';
 if(first){
  const selected=data.selection;fid=selected.fulfillment_id;resolved=selected.source!=='multiple';source=selected.source;
  if(resolved)selectShipment(fid,source);else render();initialized=true;
 }else{
  if(previous){const latest=data.slips.find(s=>s.id===previous.id);if(latest){if(latest.version!==previous.version&&(draft.dirty||draft.file))staleSlip=true;else slip=latest}}
  if(!slip&&!draft.dirty&&!draft.file)draft.tracking=shipment()?.tracking_number||'';
  render();
 }history();controls();
}
async function action(fn){
 if(busy)return;busy=true;controls();report('Processing courier action…');
 try{await fn()}catch(e){report(e.message,true);if($('courier-preview-dialog').open){$('courier-send-state').textContent=e.message;$('courier-send-state').dataset.error='true'}}
 finally{busy=false;controls()}
}
$('courier-shipment').onchange=()=>{const v=$('courier-shipment').value;if(v)selectShipment(v==='separate'?null:Number(v));};
$('courier-existing').onchange=()=>{const selected=context.slips.find(s=>s.id===$('courier-existing').value);if(selected)select(selected.fulfillment_id,selected,'saved');else if(newIntent)selectShipment(fid,'manual',true)};
$('courier-new').onclick=()=>selectShipment(fid,'manual',true);
$('courier-tracking').oninput=()=>{draft.tracking=$('courier-tracking').value;draft.dirty=true;draft.reviewToken=null;createAttempt=null;invalidate();remember();indicators()};
$('courier-conflict-reviewed').onchange=()=>{draft.reviewToken=$('courier-conflict-reviewed').checked?token():null;invalidate();remember();controls()};
async function uploadPhoto(){
 const file=draft.file;if(!file||!slip)return;
 const response=await fetch(base+'/slips/'+slip.id+'/image?version='+slip.version,{method:'PUT',credentials:'same-origin',headers:{'Content-Type':file.type,'X-CSRF-Token':root.dataset.csrf,'Idempotency-Key':crypto.randomUUID(),'X-Courier-Fulfillment-Review':JSON.stringify(review().fulfillment_review),'X-Courier-Tracking-Reviewed':String(review().tracking_reviewed)},body:file});
 const d=await response.json();if(!response.ok)throw Error(d.detail||'Image upload unavailable. The photo is retained locally.');
 slip=d;draft.file=null;draft.dirty=false;draft.tracking=d.tracking;
}
$('courier-save').onclick=()=>action(async()=>{
 if(!resolved||(!slip&&!newIntent))throw Error('Choose the exact shipment and saved slip before saving.');
 if(conflict()&&!confirmed())throw Error('Review both tracking values before saving.');
 if(slip)slip=await api('/slips/'+slip.id+'/tracking',{version:slip.version,tracking:draft.tracking,...review()});
 else{
  const body={tracking:draft.tracking,fulfillment_id:fid,...review()};createAttempt||={key:crypto.randomUUID(),body};
  slip=await api('/orders/'+oid+'/slips',createAttempt.body,createAttempt.key);createAttempt=null;
 }
 draft.tracking=slip.tracking;draft.dirty=false;
 // The saved-slip identity/revision changed; retain explicit conflict review for
 // this same user action only, while the server rechecks the current fingerprint.
 if(conflict())draft.reviewToken=token();
 const hadPhoto=Boolean(draft.file);await uploadPhoto();invalidate();await refresh();
 report(hadPhoto?'Private slip image saved. Check printed details are readable. Nothing sent.':'Courier slip saved. No notification sent and dispatch status unchanged.');
});
for(const id of ['courier-camera','courier-file'])$(id).onchange=()=>{
 const file=$(id).files[0];if(!file)return;
 draft.file=file;$(id).value='';invalidate();remember();image();controls();report('Photo retained locally. Review tracking and Save slip & photo when ready. Nothing uploaded or sent.');
};
for(const button of root.querySelectorAll('[data-image-action]'))button.onclick=()=>action(async()=>{
 slip=await api('/slips/'+slip.id+'/image',{version:slip.version,action:button.dataset.imageAction,...review()});invalidate();await refresh();report('Image updated. Review again before sending.');
});
$('courier-replace').onclick=()=>$('courier-file').click();
$('courier-copy').onclick=()=>action(async()=>{await navigator.clipboard.writeText(draft.tracking);report('Tracking number copied.')});
function showPreview(value){
 preview=value;const s=value.snapshot,utility=value.method==='UTILITY_TEMPLATE';
 $('courier-preview-recipient').textContent='To: '+s.name+' · '+s.recipient+' · Order '+s.reference+' · Tracking '+s.tracking+' · Courier: '+s.courier;
 $('courier-preview-method').textContent='Method: '+value.method+(utility?' · '+context.template:'');
 $('courier-preview-image').src=base+'/images/'+s.image_id;$('courier-preview-enlarge').href=base+'/images/'+s.image_id;
 $('courier-preview-text').textContent=utility?(s.template_body||'Approved template verification required').replace(/\{\{\s*1\s*\}\}/g,s.reference).replace(/\{\{\s*2\s*\}\}/g,s.tracking):s.caption;
 $('courier-preview-footer').hidden=!utility;$('courier-preview-track').hidden=!utility;$('courier-preview-track').href=s.url;
 $('courier-preview-care').textContent='Customer-care contact: '+context.care_phone;
 $('courier-preview-charge').textContent=utility?'Meta Utility template messaging charges may apply. No billing amount is inferred.':'Normal image inside the customer-service window; billing is not inferred.';
 $('courier-approved').checked=false;$('courier-send-state').dataset.error='false';$('courier-send-state').textContent=value.status+' · '+(value.delivery_status||'Delivery not confirmed')+(value.error?' · '+value.error:'');
 if(!$('courier-preview-dialog').open)$('courier-preview-dialog').showModal();controls();
}
$('courier-preview').onclick=()=>action(async()=>{
 if(draft.dirty||draft.file)throw Error('Save your tracking/photo changes before previewing.');
 previewKey||=crypto.randomUUID();const d=await api('/slips/'+slip.id+'/preview',{version:slip.version,resend:$('courier-resend').checked,reason:$('courier-reason').value,...review()},previewKey);previewKey=null;showPreview(d);
});
$('courier-preview-check').onclick=()=>{if(preview)checkOriginal(preview.id)};
$('courier-approved').onchange=controls;$('courier-preview-close').onclick=()=>$('courier-preview-dialog').close();
$('courier-send').onclick=()=>action(async()=>{
 if(!preview||!$('courier-approved').checked)return;
 sessionStorage.setItem(storage,preview.id);$('courier-send-state').textContent='Submitting once. Check the original request if the connection is interrupted.';
 const d=await api('/notifications/'+preview.id+'/send',{approved:true});preview=d;
 $('courier-send-state').textContent=d.status+' · '+(d.delivery_status||'Delivery not confirmed')+(d.error?' · '+d.error:'')+'. No automatic retry.';
 await refresh();preview=d;report(d.status==='SUBMITTED'?'Notification submitted to Meta. Delivery/read status is separate.':d.status+' · '+(d.error||'Check original notification before another action.'),d.status!=='SUBMITTED');
});
async function checkOriginal(id){await action(async()=>{showPreview(await api('/notifications/'+id));report('Original notification: '+preview.status+'. No message sent by this status check.')})}
$('courier-refresh').onclick=()=>action(async()=>{await refresh();report('History refreshed. Unsaved tracking and locally retained photos were preserved. Nothing sent.')});
$('courier-dispatch').onclick=()=>action(async()=>{
 const f=shipment();if(!confirm('Record that this exact shipment has actually been handed to the courier? This does not send WhatsApp.'))return;
 await api('/slips/'+slip.id+'/dispatch',{version:f.version,confirmation:'RECORD ACTUAL DISPATCH'});await refresh();report('Actual dispatch recorded through existing fulfillment controls. No notification sent.');
});
if($('courier-shopify'))$('courier-shopify').onclick=()=>action(async()=>{
 const f=shipment();if(!confirm('Prepare the reviewed tracking in the existing fulfillment preflight? This copies local tracking but does not create a Shopify fulfillment or notify the customer.'))return;
 const d=await api('/slips/'+slip.id+'/shopify-prepare',{version:slip.version,fulfillment_version:f.version,confirmation:'PREPARE TRACKING ONLY'});report(d.message||d.status);
});
(async()=>{try{await refresh();const id=sessionStorage.getItem(storage);if(id)showPreview(await api('/notifications/'+id));report('Verify this order, shipment and recipient. No automatic sends.')}catch(e){report(e.message,true)}finally{controls()}})();
window.addEventListener('pagehide',()=>{if(objectURL)URL.revokeObjectURL(objectURL)});
})();
