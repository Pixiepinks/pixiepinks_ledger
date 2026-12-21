"""Opt-in delivery transitions on the existing durable question engine.

Settings are pinned at checkout entry; legacy and already-running sessions retain
legacy semantics. Disabling a pinned capability pauses instead of reinterpreting it.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
import secrets
from fastapi import HTTPException
from settings import settings
import bicycle_contact_validation as check

FLAGS={'smart_contact':'BICYCLE_FLOW_SMART_CONTACT_ENABLED','field_edit':'BICYCLE_FLOW_FIELD_EDIT_ENABLED',
       'recipient_separation':'BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED','validation':'BICYCLE_FLOW_VALIDATION_ENABLED'}
EDIT=[('name','Recipient name'),('address','Delivery address'),('city','City'),('phone1','Primary telephone'),
      ('phone2','Secondary telephone'),('purchaser_contact','Purchaser WhatsApp'),('greasing','Greasing service'),('review','Return to summary')]
PRIMARY='බයිසිකලය භාරගන්නා පුද්ගලයාගේ දුරකථන අංකය එවන්න. අංක දෙකක් තිබේ නම් අංක දෙකම එකවර එවන්න පුළුවන්.'
PHONE_ERRORS={
 'missing':'දුරකථන අංකයක් හමු නොවීය. 0771234567 හෝ +94771234567 ලෙස එවන්න.',
 'invalid':'අංකයේ රටේ කේතය සහ ඉලක්කම් ගණන පරීක්ෂා කරන්න. අංක කිහිපයක් නම් කොමා හෝ අලුත් පේළි භාවිතා කරන්න.',
 'ambiguous':'ඇණවුම් අංක, මිල හෝ ලිපිනය වෙනුවට සම්බන්ධ කරගත හැකි දුරකථන අංක පමණක් එවන්න. විදේශ අංක සඳහා + රටේ කේතය අවශ්‍යයි.',
 'too_long':'දුරකථන අංක පමණක් කෙටි පණිවිඩයකින් එවන්න.',
 'local':'අංකය හඳුනාගත්තා. ශ්‍රී ලංකාවේ බෙදාහැරීම සඳහා භාරගන්නා පුද්ගලයාගේ දේශීය mobile අංකයක් අවශ්‍යයි. විදේශ හෝ ස්ථාවර අංකය වෙනත් සම්බන්ධතාවයක් ලෙස තබාගත හැක.',
}


def options():return {k:bool(getattr(settings,v)) for k,v in FLAGS.items()}


def checkout_options(run):
    from question_delivery_details import selected
    from bicycle_recommendation import is_bicycle_request
    answer=selected(run) or {}
    # Greasing checkout is the existing bicycle path. Reusable product checkouts
    # require a bicycle title; unrelated products retain their existing behavior.
    bicycle='greasing_service' in answer or is_bicycle_request(str(answer.get('title') or ''))
    return options() if bicycle else {k:False for k in FLAGS}


def enrolled(run):
    from question_delivery_details import selected
    a=selected(run)
    return bool(a and a.get('delivery_details',{}).get('reliability'))


def enabled(d,key):return bool(d.get('reliability',{}).get(key))


def available(d):return all(not value or getattr(settings,FLAGS[key]) for key,value in d.get('reliability',{}).items() if key in FLAGS)


def save(run,d):
    from question_delivery_details import save as retain
    retain(run,d)


def transition(run,d,stage):
    d.update(stage=stage,status='REVIEW' if stage in {'review','review_confirm'} else 'COLLECTING',sequence=d['sequence']+1)
    save(run,d);run.status='QUEUED' if d['sequence']<100 else 'PAUSED'
    run.provider_id=None;run.token=secrets.token_urlsafe(24);run.version+=1;run.updated_at=datetime.utcnow()


def prepare(run,c):
    from question_delivery_details import selected
    d=dict(selected(run)['delivery_details'])
    if enabled(d,'recipient_separation') and 'purchaser_whatsapp' not in d:
        from marketing_identity import phone
        d.update(purchaser_whatsapp=phone(c.phone_number),purchaser_name=c.customer_name or 'WhatsApp purchaser')
        save(run,d)
    return d


def guard(run):
    from question_delivery_details import selected
    d=selected(run)['delivery_details']
    if available(d):return True
    run.status='PAUSED';run.version+=1;run.updated_at=datetime.utcnow()
    return False


def prompt(run,d):
    from question_delivery_details import PROMPTS, summary, selected
    stage=d['stage'];labels=[];listing=False
    if stage=='review':body=summary(selected(run));labels=['Confirm order','Edit details']
    elif stage=='continued_prompt':
        original={**d,'stage':d['continuation_stage']}
        _,labels,listing=prompt(run,original)
        body='ඉහත සම්පූර්ණ විස්තර පරීක්ෂා කර පහත තේරීම තහවුරු කරන්න.'
    elif stage=='review_confirm':body='ඉහත සම්පූර්ණ ඇණවුම් විස්තර නිවැරදි නම් Confirm order තෝරන්න. වෙනස් කිරීමට Edit details තෝරන්න.';labels=['Confirm order','Edit details']
    elif stage=='edit_menu':body='වෙනස් කළ යුතු විස්තරය තෝරන්න. අනෙක් විස්තර වෙනස් නොවේ.';labels=[label for _,label in EDIT];listing=True
    elif stage=='contacts_confirm':
        v=d['proposed_contacts'];body='මෙම දුරකථන අංක භාවිතා කරන්නද?\n'+'\n'.join(f'{k}: {v[k]}' for k in ['phone1','phone2','purchaser_contact','international_recipient_contact'] if v.get(k))
        if v.get('other_contacts'):body+='\nOther contacts: '+', '.join(v['other_contacts'])
        labels=['Use these numbers','Edit numbers']
    elif stage=='contact_roles':
        body='මෙම අංකවල භාවිතය තහවුරු කරන්න:\n'+'\n'.join(d['pending_numbers'])+'\nPrimary: ..., Secondary: ..., Purchaser: ... ලෙස වෙන වෙනම පේළිවල එවන්න. අනෙක් අංක සඳහා Other: ... භාවිතා කරන්න. සියලු අංක සඳහන් කරන්න.'
    elif stage=='international_role':
        body='මෙම විදේශ හෝ ස්ථාවර අංකය අයිති කාටද?\n'+'\n'.join(d['pending_numbers'])+'\nශ්‍රී ලංකාවේ බෙදාහැරීම සඳහා දේශීය mobile සම්බන්ධතාවයක් අවශ්‍යයි.'
        labels=['Purchaser','Delivery recipient','Edit numbers']
    elif stage=='name_confirm':body='භාරගන්නා පුද්ගලයාගේ නම මෙයද?\n'+d['candidate_name'];labels=['Use this name','Enter name again']
    elif stage=='city_confirm':body='ඔබගේ ආසන්නතම නගරය '+d['suggested_city']+' ද?';labels=['Use this city','Enter another city']
    elif stage=='greasing_edit':
        config=run.definition['steps'][run.step].get('service',{})
        body=f"ග්‍රීස් සේවාව සඳහා ගාස්තුව Rs. {Decimal(config['charge']):,.2f}. සේවාව අවශ්‍යද?";labels=['Yes','No','Return to summary']
    elif stage=='assistance':body='මෙම විස්තරය තහවුරු කිරීමට අපගේ කාර්ය මණ්ඩලය සහාය වේවි. ඔබගේ දැනට දුන් විස්තර සුරක්ෂිතයි. Staff assistance requested; automated questions are paused.'
    else:
        body=PRIMARY if stage=='phone1' and enabled(d,'smart_contact') else 'බයිසිකලය භාරගන්නා පුද්ගලයාගේ සම්පූර්ණ නම එවන්න.' if stage=='name' and enabled(d,'recipient_separation') else 'අමතර purchaser contact අංකයක් එවන්න, නැත්නම් Skip තෝරන්න. මෙම අංකය WhatsApp සංවාදයේ අනන්‍යතාවය වෙනස් නොකරයි.' if stage=='purchaser_contact' else PROMPTS[stage]
        if stage in {'phone2','purchaser_contact'} or (stage=='city' and not enabled(d,'validation')):labels=['Skip']
        if stage=='address':body=run.definition['steps'][run.step].get('address_prompt',body)
    if d.get('error'):body=d['error']+'\n\n'+body
    from bicycle_shopping import localize_delivery
    return localize_delivery(selected(run),stage,body,labels,listing)


def notify(db,run,d,incoming):
    from models import WhatsAppConversation
    from staff_notification_models import StaffNotificationControl
    import staff_notifications as notices
    c=db.get(WhatsAppConversation,run.conversation_id);control=db.get(StaffNotificationControl,1)
    recipients=[c.assigned_to_user_id] if c.assigned_to_user_id else (control.shared_users if control else [])
    notices.best_effort(db,lambda:notices.enqueue(db,c,recipients,'MESSAGE',f'bicycle-assistance:{run.id}:{d["sequence"]}',incoming.id))


def invalid(db,run,d,incoming,error):
    from customer_questions import audit
    field=d.get('edit_field') or d['stage']
    attempts=dict(d.get('invalid_attempts',{}));attempts[field]=attempts.get(field,0)+1
    d.update(invalid_attempts=attempts,error=error)
    audit(db,run,'BICYCLE_FIELD_INVALID','Customer',field=field,attempts=attempts[field],inbound_id=incoming.id)
    if attempts[field]>=3:
        d['resume_stage']=d['stage'];d.pop('error',None)
        transition(run,d,'assistance');notify(db,run,d,incoming)
        audit(db,run,'BICYCLE_ASSISTANCE_REQUESTED','System',field=field,inbound_id=incoming.id)
    else:transition(run,d,d['stage'])


def accepted(db,run,d,incoming,field,value):
    from customer_questions import audit
    d[field]=value;d.pop('error',None);d.pop('candidate_name',None)
    attempts=dict(d.get('invalid_attempts',{}));attempts.pop(d.get('edit_field') or field,None);d['invalid_attempts']=attempts
    audit(db,run,'DELIVERY_FIELD','Customer',field=field,inbound_id=incoming.id)
    editing=d.pop('edit_field',None)
    if editing:
        if field=='address' and enabled(d,'validation'):
            suggestion=check.suggest_city(value)
            if suggestion and suggestion!=d.get('city'):d['suggested_city']=suggestion;d['edit_field']='city';transition(run,d,'city_confirm');return
        transition(run,d,'review');return
    next_stage={'name':'address','address':'city','city':'phone1','phone1':'phone2','phone2':'review','purchaser_contact':'review'}[field]
    if field=='address' and enabled(d,'validation'):
        d['schema_version']=2
        suggestion=check.suggest_city(value)
        if suggestion:d['suggested_city']=suggestion;next_stage='city_confirm'
    transition(run,d,next_stage)


def contact_input(db,run,d,incoming,raw):
    numbers,error=check.parse(raw)
    if error:
        d['detected_numbers']=numbers
        recognized=('\nහඳුනාගත් වලංගු අංක: '+', '.join(numbers)) if numbers else ''
        return invalid(db,run,d,incoming,PHONE_ERRORS[error]+recognized)
    stage=d['stage']
    if stage=='purchaser_contact':
        if len(numbers)!=1:return invalid(db,run,d,incoming,'Purchaser contact සඳහා එක් අංකයක් පමණක් එවන්න.')
        return accepted(db,run,d,incoming,stage,numbers[0])
    d['contact_target']=stage;d['pending_numbers']=numbers
    if len(numbers)>2:return transition(run,d,'contact_roles')
    local=[n for n in numbers if check.local_delivery(n)]
    foreign=[n for n in numbers if not check.local_delivery(n)]
    if foreign:
        # International/landline purpose is never silently assumed.
        return transition(run,d,'international_role' if len(foreign)==1 else 'contact_roles')
    if len(local)==2:
        d['proposed_contacts']={'phone1':local[0],'phone2':local[1]}
        return transition(run,d,'contacts_confirm')
    if stage=='phone2' and numbers[0]==d.get('phone1'):
        return invalid(db,run,d,incoming,'මෙම අංකය දැනට primary ලෙස ඇත. වෙනත් secondary අංකයක් එවන්න හෝ Skip තෝරන්න.')
    return accepted(db,run,d,incoming,stage,numbers[0])


def roles(db,run,d,incoming,raw):
    aliases={'primary':'phone1','ප්‍රධාන':'phone1','முதன்மை':'phone1','secondary':'phone2','දෙවන':'phone2','இரண்டாவது':'phone2',
             'purchaser':'purchaser_contact','ගැණුම්කරු':'purchaser_contact','வாங்குபவர்':'purchaser_contact','other':'other_contacts','වෙනත්':'other_contacts','மற்றவை':'other_contacts'}
    result={};all_numbers=[]
    for line in re.split(r'[\n;]+',raw):
        label,sep,value=line.partition(':');key=aliases.get(label.strip().casefold())
        numbers,error=check.parse(value)
        if not sep or not key or error or not numbers or (key!='other_contacts' and (len(numbers)!=1 or key in result)):
            return invalid(db,run,d,incoming,'සෑම අංකයකම භාවිතය Primary: ..., Secondary: ..., Purchaser: ... හෝ Other: ... ලෙස සඳහන් කරන්න.')
        if key in {'phone1','phone2'} and not check.local_delivery(numbers[0]):return invalid(db,run,d,incoming,PHONE_ERRORS['local'])
        result[key]=(result.get(key,[])+numbers) if key=='other_contacts' else numbers[0];all_numbers+=numbers
    if not set(d['pending_numbers']).issubset(set(all_numbers)) or len(all_numbers)!=len(set(all_numbers)) or not (result.get('phone1') or d.get('phone1')):
        return invalid(db,run,d,incoming,'ලබා දුන් සියලු අංක එක වරක් බැගින් සඳහන් කර දේශීය primary mobile අංකය තෝරන්න. අමතර අංක ඉවත් නොකරන්න.')
    if result.get('purchaser_contact') and not enabled(d,'recipient_separation'):
        return invalid(db,run,d,incoming,'Purchaser contact separation is unavailable. Staff can help assign these numbers.')
    d['proposed_contacts']=result;d['invalid_attempts']={};transition(run,d,'contacts_confirm')


def receive_text(db,run,incoming):
    from question_delivery_details import selected,valid_text
    d=dict(selected(run)['delivery_details']);stage=d['stage'];raw=incoming.message_text or ''
    if not guard(run):return
    if stage in {'review','review_confirm','continued_prompt','edit_menu','contacts_confirm','international_role','name_confirm','city_confirm','greasing_edit','assistance'}:return
    if stage=='contact_roles':return roles(db,run,d,incoming,raw)
    skip=raw.strip().casefold() in {'skip','none','no','නැහැ'}
    if skip and (stage in {'phone2','purchaser_contact'} or (stage=='city' and not enabled(d,'validation'))):return accepted(db,run,d,incoming,stage,'')
    if stage in {'phone1','phone2','purchaser_contact'} and (enabled(d,'smart_contact') or stage=='purchaser_contact'):
        return contact_input(db,run,d,incoming,raw)
    if stage=='name' and enabled(d,'validation'):
        value,error=check.person(raw)
        if value and error=='confirm':d['candidate_name']=value;return transition(run,d,'name_confirm')
        if not value:return invalid(db,run,d,incoming,'භාරගන්නා පුද්ගලයාගේ නම පමණක් එවන්න. හදිසි අංක, උපදෙස් සහ ලිපිනය ඊළඟ ප්‍රශ්නවලදී දෙන්න.')
    elif stage=='address' and enabled(d,'validation'):value=check.address(raw)
    elif stage=='city' and enabled(d,'validation'):value=check.city(raw)
    else:value=valid_text(stage,raw)
    if value is None:
        from question_delivery_details import ERRORS
        return invalid(db,run,d,incoming,ERRORS[stage])
    if stage=='name' and not enabled(d,'validation') and enabled(d,'recipient_separation'):
        value,error=check.person(raw)
        if not value:return invalid(db,run,d,incoming,'භාරගන්නා පුද්ගලයාගේ නම පමණක් එවන්න.')
    return accepted(db,run,d,incoming,stage,value)


def final_issue(db,run,answer):
    """Read-only verification. No order mutation, financial change or API send."""
    d=answer['delivery_details']
    if enabled(d,'validation'):
        if not check.person(d.get('name'))[0]:return 'name','භාරගන්නා පුද්ගලයාගේ නම නැවත තහවුරු කරන්න.'
        if not check.address(d.get('address')):return 'address','සම්පූර්ණ බෙදාහැරීමේ ලිපිනය නැවත එවන්න.'
        if not check.city(d.get('city')):return 'city','බෙදාහැරීම සඳහා නගරය අවශ්‍යයි.'
    if enabled(d,'validation') or enabled(d,'recipient_separation'):
        for field in ['phone1','phone2']:
            raw=d.get(field)
            if field=='phone2' and not raw:continue
            numbers,error=check.parse(raw)
            if error or len(numbers)!=1 or not check.local_delivery(numbers[0]):return field,PHONE_ERRORS['local']
        if d.get('phone1')==d.get('phone2'):return 'phone2','Primary සහ secondary අංක වෙනස් විය යුතුයි.'
    if enabled(d,'recipient_separation'):
        from models import WhatsAppConversation
        from marketing_identity import phone
        c=db.get(WhatsAppConversation,run.conversation_id)
        if d.get('purchaser_whatsapp')!=phone(c.phone_number):return 'purchaser_contact','Purchaser identity changed. Staff review required.'
    if answer.get('cart_lines'):
        from bicycle_shopping import validate_answer
        try:validate_answer(answer)
        except Exception:return 'product','The complete bicycle cart needs a fresh price/availability review.'
        return None
    if enabled(d,'validation'):
        from question_flow_actions import quote
        try:
            price=Decimal(answer['price']);q=quote(answer);charge=Decimal(q['charge']);total=Decimal(q['quoted_total'])
            config=run.definition['steps'][run.step].get('service',{})
            expected=Decimal(config['charge']) if q.get('accepted') else Decimal('0')
            if answer.get('currency')!='LKR' or q.get('currency')!='LKR' or answer.get('quantity',1)!=1 or any(not n.is_finite() or n<0 for n in (price,charge,total)) or charge!=expected or total!=price+charge:raise ValueError()
            if 'greasing_service' in answer and type(q.get('accepted')) is not bool:raise ValueError()
        except (KeyError,TypeError,ValueError,InvalidOperation):return 'product','Quote needs staff review; no payment instructions have been queued.'
        from shopify_catalog_service import resolve_inbox_product,ShopifyCatalogError
        from shopify_collection_service import available as in_stock
        try:product=resolve_inbox_product(answer['product_id'],answer['variant_id'])
        except (ShopifyCatalogError,KeyError):return 'product','Current product verification is unavailable. Staff will help; your selection is saved.'
        try:
            if not product or str(product['id'])!=str(answer['product_id']) or str(product['variant_id'])!=str(answer['variant_id']) or not in_stock(product) or product.get('currency')!='LKR' or Decimal(str(product['price']))!=price:
                return 'product','Product availability or price changed. Staff must review the quote with you before payment.'
        except (KeyError,TypeError,InvalidOperation):return 'product','Product verification needs staff review.'
    return None


def receive_button(db,run,incoming,choice):
    from question_delivery_details import selected,advance
    from customer_questions import audit
    if not guard(run):return
    answer=selected(run);d=dict(answer['delivery_details']);stage=d['stage']
    if stage=='continued_prompt':
        stage=d.pop('continuation_stage');d['stage']=stage;save(run,d)
    if stage in {'review','review_confirm'}:
        if choice==0:
            issue=final_issue(db,run,answer)
            if issue:
                field,error=issue
                if field=='product':d['resume_stage']='review';transition(run,d,'assistance');notify(db,run,d,incoming);audit(db,run,'BICYCLE_CONFIRMATION_BLOCKED','System',reason=error,inbound_id=incoming.id)
                else:d['edit_field']=field;invalid(db,run,d,incoming,error) if d['stage']==field else transition(run,{**d,'error':error},field)
                return
            if stage=='review_confirm':d['stage']='review';save(run,d)
            advance(db,run,incoming,choice=0,checked=True);return
        if choice==1:
            if enabled(d,'field_edit'):return transition(run,d,'edit_menu')
            if stage=='review_confirm':d['stage']='review';save(run,d)
            return advance(db,run,incoming,choice=1,checked=True)
    elif stage=='edit_menu' and 0<=choice<len(EDIT):
        field=EDIT[choice][0]
        if field=='review':return transition(run,d,'review')
        if field=='purchaser_contact' and not enabled(d,'recipient_separation'):return transition(run,{**d,'error':'Purchaser contact separation is unavailable.'},'edit_menu')
        if field=='greasing' and answer.get('cart_lines'):
            from bicycle_shopping import return_to_cart
            return return_to_cart(db,run)
        if field=='greasing':
            if 'greasing_service' not in answer:return transition(run,{**d,'error':'මෙම ඇණවුමේ optional greasing service නැත.'},'edit_menu')
            return transition(run,d,'greasing_edit')
        d['edit_field']=field;return transition(run,d,field)
    elif stage=='greasing_edit' and choice in {0,1,2}:
        if choice!=2:
            from question_delivery_details import save as retain
            decision=dict(answer['greasing_service']);decision['accepted']=choice==0
            charge=Decimal(run.definition['steps'][run.step]['service']['charge']) if choice==0 else Decimal('0')
            decision.update(charge=f'{charge:.2f}',quoted_total=f'{Decimal(answer["price"])+charge:.2f}')
            key=run.definition['steps'][run.step]['key'];run.answers={**run.answers,key:{**answer,'greasing_service':decision}}
            audit(db,run,'BICYCLE_GREASING_EDIT','Customer',accepted=choice==0,inbound_id=incoming.id)
        return transition(run,d,'review')
    elif stage in {'phone2','purchaser_contact'} and choice==0:return accepted(db,run,d,incoming,stage,'')
    elif stage=='city' and choice==0 and not enabled(d,'validation'):return accepted(db,run,d,incoming,'city','')
    elif stage=='name_confirm' and choice in {0,1}:
        return accepted(db,run,d,incoming,'name',d['candidate_name']) if choice==0 else transition(run,d,'name')
    elif stage=='city_confirm' and choice in {0,1}:
        return accepted(db,run,d,incoming,'city',d['suggested_city']) if choice==0 else transition(run,d,'city')
    elif stage=='international_role' and choice in {0,1,2}:
        if choice==2:return transition(run,d,d['contact_target'])
        if not enabled(d,'recipient_separation'):return invalid(db,run,d,incoming,'Staff assistance is needed to keep this contact separate from the purchaser identity.')
        local=[n for n in d['pending_numbers'] if check.local_delivery(n)]
        other=next(n for n in d['pending_numbers'] if not check.local_delivery(n))
        proposal={'purchaser_contact' if choice==0 else 'international_recipient_contact':other}
        if local:proposal[d['contact_target']]=local[0]
        d['proposed_contacts']=proposal;return transition(run,d,'contacts_confirm')
    elif stage=='contacts_confirm' and choice in {0,1}:
        if choice==1:return transition(run,d,d['contact_target'])
        d.update(d.pop('proposed_contacts'));d.pop('error',None)
        attempts=dict(d.get('invalid_attempts',{}));attempts.pop(d.get('edit_field') or d.get('contact_target'),None);d['invalid_attempts']=attempts
        target=d.pop('contact_target','phone1');d.pop('pending_numbers',None)
        if not check.local_delivery(d.get('phone1')):
            d['error']=PHONE_ERRORS['local'];return transition(run,d,'phone1')
        if d.get('phone1')==d.get('phone2'):return invalid(db,run,d,incoming,'Primary සහ secondary අංක වෙනස් විය යුතුයි.')
        editing=d.pop('edit_field',None)
        return transition(run,d,'review' if editing or target=='phone2' or d.get('phone2') else 'phone2')


def resume(run):
    from question_delivery_details import selected
    d=dict(selected(run)['delivery_details'])
    if not available(d):raise HTTPException(409,'Re-enable the pinned bicycle flow features before resuming this session.')
    if d['stage']=='assistance':
        stage=d.pop('resume_stage','review');d.pop('error',None);d['invalid_attempts']={}
        transition(run,d,stage)
        run.status='PAUSED'  # Existing authorized resume performs the final status transition.


def staff_takeover(db,conversation,actor):
    from customer_questions import latest,audit,TERMINAL
    run=latest(db,conversation.id,True)
    from bicycle_shopping import marked,halt
    shopping=marked(run)
    if run and run.status not in TERMINAL and (enrolled(run) or shopping):
        if shopping:halt(db,run,'takeover')
        run.status='UNCERTAIN' if run.status in {'SENDING','UNCERTAIN'} else 'PAUSED'
        run.version+=1;run.updated_at=datetime.utcnow()
        audit(db,run,'BICYCLE_STAFF_TAKEOVER',actor,note='Collected fields retained. Claimed sends cannot be automatically replayed.')
        return True
    return False
