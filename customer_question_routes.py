"""Private frontend configuration and per-conversation question controls."""
import json
from fastapi import APIRouter,Depends,Request,HTTPException,Query
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError


class QuestionRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def safe(request):
            try:
                response=await original(request)
            except HTTPException as exc:
                response=JSONResponse({"detail":exc.detail},status_code=exc.status_code)
            except SQLAlchemyError:
                response=JSONResponse({"detail":"Customer questions are unavailable. Refresh before trying again; do not repeat an uncertain send."},status_code=503)
            response.headers["Cache-Control"]="private, no-store"
            return response
        return safe
from models import CustomerQuestionFlow as Flow,CustomerQuestionConfig as Config,CustomerQuestionEvent as Event
import customer_questions as questions
import conversation_access


def build_router(get_db,require_user,csrf,csrf_token,templates):
    router=APIRouter(route_class=QuestionRoute)
    def admin(user):
        if user.role!='ADMIN':raise HTTPException(403,'Only administrators can configure Customer Question Automation')
    async def body(request):
        csrf(request);raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>262144:raise HTTPException(413,'Question settings are too large')
            raw.extend(chunk)
        try:
            value=json.loads(raw)
            if not isinstance(value,dict):raise ValueError()
            return value
        except (ValueError,UnicodeError):raise HTTPException(422,'Invalid question settings') from None

    @router.get('/crm/quick-messages/customer-questions')
    def page(request:Request,user=Depends(require_user)):
        admin(user)
        return templates.TemplateResponse('customer_questions.html',{'request':request,'user':user,
            'page_title':'Customer Question Automation','csrf_token':csrf_token(request)})

    @router.get('/crm/quick-messages/customer-questions/voices')
    def voices(q:str=Query('',max_length=100),db=Depends(get_db),user=Depends(require_user)):
        admin(user)
        from models import SavedVoice
        from audio_service import NORMALIZATION_VERSION
        rows=db.query(SavedVoice).filter_by(active=True,processing_status='READY',normalization_version=NORMALIZATION_VERSION)
        if q:rows=rows.filter(SavedVoice.title.ilike('%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%',escape='\\'))
        return {'voices':[{'id':v.id,'revision':v.revision,'title':v.title,'duration':v.duration_seconds} for v in rows.order_by(SavedVoice.title).limit(100)]}

    @router.post('/crm/quick-messages/customer-questions/payment-images')
    async def payment_image_upload(request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);csrf(request)
        import asyncio
        from starlette.concurrency import run_in_threadpool
        import question_payment_followup as payment
        import outbound_media_service as media
        mime=request.headers.get('content-type','').split(';')[0].strip().lower()
        if mime not in {'image/png','image/jpeg'}:raise HTTPException(415,'Upload a PNG or JPEG bank-details image')
        if not payment.image_slots.acquire(blocking=False):raise HTTPException(429,'Image uploads are busy. Try again shortly.')
        try:
            raw=bytearray()
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(raw)+len(chunk)>media.size_limit('image'):raise HTTPException(413,'Bank image exceeds the configured image size limit')
                    raw.extend(chunk)
            reference=await run_in_threadpool(payment.store_image,bytes(raw),mime)
            questions.audit(db,None,'BANK_IMAGE_UPLOADED',user.username,image_ref=reference)
            db.commit()
            return {'image_ref':reference,'preview_url':'/crm/quick-messages/customer-questions/payment-images/'+reference}
        except TimeoutError:raise HTTPException(408,'Bank image upload timed out') from None
        except media.ValidationUnavailable:raise HTTPException(503,'Image validation is temporarily unavailable. No image was saved.') from None
        finally:payment.image_slots.release()

    @router.get('/crm/quick-messages/customer-questions/payment-images/{reference}')
    def payment_image_preview(reference:str,user=Depends(require_user)):
        admin(user)
        from fastapi.responses import Response
        from question_payment_followup import read_image
        raw,mime=read_image(reference)
        return Response(raw,media_type=mime,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
            'Content-Security-Policy':"sandbox; default-src 'none'",'Referrer-Policy':'no-referrer'})

    @router.post('/crm/quick-messages/customer-questions/images')
    async def image_upload(request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);csrf(request)
        import asyncio
        from starlette.concurrency import run_in_threadpool
        import question_uploaded_images as images
        import outbound_media_service as media
        mime=request.headers.get('content-type','').split(';')[0].lower().strip()
        if mime not in {'image/png','image/jpeg'}:raise HTTPException(415,'Choose a JPG, JPEG or PNG photograph')
        if not images.slots.acquire(blocking=False):raise HTTPException(429,'Image uploads are busy; try again shortly')
        try:
            raw=bytearray()
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(raw)+len(chunk)>media.size_limit('image'):raise HTTPException(413,'Photograph exceeds the WhatsApp image limit; choose a smaller original')
                    raw.extend(chunk)
            ref=await run_in_threadpool(images.store,bytes(raw),mime)
            questions.audit(db,None,'AUTOMATION_IMAGE_UPLOADED',user.username,image_ref=ref);db.commit()
            return {'image_ref':ref,'preview_url':images.PREFIX+ref,'max_images':10,'max_bytes':media.size_limit('image')}
        except TimeoutError:raise HTTPException(408,'Photograph upload timed out') from None
        except media.ValidationUnavailable:raise HTTPException(503,'Image validator unavailable; no photograph was saved') from None
        finally:images.slots.release()

    @router.get('/crm/quick-messages/customer-questions/images/{reference}')
    def image_preview(reference:str,user=Depends(require_user)):
        admin(user)
        from fastapi.responses import Response
        from question_uploaded_images import read
        raw,mime=read(reference)
        return Response(raw,media_type=mime,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"sandbox; default-src 'none'",'Referrer-Policy':'no-referrer'})

    @router.post('/crm/whatsapp/api/conversations/{cid}/customer-questions/images/retry')
    async def retry_image(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);c=conversation_access.require_visible(db,user,cid);p=await body(request)
        if set(p)!={'run_id','version'} or type(p.get('run_id')) is not int:raise HTTPException(422,'Provide the exact run identity and current version')
        questions.write_transaction(db);control=questions.config(db,True)
        if not control.enabled:raise HTTPException(409,'Customer Question Automation is OFF')
        run=questions.latest(db,cid,True)
        if not run or run.id!=p['run_id']:raise HTTPException(409,'Run changed; refresh and review before retrying')
        from question_uploaded_images import retry
        retry(db,run,c,user,p['version']);db.commit();return {'run':questions.snapshot(run,db)}

    @router.get('/crm/quick-messages/customer-questions/collections')
    def collections(q:str=Query('',max_length=100),user=Depends(require_user)):
        admin(user)
        from shopify_catalog_service import discover_collections,ShopifyCatalogError
        from shopify_collection_service import SLOTS
        if not SLOTS.acquire(blocking=False):raise HTTPException(429,'Catalogue is busy. Please try again shortly.')
        try:return {'collections':discover_collections(q,100)}
        except ShopifyCatalogError:raise HTTPException(503,'Shopify collections are temporarily unavailable') from None
        finally:SLOTS.release()

    @router.get('/crm/quick-messages/customer-questions/products')
    def products(q:str=Query('',max_length=100),collection_id:str|None=Query(None,max_length=100,pattern=r'^gid://shopify/Collection/[0-9]{1,30}$'),cursor:str|None=Query(None,max_length=500,pattern=r'^[A-Za-z0-9_+=/.-]+$'),user=Depends(require_user)):
        admin(user)
        from shopify_catalog_service import search_products_for_inbox,ShopifyCatalogError
        try:
            if collection_id:
                from question_product_catalogue import collection_products
                return collection_products(collection_id,q)
            return search_products_for_inbox(q,20,cursor)
        except ShopifyCatalogError:raise HTTPException(503,'Product catalogue is temporarily unavailable') from None

    @router.get('/crm/quick-messages/customer-questions/api')
    def settings(request:Request,flow_id:int|None=Query(None,ge=1,le=2147483647),db=Depends(get_db),user=Depends(require_user)):
        admin(user);c=questions.config(db)
        flow=db.get(Flow,flow_id if flow_id is not None else 1)
        if flow is None:raise HTTPException(404,'Flow not found')
        if flow_id is None:return {'enabled':c.enabled,'version':c.version,'definition':flow.definition,'csrf_token':csrf_token(request)}
        return {'enabled':c.enabled,'version':c.version,'definition':flow.definition,'flow':questions.flow_snapshot(flow),
            'flows':questions.library(db,True),'csrf_token':csrf_token(request)}

    @router.post('/crm/quick-messages/customer-questions/api')
    async def save(request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);p=await body(request)
        if set(p) not in ({'enabled','version','definition'},{'enabled','version','definition','flow_id'}) or type(p.get('enabled')) is not bool or type(p.get('version')) is not int:raise HTTPException(422,'Invalid question settings')
        from settings import settings
        if p['enabled'] and not settings.META_APP_SECRET:raise HTTPException(409,'Webhook signature verification must be configured before enabling customer questions')
        definition=questions.validate(p['definition']);questions.write_transaction(db);c=questions.config(db,True)
        from question_greasing_service import verify_recordings
        verify_recordings(db,definition)
        if c.version!=p['version']:raise HTTPException(409,'Settings changed. Refresh before saving.')
        flow_id=p.get('flow_id',1)
        if type(flow_id) is not int or not 1<=flow_id<=2147483647:raise HTTPException(422,'Choose a saved flow')
        flow=db.get(Flow,flow_id)
        if flow is None or flow.archived:raise HTTPException(409,'Archived or missing flows cannot be edited')
        flow.definition=definition;flow.version+=1
        from datetime import datetime
        flow.updated_at=datetime.utcnow()
        # Conditional UPDATE also serializes concurrent SQLite editors.
        from sqlalchemy import update
        if db.execute(update(Config).where(Config.id==1,Config.version==p['version']).values(enabled=p['enabled'],definition=definition if flow_id==1 else c.definition,version=Config.version+1)).rowcount!=1:raise HTTPException(409,'Settings changed. Refresh before saving.')
        questions.audit(db,None,'CONFIGURE',user.username,enabled=p['enabled'],definition=definition,version=p['version']+1,flow_id=flow_id)
        db.commit();return {'ok':True,'version':p['version']+1}

    @router.post('/crm/quick-messages/customer-questions/flows')
    async def library_action(request:Request,db=Depends(get_db),user=Depends(require_user)):
        admin(user);p=await body(request)
        if set(p)-{'action','version','flow_id','title','enabled'} or type(p.get('version')) is not int:raise HTTPException(422,'Invalid flow action')
        questions.write_transaction(db);control=questions.config(db,True)
        if p['version']!=control.version:raise HTTPException(409,'Flow library changed. Refresh and review.')
        action=p.get('action');source=None
        if not isinstance(action,str):raise HTTPException(422,'Choose a flow action')
        if action in {'duplicate','archive','restore'}:
            if type(p.get('flow_id')) is not int or not 1<=p['flow_id']<=2147483647:raise HTTPException(422,'Choose a flow')
            source=db.get(Flow,p['flow_id'])
            if source is None:raise HTTPException(404,'Flow not found')
        if action=='toggle':
            from settings import settings
            if type(p.get('enabled')) is not bool:raise HTTPException(422,'Choose ON or OFF')
            if p['enabled'] and not settings.META_APP_SECRET:raise HTTPException(409,'Webhook signature verification must be configured before enabling customer questions')
            control.enabled=p['enabled'];control.version+=1
            questions.audit(db,None,'AUTOMATION_SWITCH',user.username,enabled=control.enabled)
            db.commit();return {'version':control.version}
        if action in {'create','duplicate'}:
            if db.query(Flow).count()>=100:raise HTTPException(409,'Flow library limit of 100 reached')
            title=p.get('title')
            if not isinstance(title,str) or not 1<=len(title.strip())<=100:raise HTTPException(422,'Flow title must be 1–100 characters')
            definition=json.loads(json.dumps(source.definition if source else questions.DEFAULT));definition['title']=title.strip()
            flow=Flow(definition=definition,created_by=user.username,archived=False,version=0);db.add(flow);db.flush()
        elif action in {'archive','restore'}:
            flow=source;flow.archived=action=='archive';flow.version+=1
        else:raise HTTPException(422,'Choose create, duplicate, archive or restore')
        from datetime import datetime
        flow.updated_at=datetime.utcnow();control.version+=1
        questions.audit(db,None,'FLOW_'+action.upper(),user.username,flow_id=flow.id,definition=flow.definition)
        db.commit();return {'flow_id':flow.id,'version':control.version}

    @router.get('/crm/whatsapp/api/conversations/{cid}/customer-questions')
    def current(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        c=conversation_access.require_visible(db,user,cid);cfg=questions.config(db);run=questions.latest(db,cid)
        from question_payment_review import eligible
        from settings import settings
        events=[]
        if run:
            events=[{'action':e.action,'actor':e.actor,'at':e.created_at.isoformat()+'Z'} for e in db.query(Event).filter_by(run_id=run.id).order_by(Event.id.desc()).limit(30)]
        import ad_flow_service
        return {'ad_automation':ad_flow_service.inbox(db,c),'enabled':cfg.enabled,'title':cfg.definition['title'],'flows':questions.library(db),'run':questions.snapshot(run,db),'history':events,
            'can_manage':conversation_access.permissions(db,user,c)['can_manage'],'can_review_payments':eligible(user) and settings.SALES_ORDERS_ENABLED and settings.SALES_PAYMENT_TRACKING_ENABLED,'csrf_token':csrf_token(request)}

    @router.post('/crm/whatsapp/api/conversations/{cid}/customer-questions')
    async def act(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        c=conversation_access.require_visible(db,user,cid)
        if not conversation_access.permissions(db,user,c)['can_manage']:raise HTTPException(403,'Only the conversation owner or administrator can manage questions')
        p=await body(request)
        if set(p)-{'action','version','flow_id','flow_version'}:raise HTTPException(422,'Invalid question action')
        # SQLite needs a real write transaction before read/compare/write operations.
        conn=db.connection()
        if conn.dialect.name=='sqlite' and not conn.connection.driver_connection.in_transaction:conn.exec_driver_sql('BEGIN IMMEDIATE')
        if 'flow_id' in p and (type(p.get('flow_version')) is not int):raise HTTPException(422,'Preview the selected flow before starting')
        run=questions.start(db,c,user,p.get('flow_id',1),p.get('flow_version')) if p.get('action')=='start' else questions.change(db,c,user,p.get('action'),p.get('version'))
        db.commit();return {'run':questions.snapshot(run,db)}
    @router.post('/crm/whatsapp/api/conversations/{cid}/live-bicycle-cart')
    async def cart_action(cid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        payload=await body(request)
        from bicycle_live_cart import queue
        result=queue(db,conversation_access.require_visible(db,user,cid),user,payload)
        db.commit();return result

    from question_payment_review import build_router as review_router
    router.include_router(review_router(get_db,require_user,csrf,body,QuestionRoute))
    return router
