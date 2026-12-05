"""Administrator operations: GET-only provider verification and local diagnostic projections."""
from datetime import datetime,timedelta,date,time,timezone
from zoneinfo import ZoneInfo
from collections import Counter
from decimal import Decimal
from sqlalchemy import text
from fastapi import HTTPException
from models import SalesOrder,SalesPayment
from meta_intelligence_models import MetaOpportunityAttribution as Attribution,MetaReferralEvidence as Referral,MetaPurchaseIntent as Intent
from meta_phase2_models import MetaReadinessEvidence as Evidence,MetaPurchaseOwnership as Ownership
from settings import settings
import meta_phase2_service as phase2
import meta_capi_verification as verification
import meta_intelligence_service as service
LOCK=714206273

def automation(db):
    cfg=phase2.config(db).get('automation',{})
    return {'enabled':bool(settings.META_CAPI_AUTO_VERIFY_ENABLED and cfg.get('enabled',False)),
            'operator_enabled':bool(cfg.get('enabled',False)),'deployment_enabled':settings.META_CAPI_AUTO_VERIFY_ENABLED,
            'interval_hours':cfg.get('interval_hours',settings.META_CAPI_AUTO_VERIFY_INTERVAL_HOURS)}

def latest(db,kind):
    return db.query(Evidence).filter_by(kind=kind,binding=verification.binding(phase2.config(db))).order_by(Evidence.created_at.desc(),Evidence.id.desc()).first()

def health(db):
    success=latest(db,'API_VERIFICATION');failure=latest(db,'CAPI_VERIFY_FAILURE');schedule=automation(db)
    checked=datetime.fromisoformat(success.data['evidence']['checked_at']) if success else None
    next_at=(max(checked or datetime.min,failure.created_at if failure else datetime.min)+timedelta(hours=1 if failure and (not success or failure.created_at>success.created_at) else schedule['interval_hours'])) if success or failure else datetime.utcnow()
    reviews=[]
    for kind in ['PRIVACY_DATA_SHARING','AD_ACCOUNT_ASSOCIATION']:
        r=latest(db,kind)
        reviews.append({'kind':kind,'reference':r.data.get('reference') if r else None,'reviewed_at':r.created_at.isoformat()+'Z' if r else None,'reviewer_id':r.actor_id if r else None})
    from meta_ads_models import MetaAdsDaily,MetaAdsSync
    from meta_ads_client import account_id
    from meta_phase2_models import MetaFxRate,MetaAdDestination
    from sqlalchemy import func
    account=account_id();sync=db.get(MetaAdsSync,account) if account else None
    fact_dates={day for day, in db.query(MetaAdsDaily.report_date).filter(MetaAdsDaily.account_id==account,MetaAdsDaily.currency=='USD',MetaAdsDaily.spend>0).distinct().limit(10001)} if account else set()
    rate_dates={day for day, in db.query(MetaFxRate.effective_date).filter_by(currency='USD').distinct()}
    unknown={aid for aid, in db.query(MetaAdsDaily.ad_id).filter_by(account_id=account,level='ad').distinct()} if account else set()
    reviewed={aid for aid, in db.query(MetaAdDestination.ad_id).filter_by(account_id=account).distinct()} if account else set()
    attention=db.query(Intent).filter(Intent.status=='REQUIRES_RECONCILIATION').count()
    return {'monitoring':{'marketing_status':sync.status if sync else 'UNAVAILABLE','marketing_last_success':sync.last_success_at.isoformat()+'Z' if sync and sync.last_success_at else None,'missing_fx_dates':sorted(str(day) for day in fact_dates-rate_dates),'fx_scope_truncated':len(fact_dates)>10000,'unreviewed_destination_ads':len(unknown-reviewed),'reconciliation_events':attention},'ownership_policy':{'global_policy':'EXPLICIT_PER_ORDER_REVIEW_REQUIRED','historical_backfill_enabled':settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED,'bulk_approval_enabled':False,'per_order_eligibility_required':True,'note':'Historical diagnostic backlog is not per-order eligibility. Existing conservative global readiness indicator remains; worker checks exact per-order ownership separately.'},'automation':schedule,'last_success':checked.isoformat()+'Z' if checked else None,'expires_at':(checked+timedelta(hours=24)).isoformat()+'Z' if checked else None,
            'next_verification':next_at.isoformat()+'Z' if schedule['enabled'] else None,'alert':'VERIFICATION_FAILED' if failure and (not success or failure.created_at>success.created_at) else 'VERIFICATION_STALE' if not success or not verification.valid_artifact(success.data,phase2.config(db)) else None,
            'last_failure':failure.data if failure else None,'reviews':reviews,'fx_sync':{'requested':settings.META_FX_AUTO_SYNC_ENABLED,'enabled':__import__('meta_fx_sync').status(db)['effective_enabled'],'status':'REVIEWED_COMMUNITY_SOURCE_REQUIRED_NOT_CBSL'},'destination_detection':'SUPPORTED_FIELDS_UNVERIFIED_REVIEWED_AND_OBSERVED_EVIDENCE_ONLY'}

def verify_and_record(db,user=None,*,transport=None,scheduled=False):
    if db.bind.dialect.name!='postgresql' and scheduled:return {'status':'POSTGRESQL_REQUIRED'}
    if db.bind.dialect.name=='postgresql' and not db.execute(text('SELECT pg_try_advisory_xact_lock(:key)'),{'key':LOCK}).scalar():return {'status':'BUSY'}
    policy=db.query(__import__('meta_intelligence_models').MetaIntelligencePolicy).filter_by(id=1).with_for_update().first()
    config=dict(policy.data) if policy else {}
    now=datetime.utcnow();last=latest(db,'API_VERIFICATION');failed=latest(db,'CAPI_VERIFY_FAILURE')
    if scheduled:
        auto=automation(db)
        if not auto['enabled']:return {'status':'DISABLED'}
        if failed and failed.created_at>now-timedelta(hours=1):return {'status':'BACKOFF'}
        if last and verification.valid_artifact(last.data,config) and datetime.fromisoformat(last.data['evidence']['checked_at'])>now-timedelta(hours=auto['interval_hours']):return {'status':'NOT_DUE'}
    elif any(row and row.created_at>now-timedelta(seconds=60) for row in [last,failed]):raise HTTPException(429,'Verification recently attempted; wait one minute')
    try:
        artifact=verification.verify(config,transport=transport)
        phase2.import_api_evidence(db,user,artifact)
        service.audit(db,user,'CAPI_VERIFICATION_RECORDED',external_api_requests=artifact['evidence']['external_api_requests'],trigger='SCHEDULED' if scheduled else 'ADMINISTRATOR')
        db.commit();return {'status':'VERIFIED','stages':artifact['evidence']['stages'],'external_api_requests':artifact['evidence']['external_api_requests'],'local_evidence_recorded':True}
    except verification.VerificationError as e:
        data={'code':str(e),'stages':e.stages,'external_api_requests':e.requests}
        db.add(Evidence(kind='CAPI_VERIFY_FAILURE',binding=verification.binding(config),data=data,actor_id=getattr(user,'id',None)))
        db.add(Evidence(kind='CREDENTIAL_REJECTED',binding=verification.binding(config),data={'code':str(e)},actor_id=getattr(user,'id',None)))
        service.audit(db,user,'CAPI_VERIFICATION_FAILED',code=str(e));db.commit()
        return {'status':'UNVERIFIED',**data,'local_failure_recorded':True}

def scheduled_tick(sessions):
    if not settings.META_CAPI_AUTO_VERIFY_ENABLED:return 'DISABLED'
    with sessions() as db:
        return verify_and_record(db,scheduled=True)['status']

def ownership_diagnostic(db,q='',offset=0,channel='',payment='',owner='',classification='',date_from='',date_to='',attribution=''):
    query=db.query(SalesOrder)
    if q:query=query.filter(__import__('sqlalchemy').or_(SalesOrder.internal_order_number.ilike('%'+q+'%'),SalesOrder.shopify_order_id.ilike('%'+q+'%')))
    try:
        if date_from:
            start=datetime.combine(date.fromisoformat(date_from),time.min,tzinfo=ZoneInfo('Asia/Colombo')).astimezone(timezone.utc).replace(tzinfo=None);query=query.filter(SalesOrder.created_at>=start)
        if date_to:
            end=datetime.combine(date.fromisoformat(date_to)+timedelta(days=1),time.min,tzinfo=ZoneInfo('Asia/Colombo')).astimezone(timezone.utc).replace(tzinfo=None);query=query.filter(SalesOrder.created_at<end)
    except ValueError:raise HTTPException(422,'Use valid ISO dates for ownership filters') from None
    if channel:query=query.filter(SalesOrder.sales_channel==channel)
    if payment:query=query.filter(SalesOrder.payment_status==payment)
    orders=query.order_by(SalesOrder.id.desc()).limit(10001).all();truncated=len(orders)>10000;orders=orders[:10000]
    ids=[o.id for o in orders]
    attrs={a.order_id:a for a in db.query(Attribution).filter(Attribution.order_id.in_(ids or [-1]))}
    refs={r.id:r for r in db.query(Referral).filter(Referral.id.in_([a.last_referral_id for a in attrs.values() if a.last_referral_id] or [-1]))}
    payments={}
    for receipt in db.query(SalesPayment).filter(SalesPayment.sales_order_id.in_(ids or [-1]),SalesPayment.verification_status=='VERIFIED'):
        payments[receipt.sales_order_id]=payments.get(receipt.sales_order_id,Decimal(0))+Decimal(str(receipt.amount))
    intents={i.order_id:i for i in db.query(Intent).filter(Intent.order_id.in_(ids or [-1]))}
    histories={}
    for decision in db.query(Ownership).filter(Ownership.order_id.in_(ids or [-1])).order_by(Ownership.version):histories.setdefault(decision.order_id,[]).append(decision)
    config=phase2.config(db)
    rows=[]
    for o in orders:
        a=attrs.get(o.id);click=refs.get(a.last_referral_id) if a else None
        paid=payments.get(o.id,Decimal(0));history=histories.get(o.id,[]);last=history[-1] if history else None
        current=last.decision if last and last.binding==phase2.ownership_binding(o,config) else 'UNVERIFIED';intent=intents.get(o.id)
        tags=[]
        if current!='UNVERIFIED':tags.append('ALREADY_REVIEWED')
        if not o.crm_conversation_id or o.sales_channel in {'POS','EXTERNAL'}:tags.append('NON_WHATSAPP_ORDER')
        if not a or a.classification!='PAID_META_CONFIRMED' or not click or not click.data.get('ctwa_clid'):tags.append('NO_VALID_AD_ATTRIBUTION')
        if o.payment_status!='PAID' or paid<Decimal(str(o.grand_total or 0)) or paid<=0:tags.append('PAYMENT_NOT_VERIFIED')
        if o.shopify_order_id or o.shopify_draft_order_id:tags.extend(['POSSIBLE_DUPLICATE_REPORTING','SHOPIFY_CANDIDATE'])
        canonical_reason=None
        if not tags:
            snapshot,canonical_reason=service.eligibility(db,o)
            tags.append('CRM_WHATSAPP_CANDIDATE' if snapshot else 'INSUFFICIENT_EVIDENCE')
        if current=='UNVERIFIED':tags.extend(['INSUFFICIENT_EVIDENCE','ADMIN_REVIEW_REQUIRED'])
        valid_attribution=bool(a and a.classification=='PAID_META_CONFIRMED' and click and click.data.get('ctwa_clid'))
        if attribution and (valid_attribution!=(attribution=='available')):continue
        tags=list(dict.fromkeys(tags))
        if owner and current!=owner:continue
        if classification and classification not in tags:continue
        rows.append({'order_id':o.id,'review_binding':phase2.ownership_binding(o,config),'reference':o.internal_order_number,'date':o.created_at.isoformat(),'channel':o.sales_channel,'payment_status':o.payment_status,'verified_payment_amount':str(paid),'shopify_order_reference':str(o.shopify_order_id) if o.shopify_order_id else None,'shopify_reporting_evidence':'UNAVAILABLE_IN_LOCAL_MIRROR','source_draft_reference':o.shopify_source_draft_order_id,'shopify_sync_status':o.shopify_sync_status,'shopify_lifecycle_status':o.shopify_lifecycle_status,'payment_reconciliation_status':o.shopify_payment_reconciliation_status,'opportunity_id':a.opportunity_id if a else None,'canonical_eligibility_blocker':canonical_reason,'shopify_draft_reference':str(o.shopify_draft_order_id) if o.shopify_draft_order_id else None,
            'has_conversation':bool(o.crm_conversation_id),'attribution_available':valid_attribution,'ownership':current,'classifications':tags,
            'classification':', '.join(tags),'blocking_reason':'Reporting ownership requires factual administrator evidence; Shopify synchronization is not reporting evidence' if current=='UNVERIFIED' else 'Existing per-order decision; all other eligibility gates apply',
            'recommended_action':'Review actual Shopify Facebook/Instagram reporting behavior; do not submit historical purchases','attempt_status':intent.status if intent else 'NONE','version':history[-1].version if history else 0,
            'history':[{'decision':r.decision,'version':r.version,'reference':r.evidence,'reviewer_id':r.actor_id,'date':r.created_at.isoformat()+'Z'} for r in history]})
    counts=Counter(tag for r in rows for tag in set(r['classifications']))
    return {'counts':dict(counts),'total':len(rows),'offset':offset,'truncated':truncated,'rows':rows[offset:offset+50],'database_write_count':0,'external_api_requests':0,'scope':'Filtered local orders, capped at 10000; overlapping proposed classifications, never authorization','bulk_approval_enabled':False}

def referral_diagnostic(db):
    from sales_pipeline_models import SalesOpportunity
    opportunities=db.query(SalesOpportunity.conversation_id).distinct().limit(10001).all();op_conversations={row[0] for row in opportunities}
    refs=db.query(Referral).order_by(Referral.id).limit(10001).all();attrs=db.query(Attribution).limit(10001).all()
    linked={a.last_referral_id for a in attrs if a.last_referral_id};first={a.first_referral_id for a in attrs if a.first_referral_id}
    counts=Counter();rows=[];clicks=set()
    for r in refs[:10000]:
        tags=[];data=r.data;click=data.get('ctwa_clid')
        if r.conversation_id not in op_conversations:tags.append('REFERRAL_WITHOUT_OPPORTUNITY')
        else:tags.append('REFERRAL_WITH_EXISTING_OPPORTUNITY')
        if not click:tags.append('MISSING_CLICK_IDENTIFIER')
        elif not isinstance(click,str) or not __import__('re').fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',click):tags.append('UNUSABLE_CLICK_IDENTIFIER')
        elif click in clicks:tags.append('REPEATED_CLICK')
        if isinstance(click,str) and click:clicks.add(click)
        if data.get('source_type')!='ad':tags.append('UNSUPPORTED_SOURCE')
        if r.id in linked:tags.append('CURRENT_OPPORTUNITY_ATTRIBUTION')
        elif r.id in first:tags.append('FIRST_TOUCH_NOT_SELECTED_LAST_TOUCH')
        else:tags.append('NOT_LINKED_TO_CURRENT_ATTRIBUTION')
        for tag in tags:counts[tag]+=1
        rows.append({'evidence_id':r.id,'categories':tags})
    return {'distinct_opportunities':len({a.opportunity_id for a in attrs[:10000]}),'unresolved_attributions':sum(a.classification=='PAID_META_UNRESOLVED' for a in attrs[:10000]),'duplicate_evidence_policy':'Message and provider IDs are unique; repeated click values are counted without exposing them','referral_records':len(refs[:10000]),'distinct_conversations':len({r.conversation_id for r in refs[:10000]}),'distinct_clicks':len(clicks),'opportunity_attributions':len(attrs[:10000]),'valid_attributions':sum(a.classification=='PAID_META_CONFIRMED' for a in attrs[:10000]),'categories':dict(counts),'rows':rows,'truncated':len(refs)>10000 or len(attrs)>10000 or len(opportunities)>10000,'explanation':'Referral messages, distinct clicks and opportunity attribution rows measure different entities. Unlinked evidence is not automatically defective. No historical reassignment performed.','database_write_count':0,'external_api_requests':0}


def destination_diagnostic(db):
    """Only established local provenance; no invented Marketing API fields."""
    from meta_ads_client import account_id
    from meta_ads_models import MetaAdsDaily
    account=account_id();reviewed=phase2.destination_map(db,account)
    rows=db.query(MetaAdsDaily).filter_by(account_id=account,level='ad').order_by(MetaAdsDaily.synced_at).limit(10001).all() if account else []
    observed={r.data.get('source_id') for r in db.query(Referral).limit(10001) if r.data.get('source_type')=='ad' and r.data.get('ctwa_clid')}
    ads={r.ad_id:r.ad_name for r in rows if r.ad_id};ads.update({aid:ads.get(aid) for aid in reviewed})
    result=[]
    for aid,name in ads.items():
        r=reviewed.get(aid);conflict=bool(r and aid in observed and r.channel!='WHATSAPP_API')
        result.append({'ad_id':aid,'name':name,'reviewed_destination':r.channel if r else None,'reviewed_version':r.version if r else 0,'observed_provenance':'OBSERVED_API_REFERRAL' if aid in observed else None,
            'proposed_destination':r.channel if r else 'WHATSAPP_API' if aid in observed else 'UNKNOWN','conflict':conflict,'api_metadata_verified':False,'action':'ADMIN_REVIEW_REQUIRED' if conflict else 'PRESERVE_REVIEWED_MAPPING' if r else 'REVIEW_OR_WAIT_FOR_SUPPORTED_METADATA'})
    return {'rows':result,'source_status':'GRAPH_CREATIVE_FIELDS_UNVERIFIED','external_api_requests':0,'truncated':len(rows)>10000,'automatic_overwrite':False}
