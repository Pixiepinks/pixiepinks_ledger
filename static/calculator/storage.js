/* Only arithmetic history and panel preferences persist. Product labels/drafts never do. */
(function(root){'use strict';const E=typeof module!=='undefined'&&module.exports?require('./engine.js'):root.PixieCalculator;
class LocalStore{
 constructor(storage,user){this.storage=storage;this.user=String(user);if(!/^\d+$/.test(this.user))throw Error('Authenticated staff identity required');this.key='pixiepinks-calculator:v1:'+this.user}
 read(){try{const v=JSON.parse(this.storage.getItem(this.key)||'{}');return {history:Array.isArray(v.history)?v.history.filter(x=>this.safe(x)).slice(-50):[],mode:['standard','sales'].includes(v.mode)?v.mode:'standard',position:v.position&&Number.isFinite(v.position.x)&&Number.isFinite(v.position.y)?{x:v.position.x,y:v.position.y}:null}}catch(_){return {history:[],mode:'standard',position:null}}}
 safe(entry){try{return entry&&Object.keys(entry).every(k=>['mode','expression','result','at','snapshot'].includes(k))&&['standard','sales'].includes(entry.mode)&&typeof entry.expression==='string'&&entry.expression.length<=200&&/^[\d,.+−×÷*/%() =\-]+$/.test(entry.expression)&&typeof entry.result==='string'&&E.text(E.decimal(entry.result))===entry.result&&typeof entry.at==='string'&&/^\d{4}-\d{2}-\d{2}T[\d:.]+Z$/.test(entry.at)&&Number.isFinite(Date.parse(entry.at))&&(!entry.snapshot||this.safeSnapshot(entry.snapshot))}catch(_){return false}}
 safeSnapshot(s){if(!s||!['en','si','ta'].includes(s.language)||typeof s.freeDelivery!=='boolean'||!Array.isArray(s.lines)||s.lines.length>50)return false;const allowed=['price','quantity','discount','discountType'];if(s.lines.some(l=>Object.keys(l).some(k=>!allowed.includes(k))))return false;try{E.sales(s);return Object.keys(s).every(k=>['lines','discount','discountType','delivery','freeDelivery','advance','language'].includes(k))}catch(_){return false}}
 save(value){try{this.storage.setItem(this.key,JSON.stringify(value));return true}catch(_){return false}}
 preferences(mode,position){const v=this.read();return this.save({...v,mode,position})}
 add(entry){if(!this.safe(entry))throw Error('History contains unsupported data');const v=this.read();v.history.push(entry);v.history=v.history.slice(-50);return this.save(v)}
 clear(){const v=this.read();v.history=[];return this.save(v)}
}
function salesSnapshot(state){return {lines:state.lines.map(l=>({price:l.price,quantity:l.quantity,discount:l.discount,discountType:l.discountType})),discount:state.discount,discountType:state.discountType,delivery:state.delivery,freeDelivery:state.freeDelivery,advance:state.advance,language:state.language}}
const api={LocalStore,salesSnapshot};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.PixieCalculatorStorage=api;
})(typeof window!=='undefined'?window:globalThis);
