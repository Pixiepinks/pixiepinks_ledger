"""Authorized, no-store local reporting; explicit CSRF-protected administrative actions."""
from datetime import datetime
import json
import re
from fastapi import APIRouter,Depends,Request,HTTPException
from fastapi.responses import JSONResponse,Response
from sqlalchemy import inspect,func
from settings import settings
from staff_access import managed_grant
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaIntelligencePolicy as Policy,MetaIntelligenceAudit as Audit,MetaConversionAttempt as Attempt
import meta_ad_payments_models
import meta_intelligence_service as service
import meta_intelligence_report as reporting
import meta_conversions_client as contract


def can_view(user):return bool(user.is_active and (user.role=='ADMIN' or user.role=='SALES_MANAGER' and managed_grant(user,'ad_analytics')))
def readiness(db):
    policy=db.get(Policy,1)
    raw=policy.data if policy else {}
    configuration={key:value for key,value in raw.items() if key in {'app_id','business_id','waba_id','phone_id','account_id','dataset_id','page_id','api_number'} and isinstance(value,str) and (not value or re.fullmatch('[0-9]{1,40}',value))}
    thresholds=raw.get('thresholds') or {}
    if isinstance(raw.get('api_number'),str) and re.fullmatch(r'\+[1-9][0-9]{7,14}',raw['api_number']):configuration['api_number']=raw['api_number']
    configuration['thresholds']={key:value for key,value in thresholds.items() if key in {'minimum_paid_orders','minimum_inquiries','strong_roas'} and isinstance(value,(int,str)) and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',str(value))} if isinstance(thresholds,dict) else {}
    from meta_phase2_service import readiness as phase2_readiness
    verified=phase2_readiness(db)
    import meta_ad_costs
    from meta_ads_client import account_id
    finance_ready=meta_ad_costs.ready(db);current=meta_ad_costs.default_for(meta_ad_costs.defaults(db,account_id()),__import__('meta_fx_sync').today()) if finance_ready else None
    finance={'schema_ready':finance_ready,'payments_enabled':settings.META_AD_PAYMENTS_ENABLED,'default_fallback_enabled':settings.META_DEFAULT_FX_FALLBACK_ENABLED,'current_default':str(current.rate) if current and current.enabled else None,'classification':'Versioned management estimate; approved actual and dated FX retain priority'}
    return {'advertising_finance':finance,'flags':service.flags(),'configuration':configuration,'policy_version':policy.version if policy else 0,
        'credentials_present':bool(settings.META_CONVERSIONS_ACCESS_TOKEN),'graph_version':settings.META_CONVERSIONS_GRAPH_API_VERSION,
        'official_contract_verified':contract.DOCUMENTATION_VERIFIED,'live_ready':False,'events_manager_verification':'ADMINISTRATOR_VERIFICATION_REQUIRED',
        'purchase_optimization':'UNCONFIRMED','blockers':['OFFICIAL_BUSINESS_MESSAGING_DOCUMENTATION_UNVERIFIED','DATASET_WABA_ASSOCIATION_UNVERIFIED','SHOPIFY_PURCHASE_OWNERSHIP_UNVERIFIED'],
        'database_write_count':0,'external_api_requests':0,**verified}

def public_event(db,row,detail=False,order=None):
    from models import SalesOrder
    order=order or db.get(SalesOrder,row.order_id)
    result={'id':row.id,'reference':order.internal_order_number if order else None,'order_id':row.order_id,'event_time':row.event_time.isoformat()+'Z','status':row.status,'reason':row.reason,'attempts':row.attempts,'value':(row.snapshot or {}).get('value'),'currency':(row.snapshot or {}).get('currency')}
    if detail:
        result['attempt_history']=[{'number':v.number,'outcome':v.outcome,'code':v.code,'at':v.created_at.isoformat()+'Z'} for v in db.query(Attempt).filter_by(intent_id=row.id).order_by(Attempt.number)]
        try:result['preview']=contract.payload(row,row.snapshot,masked=True) if row.snapshot and row.snapshot.get('ctwa_clid') else {'status':'NO_ELIGIBLE_PAYLOAD'}
        except contract.CapiError as e:result['preview']={'status':'BLOCKED','reason':str(e)}
        import meta_phase2_service
        if meta_phase2_service.ready(db):
            from meta_phase2_models import MetaCapiReceipt,MetaEventVerification
            result['provider_receipts']=[{'attempt':v.attempt,'http_status':v.http_status,'provider_code':v.provider_code,'trace_id':v.trace_id,'outcome':v.outcome,'context':v.context} for v in db.query(MetaCapiReceipt).filter_by(intent_id=row.id).order_by(MetaCapiReceipt.attempt)]
            result['events_manager']='ADMINISTRATOR_VERIFIED' if db.query(MetaEventVerification.id).filter_by(intent_id=row.id).first() else 'UNVERIFIED'
            result['ownership']=meta_phase2_service.ownership(db,order) if order else 'UNVERIFIED'
    return result

def build_router(get_db,require_user,csrf,csrf_token,templates):
    r=APIRouter()
    def viewer(user=Depends(require_user)):
        if not settings.META_AD_INTELLIGENCE_DASHBOARD_ENABLED:raise HTTPException(404,'Advertisement Intelligence disabled')
        if not can_view(user):raise HTTPException(403,'Management advertising report permission required')
        return user
    def admin(user=Depends(viewer)):
        if user.role!='ADMIN':raise HTTPException(403,'Administrator required')
        return user
    def schema(db):
        if not service.ready(db):raise HTTPException(409,'Meta Intelligence migration required')
    async def body(request):
        raw=await request.body()
        if len(raw)>16000:raise HTTPException(413,'Request too large')
        try:return json.loads(raw)
        except (ValueError,UnicodeDecodeError):raise HTTPException(422,'JSON object required') from None
    def response(value):return JSONResponse(value,headers={'Cache-Control':'private, no-store'})
    @r.get('/crm/advertisement-intelligence')
    def page(request:Request,user=Depends(viewer)):
        return templates.TemplateResponse('meta_intelligence.html',{'request':request,'user':user,'page_title':'Advertisement Intelligence','csrf_token':csrf_token(request),'meta_admin':user.role=='ADMIN','meta_unified':settings.META_UNIFIED_REPORTING_ENABLED,'meta_ad_payments':settings.META_AD_PAYMENTS_ENABLED},headers={'Cache-Control':'private, no-store'})
    @r.get('/api/meta-intelligence/report')
    def report(date_from:str='',date_to:str='',campaign:str='',ad:str='',offset:int=0,level:str='ad',sort:str='revenue',channel:str='',tracking:str='',q:str='',db=Depends(get_db),user=Depends(viewer)):
        schema(db);return response(reporting.report(db,date_from,date_to,campaign=campaign,ad=ad,offset=offset,level=level,sort=sort,channel=channel,tracking=tracking,q=q))
    @r.get('/api/meta-intelligence/export')
    def export(date_from:str='',date_to:str='',campaign:str='',ad:str='',offset:int=0,level:str='ad',sort:str='revenue',channel:str='',tracking:str='',q:str='',db=Depends(get_db),user=Depends(viewer)):
        import csv,io
        from meta_ads_routes import csv_cell
        schema(db);data=reporting.report(db,date_from,date_to,campaign=campaign,ad=ad,offset=offset,level=level,sort=sort,channel=channel,tracking=tracking,q=q)
        output=io.StringIO();writer=csv.writer(output)
        fields=['id','name','campaign','destination_channel','crm_tracking','spend_usd','spend','impressions','reach','ctr','cpc','cpm','inquiries','opportunities','payment_pending','paid_orders','revenue','cost_per_sale','roas','performance']
        writer.writerow(fields)
        for row in data['rows']:writer.writerow([csv_cell(row.get(k)) for k in fields])
        return Response(output.getvalue(),media_type='text/csv',headers={'Cache-Control':'private, no-store','Content-Disposition':'attachment; filename="advertisement-intelligence-page.csv"'})
    @r.get('/api/meta-intelligence/events-export')
    def event_export(db=Depends(get_db),user=Depends(admin)):
        schema(db)
        return response({'scope':'Most recent 50 local events; no raw identifiers or provider responses','rows':[{'id':r.id,'order_id':r.order_id,'event_time':r.event_time.isoformat()+'Z','status':r.status,'attempts':r.attempts,'reason':r.reason} for r in db.query(Intent).order_by(Intent.event_time.desc()).limit(50)]})
    @r.get('/api/meta-intelligence/settings')
    def configuration(db=Depends(get_db),user=Depends(admin)):
        schema(db);return response(readiness(db))
    @r.post('/api/meta-intelligence/settings')
    async def save(request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request);p=await body(request)
        if not isinstance(p,dict) or set(p)!={'version','configuration'} or type(p['version']) is not int or not isinstance(p['configuration'],dict):raise HTTPException(422,'Version and configuration required')
        config=p['configuration'];allowed={'app_id','business_id','waba_id','phone_id','account_id','dataset_id','page_id','api_number','thresholds'}
        thresholds=config.get('thresholds',{})
        if not isinstance(thresholds,dict) or set(thresholds)-{'minimum_paid_orders','minimum_inquiries','strong_roas'}:raise HTTPException(422,'Invalid performance thresholds')
        try:
            if not 30<=int(thresholds.get('minimum_paid_orders',30))<=1000 or not 100<=int(thresholds.get('minimum_inquiries',100))<=10000 or not 1<=float(thresholds.get('strong_roas',3))<=100:raise ValueError()
        except (ValueError,TypeError,OverflowError):raise HTTPException(422,'Performance sample/ROAS thresholds outside supported bounds') from None
        if set(config)-allowed:raise HTTPException(422,'Unsupported configuration fields; credentials belong in secret storage')
        for key,value in config.items():
            if key in {'thresholds','api_number'}:continue
            if not isinstance(value,str) or (value!='' and not re.fullmatch('[0-9]{1,40}',value)):raise HTTPException(422,key.replace('_',' ').title()+' must contain only numeric digits (1–40)')
        if 'api_number' in config and (not isinstance(config['api_number'],str) or (config['api_number']!='' and not re.fullmatch(r'\+[1-9][0-9]{7,14}',config['api_number']))):raise HTTPException(422,'API Number must use E.164 format, for example +94705735777')
        row=db.query(Policy).filter_by(id=1).with_for_update().first()
        if (row.version if row else 0)!=p['version']:raise HTTPException(409,'Configuration changed; reload')
        if not row:row=Policy(id=1,version=0);db.add(row)
        row.data={**(row.data or {}),**config};row.version+=1;service.audit(db,user,'CONFIGURATION_SAVED',version=row.version,keys=sorted(config))
        from sqlalchemy.exc import IntegrityError
        try:db.commit()
        except IntegrityError:
            db.rollback();raise HTTPException(409,'Concurrent configuration update; reload') from None
        return response(readiness(db))
    @r.get('/api/meta-intelligence/events')
    def events(q:str='',offset:int=0,db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if len(q)>100 or not 0<=offset<=100000:raise HTTPException(422,'Invalid search/page')
        query=db.query(Intent)
        if q:
            from models import SalesOrder
            from sqlalchemy import or_
            query=query.join(SalesOrder,SalesOrder.id==Intent.order_id).filter(or_(Intent.id.contains(q),SalesOrder.internal_order_number.contains(q)))
        from models import SalesOrder
        rows=query.order_by(Intent.event_time.desc()).offset(offset).limit(50).all()
        orders={o.id:o for o in db.query(SalesOrder).filter(SalesOrder.id.in_([v.order_id for v in rows] or [-1]))}
        import meta_phase2_service
        metadata=meta_phase2_service.event_metadata(db,rows,orders) if meta_phase2_service.ready(db) else {}
        return response({'total':query.count(),'rows':[{**public_event(db,v,order=orders.get(v.order_id)),**metadata.get(v.id,{})} for v in rows]})
    @r.get('/api/meta-intelligence/events/{eid}')
    def event(eid:str,db=Depends(get_db),user=Depends(admin)):
        schema(db);row=db.get(Intent,eid)
        if not row:raise HTTPException(404,'Event not found')
        return response(public_event(db,row,True))
    @r.post('/api/meta-intelligence/events/{eid}/{action}')
    async def action(eid:str,action:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request);p=await body(request);reason=p.get('reason') if isinstance(p,dict) else None
        if not isinstance(reason,str) or not 10<=len(reason.strip())<=500:raise HTTPException(422,'Document the actual review reason (10–500 characters)')
        row=db.query(Intent).filter_by(id=eid).with_for_update().first()
        if not row:raise HTTPException(404,'Event not found')
        if action in {'retry','recheck'} and p.get('confirmation')!='QUEUE_VERIFIED_PURCHASE':raise HTTPException(422,'Explicit queue approval required')
        if action=='suppress' and row.status not in {'PROCESSING','ACCEPTED_BY_API'}:row.status='SUPPRESSED';row.reason='ADMINISTRATOR_SUPPRESSED'
        elif action=='recheck' and row.attempts==0 and row.status in {'BLOCKED_CONFIGURATION','BLOCKED_MISSING_ATTRIBUTION','BLOCKED_DUPLICATE_RISK'}:row.status='PENDING';row.reason='ADMINISTRATOR_RECHECK'
        elif action=='retry' and row.status=='FAILED_RETRYABLE' and row.attempts<5:row.next_at=datetime.utcnow()
        else:raise HTTPException(409,'No safe action available; accepted or uncertain events cannot be replayed')
        service.audit(db,user,'EVENT_'+action.upper(),event_id=eid,reason=reason.strip());db.commit();return response(public_event(db,row))
    @r.get('/api/meta-intelligence/backfill-preview')
    def backfill(db=Depends(get_db),user=Depends(admin)):
        from models import WhatsAppMessageReferral,SalesOrder
        schema(db);return response({'mode':'PREVIEW_ONLY','historical_referrals':db.query(WhatsAppMessageReferral).count(),'retained_signed_contexts':db.query(Evidence).count(),'referrals_missing_click':db.query(WhatsAppMessageReferral).filter(WhatsAppMessageReferral.ctwa_clid.is_(None)).count(),'orders_mirrored_to_shopify':db.query(SalesOrder).filter(SalesOrder.shopify_order_id.is_not(None)).count(),'existing_intents':db.query(Intent).count(),'submission_window':'UNVERIFIED_NO_HISTORICAL_SUBMISSION','database_write_count':0,'external_api_requests':0})
    @r.get('/api/meta-intelligence/orders/{order_id}/attribution')
    def attribution_review(order_id:int,db=Depends(get_db),user=Depends(admin)):
        schema(db)
        from sales_pipeline_models import SalesOpportunity
        from opportunity_identity import resolve_many
        rows=db.query(SalesOpportunity).filter_by(order_id=order_id).limit(2).all()
        if len(rows)!=1:raise HTTPException(409,'An exact unique opportunity is required')
        o=rows[0];identity=resolve_many(db,[o])[o.id]
        if identity['identity_conflicts']:raise HTTPException(409,'Canonical identity requires reconciliation')
        row=db.get(Attribution,o.id);intent=db.query(Intent).filter_by(order_id=order_id).first()
        candidates=db.query(Evidence).filter(Evidence.conversation_id==o.conversation_id,Evidence.occurred_at<=o.created_at,Evidence.occurred_at>=o.created_at-service.WINDOW).order_by(Evidence.occurred_at.desc()).limit(50).all()
        consumed={v for v, in db.query(Attribution.last_referral_id).filter(Attribution.opportunity_id!=o.id,Attribution.last_referral_id.is_not(None))}
        return response({'opportunity_id':o.id,'version':row.version if row else 0,'frozen':bool(intent and intent.attempts),
            'classification':row.classification if row else 'UNKNOWN_SOURCE','candidates':[{'id':v.id,'ad_id':v.data.get('source_id'),'headline':v.data.get('headline'),'occurred_at':v.occurred_at.isoformat()+'Z'} for v in candidates if v.id not in consumed and v.data.get('ctwa_clid') and v.data.get('source_type')=='ad']})
    @r.post('/api/meta-intelligence/attribution/{oid}')
    async def reconcile(oid:int,request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request);p=await body(request)
        if not isinstance(p,dict) or set(p)!={'referral_id','version','reason'} or type(p['referral_id']) is not int or type(p['version']) is not int or not isinstance(p['reason'],str) or not 10<=len(p['reason'].strip())<=500:raise HTTPException(422,'Reviewed evidence, version and actual audit reason required')
        from sales_pipeline_models import SalesOpportunity
        from opportunity_identity import resolve_many
        o=db.query(SalesOpportunity).filter_by(id=oid).with_for_update().first()
        if not o:raise HTTPException(404,'Opportunity not found')
        identity=resolve_many(db,[o])[oid]
        click=db.get(Evidence,p['referral_id'])
        if identity['identity_conflicts'] or not click or click.conversation_id!=o.conversation_id or click.data.get('source_type')!='ad' or not re.fullmatch('[0-9]{1,40}',click.data.get('source_id','')) or not click.data.get('ctwa_clid'):raise HTTPException(409,'Exact signed conversation/click evidence required')
        if click.occurred_at>o.created_at or click.occurred_at<o.created_at-service.WINDOW:raise HTTPException(409,'Evidence outside local attribution window')
        intent=db.query(Intent).filter_by(order_id=o.order_id).first() if o.order_id else None
        if intent and intent.attempts:raise HTTPException(409,'Submitted or uncertain attribution is frozen')
        row=db.get(Attribution,oid)
        if (row.version if row else 0)!=p['version']:raise HTTPException(409,'Attribution changed; reload')
        if db.query(Attribution).filter(Attribution.last_referral_id==click.id,Attribution.opportunity_id!=oid).first():raise HTTPException(409,'Click already belongs to another opportunity')
        before={'first':row.first_referral_id,'last':row.last_referral_id,'classification':row.classification} if row else {}
        if not row:row=Attribution(opportunity_id=oid,order_id=o.order_id,version=0);db.add(row)
        row.first_referral_id=row.first_referral_id or click.id;row.last_referral_id=click.id;row.classification='PAID_META_CONFIRMED';row.reason='ADMINISTRATOR_REVIEWED_EXACT_EVIDENCE';row.version+=1
        service.audit(db,user,'ATTRIBUTION_RECONCILED',opportunity_id=oid,before=before,referral_id=click.id,reason=p['reason'].strip());db.commit()
        return response({'opportunity_id':oid,'version':row.version,'classification':row.classification})
    @r.get('/api/meta-intelligence/conversations/{cid}/source')
    def source(cid:int,opportunity:int|None=None,db=Depends(get_db),user=Depends(require_user)):
        if not settings.META_AD_ATTRIBUTION_ENABLED:raise HTTPException(404,'Attribution disabled')
        import conversation_access as access
        from sales_pipeline_models import SalesOpportunity
        from staff_access import allowed
        if not user.is_active or not allowed(user,'whatsapp'):raise HTTPException(403,'Inbox permission required')
        schema(db);access.require_visible(db,user,cid)
        query=db.query(SalesOpportunity).filter_by(conversation_id=cid)
        row=query.filter_by(id=opportunity).first() if opportunity else query.filter_by(active_conversation_id=cid).first()
        if opportunity and not row:raise HTTPException(404,'Opportunity does not belong to conversation')
        history=db.query(Evidence).filter_by(conversation_id=cid).order_by(Evidence.occurred_at.desc()).limit(20).all()
        return response({'conversation_id':cid,'opportunity_id':row.id if row else None,'source':service.source_badges(db,[row.id]).get(row.id) if row else None,
            'history':[{'headline':v.data.get('headline'),'ad_id':v.data.get('source_id'),'received_at':v.occurred_at.isoformat()+'Z'} for v in history]})
    @r.post('/api/meta-intelligence/verify-ads-read')
    async def verify_ads(request:Request,db=Depends(get_db),user=Depends(admin)):
        csrf(request)
        if not settings.META_MARKETING_API_ENABLED:raise HTTPException(409,'Marketing API gate is off')
        from meta_ads_client import Client,AdsError
        c=None
        try:
            c=Client();account=c.verify()
            service.audit(db,user,'ADS_READ_PERMISSION_CHECK',api_requests=c.diagnostics.get('api_requests',0));db.commit()
            return response({'ads_read_verified':True,'account':account,'dataset_association_verified':False,'live_ready':False})
        except AdsError as e:raise HTTPException(409,e.code) from None
        finally:
            if c:c.close()
    @r.get('/api/meta-intelligence/fx-sync')
    def fx_sync_status(date_from:str='',date_to:str='',db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import meta_fx_sync as fx
        from datetime import timedelta
        end=fx.today();start=end-timedelta(days=30)
        selected=fx.days(date_from or str(start),date_to or str(end));needed=fx.required(db,selected[0],selected[-1]);existing=fx.phase2.rate_map(db,selected[0],selected[-1])
        return response({**fx.status(db),'required_dates':[str(d) for d in needed],'missing_dates':[str(d) for d in needed if d not in existing],'from':str(selected[0]),'to':str(selected[-1])})
    @r.post('/api/meta-intelligence/fx-sync/{action}')
    async def fx_sync_action(action:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request)
        if settings.META_AD_PAYMENTS_ENABLED:raise HTTPException(409,'External provider synchronization is disabled in payment-based FX mode; use Payments & FX or reviewed dated CSV')
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import meta_fx_sync as fx
        from sqlalchemy.exc import IntegrityError
        p=await body(request)
        if not isinstance(p,dict):raise HTTPException(422,'Explicit FX request required')
        try:
            if action=='verify':
                if p:raise HTTPException(422,'No external URL or credentials accepted')
                data=fx.check(db,user);db.commit();return response(data)
            if action=='settings':
                data=fx.save_configuration(db,user,p);db.commit();return response(data)
            if action not in {'preview','record'}:raise HTTPException(404,'Unknown FX action')
            if set(p)!=({'from','to'} if action=='preview' else {'from','to','digest','confirmation'}):raise HTTPException(422,'Exact date range and reviewed confirmation required')
            if action=='record' and p['confirmation']!='RECORD_REVIEWED_EXACT_FX':raise HTTPException(422,'Explicit historical batch approval required')
            data=fx.preview(db,p['from'],p['to'])
            if action=='preview':return response(data)
            data=fx.record(db,user,data,p['digest']);db.commit();return response(data)
        except IntegrityError:
            db.rollback();raise HTTPException(409,'FX history changed; re-preview the complete batch') from None
        except HTTPException:
            db.rollback();raise
    @r.get('/api/meta-intelligence/unified-report')
    def unified_report(date_from:str='',date_to:str='',campaign:str='',ad:str='',offset:int=0,level:str='ad',sort:str='revenue',channel:str='',tracking:str='',q:str='',date_basis:str='order',db=Depends(get_db),user=Depends(viewer)):
        schema(db)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import unified_advertisement_report as unified
        data=unified.report(db,date_from,date_to,campaign=campaign,ad=ad,offset=offset,level=level,sort=sort,channel=channel,tracking=tracking,q=q,date_basis=date_basis)
        data.pop('orders',None)
        return response(data)
    @r.get('/api/meta-intelligence/historical-review-context')
    def historical_review_context(referral_id:int,opportunity_id:int,db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import historical_advertisement_review as review
        from meta_phase2_models import MetaReadinessEvidence
        digest=review.snapshot(db,referral_id,opportunity_id)
        history=db.query(MetaReadinessEvidence).filter(MetaReadinessEvidence.kind=='HISTORICAL_REVIEW_NOTE',MetaReadinessEvidence.data['referral_id'].as_integer()==referral_id,MetaReadinessEvidence.data['opportunity_id'].as_integer()==opportunity_id).order_by(MetaReadinessEvidence.created_at).all()
        return response({'digest':digest,'history':[{'reference':r.data.get('reference'),'reviewer_id':r.actor_id,'reviewed_at':r.created_at.isoformat()+'Z','purpose':r.data.get('purpose'),'current_context':r.binding==digest} for r in history],'writes_change_attribution':False})
    @r.post('/api/meta-intelligence/historical-review-note')
    async def historical_review_note(request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import historical_advertisement_review as review
        row=review.save(db,user,await body(request))
        if row in db.new:service.audit(db,user,'HISTORICAL_ANALYTICS_NOTE',referral_id=row.data['referral_id'],opportunity_id=row.data['opportunity_id'])
        db.commit()
        return response({'saved':True,'id':row.id,'attribution_changed':False,'capi_authorized':False})
    @r.post('/api/meta-intelligence/historical-fx-import')
    async def historical_fx_import(request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        p=await body(request)
        if not isinstance(p,dict) or set(p)-{'csv','confirmation'}:raise HTTPException(422,'CSV and optional explicit confirmation required')
        import unified_fx_import
        rows=unified_fx_import.parse(db,p.get('csv'))
        if p.get('confirmation') is None:return response({'preview':rows,'database_write_count':0,'external_api_requests':0,'confirmation_required':'SAVE_REVIEWED_HISTORICAL_FX'})
        if p['confirmation']!='SAVE_REVIEWED_HISTORICAL_FX':raise HTTPException(422,'Explicit reviewed FX confirmation required')
        from sqlalchemy.exc import IntegrityError
        try:
            for row in rows:__import__('meta_phase2_service').save_fx(db,user,row)
            service.audit(db,user,'HISTORICAL_FX_IMPORT',dates=[row['date'] for row in rows]);db.commit()
        except IntegrityError:
            db.rollback();raise HTTPException(409,'FX history changed; re-preview all rows') from None
        return response({'saved':len(rows),'external_api_requests':0})
    @r.get('/api/meta-intelligence/unified-export')
    def unified_export(date_from:str='',date_to:str='',campaign:str='',ad:str='',offset:int=0,level:str='ad',sort:str='revenue',channel:str='',tracking:str='',q:str='',date_basis:str='order',db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        import csv,io,unified_advertisement_report as unified
        from meta_ads_routes import csv_cell
        data=unified.report(db,date_from,date_to,campaign=campaign,ad=ad,offset=offset,level=level,sort=sort,channel=channel,tracking=tracking,q=q,date_basis=date_basis)
        fields=['id','name','spend_usd','spend','historical_leads','inquiries','opportunities','confirmed_orders','paid_orders','historical_verified_revenue','strict_verified_revenue','revenue','roas','actual_spend_lkr','estimated_spend_lkr','cost_basis','historical_roas','cost_per_attributed_order','cost_per_historical_lead','cost_per_sale','cpc','cpm']
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(['Current page only','financial basis',date_basis,'Historical/strict layers overlap; do not add'])
        writer.writerow(fields)
        for row in data['rows']:writer.writerow([csv_cell(row.get(key)) for key in fields])
        return Response(stream.getvalue(),media_type='text/csv',headers={'Cache-Control':'private, no-store','Content-Disposition':'attachment; filename="unified-advertisement-page.csv"'})
    @r.get('/api/meta-intelligence/sales-attribution')
    def sales_attribution(date_from:str='',date_to:str='',ad:str='',opportunity:int|None=None,order:int|None=None,evidence_type:str='',classification:str='',payment:str='',conflict:bool=False,order_reference:str='',campaign:str='',capi_status:str='',channel:str='',tracking:str='',q:str='',date_basis:str='order',offset:int=0,db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if not settings.META_UNIFIED_REPORTING_ENABLED:raise HTTPException(404,'Unified reporting disabled')
        if not 0<=offset<=100000:raise HTTPException(422,'Invalid page')
        import unified_advertisement_report as unified
        data=unified.collect(db,date_from,date_to,date_basis);refs=data['referrals'];orders=data['orders']
        _,_,selected_ad=unified.report_selection(db,data,campaign=campaign,ad=ad,channel=channel,tracking=tracking,q=q)
        if channel or tracking or q:
            refs=[r for r in refs if selected_ad(r['advertisement_id'])];orders=[r for r in orders if selected_ad(r['historical_advertisement_id']) or selected_ad(r['strict_advertisement_id'])]
        if ad:refs=[r for r in refs if r['advertisement_id']==ad];orders=[r for r in orders if ad in [r['historical_advertisement_id'],r['strict_advertisement_id']]]
        if opportunity:refs=[r for r in refs if opportunity in r['opportunity_ids']];orders=[r for r in orders if opportunity in r['opportunity_ids']]
        if order:orders=[r for r in orders if r['order_id']==order]
        if evidence_type:refs=[r for r in refs if r['evidence_type']==evidence_type]
        if classification:refs=[r for r in refs if classification in r['classifications']]
        if payment:orders=[r for r in orders if r['payment_status']==payment]
        if order_reference:orders=[r for r in orders if r['reference']==order_reference]
        if capi_status:orders=[r for r in orders if r['capi_review_status']==capi_status]
        if campaign:
            aids={f.ad_id for f in data['facts'] if f.campaign_id==campaign}
            refs=[r for r in refs if r['advertisement_id'] in aids];orders=[r for r in orders if r['historical_advertisement_id'] in aids or r['strict_advertisement_id'] in aids]
        if conflict:refs=[r for r in refs if 'CONFLICTING_ATTRIBUTION' in r['classifications']];orders=[r for r in orders if r['attribution_blockers']]
        from collections import Counter
        result={'read_only':True,'summary':{'referrals':len(refs),'retained_clicks':sum(r['has_retained_click'] for r in refs),'new_signed_evidence':sum(r['evidence_type']=='SIGNED_CAPTURE' for r in refs),'distinct_conversations':len({r['conversation_id'] for r in refs if r['conversation_id']}),'distinct_opportunities':len({v for r in refs for v in r['opportunity_ids']}),'orders':len(orders),'unlinked_orders':sum(not row['opportunity_ids'] for row in orders),'unlinked_opportunities':sum(not op.order_id and data['dates'][2]<=op.created_at<data['dates'][3] and op.channel in {None,'WHATSAPP'} for op in data['opportunities']),'verified_attribution_records':sum('VERIFIED_CURRENT_ATTRIBUTION' in row['classifications'] for row in refs),'conflicting_referrals':sum('CONFLICTING_ATTRIBUTION' in row['classifications'] for row in refs),'canonical_qualifying_orders':sum(row['canonical_qualifying'] for row in orders),'classifications':dict(Counter(tag for r in refs for tag in r['classifications']))},'referrals':refs[offset:offset+50],'orders':orders[offset:offset+50],'total':max(len(refs),len(orders)),'offset':offset,'reconciliation_writes_enabled':False,'capi_eligibility':'NOT_GRANTED_BY_REPORTING','external_api_requests':0,'database_write_count':0}
        if settings.META_AD_PAYMENTS_ENABLED or settings.META_DEFAULT_FX_FALLBACK_ENABLED:
            import meta_ad_costs
            projected=meta_ad_costs.resolve(db,data['facts']);selected=[f for f in data['facts'] if selected_ad(f.ad_id)];cost_summary=meta_ad_costs.summarize(selected,projected)
            result['reporting_costs']={'scope':'Selected cached advertisement/account expenditure dates; not individual customer order charges','total_lkr':str(cost_summary['total']) if cost_summary['total'] is not None else None,'actual_lkr':str(cost_summary['actual']) if cost_summary['actual'] is not None else None,'basis':'Approved actual, then dated FX, then approved management default'}
        if opportunity:
            from scripts.diagnose_ad_intelligence_reconciliation_readonly import investigate
            result['opportunity_preview']=investigate(db,date_from,date_to,opportunity,ad)['target_opportunity']
        return response(result)
    @r.get('/api/meta-intelligence/cached-choices')
    def cached_choices(db=Depends(get_db),user=Depends(viewer)):
        from meta_ads_models import MetaAdsDaily
        from meta_ads_client import account_id
        rows=db.query(MetaAdsDaily).filter_by(account_id=account_id(),level='ad').order_by(MetaAdsDaily.synced_at.desc()).limit(10001).all()
        campaigns={};ads={}
        for row in rows[:10000]:
            if row.campaign_id:campaigns.setdefault(row.campaign_id,row.campaign_name)
            if row.ad_id:ads.setdefault(row.ad_id,{'id':row.ad_id,'name':row.ad_name or row.ad_id,'campaign_id':row.campaign_id,'status':row.delivery_status})
        # Reuse retained references only for advertisements in this account's cache.
        from models import WhatsAppMessageReferral as R,WhatsAppConversationMessage as M,WhatsAppConversation as C
        from referral_preview_service import preview_candidate
        candidates=db.query(R,M).join(M,M.id==R.message_id).filter(R.source_id.in_(list(ads) or ['']),R.source_type=='ad',M.direction=='inbound').order_by(M.created_at.desc(),M.id.desc()).limit(300).all()
        conversations={}
        for c in db.query(C).filter(C.phone_number.in_([m.phone_number for ref,m in candidates] or [''])).order_by(C.id).limit(1000):conversations.setdefault(c.phone_number,c.id)
        for ref,msg in candidates:
            aid=ref.source_id;cid=conversations.get(msg.phone_number)
            if cid and preview_candidate({'media_type':ref.media_type,'image_url':ref.image_url,'thumbnail_url':ref.thumbnail_url}):
                choices=ads[aid].setdefault('preview_candidates',[])
                if len(choices)<3:choices.append({'conversation_id':cid,'message_id':msg.id,'referral_id':ref.id})
        return response({'campaigns':[{'id':k,'name':v} for k,v in campaigns.items()], 'ads':list(ads.values()),'truncated':len(rows)>10000})
    @r.get('/api/meta-intelligence/operations')
    def operations(q:str='',offset:int=0,channel:str='',payment:str='',owner:str='',classification:str='',date_from:str='',date_to:str='',attribution:str='',db=Depends(get_db),user=Depends(admin)):
        schema(db)
        if len(q)>100 or not 0<=offset<=10000 or any(len(v)>60 for v in [channel,payment,owner,classification]):raise HTTPException(422,'Invalid diagnostic filters')
        import meta_operations as ops
        return response({'health':ops.health(db),'ownership':ops.ownership_diagnostic(db,q,offset,channel,payment,owner,classification,date_from,date_to,attribution),'attribution':ops.referral_diagnostic(db),'destinations':ops.destination_diagnostic(db)})
    @r.post('/api/meta-intelligence/connection-verify')
    def verify_connection(request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request)
        import meta_operations as ops
        return response(ops.verify_and_record(db,user))
    @r.post('/api/meta-intelligence/verification-schedule')
    async def verification_schedule(request:Request,db=Depends(get_db),user=Depends(admin)):
        schema(db);csrf(request);p=await body(request)
        if not isinstance(p,dict) or set(p)!={'version','enabled','interval_hours'} or type(p['enabled']) is not bool or type(p['interval_hours']) is not int or not 6<=p['interval_hours']<=23 or type(p['version']) is not int:raise HTTPException(422,'Boolean approval, current version and interval of 6–23 hours required')
        row=db.query(Policy).filter_by(id=1).with_for_update().first()
        if not row or row.version!=p['version']:raise HTTPException(409,'Configuration changed; reload')
        row.data={**row.data,'automation':{'enabled':p['enabled'],'interval_hours':p['interval_hours']}};row.version+=1
        service.audit(db,user,'VERIFICATION_SCHEDULE_SAVED',enabled=p['enabled'],interval_hours=p['interval_hours']);db.commit()
        return response({'saved':True,'version':row.version})
    @r.get('/api/meta-intelligence/phase2')
    def phase2_info(db=Depends(get_db),user=Depends(admin)):
        import meta_phase2_service as phase2
        from meta_phase2_models import MetaFxRate,MetaAdDestination
        if not phase2.ready(db):raise HTTPException(409,'Phase 2 migration required')
        rates=db.query(MetaFxRate).order_by(MetaFxRate.effective_date.desc(),MetaFxRate.version.desc()).limit(90).all()
        destinations=db.query(MetaAdDestination).order_by(MetaAdDestination.created_at.desc()).limit(100).all()
        return response({'readiness':phase2.readiness(db),'fx_rates':[{'id':v.id,'date':str(v.effective_date),'rate':str(v.rate),'source':v.source,'version':v.version,'retrieved_at':v.retrieved_at.isoformat()+'Z'} for v in rates],
            'destinations':[{'account_id':v.account_id,'ad_id':v.ad_id,'channel':v.channel,'version':v.version,'reason':v.reason} for v in destinations]})
    @r.post('/api/meta-intelligence/phase2/{action}')
    async def phase2_action(action:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        import meta_phase2_service as phase2
        from sqlalchemy.exc import IntegrityError
        if not phase2.ready(db):raise HTTPException(409,'Phase 2 migration required')
        csrf(request);p=await body(request)
        if not isinstance(p,dict):raise HTTPException(422,'Object required')
        handlers={'fx':phase2.save_fx,'destination':phase2.save_destination,'ownership':phase2.save_ownership,'api-evidence':phase2.import_api_evidence,'review':phase2.review}
        if action not in handlers:raise HTTPException(404,'Unsupported action')
        try:
            row=handlers[action](db,user,p)
            service.audit(db,user,'PHASE2_'+action.upper(),record_type=type(row).__name__)
            db.commit()
        except IntegrityError:
            db.rollback();raise HTTPException(409,'Evidence changed concurrently; reload') from None
        return response({'saved':True,'id':row.id,'readiness':phase2.readiness(db)})
    @r.post('/api/meta-intelligence/events-manager/{eid}')
    async def events_manager(eid:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        import meta_phase2_service as phase2
        from meta_phase2_models import MetaEventVerification
        csrf(request);p=await body(request)
        row=db.get(Intent,eid)
        if not row or not row.attempts or row.status not in {'ACCEPTED_BY_API','REQUIRES_RECONCILIATION'}:raise HTTPException(409,'An attempted accepted/uncertain event is required')
        from meta_phase2_models import MetaCapiReceipt
        receipt=db.query(MetaCapiReceipt).filter_by(intent_id=eid).order_by(MetaCapiReceipt.attempt.desc()).first()
        if not receipt or not receipt.context.get('dataset_id') or p.get('dataset_id')!=receipt.context['dataset_id']:raise HTTPException(409,'Exact submitted dataset evidence is required')
        evidence=phase2.reason(p.get('reference'),30)
        db.add(MetaEventVerification(intent_id=eid,evidence=evidence,actor_id=user.id));service.audit(db,user,'EVENTS_MANAGER_REVIEWED',event_id=eid);db.commit()
        return response({'events_manager':'ADMINISTRATOR_VERIFIED','advertisement_attribution':'NOT_ESTABLISHED'})
    @r.post('/api/meta-intelligence/test-preview/{eid}')
    async def test_preview(eid:str,request:Request,db=Depends(get_db),user=Depends(admin)):
        csrf(request)
        raise HTTPException(409,'Official WhatsApp test-event mechanism unverified; no submission performed')
    @r.post('/api/meta-intelligence/ads-refresh')
    async def refresh(request:Request,db=Depends(get_db),user=Depends(admin)):
        csrf(request)
        if not settings.META_MARKETING_API_ENABLED or not settings.META_AD_INSIGHTS_SYNC_ENABLED:raise HTTPException(409,'Marketing synchronization gates are off')
        from meta_ads_worker import request_sync
        from meta_ads_client import AdsError
        try:return response({'status':request_sync(db)})
        except AdsError as error:raise HTTPException(409,error.code) from None
    from meta_ad_payment_routes import build as payment_routes
    payment_routes(r,get_db,admin,csrf,body,response)
    from meta_capi_readiness_routes import build as capi_readiness_routes
    capi_readiness_routes(r,get_db,admin,csrf,body,response)
    return r
