"""Explicit courier actions. No financial, stock or Shopify mutations here."""
import hashlib,json,re
from datetime import datetime,timedelta
from uuid import uuid4
from sqlalchemy import func
from fastapi import HTTPException
from models import User,SalesOrder,SalesFulfillment,WhatsAppConversationMessage as Message
from courier_models import CourierImage as Image,CourierSlip as Slip,CourierSend as Send,CourierPolicy as Policy,CourierEvent as Event
from settings import settings
import courier_meta as meta
import courier_fulfillments as shipments
import conversation_access as access
import staff_access
from inbox_customer_panel import confirmed_customer_id
from quick_message_service import require_reply_window
from courier_images import normalize


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
def key(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}',value):raise HTTPException(422,'A valid action idempotency key is required')
    return value

def event(db,user,action,slip=None,send=None,detail=None,request_key=None):
    db.add(Event(actor_id=user.id if user else None,action=action,slip_id=slip.id if slip else send.slip_id if send else None,send_id=send.id if send else None,detail=detail or {},request_key=request_key))

def authorize(user,write=False,admin=False):
    if not settings.COURIER_DISPATCH_ENABLED or not settings.SALES_ORDERS_ENABLED:raise HTTPException(404,'Courier Dispatch is disabled')
    if not user.is_active or user.role not in {'ADMIN','SALES_MANAGER','SALES_AGENT','STAFF'} or not staff_access.allowed(user,'sales_orders') or not staff_access.allowed(user,'whatsapp'):raise HTTPException(403,'Order and Inbox access are required')
    if admin and user.role!='ADMIN':raise HTTPException(403,'Administrator required')
    if write:
        import main
        main._require_sales_permission(user,'dispatch')
        main._require_sales_permission(user,'fulfill_operate')

def order_access(db,user,oid,write=False,lock=False):
    authorize(user,write)
    query=db.query(SalesOrder).filter_by(id=oid).populate_existing()
    order=query.with_for_update().one_or_none() if lock else query.one_or_none()
    if not order or not order.crm_conversation_id or order.sales_channel=='POS':raise HTTPException(404,'An exact non-POS order linked to a conversation is required')
    c=access.require_owned(db,user,order.crm_conversation_id) if write else access.require_visible(db,user,order.crm_conversation_id)
    if re.sub(r'\D','',order.whatsapp_phone)!=c.phone_number:raise HTTPException(409,'Order recipient and conversation disagree; correct the association before using courier dispatch')
    from loyalty_models import LoyaltyOrderIdentity
    reviewed=db.query(LoyaltyOrderIdentity).filter_by(order_id=order.id).one_or_none()
    if reviewed and order.customer_id and reviewed.customer_id!=order.customer_id:raise HTTPException(409,'Conflicting customer identity requires review')
    return order,c

def load(db,user,sid,write=False,lock=False):
    row=db.query(Slip).filter_by(id=sid).populate_existing().with_for_update().one_or_none() if lock else db.get(Slip,sid)
    if not row:raise HTTPException(404,'Courier slip not found')
    order,c=order_access(db,user,row.order_id,write)
    if row.conversation_id!=c.id or row.recipient!=c.phone_number or row.customer_id!=confirmed_customer_id(db,order):raise HTTPException(409,'Saved slip identity changed; supervisor review required')
    if row.fulfillment_id:
        f=db.get(SalesFulfillment,row.fulfillment_id)
        if not f or f.sales_order_id!=order.id:raise HTTPException(409,'Shipment/order association mismatch')
        from models import SalesDeliveryDetail
        delivery=db.query(SalesDeliveryDetail).filter_by(fulfillment_id=f.id).one_or_none()
        if delivery and delivery.courier_name and re.sub(r'[^a-z]','',delivery.courier_name.lower()) not in {'promptxpress','promptexpress'}:raise HTTPException(409,'This shipment uses another courier; the Prompt Xpress template cannot be used')
    return row,order,c

def configuration(db):
    row=db.get(Policy,1)
    return meta.effective_config(row.data if row else {})

def verification_status(db):
    row=db.get(Policy,1);evidence=row.verification if row else {}
    if not evidence or meta.current_verification(configuration(db),evidence):return evidence
    return {**evidence,'verified':False,'requires_fresh_verification':True,'expected_language':meta.LANGUAGE}

def policy_save(db,user,values,request_key):
    authorize(user,admin=True);key(request_key)
    if not isinstance(values,dict) or set(values)!={'version','waba_id','care_phone'} or type(values['version']) is not int or not isinstance(values['waba_id'],str) or not re.fullmatch(r'\d{1,40}',values['waba_id']) or not isinstance(values['care_phone'],str) or not re.fullmatch(r'\+?[1-9]\d{7,14}',values['care_phone']):raise HTTPException(422,'Version, exact WABA ID and customer-care phone are required')
    prior=db.query(Event).filter_by(request_key=request_key).one_or_none()
    if prior:
        if prior.actor_id!=user.id or prior.detail.get('request')!=values:raise HTTPException(409,'Action key belongs to different settings')
        return prior.detail['version']
    row=db.query(Policy).filter_by(id=1).with_for_update().one_or_none()
    if values['version']!=(row.version if row else 0):raise HTTPException(409,'Settings changed; reload before saving')
    if not row:row=Policy(id=1,data=meta.DEFAULT,version=0,verification={});db.add(row)
    row.version+=1;row.data={**meta.DEFAULT,'waba_id':values['waba_id'],'care_phone':values['care_phone']};row.verification={}
    event(db,user,'POLICY_UPDATED',detail={'request':values,'version':row.version},request_key=request_key);db.commit();return row.version

def window(db,c):
    try:require_reply_window(db,c);return 'NORMAL_IMAGE'
    except HTTPException:return 'UTILITY_TEMPLATE'

def tracking(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',value.strip()):raise HTTPException(422,'Enter the actual courier tracking number (up to 100 letters/digits, dot, slash, underscore or hyphen)')
    return value.strip()

def create(db,user,oid,p,request_key):
    key(request_key);order,c=order_access(db,user,oid,True,True)
    if not isinstance(p,dict) or (not {'tracking','fulfillment_id'}<=set(p) or set(p)-{'tracking','fulfillment_id','fulfillment_review','tracking_reviewed'}):raise HTTPException(422,'Tracking and explicit shipment selection are required')
    t=tracking(p['tracking']);fid=p['fulfillment_id']
    if fid is not None and type(fid) is not int:raise HTTPException(422,'Choose an existing shipment or explicitly choose a separate unlinked slip')
    if fid:
        f=db.get(SalesFulfillment,fid)
        if not f or f.sales_order_id!=oid:raise HTTPException(422,'Choose a shipment belonging to this exact order')
    value={'order':oid,'tracking':t,'fid':fid,'actor':user.id,'recipient':c.phone_number}
    if 'fulfillment_review' in p:value.update(review=p['fulfillment_review'],tracking_reviewed=p.get('tracking_reviewed',False))
    h=digest(value)
    prior=db.query(Slip).filter_by(request_key=request_key).one_or_none()
    if prior:
        if prior.request_hash!=h:raise HTTPException(409,'Action key belongs to a different slip')
        return prior
    shipments.validate(db,order,fid,p.get('fulfillment_review'),t,p.get('tracking_reviewed',False))
    if db.query(Slip.id).filter_by(order_id=oid,tracking=t).first():raise HTTPException(409,'This tracking number already has a slip for this order. Select the existing slip instead of creating a duplicate.')
    if db.query(Send.id).join(Slip,Send.slip_id==Slip.id).filter(Slip.order_id==oid,Send.status.in_(['UPLOADING','SENDING','UNKNOWN','SUBMITTED']),Send.snapshot['tracking'].as_string()==t).first():raise HTTPException(409,'A historical notification already uses this order/tracking number. Review the original slip instead of creating a duplicate.')
    row=Slip(order_id=oid,fulfillment_id=fid,customer_id=confirmed_customer_id(db,order),conversation_id=c.id,recipient=c.phone_number,tracking=t,tracking_url=meta.TRACKING_URL,actor_id=user.id,request_key=request_key,request_hash=h)
    db.add(row);db.flush();event(db,user,'SLIP_CREATED',row,detail={'version':1,'tracking':t,'fulfillment_id':fid});db.commit();return row

def editable(db,row):
    active=db.get(Send,row.active_send_id) if row.active_send_id else None
    if active and active.status in {'UPLOADING','SENDING','UNKNOWN'}:raise HTTPException(409,'Notification outcome requires reconciliation; retain the original slip')

def change(db,user,sid,version,request_key,*,value=None,raw=None,rotation=None,remove=False,review=None,tracking_reviewed=False):
    key(request_key);row,order,c=load(db,user,sid,True,True);editable(db,row)
    fingerprint_values=[sid,version,value,hashlib.sha256(raw).hexdigest() if raw else None,rotation,remove]
    if review is not None:fingerprint_values.extend([review,tracking_reviewed])
    fingerprint=digest(fingerprint_values)
    prior=db.query(Event).filter_by(request_key=request_key).one_or_none()
    if prior:
        if prior.actor_id!=user.id or prior.detail.get('fingerprint')!=fingerprint:raise HTTPException(409,'Action key belongs to another edit')
        return row
    if type(version) is not int or row.version!=version:raise HTTPException(409,'Slip changed; reload before editing')
    shipments.validate(db,order,row.fulfillment_id,review,tracking(value) if value is not None else row.tracking,tracking_reviewed)
    before={'tracking':row.tracking,'image_id':row.image_id,'version':row.version}
    if value is not None:
        t=tracking(value)
        if db.query(Slip.id).filter(Slip.order_id==order.id,Slip.tracking==t,Slip.id!=row.id).first():raise HTTPException(409,'Another slip already uses this tracking number for this order')
        if db.query(Send.id).join(Slip,Send.slip_id==Slip.id).filter(Slip.order_id==order.id,Send.slip_id!=row.id,Send.status.in_(['UPLOADING','SENDING','UNKNOWN','SUBMITTED']),Send.snapshot['tracking'].as_string()==t).first():raise HTTPException(409,'Another slip has historical notification evidence for this tracking number; review it first')
        row.tracking=t
    if remove:row.image_id=None
    elif raw is not None or rotation is not None:
        source=db.get(Image,row.image_id) if row.image_id else None
        if raw is None and source is None:raise HTTPException(422,'Upload a slip image first')
        from outbound_media_service import size_limit
        output,sha,width,height=normalize(raw if raw is not None else source.raw,rotation or 0,maximum=size_limit('image'))
        # Serialize uploads against the policy row to enforce a global storage cap.
        policy=db.query(Policy).filter_by(id=1).with_for_update().one_or_none()
        if not policy:raise HTTPException(409,'Administrator must configure courier settings before image uploads')
        used=db.query(func.coalesce(func.sum(func.length(Image.raw)),0)).scalar()
        if used+len(output)>settings.COURIER_IMAGE_STORAGE_MAX_BYTES:raise HTTPException(409,'Private courier image storage limit reached; supervisor review required')
        image=Image(order_id=order.id,raw=output,sha256=sha,width=width,height=height,actor_id=user.id);db.add(image);db.flush();row.image_id=image.id
    row.version+=1
    event(db,user,'SLIP_UPDATED',row,detail={'before':before,'after':{'tracking':row.tracking,'image_id':row.image_id,'version':row.version},'fingerprint':fingerprint},request_key=request_key)
    db.commit();return row

def caption(reference,t,care):return f'ඔබගේ ඇණවුම කුරියර් සේවයට භාර දී ඇත.\nඇණවුම: {reference}\nPrompt Xpress\nTracking: {t}\n{meta.TRACKING_URL}\nPixiePinks Customer Care: {care}'

def preview(db,user,sid,values,request_key):
    key(request_key);row,order,c=load(db,user,sid,True,True);editable(db,row)
    if not isinstance(values,dict) or (not {'version','resend','reason'}<=set(values) or set(values)-{'version','resend','reason','fulfillment_review','tracking_reviewed'}) or type(values['resend']) is not bool or not isinstance(values['reason'],str) or len(values['reason'])>500:raise HTTPException(422,'Version, explicit resend choice and reason required')
    prior=db.query(Send).filter_by(request_key=request_key).one_or_none()
    if prior:
        if prior.slip_id!=sid or prior.actor_id!=user.id or prior.version!=values['version'] or prior.resend!=values['resend'] or prior.reason!=values['reason']:raise HTTPException(409,'Preview key belongs to another action')
        return prior
    if row.version!=values['version']:raise HTTPException(409,'Slip changed; reload before preview')
    fulfillment_review=shipments.validate(db,order,row.fulfillment_id,values.get('fulfillment_review'),row.tracking,values.get('tracking_reviewed',False))
    image=db.get(Image,row.image_id) if row.image_id else None
    if not image:raise HTTPException(422,'A valid actual courier slip image is required')
    p=configuration(db)
    if not p['care_phone']:raise HTTPException(409,'Configure the actual customer-care number before preview')
    previous=db.get(Send,row.active_send_id) if row.active_send_id else db.query(Send).filter(Send.slip_id==sid,Send.status!='PREVIEWED').order_by(Send.created_at.desc(),Send.id.desc()).first()
    if previous and (not values['resend'] or not values['reason'].strip()):raise HTTPException(409,'Existing notification: explicitly choose retry/resend and enter a reason')
    if not previous and values['resend']:raise HTTPException(422,'No previous notification to retry or resend')
    method='UTILITY_TEMPLATE' if previous and previous.error=='WINDOW_EXPIRED' else window(db,c);verified=verification_status(db)
    if method=='UTILITY_TEMPLATE' and not meta.current_verification(p,verified):raise HTTPException(409,'Verify the exact approved template before previewing a closed-window notification')
    fulfillment=db.get(SalesFulfillment,row.fulfillment_id) if row.fulfillment_id else None
    identity={'fulfillment_review':fulfillment_review,'tracking_reviewed':values.get('tracking_reviewed',False),'fulfillment_reference':fulfillment.fulfillment_reference if fulfillment else None,'shopify_fulfillment_id':fulfillment.shopify_fulfillment_id if fulfillment else None,'sender_phone_id':settings.META_WHATSAPP_PHONE_NUMBER_ID,'waba_id':p['waba_id'],'previous_send_id':row.active_send_id,'template_body':verified.get('body') if method=='UTILITY_TEMPLATE' else None,'order_id':order.id,'reference':order.internal_order_number,'shopify_order_id':order.shopify_order_id,'customer_id':row.customer_id,'cid':c.id,'recipient':row.recipient,'name':order.customer_name,'fulfillment_id':row.fulfillment_id,'tracking':row.tracking,'courier':row.courier,'url':row.tracking_url,'image_id':image.id,'sha256':image.sha256,'caption':caption(order.internal_order_number,row.tracking,p['care_phone']),'config_hash':meta.config_hash(p)}
    send=Send(slip_id=sid,actor_id=user.id,request_key=request_key,version=row.version,snapshot=identity,method=method,expires_at=datetime.utcnow()+timedelta(minutes=10),resend=values['resend'],reason=values['reason'],retry_count=(previous.retry_count+1 if previous else 0))
    db.add(send);db.flush();event(db,user,'PREVIEW_CREATED',row,send,{'method':send.method,'resend':send.resend,'reason':send.reason,'retry_count':send.retry_count,'version':send.version});db.commit();return send

def submitted(db,send,provider_id):
    """Idempotent local recording, shared by HTTP completion and signed webhook reconciliation."""
    if send.whatsapp_message_id and send.whatsapp_message_id!=provider_id:raise HTTPException(409,'Provider identity conflict requires review')
    if send.message_id:return
    s=send.snapshot
    message=Message(phone_number=s['recipient'],customer_name=s['name'],direction='outbound',message_text=s['caption']+'\n'+('Template: '+meta.NAME if send.method=='UTILITY_TEMPLATE' else 'Normal image')+'\nSending staff: '+db.get(User,send.actor_id).username,whatsapp_message_id=provider_id,response_kind='courier_dispatch',send_status='submitted',sent_by=(db.get(User,send.actor_id).username),analytics_actor_id=send.actor_id,analytics_actor_kind='staff',analytics_category='courier_dispatch')
    db.add(message);db.flush();send.message_id=message.id;send.whatsapp_message_id=provider_id;send.sent_at=send.sent_at or datetime.utcnow();send.status='SUBMITTED';send.error=None
    from models import WhatsAppMessageAttachment,WhatsAppConversation
    image=db.get(Image,s['image_id'])
    db.add(WhatsAppMessageAttachment(_archive_bytes=image.raw, message_id=message.id,media_id=send.media_id or 'courier-'+send.id,media_type='image',mime_type='image/jpeg',filename='courier-slip.jpg',caption=message.message_text,sha256=s['sha256'],file_size_bytes=len(image.raw)))
    c=db.get(WhatsAppConversation,s['cid'])
    if c and c.phone_number==s['recipient']:c.last_message_at=message.created_at
    event(db,None,'NOTIFICATION_SUBMITTED',send=send,detail={'method':send.method})

def transmit(db,user,nid,approved):
    authorize(user,True)
    if not settings.COURIER_WHATSAPP_SEND_ENABLED:raise HTTPException(404,'Courier WhatsApp sending is disabled')
    if not settings.META_APP_SECRET:raise HTTPException(409,'Verified webhook signature configuration is required before courier sending')
    attempt=db.get(Send,nid)
    if not attempt:raise HTTPException(404,'Notification not found')
    row,order,c=load(db,user,attempt.slip_id,True,True)
    db.refresh(attempt)
    if attempt.actor_id!=user.id:raise HTTPException(403,'Only the previewing staff member may confirm this notification')
    if attempt.status!='PREVIEWED':return attempt
    if approved is not True:raise HTTPException(422,'Explicit preview approval required')
    editable(db,row)
    active=db.get(Send,row.active_send_id) if row.active_send_id else None
    if active and active.id!=attempt.id and not attempt.resend:raise HTTPException(409,'Another notification already claimed this slip; review before explicit resend')
    s=attempt.snapshot
    if active and active.id!=attempt.id and active.id!=s.get('previous_send_id'):raise HTTPException(409,'Another staff notification superseded this preview; review current history')
    if row.version!=attempt.version or attempt.expires_at<=datetime.utcnow() or s['reference']!=order.internal_order_number or s['image_id']!=row.image_id:raise HTTPException(409,'Fresh notification preview required')
    shipments.validate(db,order,row.fulfillment_id,s.get('fulfillment_review'),row.tracking,s.get('tracking_reviewed',False))
    method=attempt.method
    if method=='NORMAL_IMAGE' and window(db,c)!='NORMAL_IMAGE':raise HTTPException(409,'Service window changed; preview again to explicitly approve the Utility template and possible charge')
    f=db.get(SalesFulfillment,row.fulfillment_id) if row.fulfillment_id else None
    if order.order_status in {'CANCELLED','RETURNED'} or (f and f.status not in {'DISPATCHED','IN_TRANSIT','OUT_FOR_DELIVERY','DELIVERED','DELIVERY_FAILED','RETURN_TO_SENDER'}) or (not f and order.fulfillment_status not in {'DISPATCHED','IN_TRANSIT','DELIVERED'}):raise HTTPException(409,'Record the actual dispatch using the existing fulfillment controls before sending')
    p=configuration(db)
    if s['config_hash']!=meta.config_hash(p):raise HTTPException(409,'Settings or Meta phone changed; preview again')
    # The template/account relationship is reverified even for open-window sends.
    evidence=meta.verify(p)
    if method=='UTILITY_TEMPLATE' and evidence['body']!=s['template_body']:raise HTTPException(409,'Approved template body changed; verify settings and preview again')
    image=db.get(Image,s['image_id'])
    from outbound_media_service import size_limit
    if image and len(image.raw)>size_limit('image'):raise HTTPException(409,'Slip exceeds the current configured media limit; replace and preview it again')
    if not image or hashlib.sha256(image.raw).hexdigest()!=s['sha256']:raise HTTPException(409,'Private slip integrity check failed')
    current=db.query(Send).filter_by(id=nid,status='PREVIEWED').update({'status':'UPLOADING'},synchronize_session=False)
    if not current:db.rollback();return db.get(Send,nid)
    row.active_send_id=nid;event(db,user,'SEND_CLAIMED',row,attempt,{'method':method,'verification':{k:evidence.get(k) for k in ['waba_id','phone_number_id','template_id','checked_at']}});db.commit();db.refresh(attempt)
    try:media_id=meta.upload_media(image.raw,{'filename':'courier-slip.jpg','mime_type':'image/jpeg'})
    except Exception:
        attempt.status='FAILED';attempt.error='UPLOAD_FAILED_NO_NOTIFICATION';event(db,user,'UPLOAD_FAILED',row,attempt);db.commit();return attempt
    attempt.media_id=media_id;db.commit();db.expire_all()
    # Upload is not a customer notification. Revalidate restrictions after it.
    try:
        row,order,c=load(db,user,row.id,True)
        db.refresh(user);authorize(user,True)
        shipments.validate(db,order,row.fulfillment_id,s.get('fulfillment_review'),row.tracking,s.get('tracking_reviewed',False))
        f=db.get(SalesFulfillment,row.fulfillment_id) if row.fulfillment_id else None
        if order.internal_order_number!=s['reference'] or order.order_status in {'CANCELLED','RETURNED'} or (f and f.status not in {'DISPATCHED','IN_TRANSIT','OUT_FOR_DELIVERY','DELIVERED','DELIVERY_FAILED','RETURN_TO_SENDER'}):raise HTTPException(409,'DISPATCH_CHANGED')
        if method=='NORMAL_IMAGE' and window(db,c)!='NORMAL_IMAGE':raise HTTPException(409,'WINDOW_CHANGED')
        if s['config_hash']!=meta.config_hash(configuration(db)):raise HTTPException(409,'SETTINGS_CHANGED')
        if not settings.COURIER_WHATSAPP_SEND_ENABLED:raise HTTPException(409,'SEND_DISABLED')
    except HTTPException:
        attempt.status='FAILED';attempt.error='RESTRICTION_CHANGED_NO_NOTIFICATION';event(db,user,'SEND_REVALIDATION_FAILED',row,attempt);db.commit();return attempt
    attempt.status='SENDING';db.commit()
    try:outcome,mid,error=meta.send(meta.payload(s['recipient'],media_id,s['reference'],s['tracking'],method,s['caption'],nid))
    except Exception:outcome,mid,error='UNKNOWN',None,'OUTCOME_UNCERTAIN'
    # Serialize HTTP completion with signed callback reconciliation: both paths
    # must observe the same provider/message record before inserting Inbox history.
    attempt=db.query(Send).filter_by(id=nid).populate_existing().with_for_update().one()
    if attempt.whatsapp_message_id:
        if mid and mid!=attempt.whatsapp_message_id:raise HTTPException(409,'Conflicting provider evidence; reconcile before sending')
        return attempt
    if outcome=='SUBMITTED' and mid:submitted(db,attempt,mid)
    else:attempt.status=outcome if outcome in {'FAILED','UNKNOWN'} else 'UNKNOWN';attempt.error=error
    event(db,user,'SEND_RESULT',row,attempt,{'status':attempt.status,'error':attempt.error});db.commit();return attempt

def webhook(db,provider_id,status,when,errors=None,callback=None,*,verified=False,phone_id=None,waba_id=None,recipient=None):
    if not verified or status not in {'sent','delivered','read','failed'} or not isinstance(provider_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:=+/-]{1,255}',provider_id):return
    query=db.query(Send)
    row=query.filter_by(whatsapp_message_id=provider_id).with_for_update().one_or_none()
    if not row and isinstance(callback,str) and re.fullmatch(r'courier:[0-9a-f]{32}',callback):
        row=query.filter_by(id=callback.split(':')[1]).with_for_update().one_or_none()
        if not row or row.status not in {'SENDING','UNKNOWN'} or row.whatsapp_message_id:return
        if status not in {'sent','delivered','read'}:return # Failure alone cannot prove accepted recipient content.
    if not row:return
    if phone_id!=row.snapshot.get('sender_phone_id') or waba_id!=row.snapshot.get('waba_id') or recipient!=row.snapshot['recipient']:return
    if not row.whatsapp_message_id:submitted(db,row,provider_id)
    rank={'submitted':0,'sent':1,'failed':2,'delivered':3,'read':4}
    if row.delivery_at and when<row.delivery_at or rank.get(row.delivery_status,0)>rank[status]:
        if row.message_id:db.get(Message,row.message_id).send_status=row.delivery_status or 'submitted'
        return
    if row.delivery_status==status and row.delivery_at==when:return
    row.delivery_status=status;row.delivery_at=when
    if row.message_id:db.get(Message,row.message_id).send_status=status
    code=errors[0].get('code') if isinstance(errors,list) and errors and isinstance(errors[0],dict) else None
    if status=='failed':row.error='WINDOW_EXPIRED' if code==131047 else 'DELIVERY_FAILED_META_'+str(code) if type(code) is int else 'DELIVERY_FAILED'
    elif status in {'delivered','read'}:row.error=None
    import crm_analytics_tracking
    crm_analytics_tracking.delivery(db,provider_id,status,when)
    event(db,None,'DELIVERY_STATUS',send=row,detail={'status':status,'code':code if type(code) is int else None,'at':when.isoformat()})
