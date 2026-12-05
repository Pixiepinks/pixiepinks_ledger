"""Cached Meta dates and captured CRM transaction cohort; no external calls or writes."""
from collections import defaultdict,Counter
from datetime import datetime,time,timedelta,timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from sqlalchemy import func
from meta_ads_client import account_id
from meta_ads_models import MetaAdsDaily,MetaAdsSync
from meta_intelligence_models import MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent,MetaIntelligencePolicy as Policy
from models import SalesOrder
from sales_pipeline_models import SalesOpportunity
from meta_ads_report import period
import meta_phase2_service as phase2

TZ=ZoneInfo('Asia/Colombo')
def ratio(a,b,percent=False):return str((a/b*(100 if percent else 1)).quantize(Decimal('.01'))) if a is not None and b else None

def report(db,start='',end='',*,campaign='',ad='',offset=0,level='ad',sort='revenue',channel='',tracking='',q=''):
    a,b,lo,hi=period(start,end,'Asia/Colombo')
    if (b-a).days>89:raise HTTPException(422,'Select at most 90 days')
    if level not in {'ad','campaign','adset'} or sort not in {'revenue','spend','inquiries','paid_orders','name'}:raise HTTPException(422,'Invalid report grouping or sort')
    if not 0<=offset<=100000:raise HTTPException(422,'Invalid page')
    account=account_id();sync=db.get(MetaAdsSync,account) if account else None
    facts=db.query(MetaAdsDaily).filter(MetaAdsDaily.account_id==account,MetaAdsDaily.level=='ad',MetaAdsDaily.report_date.between(a,b)).limit(10001).all() if account else []
    referrals=db.query(Evidence).filter(Evidence.occurred_at>=lo,Evidence.occurred_at<hi).limit(10001).all()
    conversions=db.query(Intent,SalesOrder,Attribution,Evidence).join(SalesOrder,SalesOrder.id==Intent.order_id).outerjoin(Attribution,Attribution.order_id==Intent.order_id).outerjoin(Evidence,Evidence.id==Attribution.last_referral_id).filter(Intent.event_time>=lo,Intent.event_time<hi).limit(10001).all()
    if any(len(v)>10000 for v in [facts,referrals,conversions]):raise HTTPException(422,'Narrow the report: more than 10,000 scoped evidence rows')
    cohort=db.query(Intent,SalesOrder,Evidence).join(SalesOrder,SalesOrder.id==Intent.order_id).join(Attribution,Attribution.order_id==Intent.order_id).join(Evidence,Evidence.id==Attribution.last_referral_id).filter(Evidence.occurred_at>=lo,Evidence.occurred_at<hi).limit(10001).all()
    opportunities=db.query(Attribution,SalesOpportunity).join(SalesOpportunity,SalesOpportunity.id==Attribution.opportunity_id).filter(SalesOpportunity.created_at>=lo,SalesOpportunity.created_at<hi).limit(10001).all()
    if len(cohort)>10000 or len(opportunities)>10000:raise HTTPException(422,'Narrow the evidence cohort')
    policy=db.get(Policy,1);thresholds=(policy.data or {}).get('thresholds',{}) if policy else {}
    minimum_orders=int(thresholds.get('minimum_paid_orders',30));minimum_inquiries=int(thresholds.get('minimum_inquiries',100));strong_roas=Decimal(str(thresholds.get('strong_roas','3')))
    rates=phase2.rate_map(db,a,b);destinations=phase2.destination_map(db,account)
    missing_fx=set();unknown_spend=set();unknown_daily_spend=set()
    observed_api_ads={r.data.get('source_id') for r in referrals}
    observed_api_ads.update(c.data.get('source_id') for _,_,_,c in conversions if c)
    spend_by_channel=defaultdict(lambda:{'usd':None,'lkr':None,'fx_missing':False})
    def destination(aid):return destinations[aid].channel if aid in destinations else 'WHATSAPP_API' if aid in observed_api_ads else 'UNKNOWN'
    metadata={f.ad_id:f for f in sorted(facts,key=lambda f:f.synced_at)}
    parent_rows=db.query(MetaAdsDaily).filter(MetaAdsDaily.account_id==account,MetaAdsDaily.level==level,MetaAdsDaily.report_date.between(a,b)).order_by(MetaAdsDaily.synced_at).limit(10001).all() if account and level!='ad' else facts
    parent_metadata={f.entity_id:f for f in parent_rows}
    def included(aid):
        f=metadata.get(aid)
        return (not ad or aid==ad) and (not campaign or (f and f.campaign_id==campaign)) and (not channel or destination(aid)==channel) and (not tracking or (destination(aid)=='WHATSAPP_API')==(tracking=='tracked')) and (not q or q.casefold() in ' '.join([str(aid),str(f.ad_name if f else ''),str(f.campaign_name if f else '')]).casefold())
    def group(aid):
        f=metadata.get(aid)
        return (f.campaign_id if level=='campaign' else f.adset_id if level=='adset' else aid) if f else aid if level=='ad' else 'UNMAPPED'
    groups={};days=defaultdict(lambda:{'spend':None,'revenue':Decimal(0),'paid_orders':0})
    def row(aid):
        key=group(aid);f=metadata.get(aid)
        if key not in groups:groups[key]={'id':key,'name':(f.campaign_name if level=='campaign' else f.adset_name if level=='adset' else f.ad_name) if f else aid or 'Unknown advertisement','campaign':f.campaign_name if f else None,'campaign_id':f.campaign_id if f else None,'status':f.delivery_status if f else None,'spend':None,'spend_usd':None,'channels':set(),'fx_sources':set(),'crm_tracking':'UNVERIFIED','inquiries':0,'paid_orders':0,'cohort_paid_clicks':set(),'opportunities':0,'payment_pending':0,'revenue':Decimal(0),'refunds':Decimal(0),'impressions':None,'clicks':None,'objective':None,'reach':None,'frequency':None,'meta_purchases':None,'meta_roas':None}
        return groups[key]
    for f in facts:
        if not included(f.ad_id):continue
        r=row(f.ad_id)
        parent=parent_metadata.get(group(f.ad_id))
        if parent and level!='ad':r['status']=parent.delivery_status
        if a==b and parent:
            r['reach']=parent.reach
            r['frequency']=ratio(Decimal(parent.impressions),parent.reach) if parent.impressions is not None else None
        d=days[str(f.report_date)];r['channels'].add(destination(f.ad_id));coverage=spend_by_channel[destination(f.ad_id)]
        if f.currency=='USD' and f.spend is not None:
            r['spend_usd']=(r['spend_usd'] or Decimal(0))+f.spend;d['spend_usd']=(d.get('spend_usd') or Decimal(0))+f.spend;coverage['usd']=(coverage['usd'] or Decimal(0))+f.spend
        value=phase2.converted(f,rates)
        if value is None:
            unknown_spend.add(group(f.ad_id));unknown_daily_spend.add(str(f.report_date));coverage['fx_missing']=True
            if f.currency=='USD' and f.spend is not None:missing_fx.add(str(f.report_date))
        else:
            r['spend']=(r['spend'] or Decimal(0))+value;d['spend']=(d['spend'] or Decimal(0))+value;coverage['lkr']=(coverage['lkr'] or Decimal(0))+value
        if f.currency=='USD' and f.report_date in rates:r['fx_sources'].add(rates[f.report_date].id)
        for field,value in [('impressions',f.impressions),('clicks',f.link_clicks)]:
            if value is not None:r[field]=(r[field] or Decimal(0))+Decimal(value)
        # Reach cannot be summed across days or advertisements without deduplication.
    for key in unknown_spend:groups[key]['spend']=None
    for day in unknown_daily_spend:days[day]['spend']=None
    for referral in referrals:
        aid=referral.data.get('source_id')
        if referral.data.get('source_type')=='ad' and included(aid):row(aid)['inquiries']+=1
    unattributed=Decimal(0);paid=0;refunds=Decimal(0)
    statuses=Counter()
    for intent,order,attribution,click in conversions:
        statuses[intent.status]+=1
        snapshot=intent.snapshot or {}
        if order.currency!='LKR' or not snapshot.get('value'):continue
        value=Decimal(snapshot['value'])
        if order.order_status in {'CANCELLED','RETURNED'} or order.payment_status!='PAID' or intent.status=='SUPPRESSED':
            refunds+=Decimal(order.shopify_total_refunded or 0);continue
        if intent.reason=='FINANCIAL_EVIDENCE_CHANGED':continue
        if click and not included(click.data.get('source_id')):continue
        if not click and any([campaign,ad,channel,tracking,q]):continue
        paid+=1
        if not click or not attribution or attribution.classification!='PAID_META_CONFIRMED':unattributed+=value;continue
        aid=click.data.get('source_id')
        if not included(aid):continue
        r=row(aid);r['paid_orders']+=1;r['revenue']+=value
        day=intent.event_time.replace(tzinfo=timezone.utc).astimezone(TZ).date().isoformat()
        days[day]['revenue']+=value;days[day]['paid_orders']+=1
    matched_clicks={v.id:v for v in referrals}
    for intent,order,click in cohort:
        aid=click.data.get('source_id')
        if included(aid) and order.payment_status=='PAID' and order.order_status not in {'CANCELLED','RETURNED'} and intent.snapshot and intent.reason!='FINANCIAL_EVIDENCE_CHANGED' and intent.status!='SUPPRESSED':row(aid)['cohort_paid_clicks'].add(click.id)
    # Opportunity counts use explicit frozen attribution, never phone matching.
    click_ids={v.last_referral_id for v,_ in opportunities if v.last_referral_id}
    attribution_clicks={v.id:v for v in db.query(Evidence).filter(Evidence.id.in_(click_ids or [-1]))}
    for attribution,opportunity in opportunities:
        click=attribution_clicks.get(attribution.last_referral_id)
        if click and included(click.data.get('source_id')):
            r=row(click.data.get('source_id'))
            if opportunity.data.get('stage') in {'INTERESTED','PAYMENT','FUTURE','CONFIRMED'}:r['opportunities']+=1
            if opportunity.data.get('stage')=='PAYMENT' and opportunity.order_id:r['payment_pending']+=1
    for r in groups.values():
        r['destination_channel']=next(iter(r['channels'])) if len(r['channels'])==1 else 'MIXED' if r['channels'] else 'UNKNOWN'
        partial='WHATSAPP_API' in r['channels'] and len(r['channels'])>1
        tracked=r['destination_channel']=='WHATSAPP_API' or partial
        # An exact signed referral is factual API coverage even without an ad map.
        if r['destination_channel']=='UNKNOWN' and r['inquiries']>0:tracked=True;r['destination_channel']='WHATSAPP_API';r['tracking_evidence']='SIGNED_REFERRAL'
        else:r['tracking_evidence']='ADMINISTRATOR_MAPPING' if r['channels'] else 'UNVERIFIED'
        r['crm_tracking']='PARTIAL' if partial else 'TRACKED' if tracked else 'UNAVAILABLE'
        r['channels']=sorted(r['channels']);r['fx_sources']=sorted(r['fx_sources'])
        if not tracked:
            for field in ['inquiries','paid_orders','revenue','opportunities','payment_pending']:r[field]=None
        r.update(cost_per_inquiry=ratio(r['spend'],r['inquiries']) if not partial else None,cost_per_sale=ratio(r['spend'],r['paid_orders']) if not partial else None,roas=ratio(r['revenue'],r['spend']) if not partial else None)
        # Period counts have different clocks/cohorts. No misleading conversion-rate ratio.
        r['conversion_rate']=ratio(Decimal(len(r['cohort_paid_clicks'])),r['inquiries'],True) if tracked else None
        r['cohort_paid_clicks']=len(r['cohort_paid_clicks'])
        r['ctr']=ratio(r['clicks'],r['impressions'],True);r['cpc']=ratio(r['spend'],r['clicks']);r['cpm']=ratio(r['spend']*1000 if r['spend'] is not None else None,r['impressions'])
        r['performance']='Partial tracking coverage' if partial else 'CRM tracking unavailable' if not tracked else 'Insufficient data' if r['paid_orders']<minimum_orders or r['inquiries']<minimum_inquiries else 'Missing spend' if r['spend'] is None else 'Strong performance' if r['roas'] and Decimal(r['roas'])>=strong_roas else 'Moderate performance'
    rows=list(groups.values());rows.sort(key=lambda r:(r[sort] is not None,r[sort] or 0),reverse=sort!='name')
    spend=sum((r['spend'] for r in rows if r['spend'] is not None),Decimal(0)) if rows and all(r['spend'] is not None for r in rows) else None
    revenue=sum(((r['revenue'] or Decimal(0)) for r in rows),Decimal(0));inquiries=sum(r['inquiries'] or 0 for r in rows);attributed_paid=sum(r['paid_orders'] or 0 for r in rows)
    tracked_spend=spend_by_channel.get('WHATSAPP_API',{}).get('lkr')
    if spend_by_channel.get('WHATSAPP_API',{}).get('fx_missing'):tracked_spend=None
    stale=not sync or not sync.last_success_at or sync.last_success_at<datetime.utcnow()-timedelta(hours=26)
    return {'period':{'from':str(a),'to':str(b),'crm_timezone':'Asia/Colombo','meta_timezone':sync.timezone_name if sync else None},
        'kpis':{'spend_usd':str(sum((r['spend_usd'] for r in rows if r['spend_usd'] is not None),Decimal(0))) if any(r['spend_usd'] is not None for r in rows) else None,'spend':str(spend) if spend is not None else None,'inquiries':inquiries,'verified_paid_orders':paid,'attributed_paid_orders':attributed_paid,'attributed_revenue':str(revenue),'unattributed_revenue':str(unattributed),'refunds':str(refunds),'tracked_spend_lkr':str(tracked_spend) if tracked_spend is not None else None,'cost_per_qualified_opportunity':ratio(tracked_spend,sum(r['opportunities'] or 0 for r in rows)),'cost_per_inquiry':ratio(tracked_spend,inquiries),'cost_per_sale':ratio(tracked_spend,attributed_paid),'roas':ratio(revenue,tracked_spend),'qualified_opportunities':sum(r['opportunities'] or 0 for r in rows),'payment_pending':sum(r['payment_pending'] or 0 for r in rows),'gross_attributed_revenue':str(sum((Decimal((i.snapshot or {}).get('value','0')) for i,o,a,c in conversions if c and a and a.classification=='PAID_META_CONFIRMED'),Decimal(0))),'net_attributed_revenue':None if refunds else str(revenue),'conversion_rate':ratio(Decimal(sum(r['cohort_paid_clicks'] for r in rows)),inquiries,True),'accepted':statuses['ACCEPTED_BY_API'],'attention':sum(v for k,v in statuses.items() if k not in {'ACCEPTED_BY_API','SUPPRESSED'})},
        'rows':[{k:str(v) if isinstance(v,Decimal) else v for k,v in r.items()} for r in rows[offset:offset+50]],'total':len(rows),'offset':offset,
        'daily':[{'date':d,'roas':ratio(value['revenue'],value['spend']),'cost_per_sale':ratio(value['spend'],value['paid_orders']),**{k:str(v) if isinstance(v,Decimal) else v for k,v in value.items()}} for d,value in sorted(days.items())],
        'fx':{'missing_dates':sorted(missing_fx),'method':'Daily Meta account reporting date; exact reviewed USD/LKR rate; each daily fact rounded HALF_UP to cents','sources':[{'id':r.id,'effective_date':str(r.effective_date),'rate':str(r.rate),'source':r.source,'retrieved_at':r.retrieved_at.isoformat()+'Z','provenance':'ADMINISTRATOR_REVIEWED'} for r in rates.values()]},'spend_by_channel':[{'channel':k,'usd':str(v['usd']) if v['usd'] is not None else None,'lkr':str(v['lkr']) if v['lkr'] is not None and not v['fx_missing'] else None} for k,v in spend_by_channel.items()],'tracking_coverage':dict(Counter(r['crm_tracking'] for r in rows)),'status_counts':dict(statuses),'stale':stale,'last_success':sync.last_success_at.isoformat() if sync and sync.last_success_at else None,
        'warnings':['USD/LKR conversion is indicative reporting conversion from reviewed dated rates, not actual bank/card settlement or accounting expenditure.','CRM ROAS is attributed verified revenue divided by tracked API advertising spend; it is not net profit. Non-API spend is excluded from that denominator.','Local 30-day opportunity-creation attribution is not Meta attribution.','CRM revenue uses qualifying transaction snapshots, after discounts including shipping/service/tax; overpayments capped at order value.','Conversion rate uses captured ad-referral clicks in the selected period and their subsequently verified purchases through now; spend and revenue use their own reporting dates.','Meta purchase values/ROAS and unsupported metrics are unavailable, never inferred as zero.','API acceptance is not Events Manager validation or advertisement attribution.'],
        'rankings':{'revenue':[{'name':v['name'],'value':str(v['revenue'])} for v in sorted([r for r in rows if r['revenue'] is not None],key=lambda r:r['revenue'],reverse=True)[:10]],'roas':[{'name':v['name'],'value':v['roas']} for v in sorted([r for r in rows if r['roas'] is not None and (r['paid_orders'] or 0)>=minimum_orders and (r['inquiries'] or 0)>=minimum_inquiries],key=lambda r:Decimal(r['roas']),reverse=True)[:10]]},'thresholds':{'minimum_paid_orders':minimum_orders,'minimum_inquiries':minimum_inquiries,'strong_roas':str(strong_roas)},'meta_metrics':{'purchases':None,'purchase_value':None,'roas':None}}
