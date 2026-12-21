(() => {
 'use strict';
 const root=document.getElementById('invoice-workspace');if(!root)return;
 const $=id=>document.getElementById(id);let state,policy,csrf='',proof='',previewKind='',blobURL='',busy=false;
 const order=Number(root.dataset.order)||null,conversation=Number(root.dataset.conversation)||null;
 const say=text=>{$('invoice-feedback').textContent=text;};
 async function api(path,body){
  const response=await fetch('/api/crm-invoices/'+path,{credentials:'same-origin',cache:'no-store',redirect:'error',...(body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(body)})});
  const data=await response.json().catch(()=>({}));if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Invoice request failed');return data;
 }
 function link(text,url){const a=document.createElement('a');a.className='invoice-link';a.textContent=text;a.href=url;a.target='_blank';a.rel='noopener';return a;}
 function button(text,handler){const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=()=>perform(handler);return b;}
 async function perform(action){if(busy)return;busy=true;try{await action();}catch(e){say(e.message);}finally{busy=false;}}
 function render(){
  $('invoice-actions').hidden=!order;$('invoice-generate').disabled=!state.permissions.generate;$('invoice-final').hidden=!state.final_enabled||!state.permissions.generate;$('invoice-final-preview').hidden=$('invoice-final').hidden;
  const history=$('invoice-history');history.replaceChildren();
  if(!state.invoices.length)history.textContent='No issued documents in this scope.';
  state.invoices.forEach(doc=>{
   const card=document.createElement('article');card.className='invoice-document';const title=document.createElement('strong');title.textContent=doc.number+' · revision '+doc.revision;
   const detail=document.createElement('small');detail.textContent=`${doc.kind==='PI'?'Proforma Invoice':'Final Invoice'} · ${doc.state} · ${doc.payment_status} · LKR ${doc.total} · Verified paid ${doc.paid} · Outstanding ${doc.outstanding}`;
   const status=document.createElement('small');status.textContent=`Storage: ${doc.storage_state} · Sending: ${doc.sending_state} · Delivery: ${doc.delivery_state} · ${new Date(doc.created_at).toLocaleString('en-LK',{timeZone:'Asia/Colombo'})}`;
   const actions=document.createElement('div');actions.className='invoice-actions';card.append(title,detail,status,actions);
   if(state.permissions.download&&doc.state==='ISSUED')actions.append(link('View PDF',`/api/crm-invoices/${doc.id}/pdf`),link('Download PDF',`/api/crm-invoices/${doc.id}/pdf?inline=false`));
   if(state.permissions.send&&doc.state==='ISSUED'){
    const send=button('Send Invoice via WhatsApp',async()=>{
     if(!confirm('I reviewed this exact PDF and confirm sending it to the purchaser’s WhatsApp conversation.'))return;
     const result=await api(doc.id+'/send',{reviewed:true,...(conversation?{conversation_id:conversation}:{}),language:'si'});say('Invoice sending status: '+result.state+'. Uncertain sends are never automatically replayed.');await refresh();
    });send.disabled=doc.sending_state!=='NOT_SENT';actions.append(send);
   }
   if(state.permissions.revise&&order)actions.append(button('Issue revised document',async()=>{
    const reason=prompt('Reason for this new immutable revision (at least five characters). The original PDF will remain available.');if(!reason)return;
    const revised=await api('orders/'+order+'/issue',{kind:doc.kind,revision_reason:reason});say('Revision '+revised.number+' generated: '+revised.state);await refresh();
   }));
   if(state.permissions.settings&&doc.storage_state==='FAILED')actions.append(button('Requeue reviewed storage failure',async()=>{if(confirm('I reviewed the storage configuration failure; create a fresh private upload attempt?')){await api(doc.id+'/archive-retry',{reviewed:true});await refresh();}}));
   history.append(card);
  });
 }
 async function jobsState(){
  const jobs=await api('jobs');$('invoice-jobs').replaceChildren();jobs.jobs.forEach(item=>{
   const box=document.createElement('article');box.className='invoice-document';const p=document.createElement('p');p.textContent=item.source_key+' · '+item.state+(item.failure?' · '+item.failure:'');box.append(p);
   if(['FAILED','WAITING_STORAGE','GENERATED'].includes(item.state))for(const [action,label]of [['retry','Retry reviewed processing'],['release_to_staff','Release paused checkout to staff']])box.append(button(label,async()=>{
    const reason=prompt('Factual review and recovery reason (at least five characters). No uncertain PDF will be resent.');if(!reason)return;
    const result=await api('jobs/recover',{source_key:item.source_key,action,reason});say('Checkout: '+result.state);await refresh();
   }));$('invoice-jobs').append(box);
  });
 }
 async function refresh(){state=await api('state'+(order?'?order_id='+order:conversation?'?conversation_id='+conversation:''));csrf=state.csrf_token;render();if(state.permissions.generate)await jobsState();}
 $('invoice-order-select').onsubmit=event=>{event.preventDefault();location.assign('/crm/invoices?order_id='+encodeURIComponent(new FormData(event.target).get('order_id')));};
 $('invoice-final-preview').onclick=()=>window.open('/api/crm-invoices/orders/'+order+'/preview.pdf?kind=INV','_blank','noopener');
 $('invoice-order-preview').onclick=()=>window.open('/api/crm-invoices/orders/'+order+'/preview.pdf','_blank','noopener');
 for(const [id,kind]of [['invoice-generate','PI'],['invoice-final','INV']])$(id).onclick=()=>perform(async()=>{const result=await api('orders/'+order+'/issue',{kind});say(result.number+' · '+result.state);await refresh();});
 const form=$('invoice-settings-form');
 async function settingsState(){
  policy=await api('settings');csrf=policy.csrf_token;
  Object.entries(policy.settings).forEach(([key,value])=>{const e=form?.elements[key];if(e){if(e.type==='checkbox')e.checked=value;else e.value=value??'';}});
  if(form)form.elements.confirm_bank_change.checked=false;
  $('invoice-settings-status').textContent=`Version ${policy.version} · Bank ${policy.settings.bank_verified?'VERIFIED':'NOT VERIFIED'} · Approved samples: ${Object.keys(policy.settings.approved_samples).join(', ')||'none'} · Automatic sending flag: ${policy.flags.CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED?'on':'off'}`;
  $('invoice-settings-audit').replaceChildren();policy.audit.forEach(item=>{const p=document.createElement('p');p.textContent=item.created_at+' · '+item.action+' · '+JSON.stringify(item.detail);$('invoice-settings-audit').append(p);});

 }
 if(form){
  form.onsubmit=event=>{event.preventDefault();perform(async()=>{
   const fields={version:policy.version};for(const [key,value]of new FormData(form))if(key!=='logo_file'&&key!=='automation_actor_id'&&key!=='confirm_bank_change'&&key!=='replace_bank_image')fields[key]=value;
   fields.confirm_bank_change=form.elements.confirm_bank_change.checked;fields.replace_bank_image=form.elements.replace_bank_image.checked;
   if(form.elements.automation_actor_id.value)fields.automation_actor_id=Number(form.elements.automation_actor_id.value);
   const file=form.elements.logo_file.files[0];if(file){if(file.size>1000000)throw Error('Logo must be under 1 MB');fields.logo_data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});}
   await api('settings',fields);proof='';say('Invoice settings saved. Bank changes require a new verification and PDF approval.');await settingsState();
  });};
  for(const [id,kind]of [['invoice-preview-pi','PI'],['invoice-preview-inv','INV']])$(id).onclick=()=>perform(async()=>{
   const response=await fetch('/api/crm-invoices/settings/preview.pdf?kind='+kind,{credentials:'same-origin',cache:'no-store'});if(!response.ok)throw Error('PDF preview failed');
   proof=response.headers.get('X-Invoice-Preview-Proof');previewKind=kind;if(blobURL)URL.revokeObjectURL(blobURL);blobURL=URL.createObjectURL(await response.blob());
   $('invoice-preview-link').href=blobURL;$('invoice-preview-link').hidden=false;$('invoice-preview-status').textContent=kind+' PDF generated. Open it and review every page before confirming below.';
   $('invoice-reviewed').checked=false;
  });
  for(const [id,bank]of [['invoice-bank-approve',true],['invoice-design-approve',false]])$(id).onclick=()=>perform(async()=>{
   if(!proof)throw Error('Generate and open a current PDF preview first.');
   await api('settings/approve',{version:policy.version,proof,bank,reviewed_pdf:$('invoice-reviewed').checked,beneficiary_verified:$('invoice-beneficiary').checked,account_verified:$('invoice-account').checked});
   say(bank?'Bank details verified.':'Owner approval recorded for '+previewKind+' PDF.');await settingsState();
  });
 }
 refresh().then(()=>form?settingsState():null).catch(e=>say(e.message));
})();
