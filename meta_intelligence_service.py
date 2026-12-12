"""Local attribution/eligibility. No provider calls; never changes commercial records."""
from datetime import datetime,timedelta
from decimal import Decimal
import re
from uuid import uuid5,NAMESPACE_URL
from sqlalchemy import inspect
from models import SalesOrder,SalesPayment,WhatsAppMessageReferral as Referral,WhatsAppConversation as Conversation
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_intelligence_models import (MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,
    MetaPurchaseIntent as Intent,MetaIntelligencePolicy as Policy,MetaIntelligenceAudit as Audit)
from settings import settings

FLAGS=['META_AD_REFERRAL_CAPTURE_ENABLED','META_AD_ATTRIBUTION_ENABLED','META_CONVERSIONS_API_ENABLED',
'META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_AUTO_PURCHASE_ENABLED','META_MARKETING_API_ENABLED',
'META_AD_INSIGHTS_SYNC_ENABLED','META_AD_INTELLIGENCE_DASHBOARD_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED']
WINDOW=timedelta(days=30)  # local CRM reporting heuristic, never a Meta API submission promise

def ready(db):return inspect(db.connection()).has_table(Intent.__tablename__)
def flags():return {name:bool(getattr(settings,name)) for name in FLAGS}
def audit(db,actor,action,**detail):db.add(Audit(actor_id=getattr(actor,'id',None),action=action,detail=detail))
def stable_id(order_id):return uuid5(NAMESPACE_URL,'pixiepinks:meta:purchase:'+str(order_id)).hex

def capture(db,conversation,message,metadata,account,*,verified=False):
    if not settings.META_AD_REFERRAL_CAPTURE_ENABLED or not verified or not ready(db):return None
    if not message.whatsapp_message_id or message.direction!='inbound' or message.phone_number!=conversation.phone_number:return None
    if not isinstance(account,dict):return None
    waba=account.get('waba_id');phone=account.get('phone_id')
    if not all(isinstance(v,str) and re.fullmatch(r'[0-9]{1,40}',v) for v in [waba,phone]):return None
    if settings.META_WHATSAPP_PHONE_NUMBER_ID and phone!=settings.META_WHATSAPP_PHONE_NUMBER_ID:return None
    from whatsapp_referral_service import extract_referral
    safe=extract_referral({'referral':metadata})
    if not safe:return None
    if db.query(Evidence.id).filter_by(message_id=message.id).first():return None
    referral=db.query(Referral).filter_by(message_id=message.id).first()
    if not referral:return None
    selected=db.query(Opportunity).filter_by(active_conversation_id=conversation.id).first()
    from opportunity_identity import resolve_many
    identity=resolve_many(db,[selected])[selected.id] if selected else {}
    customer_id=identity.get('customer_id') if not identity.get('identity_conflicts') else None
    row=Evidence(customer_id=customer_id,referral_id=referral.id,message_id=message.id,provider_id=message.whatsapp_message_id,
        conversation_id=conversation.id,waba_id=waba,phone_id=phone,occurred_at=message.created_at,data=safe)
    db.add(row);db.flush();return row

def attribution(db,o):
    """Freeze first/last actual clicks at intent creation. Never reuse a consumed click."""
    prior=next((r for r in db.new if isinstance(r,Attribution) and r.opportunity_id==o.id),None) or db.get(Attribution,o.id)
    if prior:
        if o.order_id and prior.order_id is None:prior.order_id=o.order_id
        return prior
    if not settings.META_AD_ATTRIBUTION_ENABLED:return None
    from opportunity_identity import resolve_many
    identity=resolve_many(db,[o])[o.id]
    if identity['identity_conflicts']:return None
    if o.order_id and o.data.get('order_id')!=o.order_id:return None
    if o.channel and o.channel!='WHATSAPP':classification='EXTERNAL_SALES';rows=[]
    elif o.conversation_id is None:classification='DIRECT_CUSTOMER';rows=[]
    else:
        # No customer-wide or current-phone attribution. Bound by exact conversation
        # and this opportunity's creation, before any later purchase intent.
        from sqlalchemy import func
        previous=db.query(func.max(Opportunity.created_at)).filter(Opportunity.conversation_id==o.conversation_id,
            Opportunity.id!=o.id,Opportunity.created_at<=o.created_at).scalar()
        lower=max(o.created_at-WINDOW,previous) if previous else o.created_at-WINDOW
        consumed=db.query(Attribution.last_referral_id).filter(Attribution.last_referral_id.is_not(None))
        rows=db.query(Evidence).filter(Evidence.conversation_id==o.conversation_id,
            Evidence.occurred_at<=o.created_at,Evidence.occurred_at>lower,
            ~Evidence.id.in_(consumed)).order_by(Evidence.occurred_at,Evidence.id).limit(201).all()
        if not rows:
            if not o.order_id:return None
            classification='UNKNOWN_SOURCE'
        elif len(rows)>200:classification='PAID_META_UNRESOLVED'
        else:
            latest=rows[-1]
            tied={r.data.get('source_id') for r in rows if r.occurred_at==latest.occurred_at}
            classification='PAID_META_CONFIRMED' if (len(tied)==1 and latest.data.get('source_type')=='ad'
                and re.fullmatch(r'[0-9]{1,40}',latest.data.get('source_id','')) and latest.data.get('ctwa_clid')) else 'PAID_META_UNRESOLVED'
    first=rows[0] if rows and len(rows)<=200 else None
    last=rows[-1] if rows and len(rows)<=200 and classification=='PAID_META_CONFIRMED' else None
    values=dict(opportunity_id=o.id,order_id=o.order_id,first_referral_id=first.id if first else None,
        last_referral_id=last.id if last else None,classification=classification,version=1,created_at=datetime.utcnow(),
        reason='LOCAL_30_DAY_OPPORTUNITY_CREATION_MODEL' if first else 'NO_VERIFIED_CLICK_FOR_THIS_INTENT')
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert=pg_insert if db.bind.dialect.name=='postgresql' else sqlite_insert
    inserted=db.connection().execute(insert(Attribution).values(**values).on_conflict_do_nothing()).rowcount
    row=db.get(Attribution,o.id)
    if inserted:audit(db,None,'ATTRIBUTION_CREATED',opportunity_id=o.id,order_id=o.order_id,classification=classification)
    return row

def eligibility(db,order):
    if not order:return None,'ORDER_MISSING'
    if order.sales_channel=='POS':return None,'POS_ISOLATED'
    if order.sales_channel=='EXTERNAL':return None,'EXTERNAL_SALES_ISOLATED'
    from external_sales_models import SalesAttribution
    if db.query(SalesAttribution.id).filter_by(order_id=order.id).first():return None,'EXTERNAL_SALES_ISOLATED'
    opportunities=db.query(Opportunity).filter_by(order_id=order.id).limit(2).all()
    if len(opportunities)!=1:return None,'AMBIGUOUS_OR_MISSING_OPPORTUNITY'
    o=opportunities[0]
    from opportunity_identity import resolve_many
    identity=resolve_many(db,[o])[o.id]
    if identity['identity_conflicts'] or o.conversation_id!=order.crm_conversation_id or o.data.get('order_id')!=order.id:return None,'IDENTITY_CONFLICT'
    if o.channel and o.channel!='WHATSAPP':return None,'EXTERNAL_SALES_ISOLATED'
    from customer_lifecycle import purchase
    data,error=purchase(db,order)
    if error:return None,error
    if data['refunded'] or order.payment_status!='PAID':return None,'REFUND_OR_NOT_FULLY_PAID'
    a=db.get(Attribution,o.id)
    if not a or a.order_id!=order.id or a.classification!='PAID_META_CONFIRMED' or not a.last_referral_id:return None,'MISSING_ATTRIBUTION'
    click=db.get(Evidence,a.last_referral_id)
    if not click or click.conversation_id!=o.conversation_id:return None,'IDENTITY_CONFLICT'
    # Merchant Pixel/server-side ownership cannot be established from CRM alone.
    if order.shopify_order_id or order.shopify_draft_order_id:
        import meta_phase2_service
        if meta_phase2_service.ownership(db,order)!='CRM_WHATSAPP':
            from meta_dual_reporting import state as dual_state
            if not dual_state(db,order)['commercial_acceptance_verified']:return None,'CROSS_CHANNEL_DUPLICATE_RISK'
    return {'order_id':order.id,'opportunity_id':o.id,'reference':order.internal_order_number,
        'value':str(data['net']),'currency':order.currency,'referral_id':click.id,
        'ad_id':click.data.get('source_id'),'waba_id':click.waba_id,'phone_id':click.phone_id,
        'ctwa_clid':click.data.get('ctwa_clid')},None

def prepare_intent(db,order_id,when):
    # The unique order key, not a customer/payment ID, owns the single Purchase.
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert=pg_insert if db.bind.dialect.name=='postgresql' else sqlite_insert
    db.connection().execute(insert(Intent).values(id=stable_id(order_id),order_id=order_id,
        event_time=when,status='PENDING',attempts=0,created_at=datetime.utcnow()).on_conflict_do_nothing(index_elements=['order_id']))
    return db.query(Intent).filter_by(order_id=order_id).one()

def source_badges(db,ids):
    rows=db.query(Attribution).filter(Attribution.opportunity_id.in_(ids or [-1])).all()
    clicks={r.id:r for r in db.query(Evidence).filter(Evidence.id.in_([a.last_referral_id for a in rows if a.last_referral_id] or [-1]))}
    from meta_ads_models import MetaAdsDaily
    from meta_ads_client import account_id
    adids={c.data.get('source_id') for c in clicks.values()}
    from sqlalchemy import func
    latest=db.query(MetaAdsDaily.id.label('id'),func.row_number().over(partition_by=MetaAdsDaily.ad_id,
        order_by=(MetaAdsDaily.synced_at.desc(),MetaAdsDaily.id.desc())).label('position')).filter(
        MetaAdsDaily.account_id==account_id(),MetaAdsDaily.level=='ad',MetaAdsDaily.ad_id.in_(adids or [''])).subquery()
    metadata={m.ad_id:m for m in db.query(MetaAdsDaily).join(latest,latest.c.id==MetaAdsDaily.id).filter(latest.c.position==1)}
    events={r.order_id:r.status for r in db.query(Intent).filter(Intent.order_id.in_([a.order_id for a in rows if a.order_id] or [-1]))}
    result={}
    for a in rows:
        click=clicks.get(a.last_referral_id);aid=click.data.get('source_id') if click else None;m=metadata.get(aid)
        result[a.opportunity_id]={'classification':a.classification,'ad_id':aid,'headline':click.data.get('headline') if click else None,
            'campaign_id':m.campaign_id if m else None,'campaign':m.campaign_name if m else None,'ad_name':m.ad_name if m else None,
            'conversion_status':events.get(a.order_id),'reason':a.reason}
    return result
