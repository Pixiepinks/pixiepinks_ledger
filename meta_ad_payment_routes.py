"""Admin-only advertising finance endpoints. No Meta/Shopify network client."""
import io,csv,hashlib
from fastapi import Depends,Request,HTTPException
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError,DBAPIError
from starlette.concurrency import run_in_threadpool
from settings import settings
from meta_ad_payments_models import AdPayment as Payment,AdPaymentVersion as Version,AdPaymentEvidence as Evidence
import meta_ad_payments as service
import meta_ad_costs as costs

PRIVATE={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"sandbox; default-src 'none'",'Referrer-Policy':'no-referrer'}

def build(r,get_db,admin,csrf,body,response):
    def gate(db):
        if not settings.META_AD_PAYMENTS_ENABLED or not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Advertising payments disabled')
        if not costs.ready(db):raise HTTPException(409,'Advertising payment migration required')
    @r.get('/api/meta-intelligence/ad-payments')
    def listing(date_from:str='',date_to:str='',q:str='',bank:str='',status:str='',offset:int=0,sort:str='date',account_id:str|None=None,db=Depends(get_db),user=Depends(admin)):
        gate(db);service.scope(account_id)
        if len(q)>160 or len(bank)>160 or not 0<=offset<=10000:raise HTTPException(422,'Narrow payment filters')
        return response(service.workspace(db,date_from,date_to,q,bank,status,offset,sort))
    @r.get('/api/meta-intelligence/ad-payments-export')
    def export(date_from:str='',date_to:str='',q:str='',bank:str='',status:str='',offset:int=0,sort:str='date',db=Depends(get_db),user=Depends(admin)):
        gate(db);data=service.workspace(db,date_from,date_to,q,bank,status,offset,sort)
        from meta_ads_routes import csv_cell
        fields=['reference','payment_date','account_id','kind','usd','non_ad_usd','eligible_advertising_usd','lkr','all_in_rate','fx_only_rate','status','reconciliation_status','allocated_usd','unallocated_usd','bank','fees','taxes'];out=io.StringIO();writer=csv.writer(out);writer.writerow(['Payment-date cash-flow scope; current page only']);writer.writerow(fields)
        for row in data['rows']:writer.writerow([csv_cell(row[k]) for k in fields])
        return Response(out.getvalue(),media_type='text/csv',headers={**PRIVATE,'Content-Disposition':'attachment; filename="advertising-payments.csv"'})
    @r.get('/api/meta-intelligence/ad-payments/{pid}')
    def detail(pid:str,history_offset:int=0,allocation_offset:int=0,audit_offset:int=0,db=Depends(get_db),user=Depends(admin)):
        gate(db);p,v=service.load(db,pid);
        if not 0<=allocation_offset<=100000:raise HTTPException(422,'Invalid allocation page')
        data=service.payment_detail(db,p,v,allocation_offset=allocation_offset)
        if not 0<=history_offset<=10000:raise HTTPException(422,'Invalid history page')
        history_query=db.query(Version).filter_by(payment_id=p.id);data['history_total']=history_query.count();data['history_offset']=history_offset
        versions=history_query.order_by(Version.version.desc()).offset(history_offset).limit(100).all()
        data['history']=[{'version':r.version,'previous_version':r.previous_version,'correction_of_version':r.data.get('correction_of_version'),'reversal_of_version':r.data.get('reversal_of_version'),'status':r.status if r.version==p.current_version else 'SUPERSEDED','kind':r.kind,'non_ad_usd':str(r.non_ad_usd),'fees':str(r.fees),'taxes':str(r.taxes),'payment_date':str(r.payment_date),'recorded_status':r.status,'reason':r.reason,'actor_id':r.actor_id,'at':r.created_at.isoformat()+'Z','usd':str(r.usd),'lkr':str(r.lkr)} for r in versions]
        data['evidence']=[{'id':e.id,'kind':e.kind,'version':e.payment_version,'url':'/api/meta-intelligence/ad-payment-evidence/'+str(e.id)} for e in db.query(Evidence).filter(Evidence.payment_id==p.id,Evidence.payment_version.in_([v.version for v in versions])).order_by(Evidence.id).limit(500)]
        from meta_intelligence_models import MetaIntelligenceAudit
        if not 0<=audit_offset<=100000:raise HTTPException(422,'Invalid audit page')
        audit_query=db.query(MetaIntelligenceAudit).filter(MetaIntelligenceAudit.detail['payment_id'].as_string()==p.id);data['audit_total']=audit_query.count();data['audit_offset']=audit_offset
        data['audit']=[{'action':e.action,'actor_id':e.actor_id,'at':e.created_at.isoformat()+'Z','detail':{k:v for k,v in e.detail.items() if k not in {'cache_facts','affected_costs'}},'snapshot_url':'/api/meta-intelligence/ad-payment-audit/'+str(e.id)} for e in audit_query.order_by(MetaIntelligenceAudit.id.desc()).offset(audit_offset).limit(100)]
        return response(data)
    @r.get('/api/meta-intelligence/ad-payments/{pid}/versions/{version}')
    def version_snapshot(pid:str,version:int,db=Depends(get_db),user=Depends(admin)):
        gate(db);p,_=service.load(db,pid);v=db.query(Version).filter_by(payment_id=p.id,version=version).first()
        if not v:raise HTTPException(404,'Immutable payment version unavailable')
        import json
        data={k:getattr(v,k) for k in ['version','previous_version','status','kind','non_ad_usd','payment_date','usd','lkr','fees','taxes','data','reason','actor_id','created_at']}
        return Response(json.dumps(data,default=str,indent=2),media_type='application/json',headers={**PRIVATE,'Content-Disposition':'attachment; filename="ad-payment-version.json"'})
    @r.post('/api/meta-intelligence/ad-payments/{action}')
    async def action(action:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        gate(db);csrf(request);p=await body(request)
        if not isinstance(p,dict):raise HTTPException(422,'Object required')
        try:
            if action=='calculate':return response(service.calculated(p))
            if action=='create':row=service.create(db,user,p);db.commit();return response({'id':row.id,'revision':row.revision})
            if action=='default-preview':return response(service.default_preview(db,p))
            if action=='default-save':row=service.save_default(db,user,p);db.commit();return response({'saved':True,'version':row.version})
            raise HTTPException(404,'Unknown action')
        except (IntegrityError,DBAPIError):db.rollback();raise HTTPException(409,'Financial ledger changed or conflicts with a database constraint; reload') from None
        except HTTPException:db.rollback();raise
    @r.post('/api/meta-intelligence/ad-payments/{pid}/{action}')
    async def payment_action(pid:str,action:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        gate(db);csrf(request);p=await body(request)
        if not isinstance(p,dict):raise HTTPException(422,'Object required')
        try:
            if action=='transition':row=service.transition(db,user,pid,p);db.commit();return response({'id':row.id,'revision':row.revision})
            if action=='allocation-preview':return response(service.allocation_preview(db,pid,p))
            if action=='allocate':data=service.allocate(db,user,pid,p);db.commit();return response(data)
            raise HTTPException(404,'Unknown action')
        except (IntegrityError,DBAPIError):db.rollback();raise HTTPException(409,'Allocation conflicts with the current ledger; refresh the complete preview') from None
        except HTTPException:db.rollback();raise
    @r.post('/api/meta-intelligence/ad-payments/{pid}/evidence/{kind}')
    async def upload(pid:str,kind:str,revision:int,request:Request,db=Depends(get_db),user=Depends(admin)):
        gate(db);csrf(request)
        if kind not in {'META_RECEIPT','BANK_DEDUCTION'}:raise HTTPException(422,'Select Meta receipt or bank deduction evidence')
        p,v=service.load(db,pid,revision)
        if v.status!='DRAFT':raise HTTPException(409,'Evidence can only be added to a current draft')
        if v.kind=='BILLING_CREDIT' and kind!='META_RECEIPT':raise HTTPException(422,'Non-cash credits require a Meta credit memo, not bank deduction evidence')
        mime=request.headers.get('content-type','').split(';')[0]
        if mime not in {'image/png','image/jpeg','application/pdf'}:raise HTTPException(422,'Upload a JPEG/PNG receipt image or PDF, not a full bank statement')
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>12_000_000:raise HTTPException(413,'Evidence exceeds 12 MB')
        if mime=='application/pdf':
            from outbound_media_service import validate_file
            await run_in_threadpool(validate_file,bytes(raw),'ad-payment-evidence.pdf','');data=bytes(raw);mime='application/pdf'
        else:
            from courier_images import normalize
            data,_,_,_=await run_in_threadpool(normalize,bytes(raw));mime='image/jpeg'
        db.refresh(user)
        if not user.is_active or user.role!='ADMIN':raise HTTPException(403,'Administrator required')
        p,v=service.load(db,pid,revision,True)
        if v.status!='DRAFT':raise HTTPException(409,'Payment review changed during upload')
        sha=hashlib.sha256(data).hexdigest();old=db.query(Evidence).filter_by(payment_id=p.id,payment_version=v.version,sha256=sha).first()
        if old:return response({'id':old.id,'created':False})
        if db.query(Evidence).filter_by(payment_id=p.id,payment_version=v.version).count()>=5:raise HTTPException(409,'At most five evidence files per draft version')
        used=db.query(func.coalesce(func.sum(func.length(Evidence.raw)),0)).join(Payment,Payment.id==Evidence.payment_id).filter(Payment.account_id==p.account_id).scalar()
        if used+len(data)>100_000_000:raise HTTPException(409,'Private advertising evidence storage limit reached')
        e=Evidence(payment_id=p.id,payment_version=v.version,kind=kind,mime=mime,raw=data,sha256=sha,actor_id=user.id);db.add(e);p.revision+=1;db.flush();service.audit.audit(db,user,'AD_PAYMENT_EVIDENCE_ADDED',payment_id=p.id,evidence_id=e.id);db.commit();return response({'id':e.id,'revision':p.revision})
    @r.get('/api/meta-intelligence/ad-payment-audit/{eid}')
    def audit_snapshot(eid:int,db=Depends(get_db),user=Depends(admin)):
        gate(db)
        from meta_intelligence_models import MetaIntelligenceAudit
        entry=db.get(MetaIntelligenceAudit,eid)
        if not entry or not entry.detail.get('payment_id'):raise HTTPException(404,'Audit snapshot unavailable')
        service.load(db,entry.detail['payment_id'])
        import json
        return Response(json.dumps({'action':entry.action,'actor_id':entry.actor_id,'at':entry.created_at.isoformat()+'Z','detail':entry.detail},default=str,indent=2),media_type='application/json',headers={**PRIVATE,'Content-Disposition':'attachment; filename="ad-payment-audit.json"'})
    @r.get('/api/meta-intelligence/ad-payment-evidence/{eid}')
    def evidence(eid:int,db=Depends(get_db),user=Depends(admin)):
        gate(db);e=db.get(Evidence,eid)
        if not e:raise HTTPException(404,'Evidence not found')
        service.load(db,e.payment_id)
        extension='pdf' if e.mime=='application/pdf' else 'jpg'
        return Response(e.raw,media_type=e.mime,headers={**PRIVATE,'Content-Disposition':'attachment; filename="ad-payment-evidence.'+extension+'"'})
