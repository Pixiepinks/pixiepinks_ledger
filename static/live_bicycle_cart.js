(()=>{"use strict";
const root=document.getElementById("inbox"),panel=document.getElementById("live-bicycle-cart");
if(!root||!panel)return;
const $=id=>document.getElementById(id), dialog=$("live-cart-dialog"), confirmBtn=$("live-cart-confirm");
let cid=null,value=null,preview=null,action=null,busy=false,signature="";
const labels={BROWSING:"Browsing",AWAITING_GREASING:"Waiting for greasing choice",AWAITING_SELECTION_CONFIRMATION:"Waiting for earlier bicycle confirmation",CHECKOUT_PENDING:"Checkout pending",CHECKOUT_IN_PROGRESS:"Checkout in progress",ORDER_CONFIRMED:"Order confirmed",COMPLETE:"Completed",PAUSED:"Paused · staff assistance",STOPPED:"Stopped",UNCERTAIN:"Delivery needs review",WINDOW_CLOSED:"Reply window closed",UPDATING:"Updating cart",SUMMARY_QUEUED:"Cart summary queued",SUMMARY_SENT:"Waiting for summary reply",REVIEW_REQUIRED:"Cart requires review"};
const money=n=>{const s=String(n??"");return /^\d+(\.\d{1,2})?$/.test(s)?"Rs. "+Number(s).toLocaleString("en-LK",{minimumFractionDigits:2,maximumFractionDigits:2}):"—";};
const node=(tag,value,cls)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(value!==undefined)el.textContent=String(value);return el;};
const same=(a,b)=>a&&b&&a.run_id===b.run_id&&a.cart_version===b.cart_version&&a.run_version===b.run_version&&a.digest===b.digest;
const imageUrl=url=>{try{const u=new URL(url);return u.protocol==="https:"&&(u.hostname==="cdn.shopify.com"||u.hostname.endsWith(".myshopify.com"))&&!u.username&&!u.password&&!u.port?u.href:null;}catch(_){return null;}};
function photo(item){
 const box=node("div",undefined,"live-cart-photo"),safe=imageUrl(item.image);
 if(safe){const img=new Image();img.alt=item.title;img.loading="lazy";img.referrerPolicy="no-referrer";img.src=safe;img.onerror=()=>{img.remove();box.textContent="Photo unavailable";};box.append(img);}else box.textContent="Photo unavailable";
 return box;
}
function line(item,full=false){
 const row=node("article",undefined,"live-cart-line"),copy=node("div");row.append(photo(item),copy);
 copy.append(node("strong",item.title));
 const variant=item.variant&&item.variant!=="Default Title"?item.variant:"";
 if(variant||item.size)copy.append(node("span",[variant,item.size].filter(Boolean).join(" · ")));
 if(item.qty)copy.append(node("span","Qty: "+item.qty+" × "+money(item.price)));
 if(Object.hasOwn(item,"greasing_total"))copy.append(node("span","Greasing: "+money(item.greasing_total)));
 if(full&&item.age)copy.append(node("span",[item.gender,item.age].filter(Boolean).join(" · ")));
 if(item.line_total)copy.append(node("strong",money(item.line_total),"live-cart-line-total"));
 return row;
}
function total(cart){
 const box=node("div",undefined,"live-cart-totals");
 for(const [label,amount] of [["Bicycles",cart.subtotal],["Greasing",cart.greasing_total],["Total",cart.total]]){
  const r=node("div");r.append(node("span",label),node("strong",money(amount)));box.append(r);
 }
 return box;
}
function pending(cart){
 const box=node("div",undefined,"live-cart-pending-inner");
 box.append(node("strong",cart.pending.editing?"Greasing change pending":"Selection pending greasing"),line(cart.pending));
 box.append(node("small",(cart.pending.editing?"Current total stays until greasing change is confirmed. ":"Not added to the total yet. ")+"Greasing option: "+money(cart.pending.greasing_possible)));
 return box;
}
function rerender(){
 panel.hidden=!value;if(!value)return;
 const next=JSON.stringify(value);
 if(next===signature)return;signature=next;
 $("live-cart-state").textContent=labels[value.status]||value.status;
 $("live-cart-state").dataset.state=value.status;
 $("live-cart-preferences").textContent=(value.preferences||[]).join(" · ");
 $("live-cart-items").replaceChildren(...(value.items?.length?value.items.map(i=>line(i)):[node("p","No bicycles added yet.")]));
 $("live-cart-pending").hidden=!value.pending;$("live-cart-pending").replaceChildren(...(value.pending?[pending(value)]:[]));
 $("live-cart-total").replaceChildren(total(value));
 $("live-cart-updated").textContent=value.updated_at?"Updated "+new Date(value.updated_at).toLocaleString("en-GB",{timeZone:"Asia/Colombo",hour12:true,day:"numeric",month:"short",hour:"numeric",minute:"2-digit"}):"";
 $("live-cart-summary").disabled=!value.can_send||busy;
 $("live-cart-assist").disabled=!value.can_assist||busy;
 $("live-cart-reason").textContent=value.send_reason||"Saved quote · stock and price checked at checkout.";
}
function clear(){cid=null;value=null;signature="";panel.hidden=true;$("live-cart-items").replaceChildren();$("live-cart-pending").replaceChildren();$("live-cart-total").replaceChildren();if(dialog.open)dialog.close();preview=null;action=null;}
root.addEventListener("inbox-conversation",e=>{const id=Number(e.detail.id)||null;if(id!==cid){clear();cid=id;}});
root.addEventListener("inbox-conversation-data",e=>{
 const id=Number(e.detail.id)||null;if(id!==cid){clear();cid=id;}
 value=e.detail.live_bicycle_cart||null;rerender();
 if(dialog.open&&action&&(!same(preview,value)|| (action==="summary"&&!value?.can_send)||(action==="assistance"&&!value?.can_assist))){
   confirmBtn.disabled=true;$("live-cart-dialog-feedback").textContent="Customer cart or flow changed. Close and review the latest cart.";
 }
});
function open(kind){
 if(!cid||!value||busy)return;
 if(kind==="summary"&&!value.can_send||kind==="assistance"&&!value.can_assist)return;
 preview=structuredClone(value);action=kind==="view"?null:kind;confirmBtn.disabled=false;confirmBtn.hidden=!action;
 $("live-cart-dialog-feedback").textContent="";
 const content=$("live-cart-dialog-content");content.replaceChildren();
 $("live-cart-dialog-title").textContent=kind==="summary"?"Preview cart summary":kind==="assistance"?"Request staff assistance":"Live customer cart";
 $("live-cart-dialog-note").textContent=kind==="summary"?"Review exactly what the customer will receive. Sending replaces the current browsing menu; it will not create an order.":kind==="assistance"?"Pause automated questions and notify staff. The cart and delivery details stay saved. No customer message is sent.":"Current saved cart, not a confirmed order.";
 confirmBtn.textContent=kind==="assistance"?"Confirm staff assistance":"Confirm and send";
 if(kind==="summary"){
  for(const entry of preview.preview.photos){const part=node("div",undefined,"live-cart-message-preview");part.append(photo(entry.card),node("pre",entry.body));content.append(part);}
  content.append(node("pre",preview.preview.body,"live-cart-prompt-preview"));
  for(const row of preview.preview.rows)content.append(node("div",row[1],"live-cart-option-preview"));
 }else{
  for(const item of preview.items||[])content.append(line(item,true));
  if(preview.pending)content.append(pending(preview));
  content.append(total(preview));
 }
 dialog.showModal();
}
$("live-cart-view").onclick=()=>open("view");
$("live-cart-summary").onclick=()=>open("summary");
$("live-cart-assist").onclick=()=>open("assistance");
$("live-cart-dismiss").onclick=()=>{if(!busy)dialog.close();};
dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault();});
confirmBtn.onclick=async()=>{
 if(!action||busy||!same(preview,value))return;
 const id=cid,kind=action,cart=preview;busy=true;confirmBtn.disabled=true;$("live-cart-dismiss").disabled=true;
 try{
  const response=await fetch("/crm/whatsapp/api/conversations/"+id+"/live-bicycle-cart",{method:"POST",credentials:"same-origin",
   headers:{"Content-Type":"application/json","X-CSRF-Token":root.dataset.assignmentCsrf},body:JSON.stringify({action:kind,run_id:cart.run_id,run_version:cart.run_version,cart_version:cart.cart_version,digest:cart.digest})});
  const result=await response.json();
  if(cid!==id)return;
  if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:"Cart action unavailable");
  $("live-cart-dialog-feedback").textContent=kind==="summary"?"Summary queued. WhatsApp delivery is tracked in the conversation.":"Automated questions paused. Staff assistance requested.";
  action=null;confirmBtn.hidden=true;
  root.dispatchEvent(new CustomEvent("inbox-bicycle-cart-updated",{detail:{id}}));
 }catch(error){
  if(cid===id){$("live-cart-dialog-feedback").textContent=error.message+" Refresh and review before trying again.";root.dispatchEvent(new CustomEvent("inbox-bicycle-cart-updated",{detail:{id}}));}
 }finally{busy=false;$("live-cart-dismiss").disabled=false;signature="";rerender();}
};
})();
