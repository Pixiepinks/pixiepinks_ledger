"""Authenticated invoice workspace, immutable PDFs, explicit staff send and admin policy."""
import base64
from datetime import datetime,timedelta
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.routing import APIRoute
from fastapi.responses import Response
from sqlalchemy import select,or_
from models import CustomerQuestionRun,User,SalesOrder,WhatsAppMediaSend,WhatsAppConversationMessage
from crm_invoice_models import Invoice,InvoiceAudit,InvoiceAssociation,InvoiceArtifact,InvoiceCheckoutJob
import crm_invoice_service as service
import crm_invoice_settings as config
from settings import settings


def build_router(get_db,require_user,csrf,csrf_token,templates):
    class PrivateRoute(APIRoute):
        def get_route_handler(self):
            handler=super().get_route_handler()
            async def private(request):
                response=await handler(request);response.headers['Cache-Control']='private, no-store';response.headers['X-Content-Type-Options']='nosniff';return response
            return private
    router=APIRouter(route_class=PrivateRoute)
    async def body(request):
        csrf(request)
        try:data=await request.json()
        except ValueError:raise HTTPException(422,'Invalid JSON') from None
        service.require(isinstance(data,dict),'Expected JSON object',422);return data
    def pdf_response(raw,filename,inline=True,headers=None):
        return Response(raw,media_type='application/pdf',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
            'Content-Disposition':f'{"inline" if inline else "attachment"}; filename="{filename}"',**(headers or {})})
    @router.get('/crm/invoices')
    def workspace(request:Request,order_id:int|None=None,conversation_id:int|None=None,db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'view')
        if order_id:service.source_order(db,user,order_id)
        if conversation_id:
            import conversation_access
            conversation_access.require_visible(db,user,conversation_id)
        return templates.TemplateResponse('crm_invoices.html',{'request':request,'user':user,'page_title':'Invoices','order_id':order_id,
            'conversation_id':conversation_id,'is_admin':user.role=='ADMIN','csrf_token':csrf_token(request)},headers={'Cache-Control':'private, no-store'})
    @router.get('/api/crm-invoices/state')
    def state(request:Request,order_id:int|None=None,conversation_id:int|None=None,db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'view');q=db.query(Invoice)
        if order_id:
            service.source_order(db,user,order_id)
            aliases=db.query(InvoiceAssociation.source_key).filter_by(order_id=order_id)
            q=q.filter(or_(Invoice.order_id==order_id,Invoice.source_key.in_(aliases)))
        elif conversation_id:
            import conversation_access
            conversation_access.require_visible(db,user,conversation_id)
            orders=db.query(SalesOrder.id).filter_by(crm_conversation_id=conversation_id)
            runs=db.query(CustomerQuestionRun.id).filter_by(conversation_id=conversation_id)
            q=q.filter(or_(Invoice.order_id.in_(orders),Invoice.checkout_run_id.in_(runs)))
        elif user.role!='ADMIN':q=q.filter(Invoice.created_by==user.id)
        rows=[]
        for doc in q.order_by(Invoice.created_at.desc()).limit(100):
            try:service.load(db,user,doc.id)
            except HTTPException:continue
            item=service.public(db,doc)
            from crm_invoice_models import InvoiceSend
            sent=db.get(InvoiceSend,doc.id)
            attempt=db.query(WhatsAppMediaSend).filter_by(idempotency_key=sent.attempt_key).first() if sent else None
            message=db.get(WhatsAppConversationMessage,attempt.message_id) if attempt and attempt.message_id else None
            item['delivery_state']=message.send_status if message else 'NOT_RECORDED';rows.append(item)
        return {'invoices':rows,'permissions':{k:service.can(user,k) for k in service.PERMISSIONS},'csrf_token':csrf_token(request),
            'final_enabled':settings.CRM_INVOICE_FINAL_ENABLED,'history_limit':100}
    @router.post('/api/crm-invoices/orders/{oid}/issue')
    async def issue(oid:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        data=await body(request);service.require(not set(data)-{'kind','revision_reason'},'Unexpected document fields',422)
        from customer_questions import write_transaction
        write_transaction(db)
        order=service.source_order(db,user,oid);kind=data.get('kind','PI');key=f'order:{order.id}';run=None;step=None
        association=db.query(InvoiceAssociation).filter_by(order_id=order.id).first()
        snapshot=service.order_snapshot(db,order)
        if kind=='PI' and association:
            previous=db.query(Invoice).filter_by(source_key=association.source_key,kind='PI').order_by(Invoice.revision.desc()).first()
            if previous:
                from crm_invoice_sending import current_snapshot
                snapshot=current_snapshot(db,previous);key=association.source_key;run=db.get(CustomerQuestionRun,previous.checkout_run_id);step=previous.checkout_step
        doc=service.issue(db,user,snapshot,key,kind,order=order if not run else None,run=run,step=step,revision_reason=data.get('revision_reason'))
        db.commit();return service.public(db,doc)
    @router.get('/api/crm-invoices/orders/{oid}/preview.pdf')
    def preview_order(oid:int,kind:str='PI',db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'generate');order=service.source_order(db,user,oid);snapshot=service.order_snapshot(db,order)
        service.require(kind in {'PI','INV'},'Choose PI or INV',422)
        if kind=='INV':
            from decimal import Decimal
            service.require(settings.CRM_INVOICE_FINAL_ENABLED and order.order_status in {'CONFIRMED','PACKED_READY','DISPATCHED','DELIVERED','COMPLETED'} and Decimal(snapshot['outstanding'])==0 and Decimal(snapshot['total'])>0,'Final invoice requires an authorized order and independently verified full payment')
        snapshot['issued_date']=datetime.now(__import__('zoneinfo').ZoneInfo('Asia/Colombo')).strftime('%d %b %Y %H:%M')
        _,policy=service.policy(db);images,_=service.product_images(snapshot)
        from crm_invoice_pdf import render
        return pdf_response(render(snapshot,policy,'PREVIEW — NOT ISSUED',kind,images,sample=True),'PixiePinks-preview.pdf')
    @router.get('/api/crm-invoices/{iid}/pdf')
    def download(iid:str,inline:bool=True,db=Depends(get_db),user=Depends(require_user)):
        doc=service.load(db,user,iid,'download')
        return pdf_response(service.bytes_for(db,doc),'PixiePinks-'+doc.number+'.pdf',inline)
    @router.post('/api/crm-invoices/{iid}/send')
    async def send(iid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        data=await body(request);service.require(not set(data)-{'reviewed','conversation_id','language'},'Unexpected send fields',422)
        doc=service.load(db,user,iid,'send')
        from crm_invoice_sending import send as transmit
        result=transmit(db,user,doc,reviewed=data.get('reviewed'),conversation_id=data.get('conversation_id'),language=data.get('language','si'))
        return {'state':result.state,'invoice':service.public(db,doc)}
    @router.post('/api/crm-invoices/{iid}/archive-retry')
    async def retry(iid:str,request:Request,db=Depends(get_db),user=Depends(require_user)):
        data=await body(request);service.authorize(user,'settings');service.require(user.role=='ADMIN' and data.get('reviewed') is True,'Administrator storage review required',403)
        doc=service.load(db,user,iid);artifact=db.get(InvoiceArtifact,doc.id)
        service.require(artifact and artifact.staged and (artifact.state=='FAILED' or artifact.state=='PROCESSING' and artifact.updated_at<datetime.utcnow()-timedelta(minutes=30)),'Only failed/stale storage jobs can be requeued')
        artifact.state='PENDING';artifact.lease=None;artifact.failure=None;artifact.updated_at=datetime.utcnow()
        service.audit(db,user,'INVOICE_ARCHIVE_REQUEUED',doc);db.commit();return {'state':'PENDING'}
    @router.get('/api/crm-invoices/settings')
    def get_settings(request:Request,db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'settings');service.require(user.role=='ADMIN','Administrator required',403)
        row,p=service.policy(db)
        return {'settings':p,'version':row.version if row else 0,'csrf_token':csrf_token(request),
            'flags':{k:bool(getattr(settings,k)) for k in ['CRM_INVOICE_ENABLED','CRM_INVOICE_AUTO_GENERATE_ENABLED','CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED','CRM_INVOICE_FINAL_ENABLED','CRM_INVOICE_ARCHIVE_ENABLED']},
            'automation_owners':[{'id':a.id,'username':a.username} for a in db.query(User).filter_by(role='ADMIN',is_active=True)],
            'audit':[{'action':r.action,'created_at':r.created_at.isoformat()+'Z','detail':r.detail} for r in db.query(InvoiceAudit).filter(InvoiceAudit.invoice_id.is_(None)).order_by(InvoiceAudit.id.desc()).limit(30)]}
    @router.post('/api/crm-invoices/settings')
    async def save_settings(request:Request,db=Depends(get_db),user=Depends(require_user)):
        row=config.save(db,user,await body(request));return {'version':row.version,'saved':True}
    @router.get('/api/crm-invoices/settings/preview.pdf')
    def settings_preview(kind:str='PI',db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'settings');service.require(kind in {'PI','INV'},'Choose PI or INV',422)
        raw,proof=config.preview(db,kind)
        return pdf_response(raw,'PixiePinks-'+kind+'-review-sample.pdf',headers={'X-Invoice-Preview-Proof':proof})
    @router.post('/api/crm-invoices/settings/approve')
    async def approve(request:Request,db=Depends(get_db),user=Depends(require_user)):
        data=await body(request);service.require(not set(data)-{'version','proof','reviewed_pdf','beneficiary_verified','account_verified','bank'},'Unexpected approval fields',422)
        row=config.approve(db,user,data,bank=data.get('bank') is True);return {'version':row.version,'saved':True}
    @router.post('/api/crm-invoices/jobs/recover')
    async def recover_job(request:Request,db=Depends(get_db),user=Depends(require_user)):
        data=await body(request);service.require(not set(data)-{'source_key','action','reason'},'Unexpected recovery fields',422)
        from crm_invoice_flow import recover
        job=recover(db,user,data.get('source_key'),data.get('action'),data.get('reason'))
        return {'state':job.state}
    @router.get('/api/crm-invoices/jobs')
    def jobs(db=Depends(get_db),user=Depends(require_user)):
        service.authorize(user,'generate')
        from conversation_access import require_owned
        visible=[]
        for job in db.query(InvoiceCheckoutJob).order_by(InvoiceCheckoutJob.created_at.desc()).limit(50):
            run=db.get(CustomerQuestionRun,job.run_id)
            try:require_owned(db,user,run.conversation_id)
            except HTTPException:continue
            visible.append(job)
        return {'jobs':[{'source_key':j.source_key,'run_id':j.run_id,'invoice_id':j.invoice_id,'state':j.state,'failure':j.failure} for j in visible]}
    return router
