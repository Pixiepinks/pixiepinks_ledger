/* Server-owned eligibility and prices; no phone-based customer association. */
(() => {'use strict';
async function request(path,data,key){
 const headers={};
 try{
  if(data){const csrf=await fetch('/api/sales-orders/csrf',{credentials:'same-origin',cache:'no-store'});if(!csrf.ok||csrf.redirected)throw Error('CRM authorization unavailable (HTTP '+csrf.status+').');headers['X-CSRF-Token']=(await csrf.json()).csrf_token;headers['Content-Type']='application/json';if(key)headers['Idempotency-Key']=key;}
  const response=await fetch(path,{credentials:'same-origin',cache:'no-store',...(data?{method:'POST',headers,body:JSON.stringify(data)}:{})});
  if(response.redirected)throw Error('Session or route redirected. Sign in again and retry.');
  if(!response.ok){const result=await response.json().catch(()=>({}));throw Error('Customer request failed (HTTP '+response.status+'). '+(typeof result.detail==='string'?result.detail:'Retry or ask an administrator to check access.'));}
  try{return await response.json();}catch(_){throw Error('Customer response was not valid JSON. Retry or ask an administrator to check routing.');}
 }catch(error){if(error instanceof TypeError)throw Error('Customer request could not reach the server (network failure). Retry; no absence of a customer was established.');throw error;}
}
function countryName(code){if(code==='LK')return 'Sri Lanka';try{return new Intl.DisplayNames(['en'],{type:'region'}).of(code);}catch(_){return code;}}
function localTime(value){if(!value)return '';try{return new Intl.DateTimeFormat('en-GB',{day:'2-digit',month:'short',year:'numeric',hour:'numeric',minute:'2-digit',hour12:true,timeZone:'Asia/Colombo'}).format(new Date(/(?:Z|[+-]\d\d:\d\d)$/.test(value)?value:value+'Z')).replace(/\b(am|pm)\b/g,v=>v.toUpperCase());}catch(_){return 'Unavailable';}}
function displayMoney(value){if(value===null||value===undefined||!/^[-]?\d+(?:\.\d{1,2})?$/.test(String(value)))return '—';const [whole,fraction='']=String(value).split('.');return 'Rs. '+whole.replace(/\B(?=(\d{3})+(?!\d))/g,',')+'.'+fraction.padEnd(2,'0');}
function summary(target,value){target.replaceChildren();const label=document.createElement('strong');label.textContent=value.status==='ACTIVE'&&value.membership_id?'Loyalty Member':value.status==='SUSPENDED'?'Loyalty membership suspended':'Not Yet Eligible';const info=document.createElement('p');info.textContent=(value.membership_id||'Registered customer · membership pending first qualifying completed purchase')+' · '+value.qualifying_count+' qualifying purchases · LKR '+value.lifetime_net+' lifetime net · '+displayMoney(value.lifetime_savings)+' recorded loyalty savings'+(value.activated_at?' · Member since '+localTime(value.activated_at):'');if(target.id==='order-loyalty-status')info.textContent=(value.membership_id||'Membership pending first qualifying purchase')+' · '+value.qualifying_count+' qualifying purchases';target.append(label,info);if(value.recalculation_status){const pending=document.createElement('small');pending.textContent='Local loyalty ledger refresh: '+value.recalculation_status;target.append(pending);}if(value.can_view_member&&value.member_id){const link=document.createElement('a');link.href='/crm/loyalty/members/'+value.member_id;link.textContent='View membership';target.append(link);}}
window.createCRMLoyalty=getPayload=>{const search=document.getElementById('order-loyalty-search'),select=document.getElementById('order-loyalty-customer'),status=document.getElementById('order-loyalty-status');if(!select)return null;let generation=0,searchGeneration=0,formVersion=0,timer=null,searchTimer=null;
async function reprice(){const seq=++generation,value=getPayload();status.textContent='';if(!value.customer_id)return;try{const member=await request('/api/sales-orders/loyalty/customers/'+value.customer_id);if(seq!==generation)return;summary(status,member);if(!value.lines.length)return;const loading=document.createElement('p');loading.textContent='Checking authoritative CRM loyalty pricing…';status.append(loading);const quote=await request('/api/sales-orders/loyalty/quote',value);if(seq!==generation)return;loading.remove();const result=document.createElement('p');result.textContent='Server quote: '+displayMoney(quote.totals.grand_total)+' · Loyalty savings '+displayMoney(quote.loyalty_savings)+' · '+quote.eligibility_reason;status.append(result);const list=document.createElement('ul');quote.lines.forEach(l=>{const li=document.createElement('li');li.textContent='Regular '+displayMoney(l.regular_unit_price)+' → '+displayMoney(l.loyalty_unit_price)+' · '+l.pricing_method+' · Saving '+displayMoney(l.loyalty_saving)+' · '+l.reason;list.append(li);});status.append(list);const totals=document.getElementById('order-preview-totals');totals.replaceChildren();for(const [label,key]of[['Subtotal','subtotal'],['Discounts','discount_total'],['Shipping','shipping_total'],['Service charge','service_total'],['Tax','tax_total'],['Grand total','grand_total']]){const row=document.createElement('span'),name=document.createElement('span'),amount=document.createElement('b');name.textContent=label;amount.textContent=displayMoney(quote.totals[key]);if(key==='grand_total')row.className='grand';row.append(name,amount);totals.append(row);}}catch(error){if(seq===generation)status.textContent=error.message+' — revalidation is required before saving.';}}
const lookupStatus=document.getElementById('order-lookup-status'),retry=document.getElementById('order-lookup-retry'),newCustomer=document.getElementById('order-new-customer'),existing=document.getElementById('order-existing-customer'),confirmIdentity=document.getElementById('order-identity-confirm'),register=document.getElementById('order-register-customer'),registrationFeedback=document.getElementById('order-registration-feedback'),country=document.getElementById('order-customer-country');
const attached=document.getElementById('order-customer-confirmed');
let lookupState='loading',lookupPhone=null,registrationKey=null,registrationFingerprint=null;
function state(kind,message){lookupState=kind;lookupStatus.dataset.state=kind;lookupStatus.textContent=message;retry.hidden=kind!=='error';newCustomer.hidden=kind!=='empty';register.disabled=kind!=='empty'||!confirmIdentity.checked;document.getElementById('order-loyalty').setAttribute('aria-busy',String(kind==='loading'));}
function clearSelection(){select.value='';attached.value='';generation++;status.textContent='';confirmIdentity.checked=false;register.disabled=true;registrationFeedback.textContent='';}
async function lookup(){
 const seq=++searchGeneration,version=formVersion,q=search.value.trim();state('loading','Checking existing customer records…');existing.hidden=true;newCustomer.hidden=true;lookupPhone=null;
 try{
  const result=await request('/api/customer-registration/search?channel=CRM&q='+encodeURIComponent(q));
  if(seq!==searchGeneration||version!==formVersion)return;
  const current=select.value,chosen=select.selectedOptions[0]?.text;select.replaceChildren(new Option('No customer selected',''));
  for(const row of result.rows)select.add(new Option(row.name+' · '+(row.phone||'Mobile unavailable')+' · '+(row.membership_id||'No membership')+' · '+row.membership_status+' · '+row.qualifying_purchases+' qualifying',String(row.id)));
  if(attached.value&&![...select.options].some(o=>o.value===attached.value))select.add(new Option(chosen,attached.value));select.value=attached.value||(result.rows.length===1&&!result.identity_conflict?String(result.rows[0].id):'');
  existing.hidden=!result.rows.length&&!current;
  const phone=document.getElementById('order-phone');lookupPhone=result.normalized_mobile;
  if(result.normalized_mobile&&q===phone.value.trim()){
   phone.value=result.normalized_mobile;
   country.textContent=result.country?'Telephone country: '+countryName(result.country)+' (numbering region, not physical location)':'Telephone country unavailable for this number';
  }
  if(result.identity_conflict)state('ambiguous','Multiple customer identities share this mobile. Explicit selection or administrator review required; no automatic merge.');
  else if(result.rows.length)state('matched',attached.value?'Customer attached to this draft.':result.rows.length===1?'One customer suggested — confirm to attach; suggestion is not an association.':'Choose the verified purchaser, then confirm to attach.');
  else if(result.normalized_mobile&&phone.value===result.normalized_mobile)state('empty','No matching customer found. Confirm the purchaser before registration.');
  else state('no-match','No matching customer. Enter a complete purchaser mobile above to check registration.');
 }catch(error){if(seq!==searchGeneration||version!==formVersion)return;state('error',error.message);country.textContent='Telephone country check unavailable — retry lookup; no location is inferred.';}
}
select.onchange=()=>{attached.value='';generation++;status.textContent='Suggestion changed. Confirm & attach customer before saving.';registrationFeedback.textContent='Not attached until confirmed.';};
document.getElementById('order-select-customer').onclick=async()=>{
 if(!select.value){status.textContent='Choose the verified customer first.';return;}
 const chosen=select.value,version=formVersion;attached.value='';generation++;
 try{const c=await request('/api/customer-registration/profile/'+chosen+'?channel=CRM');if(select.value!==chosen||version!==formVersion)return;
 document.getElementById('order-customer-name').value=c.name;document.getElementById('order-phone').value=c.phone||'';attached.value=String(c.id);
 if(c.country)country.textContent='Telephone country: '+countryName(c.country)+' (numbering region, not physical location)';
 registrationFeedback.textContent='Customer selected and confirmed. Association is persisted when the draft is saved.';reprice();
 }catch(error){if(version===formVersion){attached.value='';status.textContent=error.message;}}
};
search.oninput=()=>{clearTimeout(searchTimer);searchGeneration++;state('loading','Checking customer…');searchTimer=setTimeout(lookup,250);};retry.onclick=lookup;
document.getElementById('order-phone').addEventListener('input',()=>{clearSelection();search.value=document.getElementById('order-phone').value;country.textContent='Checking telephone country…';search.oninput();});
document.getElementById('order-customer-name').addEventListener('input',()=>{attached.value='';generation++;status.textContent='Purchaser name changed — confirm the intended customer again.';confirmIdentity.checked=false;register.disabled=true;});
confirmIdentity.onchange=()=>{register.disabled=lookupState!=='empty'||!confirmIdentity.checked;};
register.onclick=async()=>{
 if(lookupState!=='empty'||!confirmIdentity.checked)return;
 register.disabled=true;const version=formVersion;
 try{
  const data={channel:'CRM',name:document.getElementById('order-customer-name').value,phone:document.getElementById('order-phone').value},fp=JSON.stringify(data);
  if(data.phone!==lookupPhone)throw Error('Purchaser mobile changed; retry customer lookup before registering.');
  if(fp!==registrationFingerprint){registrationFingerprint=fp;registrationKey=crypto.randomUUID();}
  const result=await request('/api/customer-registration/register',data,registrationKey),c=result.customer;document.getElementById('inbox')?.dispatchEvent(new CustomEvent('inbox-customer-invalidated',{detail:{id:Number(document.getElementById('inbox').dataset.activeConversation)}}));
  if(version!==formVersion||data.name!==document.getElementById('order-customer-name').value||data.phone!==document.getElementById('order-phone').value)throw Error('Customer registered, but order details changed. Search and explicitly select the profile for the intended order.');
  select.add(new Option(c.name+' · '+c.phone+' · ID '+c.id,String(c.id)));select.value=String(c.id);attached.value=String(c.id);document.getElementById('order-unidentified').checked=false;existing.hidden=false;state('matched','Registered customer selected.');
  document.getElementById('order-customer-name').value=c.name;document.getElementById('order-phone').value=c.phone;if(c.country)country.textContent='Telephone country: '+countryName(c.country)+' (numbering region, not physical location)';reprice();registrationFeedback.textContent='Customer registered and selected. Membership awaits a qualifying completed purchase. No marketing consent granted.';
 }catch(error){if(version===formVersion)registrationFeedback.textContent=error.message;else status.textContent=error.message;}finally{register.disabled=lookupState!=='empty'||!confirmIdentity.checked;}
};
return {schedule(){generation++;clearTimeout(timer);if(select.value){status.textContent='Updating server quote…';timer=setTimeout(reprice,300);}},reset(order){attached.value=order?.customer_id?String(order.customer_id):'';formVersion++;generation++;searchGeneration++;clearTimeout(timer);clearTimeout(searchTimer);search.value=order?.whatsapp_phone||document.getElementById('order-phone').value||'';select.replaceChildren(new Option('No customer selected',''));if(order?.customer_id){select.add(new Option(order.customer_name+' · ID '+order.customer_id,String(order.customer_id)));select.value=String(order.customer_id);}status.textContent='';registrationFeedback.textContent='';confirmIdentity.checked=false;document.getElementById('order-unidentified-reason').value=order?.unidentified_reason||'';document.getElementById('order-unidentified').checked=!!order?.unidentified_reason;document.getElementById('order-advanced-identity').open=!!order?.unidentified_reason;document.getElementById('order-customer-search').open=false;lookup();}};};
const detail=document.getElementById('loyalty-customer-summary');if(detail?.dataset.customerId)request('/api/sales-orders/loyalty/customers/'+detail.dataset.customerId).then(value=>summary(detail,value)).catch(()=>detail.querySelector('.loyalty-summary-content').textContent='Membership information unavailable');
})();
