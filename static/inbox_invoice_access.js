(() => {
 const root=document.getElementById('inbox');if(!root)return;
 const header=document.getElementById('chat-header-actions'),panel=document.getElementById('order');
 const links=[];for(const target of [header,panel]){if(!target)continue;const a=document.createElement('a');a.className='btn btn-secondary';a.textContent='Invoices';a.hidden=true;links.push({a,target});}
 function clear(){links.forEach(({a})=>{a.hidden=true;a.removeAttribute('href');});}
 root.addEventListener('inbox-conversation',clear);
 root.addEventListener('inbox-conversation-data',event=>{
  const id=Number(event.detail?.id);if(!id||Number(root.dataset.activeConversation)!==id){clear();return;}
  const orderLink=panel?.querySelector('a[href^="/crm/sales-orders/"]');const oid=orderLink?.getAttribute('href')?.match(/^\/crm\/sales-orders\/(\d+)$/)?.[1];
  links.forEach(({a,target})=>{a.href='/crm/invoices?conversation_id='+id+(oid?'&order_id='+oid:'');a.hidden=false;target.append(a);});
 });
})();
