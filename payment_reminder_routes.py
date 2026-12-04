"""Explicit operator actions; no GET triggers a provider request or a send."""
import json,csv,io
from starlette.concurrency import run_in_threadpool
from datetime import datetime
from fastapi import APIRouter,Depends,Request,HTTPException,Query
from fastapi.responses import JSONResponse,Response
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from payment_reminder_models import PaymentReminderPolicy as Policy,PaymentReminderBatch as Batch,PaymentReminderOperation as Operation,PaymentReminderResponse as FlowResponse,PaymentReminderEvent as Event
import payment_reminder_service as service
import payment_reminder_meta as meta
from settings import settings

PRIVATE={'Cache-Control':'private, no-store'}
def build_router(get_db,require_user,csrf,token,templates):
    r=APIRouter()
    def ready(db):
        if not inspect(db.connection()).has_table('payment_reminder_operations'):raise HTTPException(409,'Payment Reminder migration required; existing Inbox remains available')
    async def body(request):
        raw=await request.body()
        if len(raw)>1000000:raise HTTPException(413,'Request too large; narrow selection')
        try:p=json.loads(raw)
        except (ValueError,UnicodeDecodeError):raise HTTPException(422,'JSON object required') from None
        if not isinstance(p,dict):raise HTTPException(422,'JSON object required')
        return p
    def response(v):return JSONResponse(v,headers=PRIVATE)
    @r.get('/crm/payment-reminders')
    def page(request:Request,db=Depends(get_db),u=Depends(require_user)):
        service.authorize(u)
        return templates.TemplateResponse('payment_reminders.html',{'request':request,'user':u,'page_title':'Payment Reminders','csrf_token':token(request)},headers=PRIVATE)
    @r.get('/api/payment-reminders/bootstrap')
    def bootstrap(request:Request,db=Depends(get_db),u=Depends(require_user)):
        service.authorize(u);ready(db)
        return response({'csrf':token(request),'user':{'id':u.id,'name':u.username},'permissions':{k:service.staff_access.allowed(u,'payment_reminder.'+k) for k in ['prepare','send','bulk','drafts','responses','history','retry','review','settings','export']},'admin':u.role=='ADMIN','core_ready':settings.SALES_PIPELINE_ENABLED and settings.SALES_ORDERS_ENABLED,'flags':{'flow':settings.PAYMENT_REMINDER_FLOW_ENABLED,'bulk':settings.PAYMENT_REMINDER_BULK_SEND_ENABLED,'auto_status':settings.PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED},'policy_enabled':service.policy(db)['enabled'],'verification_current':meta.current(service.policy(db),db.get(Policy,1).verification if db.get(Policy,1) else {}),'charges':'Charges may apply — verify applicable WhatsApp messaging rates.'})
    @r.get('/api/payment-reminders/opportunities')
    def listing(request:Request,db=Depends(get_db),u=Depends(require_user)):
        ready(db);return response(service.listing(db,u,dict(request.query_params)))
    @r.get('/api/payment-reminders/context')
    def context(request:Request,db=Depends(get_db),u=Depends(require_user)):
        service.authorize(u);ready(db)
        if not settings.PAYMENT_REMINDER_FLOW_ENABLED or not settings.SALES_PIPELINE_ENABLED or not settings.SALES_ORDERS_ENABLED or not service.staff_access.allowed(u,'payment_reminder.send') or not service.staff_access.allowed(u,'payment_reminder.prepare'):return response({'eligible':False})
        c=service.policy(db);row=db.get(Policy,1)
        if not c['enabled'] or not row or not meta.current(c,row.verification):return response({'eligible':False})
        p=dict(request.query_params)
        if p.get('conversation') and not p.get('opportunity'):
            from sales_pipeline_models import SalesOpportunity
            try: conversation_id=int(p['conversation'])
            except (ValueError,TypeError):raise HTTPException(422,'Conversation ID must be an integer') from None
            matches=db.query(SalesOpportunity.id).filter_by(active_conversation_id=conversation_id).limit(2).all()
            if len(matches)!=1:return response({'eligible':False})
            p['opportunity']=str(matches[0][0])
        rows=service.project(db,service.base(db,u,p).limit(2).all(),u=u)
        if len(rows)!=1:return response({'eligible':False})
        return response({'eligible':bool(rows[0]['eligible']),'review_available':True,'opportunity_id':rows[0]['id'],'url':'/crm/payment-reminders?opportunity='+str(rows[0]['id'])})
    @r.get('/api/payment-reminders/overview')
    def overview(request:Request,db=Depends(get_db),u=Depends(require_user)):
        ready(db);return response(service.overview(db,u,dict(request.query_params)))
    @r.post('/api/payment-reminders/selection')
    async def selection(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);service.authorize(u,'prepare',True);p=await body(request);eligible_only=p.pop('eligible_only',False)
        rows=service.selected(db,u,p);chosen=[v for v in rows if v['eligible']] if eligible_only else rows
        return response({'ids':[v['id'] for v in chosen],'selected':len(chosen),'eligible':sum(v['eligible'] for v in chosen),'excluded':len(chosen)-sum(v['eligible'] for v in chosen),'missing_references':sum('MISSING_ORDER_REFERENCE' in v['reasons'] for v in chosen),'confirmed_outstanding':str(sum(__import__('decimal').Decimal(v['outstanding']) for v in chosen)),'filter_scope':p.get('filters',{}),'dispatch_limit':service.policy(db)['max_batch']})
    @r.post('/api/payment-reminders/permissions/{oid}')
    async def permission(oid:int,request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);return response({'version':service.permission(db,u,oid,await body(request))})
    @r.post('/api/payment-reminders/preview')
    async def preview(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db)
        try:b=service.preview(db,u,await body(request),request.headers.get('Idempotency-Key',''));return response(service.batch_public(db,u,b.id,'prepare'))
        except IntegrityError:db.rollback();raise HTTPException(409,'A concurrent reminder already reserves this obligation; refresh instead of retrying a send') from None
    @r.post('/api/payment-reminders/drafts')
    async def drafts(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);return response(service.prepare_drafts(db,u,await body(request)))
    @r.get('/api/payment-reminders/history')
    def history(page:int=Query(1,ge=1,le=10000),db=Depends(get_db),u=Depends(require_user)):
        ready(db);q=service.operation_scope(db,u);total=q.count();rows=q.order_by(Operation.created_at.desc(),Operation.id.desc()).offset((page-1)*25).limit(25).all()
        names=dict(db.query(service.User.id,service.User.username).filter(service.User.id.in_({op.actor_id for op in rows} or {-1})))
        return response({'rows':[{**service.public_operation(op),'operator':names.get(op.actor_id)} for op in rows],'total':total,'page':page})
    @r.get('/api/payment-reminders/batches')
    def batches(page:int=Query(1,ge=1,le=10000),db=Depends(get_db),u=Depends(require_user)):
        ready(db);service.authorize(u,'history');q=db.query(Batch)
        if u.role!='ADMIN':
            from sqlalchemy import select
            from models import WhatsAppConversation as C
            ids=service.conversation_access.scope(db.query(C.id),u).subquery()
            q=q.filter(~db.query(Operation.id).filter(Operation.batch_id==Batch.id,Operation.conversation_id.notin_(select(ids.c.id))).exists())
            if not service.staff_access.allowed(u,'payment_reminder.team'):q=q.filter(Batch.actor_id==u.id)
        # Detailed history still rechecks every conversation scope on opening.
        rows=q.order_by(Batch.created_at.desc()).offset((page-1)*25).limit(25).all()
        return response({'rows':[{'id':b.id,'status':b.status,'version':b.version,'selected':b.selection['selected'],'eligible':b.selection['eligible'],'created_at':b.created_at.isoformat()+'Z'} for b in rows],'page':page})
    @r.get('/api/payment-reminders/previews/{bid}')
    def own_preview(bid:str,db=Depends(get_db),u=Depends(require_user)):
        ready(db);return response(service.batch_public(db,u,bid,'prepare'))
    @r.get('/api/payment-reminders/batches/{bid}')
    def batch(bid:str,db=Depends(get_db),u=Depends(require_user)):
        ready(db);return response(service.batch_public(db,u,bid))
    @r.post('/api/payment-reminders/batches/{bid}/{action}')
    async def batch_action(bid:str,action:str,request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);p=await body(request)
        if action=='approve':service.approve(db,u,bid,p)
        elif action=='control':service.control(db,u,bid,p)
        else:raise HTTPException(404,'Unknown batch action')
        return response(service.batch_public(db,u,bid,'send'))
    @r.post('/api/payment-reminders/operations/{oid}/new-cycle')
    async def cycle(oid:str,request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);service.new_cycle(db,u,oid,await body(request));return response({'status':'New cycle may now be previewed; nothing sent'})
    @r.post('/api/payment-reminders/operations/{oid}/review')
    async def review(oid:str,request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);service.authorize(u,'review');p=await body(request);op=service.operation_scope(db,u).filter(Operation.id==oid).one_or_none()
        if not op:raise HTTPException(404,'Reminder not found')
        service.conversation_access.require_visible(db,u,op.conversation_id)
        if not isinstance(p.get('note'),str) or not 10<=len(p['note'])<=500:raise HTTPException(422,'Record the authorized investigation note')
        service.audit(db,u,'OUTCOME_REVIEW_NOTE',operation=op,note=p['note']);db.commit();return response({'status':op.status,'automatic_replay':False})
    @r.get('/api/payment-reminders/responses')
    def responses(category:str='',page:int=Query(1,ge=1,le=10000),db=Depends(get_db),u=Depends(require_user)):
        ready(db);service.authorize(u,'responses')
        from sqlalchemy import select
        from models import WhatsAppConversation as C
        ids=service.conversation_access.scope(db.query(C.id),u).subquery()
        q=db.query(FlowResponse,Operation).outerjoin(Operation,Operation.id==FlowResponse.operation_id)
        if u.role!='ADMIN':q=q.filter(Operation.conversation_id.in_(select(ids.c.id)))
        if category=='REVIEW_REQUIRED':q=q.filter(FlowResponse.requires_review.is_(True))
        elif category:q=q.filter(FlowResponse.category==category)
        total=q.count();rows=q.order_by(FlowResponse.id.desc()).offset((page-1)*25).limit(25).all()
        return response({'rows':[{'id':v.id,'category':v.category,'requires_review':v.requires_review,'reason':v.reason,'before':v.before,'after':v.after,'received_at':v.received_at.isoformat()+'Z','conversation_id':v.conversation_id,'operation':service.public_operation(o) if o else None} for v,o in rows],'total':total,'page':page})
    @r.post('/api/payment-reminders/settings/discover')
    async def discover(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);service.authorize(u,'settings',admin=True);p=await body(request)
        if set(p)!={'waba_id','flow_id','version'} or type(p.get('version')) is not int:raise HTTPException(422,'Candidate WABA, Flow ID and current configuration version required')
        row=db.get(Policy,1);version=row.version if row else 0
        if p['version']!=version:raise HTTPException(409,'Configuration changed; reload before retrieving metadata')
        import copy,payment_reminder_discovery as discovery
        saved=copy.deepcopy(service.policy(db))
        service.audit(db,u,'METADATA_DISCOVERY_STARTED');db.commit()
        # Release the transaction during bounded provider GETs. Only audit records are written.
        try:proposal=await run_in_threadpool(discovery.discover,p['waba_id'],p['flow_id'],saved)
        except Exception as exc:
            service.audit(db,u,'METADATA_DISCOVERY_FAILED');db.commit()
            if isinstance(exc,HTTPException):raise exc
            raise HTTPException(409,'Metadata retrieval unavailable; no configuration saved') from None
        db.refresh(u);service.authorize(u,'settings',admin=True)
        row=db.query(Policy).filter_by(id=1).populate_existing().one_or_none()
        if (row.version if row else 0)!=version:raise HTTPException(409,'Configuration changed during retrieval; reload before reviewing a fresh proposal')
        service.audit(db,u,'METADATA_DISCOVERY_COMPLETED',contract_hash=meta.fingerprint(proposal['proposed_config']));db.commit()
        return response({**proposal,'base_version':version})
    @r.get('/api/payment-reminders/settings')
    def configuration(db=Depends(get_db),u=Depends(require_user)):
        ready(db);service.authorize(u,'settings',admin=True);row=db.get(Policy,1);c=service.policy(db)
        import payment_reminder_discovery as discovery
        return response({'version':row.version if row else 0,'config':c,'verification':row.verification if row else {},'current':meta.current(c,row.verification if row else {}),'template':{'name':meta.NAME,'id':meta.TEMPLATE_ID,'language':meta.LANGUAGE,'category':'UTILITY'},'last_successful_verification':row.last_success_at.isoformat()+'Z' if row and row.last_success_at else None,'fresh_meta_verification':False,'readiness':discovery.readiness(c,row.verification if row else {})})
    @r.post('/api/payment-reminders/settings')
    async def save(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);row=service.save_policy(db,u,await body(request));return response({'version':row.version,'verification_current':False})
    @r.post('/api/payment-reminders/settings/verify')
    async def verify(request:Request,db=Depends(get_db),u=Depends(require_user)):
        csrf(request);ready(db);service.authorize(u,'settings',admin=True);p=await body(request);c=service.policy(db);row=db.get(Policy,1)
        if not row or p.get('version')!=row.version:raise HTTPException(409,'Save and review the current contract first')
        original=meta.fingerprint(c)
        row.verification={'verified':False,'reason':'REVERIFICATION_PENDING','checked_at':datetime.utcnow().isoformat()};service.audit(db,u,'VERIFICATION_STARTED',config_hash=original);db.commit()
        try:evidence=await run_in_threadpool(meta.verify,c)
        except Exception:
            service.audit(db,u,'VERIFICATION_FAILED',config_hash=original);db.commit()
            raise HTTPException(409,'Live metadata verification failed; sending remains blocked and saved configuration is retained') from None
        row=db.query(Policy).filter_by(id=1).with_for_update().one()
        if original!=meta.fingerprint(service.policy(db)):raise HTTPException(409,'Settings changed during verification; no evidence saved')
        db.refresh(u);service.authorize(u,'settings',admin=True)
        row.verification=evidence;row.last_success_at=datetime.utcnow();row.last_success_hash=original;service.audit(db,u,'LIVE_METADATA_VERIFIED',version=row.version,config_hash=original);db.commit();return response(evidence)
    @r.get('/api/payment-reminders/export/{bid}')
    def export(bid:str,db=Depends(get_db),u=Depends(require_user)):
        ready(db);service.authorize(u,'export');b,ops=service.batch_access(db,u,bid)
        out=io.StringIO();w=csv.writer(out);w.writerow(['opportunity','order_reference','dispatch','delivery','response'])
        def safe(v):
            v=str(v or '');return "'"+v if v.lstrip().startswith(('=','+','-','@')) else v
        for op in ops:w.writerow([op.opportunity_id,safe(op.snapshot['reference']),op.status,op.delivery_status,op.response_status])
        return Response(out.getvalue(),media_type='text/csv',headers={**PRIVATE,'Content-Disposition':'attachment; filename=payment-reminders.csv','X-Content-Type-Options':'nosniff'})
    return r
