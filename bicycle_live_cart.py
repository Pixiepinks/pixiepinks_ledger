"""Conversation-scoped cart projection and explicitly approved staff follow-up.

Prices are the customer's retained quote, not a fresh catalogue offer. No
order is created by viewing or sending a shopping-cart summary.
"""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

from fastapi import HTTPException
from sqlalchemy import inspect
import conversation_access
import customer_questions as q
import bicycle_shopping as shop
from bicycle_shopping_models import BicycleShoppingSession as Session, BicycleShoppingMessage as Send
from models import WhatsAppConversationMessage as Message, User
from quick_message_service import require_reply_window
from settings import settings
from whatsapp_carousel_preview import _card

PHOTO = 'CART_SUMMARY_PHOTO'
PROMPT = 'STAFF_CART_SUMMARY'
STABLE = {'NAV', 'AFTER_ADD', 'CART', 'PRODUCT_CHOICES'}
ACTIVE = {'WAITING', 'QUEUED', 'SENDING'}


def _amount(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or amount > Decimal('999999999999.99'):
        raise ValueError('Invalid money')
    return amount


def fmt(value):
    return format(value, '.2f')


def _size(value):
    size=str(value or '')[:100]
    return size+'″' if re.fullmatch(r'\d+(?:\.\d+)?',size) else size


def _line(line):
    card = _card(line)
    if not card:
        raise ValueError('Invalid retained card')
    qty = line['quantity']
    if type(qty) is not int or not 1 <= qty <= 5 or type(line.get('greasing')) is not bool:
        raise ValueError('Invalid retained quantity/service')
    price = _amount(line['price'])
    service = _amount(line['service_charge'])
    if service != (_amount(line['service_unit_charge']) if line['greasing'] else Decimal('0')):
        raise ValueError('Invalid retained service')
    return {**card, 'qty': qty, 'size': _size(line.get('size')),
            'age': str(line.get('age') or '')[:100], 'gender': str(line.get('gender') or '')[:100],
            'greasing': line['greasing'], 'greasing_unit': fmt(service),
            'greasing_total': fmt(service * qty), 'subtotal': fmt(price * qty),
            'line_total': fmt((price + service) * qty)}


def digest(s, run):
    return sha256(json.dumps([s.data['lines'],shop.language_for(run.definition,s.data)],
                             sort_keys=True,separators=(',',':')).encode()).hexdigest()


def projection(s, run):
    lines = s.data.get('lines', [])
    if not isinstance(lines, list) or len(lines) > 8:
        raise ValueError('Invalid cart')
    items = [_line(line) for line in lines]
    subtotal = sum((_amount(i['subtotal']) for i in items), Decimal('0'))
    grease = sum((_amount(i['greasing_total']) for i in items), Decimal('0'))
    return items, fmt(subtotal), fmt(grease), fmt(subtotal + grease)


def preview(s, run, items, total):
    lang = shop.language_for(run.definition, s.data)
    words = shop.WORDS[lang]
    text = {
        'en': ('Here is your current bicycle cart.', 'Would you like to complete your order or change your selections?',
               'Change selections', 'Price and availability will be checked at checkout.'),
        'si': ('ඔබ දැනට තෝරාගෙන ඇති බයිසිකල් මෙන්න.', 'ඔබගේ ඇණවුම සම්පූර්ණ කරනවාද? නැත්නම් තේරීම් වෙනස් කරනවාද?',
               'තේරීම් වෙනස් කරන්න', 'ඇණවුම සම්පූර්ණ කිරීමේදී මිල සහ තොගය තහවුරු කරනු ලැබේ.'),
        'ta': ('நீங்கள் தற்போது தேர்வு செய்த சைக்கிள்கள்.', 'ஆர்டரை முடிக்க விரும்புகிறீர்களா அல்லது தேர்வுகளை மாற்றவா?',
               'தேர்வுகளை மாற்றுங்கள்', 'ஆர்டரை முடிக்கும்போது விலை மற்றும் இருப்பு சரிபார்க்கப்படும்.'),
    }[lang]
    photos=[]
    for index, item in enumerate(items):
        variant = item['variant'] if item['variant'] != 'Default Title' else ''
        size = item['size']
        caption = f"{index+1}. {item['title'][:400]}" + (f"\n{variant}" if variant else '') + (f"\n{size}" if size else '')
        caption += (f"\n{words[12]}: {item['qty']} × Rs. {Decimal(item['price']):,.2f}"
                    f"\n{words[15]}: Rs. {Decimal(item['greasing_total']):,.2f}"
                    f"\n{words[21]}: Rs. {Decimal(item['line_total']):,.2f}")
        photos.append({'card':deepcopy(item),'body':caption,'image':item['image']})
    body = f"{text[0]}\n\n{words[20]}\n{words[21]}: Rs. {Decimal(total):,.2f}\n\n{text[1]}\n{text[3]}"
    return {'photos':photos,'body':body,'rows':[('checkout',words[5]),('change',text[2]),('help',words[6])],
            'language':lang}


def _active(db, s, run):
    row = db.get(Send, s.data.get('active')) if s.data.get('active') else None
    return row if row and row.run_id == run.id else None


def _pending(db, s, run, active):
    row=active
    if not row or row.kind!='GREASE':
        row=db.query(Send).filter_by(run_id=run.id,kind='GREASE').filter(
            Send.state.in_(['QUEUED','SENDING'])).order_by(Send.sequence.desc()).first()
    if not row or row.kind!='GREASE' or row.consumed_at or row.state not in {'QUEUED','SENDING','SENT'}:
        return None
    item=row.data.get('pending')
    card=_card(item)
    if not card:return None
    try:
        return {**card,'qty':item['quantity'],'size':_size(item.get('size')),
                'greasing_possible':fmt(_amount(item['service_unit_charge'])),
                'editing':bool(row.data.get('editing'))}
    except (KeyError,TypeError,ValueError,InvalidOperation):
        return None


def _reason(db, c, user, run, s, active, pending):
    if not conversation_access.permissions(db,user,c)['can_manage']:
        return 'Only the conversation owner or administrator can send a cart summary.'
    if not settings.BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED:
        return 'Staff cart summary is not enabled.'
    if not settings.BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED or not settings.BICYCLE_FLOW_VALIDATION_ENABLED:
        return 'Checkout safeguards must be enabled.'
    control=q.config(db,optional=True)
    if not control or not control.enabled:
        return 'Customer Question Automation is disabled.'
    if any(enabled and not getattr(settings,shop.FLAGS[key]) for key,enabled in s.data.get('flags',{}).items()):
        return 'A shopping-flow feature is disabled.'
    if s.data.get('mode') != 'BROWSE' or s.data.get('halted') or run.status != 'WAITING':
        return 'The cart is not waiting for checkout. Continue the current flow or contact staff.'
    if not s.data.get('lines'):
        return 'The customer has not added a bicycle to the cart yet.'
    if pending or s.data.get('replace'):
        return 'The customer is still choosing or editing a bicycle. Let them finish first.'
    if active and active.kind==PROMPT and not active.consumed_at:
        return 'A cart summary is already waiting for the customer to respond.'
    if (not active or active.kind not in STABLE or active.state!='SENT'
            or active.consumed_at or active.version!=s.version or active.provider_id!=run.provider_id):
        return 'A different question is active. Let the customer answer it first.'
    if s.data.get('sequence',0)+len(s.data['lines'])+1>=480:
        return 'Shopping session limit reached. Staff assistance is required.'
    try:require_reply_window(db,c)
    except HTTPException:return 'WhatsApp reply window is closed. A customer reply or approved template is required.'
    return None


def _status(run,s,active,pending,items):
    if run.status in {'PAUSED','STOPPED','UNCERTAIN','WINDOW_CLOSED','COMPLETE'}:return run.status
    if s.data.get('mode')=='FROZEN':return 'ORDER_CONFIRMED'
    if s.data.get('mode')=='CHECKOUT':return 'CHECKOUT_IN_PROGRESS'
    if pending:return 'AWAITING_GREASING'
    if active and active.kind=='RECOVER_PRODUCT':return 'AWAITING_SELECTION_CONFIRMATION'
    if active and active.kind==PROMPT and not active.consumed_at:return 'SUMMARY_SENT'
    if run.status in {'QUEUED','SENDING'}:return 'UPDATING'
    return 'CHECKOUT_PENDING' if items else 'BROWSING'


def snapshot(db,c,user):
    if not inspect(db.connection()).has_table(Session.__tablename__):
        return None
    run=q.latest(db,c.id)
    s=shop.get(db,run)
    if not s or not s.data.get('flags',{}).get('cart') or s.conversation_id!=c.id:return None
    try:
        items,subtotal,grease,total=projection(s,run)
        active=_active(db,s,run);pending=_pending(db,s,run,active)
        reason=_reason(db,c,user,run,s,active,pending)
        state=_status(run,s,active,pending,items)
        if state=='UPDATING' and db.query(Send.id).filter_by(run_id=run.id,kind=PROMPT).filter(Send.state.in_(['QUEUED','SENDING'])).first():
            state='SUMMARY_QUEUED'
        preferences=[str(value)[:100] for value in s.data.get('preferences',{}).values() if isinstance(value,str)]
        return {'run_id':run.id,'run_version':run.version,'cart_version':s.version,'digest':digest(s,run),
                'status':state,'items':items,'pending':pending,'preferences':preferences,
                'subtotal':subtotal,'greasing_total':grease,'total':total,'currency':'LKR',
                'updated_at':max(s.updated_at,run.updated_at).isoformat()+'Z',
                'can_send':reason is None,'send_reason':reason,
                'can_assist':conversation_access.permissions(db,user,c)['can_manage'] and run.status=='WAITING' and not s.data.get('halted') and s.data.get('mode')!='FROZEN',
                'preview':preview(s,run,items,total) if reason is None else None}
    except (KeyError,ValueError,TypeError,InvalidOperation):
        return {'status':'REVIEW_REQUIRED','items':[],'can_send':False,'can_assist':False,
                'send_reason':'Retained cart data requires staff review.'}


def queue(db,c,user,payload):
    """Run under configuration/run locks; compare the exact preview before enqueue."""
    if set(payload)!={'action','run_id','run_version','cart_version','digest'} or payload['action'] not in {'summary','assistance'}:
        raise HTTPException(422,'Invalid cart action')
    if any(type(payload[k]) is not int for k in ('run_id','run_version','cart_version')) or not isinstance(payload['digest'],str):
        raise HTTPException(422,'Refresh the cart before acting')
    q.write_transaction(db)
    q.config(db,True)
    c=conversation_access.require_visible(db,user,c.id)
    if not conversation_access.permissions(db,user,c)['can_manage']:
        raise HTTPException(403,'Only the conversation owner or administrator can manage the cart')
    run=q.latest(db,c.id,True);s=shop.get(db,run)
    if (not s or run.id!=payload['run_id'] or run.version!=payload['run_version']
            or s.version!=payload['cart_version'] or digest(s,run)!=payload['digest']):
        raise HTTPException(409,'The customer cart or question changed. Review the latest cart before sending.')
    current=snapshot(db,c,user)
    if not current:raise HTTPException(409,'The customer cart is unavailable')
    if payload['action']=='assistance':
        if not current['can_assist']:raise HTTPException(409,'This flow cannot be paused for staff assistance')
        from bicycle_flow_reliability import staff_takeover,notify
        if not staff_takeover(db,c,user.username):raise HTTPException(409,'Flow is no longer active')
        incoming=db.query(Message).filter_by(phone_number=c.phone_number,direction='inbound').order_by(Message.created_at.desc(),Message.id.desc()).first()
        if incoming:notify(db,run,{'sequence':s.data['sequence']},incoming)
        q.audit(db,run,'SHOP_STAFF_ASSISTANCE_REQUESTED',user.username)
        return {'status':'PAUSED'}
    if not current['can_send']:raise HTTPException(409,current['send_reason'])
    if not shop.permitted(db,run,s):raise HTTPException(409,'The shopping flow is no longer available')
    require_reply_window(db,c)
    active=_active(db,s,run)
    active.consumed_at=datetime.utcnow()
    d=deepcopy(s.data);d['active']=None;shop.touch(s,d)
    plan=current['preview'];anchor=digest(s,run)
    metadata={'cart_digest':anchor,'staff_id':user.id,'staff_name':user.username}
    for photo in plan['photos']:
        shop.enqueue(db,run,s,PHOTO,{**deepcopy(photo),**metadata})
    shop.enqueue(db,run,s,PROMPT,{'body':plan['body'],'rows':plan['rows'],**metadata})
    run.version+=1;run.updated_at=datetime.utcnow()
    q.audit(db,run,'SHOP_STAFF_SUMMARY_QUEUED',user.username,line_count=len(plan['photos']))
    return {'status':'QUEUED'}


def guard(db,c,s,run,row):
    from staff_access import allowed
    actor=db.get(User,row.data.get('staff_id')) if row.data.get('staff_id') else None
    return bool(actor and actor.is_active and allowed(actor,'whatsapp')
                and conversation_access.permissions(db,actor,c)['can_manage']
                and settings.BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED and s.data.get('mode')=='BROWSE'
                and row.data.get('cart_digest')==digest(s,run))
