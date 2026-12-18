"""Private uploaded photographs and one-at-a-time durable automation dispatch.

Uses the existing run/config lock and unique run/step/position send ledger.
No deletion: references retained by other flows and run snapshots remain valid.
"""
from pathlib import Path
from datetime import datetime
from uuid import uuid4
import hashlib,os,re,threading
from fastapi import HTTPException
from models import CustomerQuestionProductSend as Item,WhatsAppConversationMessage as Message,WhatsAppMessageAttachment as Attachment
from settings import settings
import outbound_media_service as media

slots=threading.BoundedSemaphore(2)
PREFIX='/crm/quick-messages/customer-questions/images/'
INTRO=-400


def path(reference):
    if not isinstance(reference,str) or not re.fullmatch(r'[a-f0-9]{64}\.(png|jpg)',reference):raise HTTPException(422,'Select an uploaded JPG or PNG photograph')
    root=Path(settings.SAVED_VOICES_DIR).absolute()/'automation-images'
    if root.is_symlink() or any(p.is_symlink() for p in root.parents):raise HTTPException(503,'Private image storage must not use symbolic links')
    if os.getenv('RAILWAY_ENVIRONMENT_ID') or os.getenv('RAILWAY_PROJECT_ID'):
        if not any(p!=Path('/') and os.path.ismount(p) for p in [root,*root.parents]):raise HTTPException(503,'Mount a persistent Railway volume for SAVED_VOICES_DIR before uploading automation images')
    return root/reference


def read(reference):
    p=path(reference)
    try:
        if p.is_symlink():raise OSError()
        with p.open('rb') as f:raw=f.read(media.size_limit('image')+1)
    except OSError:raise HTTPException(409,'Uploaded photograph is unavailable; restore the persistent volume or replace the photograph') from None
    if not raw or len(raw)>media.size_limit('image') or hashlib.sha256(raw).hexdigest()!=reference.split('.')[0]:raise HTTPException(409,'Uploaded photograph failed integrity validation')
    return raw,'image/png' if reference.endswith('.png') else 'image/jpeg'


def store(raw,mime):
    if mime not in {'image/jpeg','image/png'}:raise HTTPException(415,'Choose a JPG, JPEG or PNG photograph')
    ext='.png' if mime=='image/png' else '.jpg'
    media.validate_file(raw,'photograph'+ext,'')  # bounded isolated decoder; no resizing/cropping/re-encoding
    reference=hashlib.sha256(raw).hexdigest()+ext;p=path(reference);temporary=p.with_name(uuid4().hex+'.tmp')
    try:
        p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with temporary.open('xb') as f:
            os.chmod(temporary,0o600);f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(temporary,p)
        fd=os.open(p.parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    except OSError:raise HTTPException(503,'Private persistent image storage is unavailable') from None
    finally:temporary.unlink(missing_ok=True)
    return reference


def validate(step):
    if set(step)-{'key','type','images','intro'} or not {'key','type','images'}<=set(step):raise HTTPException(422,'Image steps require a key and uploaded photographs only')
    images=step['images']
    if not isinstance(images,list) or not 1<=len(images)<=10:raise HTTPException(422,'Select 1–10 uploaded images per step')
    intro=step.get('intro','')
    if not isinstance(intro,str) or len(intro)>4096 or '\x00' in intro:raise HTTPException(422,'Introductory text must be at most 4096 characters')
    for image in images:
        if not isinstance(image,dict) or set(image)!={'image_ref','caption'}:raise HTTPException(422,'Each image requires its uploaded reference and optional caption')
        path(image['image_ref'])
        if not isinstance(image['caption'],str) or len(image['caption'])>1024 or '\x00' in image['caption']:raise HTTPException(422,'Each caption must be at most 1024 characters')


def verify(definition):
    for step in definition['steps']:
        if step.get('type')=='images':
            validate(step)
            for image in step['images']:read(image['image_ref'])


def positions(step):return ([INTRO] if step.get('intro','').strip() else [])+list(range(len(step['images'])))


def block(db,run,item,status,reason):
    from customer_questions import audit
    item.status=status;item.reason=reason
    run.status='UNCERTAIN' if status=='UNCERTAIN' else 'PAUSED';run.updated_at=datetime.utcnow();run.version+=1
    audit(db,run,'IMAGE_'+status,'System',step=run.step,position=item.position,reason=reason)


def claim(db,run):
    from question_flow_actions import advance
    step=run.definition['steps'][run.step]
    for position in positions(step):
        item=db.query(Item).filter_by(run_id=run.id,step=run.step,position=position).one_or_none()
        if item and item.status=='SENT':
            if db.query(Message).filter_by(whatsapp_message_id=item.provider_id,send_status='failed').first():block(db,run,item,'UNCERTAIN','Previously accepted image/text failed delivery; review before proceeding');return False
            continue
        if item is None:
            db.add(Item(run_id=run.id,step=run.step,position=position,status='SENDING'));return True
        if item.status=='QUEUED':item.status='SENDING';return True
        run.status='UNCERTAIN' if item.status in {'SENDING','UNCERTAIN'} else 'PAUSED';run.version+=1;return False
    advance(run);return False


def send_claimed(db,run,conversation):
    from customer_questions import audit
    from question_flow_actions import advance
    from quick_message_service import require_reply_window
    step=run.definition['steps'][run.step];item=db.query(Item).filter_by(run_id=run.id,step=run.step,status='SENDING').one()
    if item.position==INTRO:
        from whatsapp_service import send_whatsapp_text
        try:provider=send_whatsapp_text(conversation.phone_number,step['intro'],return_message_id=True)
        except Exception:provider=None
        outcome='SENT' if isinstance(provider,str) and 1<=len(provider)<=255 else 'OUTCOME_UNCERTAIN'
        text=step['intro'];data=None
    else:
        image=step['images'][item.position]
        try:
            raw,mime=read(image['image_ref']);data={'filename':'photograph.png' if mime=='image/png' else 'photograph.jpg','media_type':'image','mime_type':mime,'caption':image['caption']}
            media_id=media.upload_media(raw,data)
            if not isinstance(media_id,str) or not 1<=len(media_id)<=255:raise ValueError()
        except media.MediaUploadFailed as exc:
            item.audio_snapshot={'image_ref':image['image_ref'],'upload_diagnostic':exc.diagnostic}
            status=exc.diagnostic.get('http_status')
            block(db,run,item,'FAILED',f'PRE_SEND: Meta media upload failed (HTTP {status or "unavailable"}); review integration before retry. No image message submitted.');return
        except Exception:
            block(db,run,item,'FAILED','PRE_SEND: image validation/storage/upload failed; no image message submitted. Explicit retry available.');return
        item.audio_snapshot={'image_ref':image['image_ref'],'media_id':media_id}
        try:db.refresh(conversation);require_reply_window(db,conversation)
        except HTTPException:
            block(db,run,item,'FAILED','PRE_SEND: WhatsApp reply window closed after upload; no image message submitted.');run.status='WINDOW_CLOSED';return
        try:outcome,provider=media.send_media(conversation.phone_number,media_id,data)
        except Exception:outcome,provider='OUTCOME_UNCERTAIN',None
        text=image['caption']
    item.audio_snapshot={**(item.audio_snapshot or {}),'outcome':outcome}
    if outcome!='SENT' or not isinstance(provider,str) or not 1<=len(provider)<=255:
        block(db,run,item,'FAILED' if outcome=='SEND_FAILED' else 'UNCERTAIN','Meta explicitly rejected this message; explicit retry available.' if outcome=='SEND_FAILED' else 'Submission outcome uncertain. Check chat and provider records; automatic/manual replay is blocked.');return
    item.status='SENT';item.provider_id=provider;item.reason=None
    message=Message(phone_number=conversation.phone_number,direction='outbound',message_text=text,whatsapp_message_id=provider,response_kind='automation_image' if data else 'customer_question',send_status='sent',analytics_actor_kind='automatic')
    db.add(message);db.flush()
    if data:db.add(Attachment(_archive_bytes=raw, message_id=message.id,media_type='image',media_id=media_id,mime_type=data['mime_type'],filename=data['filename'],caption=text,file_size_bytes=len(raw)))
    conversation.last_message_at=max(conversation.last_message_at or datetime.utcnow(),datetime.utcnow())
    audit(db,run,'UPLOADED_IMAGE_SENT' if data else 'IMAGE_INTRO_SENT','System',step=run.step,position=item.position,provider_id=provider)
    # One durable claim/commit per image. Only advance after the final accepted message.
    if item.position==positions(step)[-1]:advance(run)
    else:run.status='QUEUED';run.updated_at=datetime.utcnow();run.version+=1


def retry(db,run,conversation,user,version):
    from quick_message_service import require_reply_window
    from customer_questions import audit
    if type(version) is not int or version!=run.version or run.status not in {'PAUSED','WINDOW_CLOSED'} or run.step>=len(run.definition['steps']) or run.definition['steps'][run.step].get('type')!='images':raise HTTPException(409,'Image step changed or is not safely retryable; refresh and review')
    item=db.query(Item).filter_by(run_id=run.id,step=run.step,status='FAILED').one_or_none()
    if not item:raise HTTPException(409,'Only a definitively failed image can be retried; uncertain/in-flight sends are never replayed')
    require_reply_window(db,conversation)
    import ad_flow_service
    if not ad_flow_service.guard_run(db,run,conversation):raise HTTPException(409,'Existing ad automation safeguards block this retry')
    item.status='QUEUED';item.reason=None;run.status='QUEUED';run.version+=1;run.updated_at=datetime.utcnow();audit(db,run,'IMAGE_RETRY_APPROVED',user.username,position=item.position,step=run.step)


def image_for_message(db,conversation_id,provider):
    from models import CustomerQuestionRun as Run
    item=db.query(Item).join(Run,Run.id==Item.run_id).filter(Run.conversation_id==conversation_id,Item.provider_id==provider).one_or_none()
    if not item or not item.audio_snapshot or 'image_ref' not in item.audio_snapshot:raise HTTPException(404,'Automation photograph unavailable')
    return read(item.audio_snapshot['image_ref'])
