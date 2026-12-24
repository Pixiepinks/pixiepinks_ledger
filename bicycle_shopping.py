"""Opt-in, durable browsing/cart capabilities on the existing signed question engine.

Older preference receipts are validated separately. Product/cart capabilities are
single-use, versioned, bound to the original provider context and exact run.
"""
from copy import deepcopy
from datetime import datetime,timedelta
from decimal import Decimal
from hashlib import sha256
import json,re,secrets
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select,update
from settings import settings
from models import CustomerQuestionRun as Run,WhatsAppConversation as Conversation,WhatsAppConversationMessage as Message
from bicycle_shopping_models import BicycleShoppingSession as Session,BicycleShoppingMessage as Send,BicyclePreferenceReceipt as Receipt

FLAGS={'browse':'BICYCLE_FLOW_SMART_BROWSING_ENABLED','correct':'BICYCLE_FLOW_ANSWER_CORRECTION_ENABLED','cart':'BICYCLE_FLOW_MULTI_CART_ENABLED'}
# Labels fit WhatsApp list-row limits. Product and configured preference labels
# remain the administrator's exact retained labels, never inbound reply titles.
WORDS={
 'en':['Select bicycle','Another age','Switch boy / girl','Previous bicycles','Shopping cart','Complete checkout','Staff assistance','Language','Choose size','Shopping options','Choose','Add another bicycle','Quantity','Remove bicycle','Replace bicycle','Greasing service','Yes','No','Back','Cart updated. Add another bicycle or complete checkout.','Free delivery','Total','Your cart is empty','Price/stock changed. Please review with staff.'],
 'si':['බයිසිකලය තෝරන්න','වයස වෙනස් කරන්න','දුව / පුතා වෙනස් කරන්න','කලින් බැලූ බයිසිකල්','තෝරාගත් බයිසිකල්','ඇණවුම සම්පූර්ණ කරන්න','කාර්යමණ්ඩලය සමඟ චැට්','භාෂාව වෙනස් කරන්න','සයිස් එක වෙනස් කරන්න','මිලදී ගැනීමේ විකල්ප','තෝරන්න','තවත් බයිසිකලයක්','ගණන','බයිසිකලය ඉවත් කරන්න','බයිසිකලය මාරු කරන්න','ග්‍රීස් සේවාව','ඔව්','නැහැ','ආපසු','බයිසිකලය එකතු කළා. තවත් බයිසිකලයක් තෝරන්න හෝ ඇණවුම සම්පූර්ණ කරන්න.','නොමිලේ බෙදාහැරීම','මුළු මුදල','තෝරාගත් බයිසිකල් නැහැ.','මිල හෝ තොගය වෙනස් වී ඇත. කාර්ය මණ්ඩලය සමඟ පරීක්ෂා කරන්න.'],
 'ta':['சைக்கிளை தேர்வு செய்','வேறு வயது','ஆண் / பெண் மாற்று','முந்தைய சைக்கிள்கள்','வாங்கும் கூடை','ஆர்டரை முடிக்கவும்','ஊழியர் உதவி','மொழி','அளவை தேர்வு செய்','வாங்கும் விருப்பங்கள்','தேர்வு','மேலும் ஒரு சைக்கிள்','எண்ணிக்கை','சைக்கிளை நீக்கு','சைக்கிளை மாற்று','கிரீஸ் சேவை','ஆம்','இல்லை','பின்செல்','கூடை புதுப்பிக்கப்பட்டது. மேலும் சேர்க்கவா அல்லது ஆர்டரை முடிக்கவா?','இலவச விநியோகம்','மொத்தம்','கூடை காலியாக உள்ளது','விலை/இருப்பு மாறியுள்ளது. ஊழியருடன் சரிபார்க்கவும்.']}

def flags():return {k:bool(getattr(settings,v)) for k,v in FLAGS.items()}
def marked(run):return bool(run and run.answers.get('_bicycle_shopping'))
def get(db,run):return db.get(Session,run.id) if marked(run) else None
def standard_preference(key):
    if key in {'boyage','girlage'}:return 'age'
    return next((kind for kind in ['age','gender'] if key==kind or key.startswith(kind+'_') or key.endswith('_'+kind)),None)


def legacy_gender_rejection(step,definition):
    """The ambiguous legacy `product` key needs verified bicycle routing context."""
    from bicycle_recommendation import is_bicycle_request,BOY_TERMS,GIRL_TERMS
    if not definition or not is_bicycle_request(definition.get('title','')):return 'LEGACY_GENDER_REQUIRES_BICYCLE_FLOW'
    options=step.get('options',[]);routes=step.get('next',[])
    if step.get('type','buttons') not in {'buttons','list'} or len(options)!=2 or len(routes)!=2:return 'LEGACY_GENDER_REQUIRES_TWO_OPTIONS_AND_ROUTES'
    def gender(label):
        normalized=label.casefold()
        matched=[]
        for kind,terms in [('boy',BOY_TERMS+('පිරිමි','පුතෙ')),('girl',GIRL_TERMS+('ගැහැණු','ගැහැනු'))]:
            if any(term in normalized if any(ord(c)>127 for c in term) else re.search(r'(?<!\w)'+re.escape(term)+r'(?!\w)',normalized) for term in terms):matched.append(kind)
        return matched[0] if len(matched)==1 else None
    genders=[gender(label) for label in options]
    if set(genders)!={'boy','girl'}:return 'LEGACY_GENDER_OPTIONS_NOT_BOY_GIRL'
    by_key={x['key']:x for x in definition['steps']}
    for kind,target in zip(genders,routes):
        age=by_key.get(target,{})
        if target not in {kind+'age',kind+'_age','age_'+kind} or standard_preference(target)!='age':return 'LEGACY_GENDER_ROUTE_NOT_MATCHING_AGE'
        choices=age.get('options',[]);leaves=age.get('next',[])
        if not choices or len(choices)!=len(leaves):return 'LEGACY_AGE_ROUTES_INCOMPLETE'
        for key in leaves:
            product=by_key.get(key,{})
            if not (product.get('type')=='products' and product.get('choose') and product.get('service',{}).get('collect_delivery')):return 'LEGACY_AGE_ROUTE_NOT_ELIGIBLE_PRODUCT'
    return None


def preference(step,definition=None):
    if step['key']=='product':return 'gender' if legacy_gender_rejection(step,definition) is None else None
    return standard_preference(step['key'])


def enrollment_eligibility(definition):
    """Shared structural checks; safe reason codes for the read-only diagnostic."""
    from bicycle_recommendation import is_bicycle_request
    steps=definition.get('steps',[]);products=[x for x in steps if x.get('type')=='products']
    reasons=[]
    if not is_bicycle_request(definition.get('title','')):reasons.append('NOT_BICYCLE_FLOW')
    counts={kind:sum(preference(x,definition)==kind for x in steps) for kind in ['age','gender']}
    if not any(counts.values()):reasons.append('NO_RECOGNIZED_PREFERENCES')
    for step in steps:
        if step['key']=='product' and step.get('type','buttons') in {'buttons','list'}:
            reason=legacy_gender_rejection(step,definition)
            if reason:reasons.append(reason)
    if not products:reasons.append('NO_PRODUCT_STEPS')
    if any(not (x.get('choose') and x.get('service',{}).get('collect_delivery')) for x in products):reasons.append('UNSUPPORTED_PRODUCT_STEP')
    return {'eligible':not reasons,'rejection_reasons':reasons,'preference_counts':counts,'product_steps':len(products)}


def t(s,index):return WORDS[s.data.get('language','en')][index]
def audit(db,run,action,**data):
    from customer_questions import audit as record
    record(db,run,'SHOP_'+action,'Customer',**data)
def touch(s,d):s.data=deepcopy(d);s.version+=1;s.updated_at=datetime.utcnow()
def require(ok,message):
    if not ok:raise HTTPException(409,message)


def language_for(definition,data):
    """Use the configured preference language until the customer changes it."""
    current=data.get('language','en')
    if data.get('language_explicit') or current in {'si','ta'}:return current
    def detect(value):
        if re.search(r'[\u0d80-\u0dff]',value):return 'si'
        if re.search(r'[\u0b80-\u0bff]',value):return 'ta'
        return None
    configured=' '.join(str(v) for v in data.get('preferences',{}).values())
    original=' '.join(str(step.get('body',''))+' '+' '.join(str(x) for x in step.get('options',[]))
                      for step in definition['steps'] if preference(step,definition))
    return detect(configured) or detect(original) or current


def refresh_language(s,run):
    language=language_for(run.definition,s.data)
    if language!=s.data['language']:
        d=deepcopy(s.data);d['language']=language;touch(s,d)


def enroll(db,run):
    if not any(flags().values()):return
    if not enrollment_eligibility(run.definition)['eligible']:return
    db.add(Session(run_id=run.id,conversation_id=run.conversation_id,data={'flags':flags(),'direct_selection':bool(settings.BICYCLE_FLOW_DIRECT_SELECTION_ENABLED and flags()['cart']),'carousel_selection':bool(settings.BICYCLE_FLOW_CAROUSEL_ENABLED),'language':language_for(run.definition,{}),'mode':'BROWSE','groups':{},'lines':[],'preferences':{},'sequence':0,'halted':False}))
    run.answers={**run.answers,'_bicycle_shopping':True}


def permitted(db,run,s):
    import customer_questions as q,ad_flow_service
    if not s or s.conversation_id!=run.conversation_id:return False
    if s.data.get('halted') or run.status in {'PAUSED','STOPPED','UNCERTAIN','COMPLETE','WINDOW_CLOSED'}:return False
    if any(v and not getattr(settings,FLAGS[k]) for k,v in s.data['flags'].items()):
        # Disarming must never turn a stopped/unknown claim into a resumable
        # paused session. Only an unclaimed active step can be paused here.
        if run.status!='SENDING':run.status='PAUSED';run.version+=1;run.updated_at=datetime.utcnow()
        return False
    c=db.get(Conversation,run.conversation_id,populate_existing=True)
    if not q.config(db,True).enabled or q.latest(db,c.id).id!=run.id or not ad_flow_service.guard_run(db,run,c):return False
    return True


def record_question(db,run,step,provider):
    s=get(db,run);kind=preference(step,run.definition)
    if s and kind and provider:db.add(Receipt(run_id=run.id,token=run.token,step=run.step,provider_id=provider,options=deepcopy(step['options']),kind=kind))


def retain_answer(db,run,step):
    s=get(db,run)
    if not s or not preference(step,run.definition):return
    d=deepcopy(s.data);d['preferences'][step['key']]=run.answers[step['key']];d['language']=language_for(run.definition,d);touch(s,d)


def enqueue(db,run,s,kind,data=None):
    d=deepcopy(s.data);d['sequence']+=1
    require(d['sequence']<=500,'Shopping session limit reached; staff can assist')
    touch(s,d)
    row=Send(id=uuid4().hex,run_id=run.id,sequence=d['sequence'],version=s.version,kind=kind,data=data or {})
    db.add(row);run.status='QUEUED';run.provider_id=None;return row


def cancel_pending(db,run,s):
    db.query(Send).filter_by(run_id=run.id,state='QUEUED').update({'state':'CANCELLED'},synchronize_session=False)
    d=deepcopy(s.data);d['active']=None;d.pop('deferred_product',None);touch(s,d)


def leaf(run,answers):
    steps=run.definition['steps'];index=0;seen=set()
    while 0<=index<len(steps) and index not in seen:
        seen.add(index);step=steps[index]
        if step.get('type')=='products':return index
        if step.get('type') in {'voice','text','details','images'}:index+=1;continue
        answer=answers.get(step['key'])
        if answer not in step.get('options',[]):return index
        target=step.get('next',[steps[index+1]['key'] if index+1<len(steps) else None]*len(step['options']))[step['options'].index(answer)]
        if target is None:return None
        index=next(i for i,x in enumerate(steps) if x['key']==target)
    return None


def active_preferences(run,answers):
    steps=run.definition['steps'];index=0;result={};seen=set()
    while 0<=index<len(steps) and index not in seen:
        seen.add(index);step=steps[index]
        if step.get('type')=='products':break
        if step.get('type') in {'voice','text','details','images'}:index+=1;continue
        value=answers.get(step['key'])
        if value not in step.get('options',[]):break
        if preference(step,run.definition):result[step['key']]=value
        target=step.get('next',[steps[index+1]['key'] if index+1<len(steps) else None]*len(step['options']))[step['options'].index(value)]
        if target is None:break
        index=next(i for i,x in enumerate(steps) if x['key']==target)
    return result


def route(db,run,s,answers):
    answers=active_preferences(run,answers)
    cancel_pending(db,run,s)
    from question_delivery_details import selected
    previous=selected(run)
    d=deepcopy(s.data)
    if previous and previous.get('delivery_details'):d['retained_delivery']=deepcopy(previous['delivery_details'])
    d['mode']='BROWSE';d['preferences']=deepcopy(answers);d.pop('size_filter',None);d.pop('active',None);touch(s,d)
    # Preserve historical checkout snapshots and the durable cart; only current
    # browsing preference answers change. No issued document/payment is touched.
    run.answers={**run.answers,**answers};index=leaf(run,answers)
    if index is None:run.status='PAUSED';return
    run.step=index;run.provider_id=None;run.token=secrets.token_urlsafe(24);run.version+=1;run.updated_at=datetime.utcnow();run.status='QUEUED'


def correction(db,c,run,incoming,button):
    s=get(db,run)
    if not s or not s.data['flags']['correct'] or s.data['mode']=='FROZEN':return False
    parts=button.split(':')
    if len(parts)!=4 or parts[0]!='ppq':return False
    try:index=int(parts[2]);choice=int(parts[3])
    except ValueError:return False
    # Only genuinely delivered retained preference questions qualify. Product,
    # checkout, unrelated and forged ppq tokens never become correction receipts.
    receipt=db.query(Receipt).filter_by(run_id=run.id,token=parts[1],step=index,provider_id=incoming.reply_to_whatsapp_message_id).one_or_none()
    if not receipt:return False
    if not permitted(db,run,s):return True
    expected='question_list' if run.definition['steps'][index].get('type')=='list' else 'question_reply'
    if incoming.response_kind!=expected or not 0<=choice<len(receipt.options) or not valid_time(receipt,incoming):return True
    step=run.definition['steps'][index];value=receipt.options[choice]
    if s.data['preferences'].get(step['key'])==value:return True
    if run.status=='SENDING':
        d=deepcopy(s.data);d['deferred_correction']={'button':button,'inbound_id':incoming.id};touch(s,d)
        audit(db,run,'CORRECTION_RETAINED',receipt_id=receipt.id,inbound_id=incoming.id);return True
    answers=deepcopy(s.data['preferences'])
    if receipt.kind=='gender':answers={k:v for k,v in answers.items() if preference(next(x for x in run.definition['steps'] if x['key']==k),run.definition)!='gender'}
    # Map an old age answer to the active branch only by exact retained label;
    # otherwise ask the current branch's genuine age question again.
    if receipt.kind=='age':
        target=leaf(run,{k:v for k,v in answers.items() if preference(next(x for x in run.definition['steps'] if x['key']==k),run.definition)!='age'})
        candidate=run.definition['steps'][target] if target is not None else None
        if candidate and preference(candidate,run.definition)=='age':
            if value not in candidate['options']:return True
            step=candidate
    answers[step['key']]=value
    route(db,run,s,answers);audit(db,run,'PREFERENCE_CORRECTED',key=step['key'],receipt_id=receipt.id,inbound_id=incoming.id)
    return True


def valid_time(row,incoming):
    sent=getattr(row,'sent_at',row.created_at)
    return bool(sent and sent.replace(microsecond=0)<=incoming.created_at<=datetime.utcnow()+timedelta(minutes=5))


def prepare_group(db,run):
    s=get(db,run)
    if not s or s.data['mode']=='FROZEN':return False
    if not permitted(db,run,s):return True
    if s.data['mode']!='BROWSE':return False
    if s.data.get('sequence',0)>=480:
        d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED';audit(db,run,'SESSION_LIMIT');return True
    step=run.definition['steps'][run.step]
    if step.get('type')!='products':return False
    # Only reviewed bicycle product/service leaves can enter shopping mode.
    if not (step.get('choose') and step.get('service',{}).get('collect_delivery')):return False
    key=sha256(json.dumps([run.step,s.data['preferences'],s.data.get('size_filter')],sort_keys=True).encode()).hexdigest()[:20]
    d=deepcopy(s.data);groups=d['groups']
    if key not in groups:
        if len(groups)>=8:
            d['halted']=True;touch(s,d);run.status='PAUSED';audit(db,run,'HISTORY_LIMIT');return True
        pairs=[(x['product_id'],x['variant_id']) for x in step['products']]
        reusable=next((g for g in groups.values() if [(x['product_id'],x['variant_id']) for x in run.definition['steps'][g['step']]['products']]==pairs),None)
        groups[key]={'step':run.step,'preferences':deepcopy(d['preferences']),'size_filter':d.get('size_filter'),'products':deepcopy(reusable['products']) if reusable else []};d['current_group']=key;touch(s,d)
        if not reusable:
            c=db.get(Conversation,run.conversation_id)
            if 2<=len(step['products'])<=10 and carousel_enabled(s,c):
                enqueue(db,run,s,'CAROUSEL',{'group':key,'selections':deepcopy(step['products'])})
            else:
                for selection in step['products']:enqueue(db,run,s,'PRODUCT',{'group':key,'selection':selection})
    else:d['current_group']=key;touch(s,d)
    enqueue(db,run,s,'NAV',{'group':key});return True


def summary(lines,lang='en'):
    words=WORDS[lang];parts=[]
    def localized_value(value):
        value=str(value or '')
        if lang=='si':return {'Not specified':'සඳහන් කර නැහැ','Confirm fit with staff':'සයිස් එක තහවුරු කරගන්න'}.get(value,value.replace(' inch (age guide; confirm fit)',' අඟල් (වයස අනුව නිර්දේශය)'))
        return value
    for i,line in enumerate(lines):
        parts.append(f"{i+1}. {line['title'][:100]} · {line.get('variant_title','')[:40]}\n{localized_value(line['age'])} · {localized_value(line['gender'])} · {localized_value(line['size'])}\n{words[12]}: {line['quantity']} × LKR {Decimal(line['price']):,.2f} · {words[15]}: LKR {Decimal(line['service_charge'])*line['quantity']:,.2f}")
    total=sum((Decimal(l['price'])+Decimal(l['service_charge']))*l['quantity'] for l in lines)
    return '\n\n'.join(parts)+f"\n\n{words[20]}\n{words[21]}: LKR {total:,.2f}"


def group_label(group,lang='en'):
    prefix=''
    if group.get('size_filter'):
        number=re.search(r'\d+',group['size_filter'])
        if number:
            from bicycle_recommendation import recommended_bicycle_size
            size=str(recommended_bicycle_size(max(2,int(number[0]))))
            prefix={'si':f'අඟල් {size} · ','ta':f'{size} அங்குலம் · '}.get(lang,size+'in · ')
    return prefix+(' / '.join(group.get('preferences',{}).values()) or {'si':'බයිසිකල්','ta':'சைக்கிள்கள்'}.get(lang,'Bicycles'))


def options(s,kind,data):
    d=s.data;w=WORDS[d['language']];group=d['groups'].get(d.get('current_group'),{})
    if kind=='NAV':
        rows=[('select',w[0])] if group.get('products') and not data.get('hide_select') else []
        if d['flags']['browse']:rows.extend([('age',w[1]),('gender',w[2]),('history',w[3]),('size',w[8])])
        if d['flags']['cart']:
            rows.append(('cart',w[4]))
            if d['lines']:rows.append(('checkout',w[5]))
        rows.extend([('help',w[6]),('language',w[7])])
        empty={'en':'No bicycles available in this group. Choose another age or ask staff.','si':'මෙම කාණ්ඩයේ බයිසිකල් නැහැ. වයස වෙනස් කරන්න හෝ කාර්යමණ්ඩලය සමඟ චැට් කරන්න.','ta':'இந்த பிரிவில் சைக்கிள்கள் இல்லை. வேறு வயதைத் தேர்வுசெய்யவும் அல்லது உதவி கேட்கவும்.'}
        return w[9]+'\n'+(group_label(group,d['language']) if group.get('products') else empty[d['language']]),rows
    if kind=='PRODUCT_CHOICES':return w[0],[(str(i),str(i+1)+'. '+p['title'][:20]) for i,p in enumerate(group.get('products',[]))]
    if kind=='LANGUAGE':return w[7],[('en','English'),('si','සිංහල'),('ta','தமிழ்')]
    if kind in {'AGE','GENDER'}:
        step=run_step(data)
        return w[1 if kind=='AGE' else 2],[(str(i),v[:24]) for i,v in enumerate(step['options'])]
    if kind=='HISTORY':return w[3],[(key,group_label(g,d['language'])[:24]) for key,g in d['groups'].items()]
    if kind=='SIZE':
        from bicycle_recommendation import recommended_bicycle_size
        def size_label(label):
            size=str(recommended_bicycle_size(max(2,int(re.search(r'\d+',label)[0]))))
            prefix={'si':f'අඟල් {size}', 'ta':f'{size} அங்குலம்'}.get(d['language'],size+' inch')
            return (prefix+' · '+label)[:24]
        return w[8],[(str(i),size_label(label)) for i,label in enumerate(data['step']['options']) if re.search(r'\d+',label)]
    if kind=='GREASE':return w[15]+f" · LKR {data['pending']['service_unit_charge']}",[('yes',w[16]),('no',w[17])]
    if kind=='CART':return (w[4] if data.get('short') else summary(d['lines'],d['language']) if d['lines'] else w[22]),[(str(i),str(i+1)+'. '+line['title'][:20]) for i,line in enumerate(d['lines'])]+[('back',w[18])]+([('checkout',w[5])] if d['lines'] else [])
    if kind=='LINE':return data['line']['title'][:200],[('quantity',w[12]),('grease',w[15]),('remove',w[13]),('replace',w[14]),('back',w[18])]
    if kind=='QUANTITY':return w[12],[(str(i),str(i)) for i in range(1,6)]
    if kind=='AFTER_ADD':return w[19],[('another',w[11]),('cart',w[4]),('checkout',w[5])]
    if kind=='STAFF_CART_SUMMARY':return data['body'],data['rows']
    if kind=='RECOVER_PRODUCT':
        card=data['product']
        text={'en':'Would you like to select this bicycle from your earlier recommendations?',
              'si':'ඔබ කලින් බැලූ මෙම බයිසිකලය තෝරා ගැනීමට අවශ්‍යද?',
              'ta':'முன்பு பார்த்த இந்த சைக்கிளை தேர்வு செய்ய விரும்புகிறீர்களா?'}[d['language']]
        choices={'en':('Yes, select','No, continue'),'si':('ඔව්, තෝරන්න','නැහැ, ඉදිරියට යන්න'),
                 'ta':('ஆம், தேர்வு','இல்லை, தொடரவும்')}[d['language']]
        return text+'\n'+card['title'][:200]+'\n'+(card.get('variant_title') or '')[:50]+f"\nRs. {Decimal(card['price']):,.2f}",[('yes',choices[0]),('no',choices[1])]
    raise ValueError('Unknown shopping prompt')


def run_step(data):return data['step']


def catalogue(line,quantity=None,client=None):
    from shopify_catalog_service import resolve_inbox_product
    from shopify_collection_service import available
    try:p=resolve_inbox_product(line['product_id'],line['variant_id'],**({'catalog_client':client} if client is not None else {}))
    except Exception:raise HTTPException(409,'Catalogue verification unavailable') from None
    require(p and p['id']==line['product_id'] and p['variant_id']==line['variant_id'] and available(p) and p.get('currency')=='LKR','Current bicycle availability could not be verified')
    price=Decimal(str(p['price']));require(price.is_finite() and price>0,'Invalid bicycle price')
    if quantity and p.get('inventory_tracked'):require(type(p.get('inventory_quantity')) is int and p['inventory_quantity']>=quantity,'Requested quantity is unavailable')
    return p


def revalidate(lines,*,update_prices=False):
    require(1<=len(lines)<=8,'Cart must contain 1–8 bicycles')
    counts={}
    for l in lines:
        require(type(l['quantity']) is int and 1<=l['quantity']<=5,'Quantity must be 1–5')
        pair=(l['product_id'],l['variant_id']);counts[pair]=counts.get(pair,0)+l['quantity']
    from shopify_catalog_service import ShopifyCatalogClient
    client=ShopifyCatalogClient();cache={};result=[]
    for l in lines:
        pair=(l['product_id'],l['variant_id'])
        if pair not in cache:cache[pair]=catalogue(l,counts[pair],client)
        p=cache[pair];price=f"{Decimal(str(p['price'])):.2f}"
        require(update_prices or price==l['price'],'Bicycle price changed; review the complete cart again')
        result.append({**l,'price':price,'image':p['image'],'title':p['title'],'variant_title':p.get('variant_title') or '', 'sku':p.get('sku'),'url':p.get('url')})
    return result


def validate_answer(answer):
    lines=answer['cart_lines'];revalidate(lines)
    for line in lines:
        require(type(line.get('greasing')) is bool,'Greasing choice requires review')
        expected=Decimal(line['service_unit_charge']) if line['greasing'] else Decimal('0')
        require(expected.is_finite() and expected>=0 and Decimal(line['service_charge'])==expected,'Per-bicycle service charge requires review')
    subtotal=sum(Decimal(l['price'])*l['quantity'] for l in lines);charge=sum(Decimal(l['service_charge'])*l['quantity'] for l in lines)
    q=answer['greasing_service']
    require(Decimal(answer['price'])==subtotal and Decimal(q['charge'])==charge and Decimal(q['quoted_total'])==subtotal+charge and answer['currency']=='LKR','Cart totals require review')
    return lines


def checkout(db,run,s):
    require(s.data['flags']['cart'] and s.data['lines'],'Select bicycles before checkout')
    require(settings.BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED and settings.BICYCLE_FLOW_VALIDATION_ENABLED,'Existing recipient separation and validation protections are required before cart checkout')
    lines=revalidate(deepcopy(s.data['lines']),update_prices=True)
    d=deepcopy(s.data);d['lines']=lines;d['mode']='CHECKOUT';touch(s,d);cancel_pending(db,run,s)
    group=d['groups'][d['current_group']];source=deepcopy(run.definition['steps'][group['step']])
    # A fresh retained runtime checkout step avoids reusing any old delivery send
    # claims. The saved flow definition and old issued documents are unchanged.
    require(len(run.definition['steps'])<100,'Checkout revision limit reached')
    source['key']='shopping_checkout_'+str(len(run.definition['steps']))
    run.definition={**run.definition,'steps':[ *run.definition['steps'],source]};run.step=len(run.definition['steps'])-1
    subtotal=sum(Decimal(l['price'])*l['quantity'] for l in lines);charge=sum(Decimal(l['service_charge'])*l['quantity'] for l in lines)
    answer={**lines[0],'cart_lines':lines,'shopping_language':s.data['language'],'price':f'{subtotal:.2f}','title':'Bicycle shopping cart','currency':'LKR',
            'greasing_service':{'accepted':any(l['greasing'] for l in lines),'charge':f'{charge:.2f}','currency':'LKR','quoted_total':f'{subtotal+charge:.2f}'}}
    run.answers={**run.answers,source['key']:answer}
    from question_delivery_details import begin,save
    begin(run)
    retained=d.get('retained_delivery')
    if retained:
        fresh=deepcopy(run.answers[source['key']]['delivery_details'])
        for k in ['name','address','city','phone1','phone2','purchaser_name','purchaser_whatsapp','purchaser_contact']:
            if k in retained:fresh[k]=retained[k]
        if all(fresh.get(k) for k in ['name','address','city','phone1']):fresh.update(stage='review',status='REVIEW')
        save(run,fresh)
    audit(db,run,'CHECKOUT_STARTED',line_count=len(lines))


def confirmed(db,run):
    s=get(db,run)
    if s:
        d=deepcopy(s.data);d.update(mode='FROZEN',active=None);touch(s,d)


def halt(db,run,action):
    s=get(db,run)
    if not s:return False
    d=deepcopy(s.data);d['halted']=action!='resume'
    if action!='resume':
        d.pop('deferred_product',None)
        if d.get('deferred_correction'):d['review_correction']=d.pop('deferred_correction')
    touch(s,d)
    if action!='resume':db.query(Send).filter_by(run_id=run.id,state='QUEUED').update({'state':'CANCELLED'},synchronize_session=False)
    elif d.get('mode')=='BROWSE' and d.get('current_group'):enqueue(db,run,s,'NAV')
    return True


def preferred_step(run,s,kind):
    answers=deepcopy(s.data['preferences'])
    for key in list(answers):
        original=next((x for x in run.definition['steps'] if x['key']==key),None)
        if original and preference(original,run.definition)==kind:answers.pop(key)
    index=leaf(run,answers)
    step=run.definition['steps'][index] if index is not None else None
    if not step or preference(step,run.definition)!=kind:
        step=next((x for x in run.definition['steps'] if preference(x,run.definition)==kind),None)
    require(step is not None,'This saved flow has no matching preference question')
    return step


def dimensions(s,product,run=None):
    definition=run.definition if run else {'steps':[{'key':key} for key in s.data['preferences']]}
    values={preference(step,definition):s.data['preferences'][step['key']] for step in definition['steps'] if step['key'] in s.data['preferences']}
    age=values.get('age','Not specified');gender=values.get('gender','Not specified')
    match=re.search(r'(?<![\d.])([1-9]\d?(?:\.\d)?)\s*(?:[- ]?inch|["″]|අඟල්|அங்குலம்)',product['title']+' '+(product.get('variant_title') or ''),re.I)
    size=match[1] if match else ''
    if not size:
        number=re.search(r'\d{1,2}',age)
        if number:
            from bicycle_recommendation import recommended_bicycle_size
            size=str(recommended_bicycle_size(max(2,int(number[0]))))+' inch (age guide; confirm fit)'
    return age,gender,size or 'Confirm fit with staff'


def prompt(db,run,s,kind,data=None):
    if kind=='CART' and len(summary(s.data['lines'],s.data['language']))>900:
        enqueue(db,run,s,'SUMMARY',{'body':summary(s.data['lines'],s.data['language'])});data={'short':True}
    if kind in {'AGE','GENDER','SIZE'}:data={'step':deepcopy(preferred_step(run,s,'age' if kind=='SIZE' else kind.lower()))}
    enqueue(db,run,s,kind,data)


def verified_card(db,c,run,retained):
    """Carousel cards share one provider ID; verify the exact durable index."""
    parent=retained.get('carousel_receipt')
    if not parent:
        message=db.query(Message).filter_by(phone_number=c.phone_number,whatsapp_message_id=retained['provider_id'],
            response_kind='question_product',shopify_product_reference=retained['product_id'],
            shopify_variant_reference=retained['variant_id']).one_or_none()
        return message is not None and message.send_status!='failed'
    receipt=db.get(Send,parent);index=retained.get('carousel_index')
    if (not receipt or receipt.run_id!=run.id or receipt.kind!='CAROUSEL' or receipt.state!='SENT'
            or receipt.provider_id!=retained['provider_id'] or type(index) is not int):return False
    cards=receipt.data.get('cards',[])
    if not 0<=index<len(cards):return False
    exact=cards[index]
    if (exact['product_id'],exact['variant_id'])!=(retained['product_id'],retained['variant_id']):return False
    return db.query(Message).filter_by(phone_number=c.phone_number,whatsapp_message_id=receipt.provider_id,
        response_kind='question_carousel',direction='outbound').filter(Message.send_status!='failed').first() is not None


def select_product(db,c,run,s,row,group,retained,*,direct=False,line_id=None):
    require(verified_card(db,c,run,retained),'Selected card history requires review')
    product=catalogue(retained);age,gender,size=dimensions(s,product,run)
    if direct:require(Decimal(str(product['price']))==Decimal(retained['price']),'Bicycle price changed; review with staff')
    service=run.definition['steps'][group['step']]['service'];fee=service['charge']
    pending={**retained,'id':line_id or row.id,'age':age,'gender':gender,'size':size,'quantity':1,'price':f"{Decimal(str(product['price'])):.2f}",'service_unit_charge':fee,'image':product['image']}
    if s.data['flags']['cart']:
        # Pin the explanation from the exact selected product group's saved
        # configuration, including historical carousel selections. Queue a unique
        # receipt per selection, before the paid-service Yes/No buttons.
        require(type(service.get('voice_id')) is int and type(service.get('revision')) is int,'Service recording requires review')
        voice=enqueue(db,run,s,'GREASE_VOICE',{'voice_id':service['voice_id'],'revision':service['revision'],'line_id':pending['id']})
        prompt(db,run,s,'GREASE',{'pending':pending,'voice_receipt':voice.id})
    else:
        selected={**pending,'currency':'LKR'}
        source=deepcopy(run.definition['steps'][run.step]);require(len(run.definition['steps'])<100,'Checkout revision limit reached')
        source['key']='shopping_single_'+str(len(run.definition['steps']))
        run.definition={**run.definition,'steps':[*run.definition['steps'],source]};run.step=len(run.definition['steps'])-1
        key=source['key'];run.answers={**run.answers,key:selected};d=deepcopy(s.data);d['mode']='CHECKOUT';touch(s,d)
        run.status='QUEUED';run.provider_id=None;run.token=secrets.token_urlsafe(24)


def direct_enabled(s):
    """Enroll only new cart sessions; the live flag also disables old buttons."""
    return bool(settings.BICYCLE_FLOW_DIRECT_SELECTION_ENABLED and s.data.get('direct_selection')
                and s.data['flags']['cart'])


def carousel_enabled(s,c):
    return bool(c is not None and settings.BICYCLE_FLOW_CAROUSEL_ENABLED and s.data.get('carousel_selection')
                and direct_enabled(s))


def carousel_caption(product):
    # Preserve variant and full price even if a Shopify marketing title is long.
    title=' '.join(product['title'].split())
    variant=' '.join((product.get('variant_title') or '').split())
    if variant=='Default Title':variant=''
    suffix=(f"\n{variant[:40]}" if variant else '')+f"\nRs. {Decimal(str(product['price'])):,.2f}"
    return title[:160-len(suffix)]+suffix


def direct_button_label(s,run):
    return {'en':'Select bicycle','si':'තෝරන්න','ta':'தேர்வு'}[language_for(run.definition,s.data)]


def fresh_carousel_selectable(db,c,run,s,data):
    """Omit the duplicate list only for a fresh, fully selectable carousel."""
    if not carousel_enabled(s,c) or data.get('group')!=s.data.get('current_group'):return False
    products=s.data['groups'].get(s.data.get('current_group'),{}).get('products',[])
    if len(products)<2:return False
    receipt_id=products[0].get('carousel_receipt')
    if not receipt_id or any(p.get('carousel_receipt')!=receipt_id for p in products):return False
    receipt=db.get(Send,receipt_id)
    if (not receipt or receipt.run_id!=run.id or receipt.kind!='CAROUSEL' or receipt.state!='SENT'
            or receipt.data.get('format')!='carousel' or receipt.data.get('group')!=s.data.get('current_group')
            or not receipt.data.get('direct_selection') or receipt.data.get('consumed_indexes')):
        return False
    if len(receipt.data.get('cards',[]))!=len(products):return False
    return all(verified_card(db,c,run,p) for p in products)




RECOVERY_NOTICE='RECOVERY_NOTICE'


def recovery_enabled():
    return bool(settings.BICYCLE_FLOW_SMART_REPLY_RECOVERY_ENABLED)


def stale_context(db,c,run,incoming):
    """An authentic older outbound message, not a forged or current context."""
    provider=incoming.reply_to_whatsapp_message_id
    if (incoming.response_kind not in {'question_reply','question_list','question_card_reply'} or not provider
            or provider==run.provider_id):return False
    historical=db.query(Message).filter_by(phone_number=c.phone_number,direction='outbound',whatsapp_message_id=provider).limit(2).all()
    message=historical[0] if len(historical)==1 else None
    return bool(message and message.response_kind in {'customer_question','question_product','question_carousel'}
                and message.send_status!='failed' and valid_time(message,incoming))


def queue_recovery_notice(db,c,run,s,incoming):
    if (not recovery_enabled() or not s or s.data['mode']=='FROZEN' or run.status!='WAITING'
            or not run.provider_id or not permitted(db,run,s) or not stale_context(db,c,run,incoming)):
        return False
    if s.data.get('sequence',0)>=480:return True
    # One notice per actual current prompt, regardless of repeated clicks.
    if any(n.data.get('anchor')==run.provider_id for n in db.query(Send).filter_by(run_id=run.id,kind=RECOVERY_NOTICE)):
        return True
    d=deepcopy(s.data);d['sequence']+=1;s.data=d  # never change the current session version
    lang=language_for(run.definition,s.data)
    body={
        'en':'That option belongs to an earlier message. Please answer the latest question. Your current choices have not changed.',
        'si':'මෙය කලින් යැවූ විකල්පයක්. කරුණාකර අලුත්ම ප්‍රශ්නයට පිළිතුරු දෙන්න. ඔබගේ දැනට ඇති තේරීම් වෙනස් කර නැහැ.',
        'ta':'இது முந்தைய செய்தியின் விருப்பம். சமீபத்திய கேள்விக்கு பதிலளிக்கவும். உங்கள் தற்போதைய தேர்வுகள் மாற்றப்படவில்லை.'}[lang]
    db.add(Send(id=uuid4().hex,run_id=run.id,sequence=d['sequence'],version=s.version,
        kind=RECOVERY_NOTICE,data={'anchor':run.provider_id,'body':body,'run_version':run.version,
                                  'inbound_provider':incoming.whatsapp_message_id}))
    audit(db,run,'STALE_REPLY_GUIDANCE',inbound_id=incoming.id)
    return True


def old_product(db,c,run,s,row,choice):
    """Find an unconsumed exact offer from this run and its original group."""
    if (not row or row.run_id!=run.id or row.kind not in {'CAROUSEL','PRODUCT'}
            or row.state!='SENT' or row.consumed_at or not row.data.get('direct_selection')):
        return None
    group=s.data['groups'].get(row.data.get('group'))
    if not group:return None
    if row.kind=='CAROUSEL':
        cards=row.data.get('cards',[])
        if not 0<=choice<len(cards) or choice in row.data.get('consumed_indexes',[]):return None
        exact=cards[choice]
        card=next((p for p in group['products'] if p.get('carousel_receipt')==row.id and p.get('carousel_index')==choice
                   and p['provider_id']==row.provider_id and (p['product_id'],p['variant_id'])==(exact['product_id'],exact['variant_id'])),None)
    else:
        if choice!=0:return None
        exact=row.data['selection']
        card=next((p for p in group['products'] if p['provider_id']==row.provider_id and
                   (p['product_id'],p['variant_id'])==(exact['product_id'],exact['variant_id'])),None)
    return (group,card) if card and verified_card(db,c,run,card) else None


def product_reply_matches(db,c,run,row,incoming):
    # Ordinary image buttons retain the strict provider-context check.
    if incoming.response_kind=='question_reply':
        return bool(row.provider_id and incoming.reply_to_whatsapp_message_id==row.provider_id)
    if (incoming.response_kind!='question_card_reply' or row.kind!='CAROUSEL'
            or row.data.get('format')!='carousel' or row.run_id!=run.id
            or incoming.direction!='inbound' or incoming.phone_number!=c.phone_number or not row.provider_id):
        return False
    context=incoming.reply_to_whatsapp_message_id
    if context==row.provider_id:return True
    # A signed quick-reply callback carries our unguessable per-receipt token
    # and exact card index. Carousel clients may omit the parent context or
    # return a card-specific reference. Never accept a reference to a
    # different known message; the durable row, current sender/run, timestamp,
    # unconsumed index and exact outbound product must still be verified.
    if context and db.query(Message.id).filter_by(whatsapp_message_id=context).first():return False
    return True


def offer_old_product(db,c,run,s,incoming,row,choice):
    if (not recovery_enabled() or not direct_enabled(s) or s.data['mode']!='BROWSE' or s.data.get('replace')
            or run.status!='WAITING' or row.data.get('group')==s.data.get('current_group')
            or not product_reply_matches(db,c,run,row,incoming)
            or not valid_time(row,incoming) or not permitted(db,run,s)):return False
    active=db.get(Send,s.data.get('active')) if s.data.get('active') else None
    if (not active or active.kind not in {'NAV','PRODUCT_CHOICES','AFTER_ADD','CART'}
            or active.state!='SENT' or active.consumed_at or active.version!=s.version
            or s.data.get('sequence',0)>=480):return False
    found=old_product(db,c,run,s,row,choice)
    if not found:return False
    group,card=found
    # Retain the current menu to reissue on decline; never mutate the cart
    # until the customer explicitly selects Yes on this new receipt.
    previous={'kind':active.kind,'data':{k:deepcopy(v) for k,v in active.data.items()
                                        if k not in {'body','rows','hide_select'}}}
    active.consumed_at=datetime.utcnow();d=deepcopy(s.data);d['active']=None;touch(s,d)
    prompt(db,run,s,'RECOVER_PRODUCT',{'receipt':row.id,'choice':choice,'product':deepcopy(card),'previous':previous})
    run.version+=1;run.updated_at=datetime.utcnow()
    audit(db,run,'OLDER_PRODUCT_CONFIRMATION',inbound_id=incoming.id)
    return True


def receive_recovery_product(db,c,run,s,row,action):
    if action=='no' or not recovery_enabled() or not direct_enabled(s):
        previous=row.data['previous'];prompt(db,run,s,previous['kind'],previous['data']);return
    require(action=='yes','Confirm the older bicycle selection')
    source=db.get(Send,row.data['receipt']);choice=row.data['choice']
    found=old_product(db,c,run,s,source,choice)
    require(found is not None,'Older bicycle requires review')
    group,card=found
    require((card['product_id'],card['variant_id'])==(row.data['product']['product_id'],row.data['product']['variant_id']),
            'Older bicycle changed')
    d=deepcopy(s.data);d['preferences']=deepcopy(group['preferences']);d['size_filter']=group.get('size_filter')
    d['current_group']=source.data['group'];touch(s,d);run.step=group['step']
    if source.kind=='CAROUSEL':
        source.data={**source.data,'consumed_indexes':[*source.data.get('consumed_indexes',[]),choice]}
    else:source.consumed_at=datetime.utcnow()
    select_product(db,c,run,s,row,group,card,direct=True)


def receive_product(db,c,run,s,incoming,row,choice):
    """Only a delivered exact card in the current group can start selection."""
    if offer_old_product(db,c,run,s,incoming,row,choice):return True
    if (not direct_enabled(s) or row.run_id!=run.id or row.state!='SENT'
            or row.consumed_at or not row.data.get('direct_selection')
            or s.data['mode']!='BROWSE' or row.data.get('group')!=s.data.get('current_group')
            or not product_reply_matches(db,c,run,row,incoming) or not valid_time(row,incoming)
            or not permitted(db,run,s)):
        queue_recovery_notice(db,c,run,s,incoming);return True
    group=s.data['groups'][s.data['current_group']]
    carousel=row.kind=='CAROUSEL'
    if carousel:
        cards=row.data.get('cards',[])
        if not 0<=choice<len(cards) or choice in row.data.get('consumed_indexes',[]):
            queue_recovery_notice(db,c,run,s,incoming);return True
        exact=cards[choice]
        retained=next((p for p in group['products'] if p.get('carousel_receipt')==row.id
            and p.get('carousel_index')==choice and p['provider_id']==row.provider_id
            and (p['product_id'],p['variant_id'])==(exact['product_id'],exact['variant_id'])),None)
    else:
        if choice!=0:return True
        retained=next((p for p in group['products'] if p['provider_id']==row.provider_id
            and p['product_id']==row.data['selection']['product_id']
            and p['variant_id']==row.data['selection']['variant_id']),None)
    if not retained:
        queue_recovery_notice(db,c,run,s,incoming);return True
    if run.status in {'QUEUED','SENDING'}:
        # Customers can tap the first card before the remaining recommendations
        # arrive. Retain one exact receipt until the same batch's NAV is ready.
        nav=db.query(Send).filter(Send.run_id==run.id,Send.kind=='NAV',Send.state.in_(['QUEUED','SENDING'])).all()
        if any(n.data.get('group')==s.data['current_group'] for n in nav) and not s.data.get('deferred_product'):
            d=deepcopy(s.data);d['deferred_product']={'row':row.id,'inbound_id':incoming.id,'choice':choice};touch(s,d)
            audit(db,run,'DIRECT_SELECTION_RETAINED',inbound_id=incoming.id)
        return True
    active=db.get(Send,s.data.get('active')) if s.data.get('active') else None
    if (run.status!='WAITING' or not active or active.kind not in {'NAV','PRODUCT_CHOICES','AFTER_ADD'}
            or active.state!='SENT' or active.consumed_at or active.version!=s.version):
        queue_recovery_notice(db,c,run,s,incoming);return True
    if s.data.get('sequence',0)>=480:
        d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED';audit(db,run,'SESSION_LIMIT');return True
    if carousel:
        row.data={**row.data,'consumed_indexes':[*row.data.get('consumed_indexes',[]),choice]}
    else:row.consumed_at=datetime.utcnow()
    active.consumed_at=datetime.utcnow()
    d=deepcopy(s.data);d['active']=None;d.pop('deferred_product',None);touch(s,d)
    try:
        select_product(db,c,run,s,row,group,retained,direct=True,line_id=sha256(f'{row.id}:{choice}'.encode()).hexdigest()[:32] if carousel else None)
        audit(db,run,'DIRECT_SELECTION',inbound_id=incoming.id)
    except (HTTPException,KeyError,ValueError,IndexError,StopIteration,ArithmeticError):
        # Reuse existing review semantics if price, availability or history changed.
        d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED'
        audit(db,run,'REVIEW_REQUIRED',inbound_id=incoming.id)
    run.version+=1;run.updated_at=datetime.utcnow()
    return True


def receive(db,c,run,incoming,button):
    if not marked(run):return False
    s=get(db,run)
    if s and s.data['mode']!='FROZEN' and not permitted(db,run,s):return True
    if button.startswith('ppq:'):
        if correction(db,c,run,incoming,button):return True
        return queue_recovery_notice(db,c,run,s,incoming)
    if not button.startswith('ppb:'):return False
    s=get(db,run)
    if not s:return True
    parts=button.split(':')
    if len(parts)!=3 or not re.fullmatch('[0-9a-f]{32}',parts[1]):return True
    try:choice=int(parts[2])
    except ValueError:return True
    row=db.get(Send,parts[1])
    if row and row.kind in {'PRODUCT','CAROUSEL'}:return receive_product(db,c,run,s,incoming,row,choice)
    if incoming.response_kind=='question_card_reply':return True
    if not row or row.run_id!=run.id or row.state!='SENT' or row.consumed_at or row.id!=s.data.get('active') or row.version!=s.version:
        queue_recovery_notice(db,c,run,s,incoming);return True
    if s.data['mode']=='FROZEN' or run.status=='SENDING' or not permitted(db,run,s):return True
    if incoming.response_kind!='question_list' or incoming.reply_to_whatsapp_message_id!=row.provider_id or not valid_time(row,incoming):return True
    rows=row.data.get('rows',[])
    if not 0<=choice<len(rows):return True
    if s.data.get('sequence',0)>=480:
        d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED';audit(db,run,'SESSION_LIMIT');return True
    action=rows[choice][0];row.consumed_at=datetime.utcnow()
    d=deepcopy(s.data);d['active']=None;touch(s,d)
    try:
        if row.kind=='NAV':
            if action=='select':prompt(db,run,s,'PRODUCT_CHOICES')
            elif action in {'age','gender','history','size'} and s.data['flags']['browse']:
                prompt(db,run,s,action.upper())
            elif action=='cart' and s.data['flags']['cart']:prompt(db,run,s,'CART')
            elif action=='checkout':checkout(db,run,s)
            elif action=='language':prompt(db,run,s,'LANGUAGE')
            elif action=='help':
                d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED'
                audit(db,run,'ASSISTANCE_REQUESTED',inbound_id=incoming.id)
                from bicycle_flow_reliability import notify
                notify(db,run,{'sequence':s.data['sequence']},incoming)
        elif row.kind=='STAFF_CART_SUMMARY':
            if action=='checkout':checkout(db,run,s)
            elif action=='change':prompt(db,run,s,'CART')
            elif action=='help':
                d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED'
                audit(db,run,'ASSISTANCE_REQUESTED',inbound_id=incoming.id)
                from bicycle_flow_reliability import notify
                notify(db,run,{'sequence':s.data['sequence']},incoming)
        elif row.kind=='RECOVER_PRODUCT':
            receive_recovery_product(db,c,run,s,row,action)
        elif row.kind=='LANGUAGE':
            require(action in WORDS,'Invalid language');d=deepcopy(s.data);d['language']=action;d['language_explicit']=True;touch(s,d);prompt(db,run,s,'NAV')
        elif row.kind in {'AGE','GENDER'}:
            step=row.data['step'];value=step['options'][int(action)];answers=deepcopy(s.data['preferences'])
            if answers.get(step['key'])==value and not s.data.get('size_filter'):prompt(db,run,s,'NAV')
            else:answers[step['key']]=value;route(db,run,s,answers)
        elif row.kind=='SIZE':
            step=row.data['step'];value=step['options'][int(action)]
            answers=deepcopy(s.data['preferences']);answers[step['key']]=value;index=leaf(run,answers)
            require(index is not None and run.definition['steps'][index].get('type')=='products','This size has no configured bicycle group')
            cancel_pending(db,run,s);d=deepcopy(s.data);d['mode']='BROWSE';d['size_filter']=value;touch(s,d)
            run.step=index;run.status='QUEUED';run.provider_id=None;run.token=secrets.token_urlsafe(24)
        elif row.kind=='HISTORY':
            group=s.data['groups'][action];d=deepcopy(s.data);d['preferences']=deepcopy(group['preferences']);d['size_filter']=group.get('size_filter');d['current_group']=action;touch(s,d)
            run.step=group['step'];prompt(db,run,s,'NAV')
        elif row.kind=='PRODUCT_CHOICES':
            group=s.data['groups'][s.data['current_group']];retained=group['products'][int(action)]
            select_product(db,c,run,s,row,group,retained)
        elif row.kind=='GREASE':
            require(s.data['flags']['cart'],'Cart is not enabled');pending=row.data['pending'];catalogue(pending)
            line={**pending,'greasing':action=='yes','service_charge':pending['service_unit_charge'] if action=='yes' else '0.00'}
            d=deepcopy(s.data)
            if row.data.get('editing'):
                index=next(i for i,l in enumerate(d['lines']) if l['id']==row.data['editing']);d['lines'][index]={**d['lines'][index],'greasing':line['greasing'],'service_charge':line['service_charge']}
            else:
                require(len(d['lines'])<8,'Cart supports at most eight child/bicycle lines')
                if d.get('replace'):
                    replacement=d.pop('replace');d['lines']=[l for l in d['lines'] if l['id']!=replacement]
                d['lines'].append(line)
            touch(s,d);prompt(db,run,s,'AFTER_ADD')
        elif row.kind=='AFTER_ADD':
            if action=='another':prompt(db,run,s,'NAV')
            elif action=='cart':prompt(db,run,s,'CART')
            elif action=='checkout':checkout(db,run,s)
        elif row.kind=='CART':
            if action=='back':prompt(db,run,s,'NAV')
            elif action=='checkout':checkout(db,run,s)
            else:prompt(db,run,s,'LINE',{'line':deepcopy(s.data['lines'][int(action)])})
        elif row.kind=='LINE':
            line=row.data['line'];require(any(l['id']==line['id'] for l in s.data['lines']),'Cart changed')
            if action=='quantity':prompt(db,run,s,'QUANTITY',{'line':line})
            elif action=='grease':prompt(db,run,s,'GREASE',{'pending':line,'editing':line['id']})
            elif action in {'remove','replace'}:
                d=deepcopy(s.data)
                if action=='remove':d['lines']=[l for l in d['lines'] if l['id']!=line['id']]
                else:d['replace']=line['id']
                touch(s,d);prompt(db,run,s,'NAV' if action=='replace' else 'CART')
            elif action=='back':prompt(db,run,s,'CART')
        elif row.kind=='QUANTITY':
            quantity=int(action);d=deepcopy(s.data);index=next(i for i,l in enumerate(d['lines']) if l['id']==row.data['line']['id'])
            d['lines'][index]['quantity']=quantity;revalidate(d['lines']);touch(s,d);prompt(db,run,s,'CART')
        audit(db,run,'ACTION',kind=row.kind,inbound_id=incoming.id,cart_line_count=len(s.data['lines']))
    except (HTTPException,KeyError,ValueError,IndexError,StopIteration):
        # Keep the original cart/fields and pause; never reinterpret a failed
        # catalogue/price/stock check as consent to a different purchase.
        d=deepcopy(s.data);d['halted']=True;touch(s,d);run.status='PAUSED'
        audit(db,run,'REVIEW_REQUIRED',inbound_id=incoming.id)
    run.version+=1;run.updated_at=datetime.utcnow()
    return True


# Only these fixed values may enter diagnostics; never copy exception/provider text.
FAILURE_STAGES={'GUARD','CATALOGUE','AVAILABILITY','IMAGE','PRODUCT_DATA','PROVIDER','HISTORY','PROMPT'}
FAILURE_REASONS={'GUARD_BLOCKED','CATALOGUE_UNAVAILABLE','PRODUCT_UNAVAILABLE','INVALID_IMAGE','INVALID_PRODUCT_DATA','CAPTION_TOO_LONG','CONFIGURATION_UNAVAILABLE','PROVIDER_AUTHORIZATION_REJECTED','PROVIDER_REJECTED','PROVIDER_REJECTED_OR_BLOCKED','PROVIDER_HTTP_UNCERTAIN','TRANSPORT_UNCERTAIN','MISSING_PROVIDER_ID','AUTHORIZATION_BLOCKED','HISTORY_UNCERTAIN','PROMPT_UNCERTAIN','PREFLIGHT_FAILED'}


class DispatchFailure(Exception):
    def __init__(self,stage,reason,disposition='FAILED'):
        self.stage=stage;self.reason=reason;self.disposition=disposition


def product_preflight(selection):
    from shopify_catalog_service import resolve_inbox_product
    from shopify_collection_service import snapshot,available,safe_image
    from product_card_service import caption,message
    try:product=resolve_inbox_product(selection['product_id'],selection['variant_id'])
    except Exception:raise DispatchFailure('CATALOGUE','CATALOGUE_UNAVAILABLE') from None
    if not product or product.get('id')!=selection['product_id'] or product.get('variant_id')!=selection['variant_id']:
        raise DispatchFailure('AVAILABILITY','PRODUCT_UNAVAILABLE','SKIPPED')
    try:image_ok=safe_image(product.get('image'))
    except (ValueError,TypeError):image_ok=False
    if not image_ok:raise DispatchFailure('IMAGE','INVALID_IMAGE','SKIPPED')
    if not available(product):raise DispatchFailure('AVAILABILITY','PRODUCT_UNAVAILABLE','SKIPPED')
    try:
        price=Decimal(str(product['price']))
        if not price.is_finite() or price<=0 or product['currency']!='LKR' or not isinstance(product['title'],str) or not product['title'].strip():raise ValueError()
        body=caption(product);retained=snapshot(product)
        # Validate all history fields before crossing the external-send boundary.
        card=message('',product,None,source='question_product')
    except (KeyError,TypeError,ValueError,ArithmeticError):raise DispatchFailure('PRODUCT_DATA','INVALID_PRODUCT_DATA','SKIPPED') from None
    if len(body)>1024:raise DispatchFailure('PRODUCT_DATA','CAPTION_TOO_LONG','SKIPPED')
    return product,body,retained,card


def prune_failed_cards(db,c,run,s):
    key=s.data.get('current_group');group=s.data.get('groups',{}).get(key)
    if not group:return
    eligible=[]
    for product in group['products']:
        if verified_card(db,c,run,product):eligible.append(product)
    if len(eligible)!=len(group['products']):
        d=deepcopy(s.data);d['groups'][key]['products']=eligible;touch(s,d)
        audit(db,run,'CARDS_REMOVED',count=len(group['products'])-len(eligible))


def dispatch_recovery_notice(sessions,rid):
    """A claimed guidance message cannot replay or block the current order."""
    import customer_questions as q
    from quick_message_service import require_reply_window
    from whatsapp_service import send_whatsapp_text
    with sessions() as db:
        q.write_transaction(db);control=q.config(db,True,optional=True)
        row=db.get(Send,rid);run=db.execute(select(Run).where(Run.id==row.run_id).with_for_update()).scalar_one()
        s=get(db,run);c=db.get(Conversation,run.conversation_id,populate_existing=True)
        if row.state!='SENDING':return True
        if (not control or not control.enabled or not recovery_enabled() or not s
                or run.status!='WAITING' or s.data['mode']=='FROZEN'
                or run.provider_id!=row.data['anchor'] or run.version!=row.data['run_version']
                or not permitted(db,run,s)):
            row.state='CANCELLED';db.commit();return True
        try:require_reply_window(db,c)
        except HTTPException:
            row.state='CANCELLED';db.commit();return True
        try:
            provider=send_whatsapp_text(c.phone_number,row.data['body'],return_message_id=True,
                                         reply_to_message_id=row.data.get('inbound_provider'))
            require(isinstance(provider,str) and 0<len(provider)<=255,'Notice delivery uncertain')
            row.provider_id=provider;row.state='SENT';row.sent_at=datetime.utcnow()
            db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=row.data['body'],
                whatsapp_message_id=provider,response_kind='question_recovery',send_status='sent',analytics_actor_kind='automatic'))
            db.commit()
        except Exception:
            db.rollback();q.write_transaction(db);q.config(db,True,optional=True)
            row=db.get(Send,rid)
            if row.state=='SENDING':
                row.state='UNCERTAIN';row.data={**row.data,'failure':{'stage':'PROMPT','reason':'PROMPT_UNCERTAIN'}};db.commit()
        return True


def grease_voice_confirmed(db,run,c,row):
    # Prompts queued before this release (and editing an existing cart line)
    # retain their behavior; never send unsolicited audio retroactively.
    ref=row.data.get('voice_receipt')
    if not ref:return True
    voice=db.get(Send,ref)
    if (not voice or voice.run_id!=run.id or voice.kind!='GREASE_VOICE' or voice.state!='SENT'
            or voice.data.get('line_id')!=row.data['pending']['id'] or not voice.provider_id):return False
    message=db.query(Message).filter_by(phone_number=c.phone_number,whatsapp_message_id=voice.provider_id,
        direction='outbound',response_kind='question_voice').one_or_none()
    return message is not None and message.send_status!='failed'


def dispatch_one(sessions):
    if not any(flags().values()):return False
    import customer_questions as q
    from quick_message_service import require_reply_window
    with sessions() as db:
        q.write_transaction(db);control=q.config(db,True,optional=True)
        if not control or not control.enabled:return False
        candidate=db.query(Send).filter_by(state='QUEUED').order_by(Send.created_at,Send.sequence).first()
        if not candidate:return False
        pending=select(Send.run_id).where(Send.kind!=RECOVERY_NOTICE,Send.state.in_(['QUEUED','SENDING']))
        # Existing delivery/payment and unrelated question work take precedence
        # over another browsing card, without duplicating its queued controls.
        if db.execute(select(Run.id).where(Run.status=='QUEUED',Run.id.notin_(pending)).limit(1)).first():return False
        run=db.execute(select(Run).where(Run.id==candidate.run_id).with_for_update()).scalar_one()
        s=get(db,run)
        if candidate.kind==RECOVERY_NOTICE:
            notice=db.execute(select(Send).where(Send.id==candidate.id,Send.state=='QUEUED').with_for_update()).scalar_one_or_none()
            if not notice:return False
            rid=notice.id;notice.state='SENDING';db.commit();return dispatch_recovery_notice(sessions,rid)
        if run.status=='SENDING':return False
        if not permitted(db,run,s):
            db.query(Send).filter_by(run_id=run.id,state='QUEUED').update({'state':'CANCELLED'},synchronize_session=False);db.commit();return True
        row=db.execute(select(Send).where(Send.id==candidate.id,Send.state=='QUEUED').with_for_update()).scalar_one_or_none()
        if not row:return False
        c=db.get(Conversation,run.conversation_id)
        try:
            require_reply_window(db,c)
            refresh_language(s,run)
            if row.kind in {'NAV','PRODUCT_CHOICES'}:
                prune_failed_cards(db,c,run,s)
                if row.kind=='PRODUCT_CHOICES' and not s.data['groups'][s.data['current_group']]['products']:row.kind='NAV'
            if row.kind=='CAROUSEL' and not carousel_enabled(s,c):
                # A disabled pilot must not strand an already queued batch.
                row.state='CANCELLED'
                db.query(Send).filter_by(run_id=run.id,kind='NAV',state='QUEUED').update({'state':'CANCELLED'},synchronize_session=False)
                for selection in row.data['selections']:
                    enqueue(db,run,s,'PRODUCT',{'group':row.data['group'],'selection':selection})
                enqueue(db,run,s,'NAV',{'group':row.data['group']});db.commit();return True
            if row.kind=='NAV':row.data={**row.data,'hide_select':fresh_carousel_selectable(db,c,run,s,row.data)}
            if row.kind in {'CART_SUMMARY_PHOTO','STAFF_CART_SUMMARY'}:
                from bicycle_live_cart import guard
                require(guard(db,c,s,run,row),'The staff cart summary changed or was disabled')
            if row.kind not in {'PRODUCT','CAROUSEL','SUMMARY','CART_SUMMARY_PHOTO','GREASE_VOICE'}:
                body,rows=options(s,row.kind,row.data);require(rows and len(rows)<=10,'No valid shopping controls available')
                require(len(body)<=1024,'Interactive shopping summary exceeds WhatsApp limit')
                row.data={**row.data,'body':body,'rows':rows}
        except Exception:
            row.data={**row.data,'failure':{'stage':'GUARD','reason':'GUARD_BLOCKED'}}
            row.state='FAILED';run.status='PAUSED';d=deepcopy(s.data);d['halted']=True;s.data=d
            audit(db,run,'PROMPT_BLOCKED',send_id=row.id);db.commit();return True
        row.state='SENDING';run.status='SENDING';db.commit();rid=row.id
    with sessions() as db:
        q.write_transaction(db);q.config(db,True)
        row=db.get(Send,rid);run=db.execute(select(Run).where(Run.id==row.run_id).with_for_update()).scalar_one();s=get(db,run);c=db.get(Conversation,run.conversation_id,populate_existing=True)
        if row.state!='SENDING' or not permitted(db,run,s):
            row.state='CANCELLED'
            if run.status=='SENDING':run.status='PAUSED';run.version+=1
            db.commit();return True
        attempted=False;stage='GUARD'
        try:
            require_reply_window(db,c)
            if row.kind in {'CART_SUMMARY_PHOTO','STAFF_CART_SUMMARY'}:
                from bicycle_live_cart import guard
                require(guard(db,c,s,run,row),'The staff cart summary changed or was disabled')
            if row.kind=='GREASE':require(grease_voice_confirmed(db,run,c,row),'Greasing explanation was not sent successfully')
            if row.kind=='GREASE_VOICE':
                import question_greasing_service as greasing
                voice,raw,duration,variant,snapshot=greasing.prepare_explanation(db,row.data)
                media=greasing.upload_whatsapp_audio(raw)
                if not isinstance(media,str) or not media.strip():raise DispatchFailure('PROVIDER','PROVIDER_REJECTED_OR_BLOCKED')
                db.refresh(c);require_reply_window(db,c);require(permitted(db,run,s),'Flow no longer available')
                stage='PROVIDER';attempted=True
                status,provider=greasing.send_whatsapp_audio(c.phone_number,media,voice=not variant,return_outcome=True)
                if status=='FAILED':raise DispatchFailure('PROVIDER','PROVIDER_REJECTED_OR_BLOCKED')
                if status!='SENT' or not isinstance(provider,str) or not 0<len(provider)<=255:
                    raise DispatchFailure('PROVIDER','TRANSPORT_UNCERTAIN' if status!='SENT' else 'MISSING_PROVIDER_ID','UNCERTAIN')
                stage='HISTORY';row.data={**row.data,'audio_snapshot':snapshot}
                db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=f'{voice.title}\n{voice.transcript}',
                    whatsapp_message_id=provider,response_kind='question_voice',send_status='sent',analytics_actor_kind='automatic',
                    _archive_bytes=raw,media_id=media,media_mime_type='audio/ogg',media_duration_seconds=duration))
                q.audit(db,run,'SERVICE_VOICE_SENT','System',voice_id=voice.id,revision=voice.revision,provider_id=provider)
                run.status='QUEUED'
            elif row.kind=='CART_SUMMARY_PHOTO':
                from whatsapp_service import send_whatsapp_image,send_whatsapp_text
                stage='PROVIDER';attempted=True
                if row.data.get('image'):
                    result=send_whatsapp_image(c.phone_number,row.data['image'],row.data['body'],return_outcome=True,return_reason=True)
                    status,provider=result[:2]
                    reason=result[2] if len(result)==3 and result[2] in FAILURE_REASONS else ('PROVIDER_REJECTED_OR_BLOCKED' if status=='FAILED' else 'TRANSPORT_UNCERTAIN')
                    if status=='FAILED':raise DispatchFailure('PROVIDER',reason)
                    if status!='SENT':raise DispatchFailure('PROVIDER',reason,'UNCERTAIN')
                else:provider=send_whatsapp_text(c.phone_number,row.data['body'],return_message_id=True)
                require(isinstance(provider,str) and 0<len(provider)<=255,'Cart summary delivery uncertain')
                stage='HISTORY';card=row.data['card']
                db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=row.data['body'],
                    whatsapp_message_id=provider,response_kind='staff_cart_photo',send_status='sent',
                    sent_by=row.data['staff_name'],analytics_actor_kind='staff',analytics_actor_id=row.data['staff_id'],
                    product_title=card['title'],variant_title=card['variant'],product_price=Decimal(card['price']),
                    product_currency='LKR',product_image_url=card['image'],product_url=card['url']))
                run.status='QUEUED'
            elif row.kind=='PRODUCT':
                from whatsapp_service import send_whatsapp_image
                stage='CATALOGUE'
                product,body,retained,card=product_preflight(row.data['selection'])
                stage='GUARD'
                db.refresh(c);require_reply_window(db,c);require(permitted(db,run,s),'Flow no longer available')
                stage='PROVIDER';attempted=True
                if direct_enabled(s):
                    result=send_whatsapp_image(c.phone_number,product['image'],body,return_outcome=True,return_reason=True,
                        reply_button={'id':f'ppb:{row.id}:0','title':direct_button_label(s,run)})
                    row.data={**row.data,'direct_selection':True}
                else:
                    result=send_whatsapp_image(c.phone_number,product['image'],body,return_outcome=True,return_reason=True)
                status,provider=result[:2]
                reason=result[2] if len(result)==3 and result[2] in FAILURE_REASONS else ('PROVIDER_REJECTED_OR_BLOCKED' if status=='FAILED' else 'TRANSPORT_UNCERTAIN')
                if status=='FAILED':raise DispatchFailure('GUARD' if reason=='CONFIGURATION_UNAVAILABLE' else 'IMAGE' if reason=='INVALID_IMAGE' else 'PROVIDER',reason)
                if status!='SENT' or not isinstance(provider,str) or not 0<len(provider)<=255:raise DispatchFailure('PROVIDER',reason if status!='SENT' else 'MISSING_PROVIDER_ID','UNCERTAIN')
                stage='HISTORY'
                p={**retained,'product_id':product['id'],'provider_id':provider}
                d=deepcopy(s.data);d['groups'][row.data['group']]['products'].append(p);s.data=d
                card.phone_number=c.phone_number;card.whatsapp_message_id=provider;db.add(card)
                run.status='QUEUED'
            elif row.kind=='CAROUSEL':
                from whatsapp_service import send_whatsapp_carousel,send_whatsapp_image
                stage='CATALOGUE';prepared=[];skipped=[]
                for selection in row.data['selections']:
                    try:prepared.append(product_preflight(selection))
                    except DispatchFailure as failure:
                        if failure.disposition!='SKIPPED':raise
                        skipped.append({'stage':failure.stage,'reason':failure.reason})
                if not prepared:raise DispatchFailure('AVAILABILITY','PRODUCT_UNAVAILABLE','SKIPPED')
                stage='GUARD';db.refresh(c);require_reply_window(db,c)
                require(permitted(db,run,s) and carousel_enabled(s,c),'Carousel no longer enabled')
                label=direct_button_label(s,run)
                intro={'තෝරන්න':'ඔබ කැමති බයිසිකලය තෝරන්න','தேர்வு':'உங்களுக்கு பிடித்த சைக்கிளை தேர்வு செய்யுங்கள்'}.get(label,'Swipe to find and select your bicycle')
                cards=[{'image':p[0]['image'],'body':carousel_caption(p[0]),'button':{'id':f'ppb:{row.id}:{i}','title':label}}
                    for i,p in enumerate(prepared)]
                stage='PROVIDER';attempted=True
                if len(cards)==1:
                    # Meta requires at least two cards. One valid item is a
                    # normal selectable image; it retains this receipt's index.
                    result=send_whatsapp_image(c.phone_number,cards[0]['image'],prepared[0][1],return_outcome=True,return_reason=True,reply_button=cards[0]['button'])
                else:result=send_whatsapp_carousel(c.phone_number,intro,cards)
                status,provider=result[:2]
                reason=result[2] if len(result)==3 and result[2] in FAILURE_REASONS else ('PROVIDER_REJECTED_OR_BLOCKED' if status=='FAILED' else 'TRANSPORT_UNCERTAIN')
                if status=='FAILED':raise DispatchFailure('GUARD' if reason=='CONFIGURATION_UNAVAILABLE' else 'PROVIDER',reason)
                if status!='SENT' or not isinstance(provider,str) or not 0<len(provider)<=255:raise DispatchFailure('PROVIDER',reason if status!='SENT' else 'MISSING_PROVIDER_ID','UNCERTAIN')
                stage='HISTORY'
                retained=[{**p[2],'product_id':p[0]['id'],'provider_id':provider,'carousel_receipt':row.id,'carousel_index':i}
                    for i,p in enumerate(prepared)]
                row.data={**row.data,'direct_selection':True,'cards':retained,'skipped':skipped,'consumed_indexes':[],
                    'format':'carousel' if len(cards)>1 else 'single'}
                d=deepcopy(s.data);d['groups'][row.data['group']]['products'].extend(retained);s.data=d
                # One real outbound message and provider delivery status; the
                # durable receipt retains each exact product, index and image.
                db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=intro+'\n\n'+'\n\n'.join(
                    f"{i+1}. {p[1]}" for i,p in enumerate(prepared)),whatsapp_message_id=provider,
                    response_kind='question_carousel',send_status='sent',analytics_actor_kind='automatic',analytics_category='products'))
                run.status='QUEUED'
            elif row.kind=='SUMMARY':
                from whatsapp_service import send_whatsapp_text
                stage='PROMPT';attempted=True
                provider=send_whatsapp_text(c.phone_number,row.data['body'],return_message_id=True);require(isinstance(provider,str) and 0<len(provider)<=255,'Summary outcome uncertain')
                run.status='QUEUED'
                db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=row.data['body'],whatsapp_message_id=provider,response_kind='customer_question',send_status='sent',analytics_actor_kind='automatic'))
            else:
                stage='PROMPT';attempted=True
                rows=row.data['rows'];provider=q.send_buttons(c.phone_number,row.data['body'],[{'id':f'ppb:{row.id}:{i}','title':label[:24]} for i,(_,label) in enumerate(rows)],list_button=t(s,10)[:20])
                require(provider,'Shopping prompt outcome uncertain')
                d=deepcopy(s.data);d['active']=row.id;s.data=d
                # The active receipt captures the final version after batch
                # creation; subsequent cart/preference changes invalidate it.
                row.version=s.version;run.provider_id=provider;run.status='WAITING'
                db.add(Message(phone_number=c.phone_number,direction='outbound',message_text=row.data['body'],whatsapp_message_id=provider,response_kind='customer_question',send_status='sent',analytics_actor_kind='staff' if row.kind=='STAFF_CART_SUMMARY' else 'automatic',analytics_actor_id=row.data.get('staff_id') if row.kind=='STAFF_CART_SUMMARY' else None,sent_by=row.data.get('staff_name') if row.kind=='STAFF_CART_SUMMARY' else None))
            if row.kind=='STAFF_CART_SUMMARY':
                q.audit(db,run,'SENT',row.data['staff_name'],provider_id=provider,options=[label[:24] for _,label in row.data['rows']])
            row.provider_id=provider;row.state='SENT';row.sent_at=datetime.utcnow();run.version+=1;run.updated_at=datetime.utcnow();c.last_message_at=run.updated_at
            apply_deferred(db,c,run,s)
            db.commit()
        except Exception as exc:
            # Classify only facts known before/after the transport boundary.
            # A crash or failed history commit after a send always stays uncertain.
            from global_ai_control import AutoReplyBlocked
            if isinstance(exc,DispatchFailure):failure=exc
            elif isinstance(exc,AutoReplyBlocked):failure=DispatchFailure('GUARD','AUTHORIZATION_BLOCKED')
            elif attempted:failure=DispatchFailure(stage,'HISTORY_UNCERTAIN' if stage=='HISTORY' else 'PROMPT_UNCERTAIN' if stage=='PROMPT' else 'TRANSPORT_UNCERTAIN','UNCERTAIN')
            else:failure=DispatchFailure(stage,'GUARD_BLOCKED' if stage=='GUARD' else 'PREFLIGHT_FAILED')
            db.rollback();q.write_transaction(db);q.config(db,True)
            row=db.get(Send,rid)
            if row.state in {'SENT','SKIPPED','FAILED'}:return True # Lost commit acknowledgement, never replay.
            run=db.execute(select(Run).where(Run.id==row.run_id).with_for_update()).scalar_one();s=get(db,run);c=db.get(Conversation,run.conversation_id)
            row.state=failure.disposition
            row.data={**row.data,'failure':{'stage':failure.stage,'reason':failure.reason}}
            if failure.disposition=='SKIPPED':
                if run.status not in q.TERMINAL and not s.data.get('halted') and permitted(db,run,s):
                    run.status='QUEUED';apply_deferred(db,c,run,s)
            else:
                if run.status not in q.TERMINAL:run.status='UNCERTAIN' if failure.disposition=='UNCERTAIN' else 'PAUSED'
                d=deepcopy(s.data);d['halted']=True;s.data=d
                db.query(Send).filter_by(run_id=run.id,state='QUEUED').update({'state':'CANCELLED'},synchronize_session=False)
            run.version+=1;run.updated_at=datetime.utcnow()
            audit(db,run,'SEND_'+failure.disposition,send_id=rid,stage=failure.stage,reason=failure.reason);db.commit()
    return True


def return_to_cart(db,run):
    s=get(db,run);require(s and s.data['mode']!='FROZEN','Confirmed checkout requires staff revision')
    from question_delivery_details import selected
    d=deepcopy(s.data);d['retained_delivery']=deepcopy(selected(run)['delivery_details']);d['mode']='BROWSE';touch(s,d)
    run.step=d['groups'][d['current_group']]['step'];prompt(db,run,s,'CART')


def checkout_summary(answer):
    d=answer['delivery_details'];language=answer.get('shopping_language','en')
    return summary(answer['cart_lines'],language)+f"\n\nPurchaser: {d.get('purchaser_name','WhatsApp purchaser')} · {d.get('purchaser_whatsapp','')}\nRecipient: {d['name']}\n{d['address']}\n{d.get('city','')}\n{d['phone1']} · {d.get('phone2','')}"


def localize_delivery(answer,stage,body,labels,listing):
    if not answer.get('cart_lines'):return body,labels,listing
    lang=answer.get('shopping_language','en')
    texts={
      'en':{'name':'Send the local delivery recipient’s full name.','address':'Send the complete Sri Lankan delivery address.','city':'Send the nearest delivery city.','phone1':'Send the local recipient’s Sri Lankan mobile number. The purchaser WhatsApp number remains separate.','phone2':'Send a second local delivery number or select Skip.','review_confirm':'Review the complete cart above. Confirm only if all bicycles, quantities, services and delivery details are correct.','assistance':'Staff assistance requested. Your cart and delivery details are retained; automatic questions are paused.'},
      'ta':{'name':'இலங்கையில் பொருளை பெறுபவரின் முழுப் பெயரை அனுப்பவும்.','address':'முழுமையான இலங்கை விநியோக முகவரியை அனுப்பவும்.','city':'அருகிலுள்ள விநியோக நகரத்தை அனுப்பவும்.','phone1':'பொருளை பெறுபவரின் இலங்கை கைபேசி எண்ணை அனுப்பவும். வாங்குபவரின் WhatsApp எண் தனியாக இருக்கும்.','phone2':'இரண்டாவது உள்ளூர் எண்ணை அனுப்பவும் அல்லது தவிர் என்பதை தேர்வு செய்யவும்.','review_confirm':'மேலே உள்ள முழு ஆர்டரை சரிபார்த்து உறுதிசெய்யவும்.','assistance':'ஊழியர் உதவி கோரப்பட்டது. உங்கள் கூடை மற்றும் விநியோக விவரங்கள் பாதுகாக்கப்பட்டுள்ளன.'}}
    if lang in texts and stage in texts[lang]:body=texts[lang][stage]
    if lang in {'en','ta'}:
        d=answer['delivery_details']
        extra={
          'en':{'name_confirm':'Use this recipient name? '+str(d.get('candidate_name','')),'city_confirm':'Use this delivery city? '+str(d.get('suggested_city','')),'contacts_confirm':'Confirm the proposed local delivery and separate purchaser numbers:\n'+str(d.get('proposed_contacts',{})),'international_role':'Is this international/landline number for the purchaser or recipient? A local Sri Lankan delivery mobile is still required.','contact_roles':'Assign every number using Primary:, Secondary:, Purchaser: or Other: on separate lines.','edit_menu':'Choose the detail to change. Other cart and delivery details remain saved.','continued_prompt':'Review the complete details above, then choose the applicable control.'},
          'ta':{'name_confirm':'இந்த பெறுபவர் பெயரை பயன்படுத்தவா? '+str(d.get('candidate_name','')),'city_confirm':'இந்த விநியோக நகரத்தை பயன்படுத்தவா? '+str(d.get('suggested_city','')),'contacts_confirm':'உள்ளூர் விநியோக மற்றும் வாங்குபவர் எண்களை உறுதிசெய்யவும்:\n'+str(d.get('proposed_contacts',{})),'international_role':'இந்த எண் வாங்குபவருடையதா அல்லது பெறுபவருடையதா? இலங்கை விநியோகத்திற்கு உள்ளூர் கைபேசி எண் தேவை.','contact_roles':'ஒவ்வொரு எண்ணையும் Primary:, Secondary:, Purchaser: அல்லது Other: என தனித்தனி வரிகளில் அனுப்பவும்.','edit_menu':'மாற்ற வேண்டிய விவரத்தை தேர்வு செய்யவும். மற்ற விவரங்கள் சேமிக்கப்பட்டுள்ளன.','continued_prompt':'மேலே உள்ள முழு விவரங்களை சரிபார்த்து தேர்வு செய்யவும்.'}}
        body=extra[lang].get(stage,body)
        if d.get('error'):body=('Please check the value before continuing.\n' if lang=='en' else 'தொடர்வதற்கு முன் விவரத்தை சரிபார்க்கவும்.\n')+body
    if lang=='ta':
        translate={'Recipient name':'பெறுபவர் பெயர்','Delivery address':'விநியோக முகவரி','City':'நகரம்','Primary telephone':'முதன்மை தொலைபேசி','Secondary telephone':'இரண்டாவது தொலைபேசி','Purchaser WhatsApp':'வாங்குபவர் WhatsApp','Greasing service':'கிரீஸ் சேவை','Confirm order':'ஆர்டரை உறுதிசெய்','Edit details':'விவரங்களை மாற்று','Skip':'தவிர்','Use this name':'இந்த பெயரை பயன்படுத்து','Enter name again':'பெயரை மீண்டும் உள்ளிடு','Use this city':'இந்த நகரை பயன்படுத்து','Enter another city':'வேறு நகரை உள்ளிடு','Use these numbers':'இந்த எண்களை பயன்படுத்து','Edit numbers':'எண்களை மாற்று','Purchaser':'வாங்குபவர்','Delivery recipient':'பொருளை பெறுபவர்','Return to summary':'சுருக்கத்திற்கு திரும்பு'}
        labels=[translate.get(v,v)[:24] for v in labels]
    return body,labels,listing


def apply_deferred(db,c,run,s):
    pending=s.data.get('deferred_correction')
    if s.data.get('halted') or s.data['mode']=='FROZEN':return
    if pending:
        d=deepcopy(s.data);d.pop('deferred_correction',None);d.pop('deferred_product',None);s.data=d
        incoming=db.get(Message,pending['inbound_id'])
        if incoming:correction(db,c,run,incoming,pending['button'])
        return
    pending=s.data.get('deferred_product')
    if pending and run.status=='WAITING':
        d=deepcopy(s.data);d.pop('deferred_product',None);s.data=d
        incoming=db.get(Message,pending['inbound_id']);row=db.get(Send,pending['row'])
        if incoming and row:receive_product(db,c,run,s,incoming,row,pending.get('choice',0))
