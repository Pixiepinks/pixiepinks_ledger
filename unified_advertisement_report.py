"""Read-only reporting layers. Historical association is never signed-capture recovery.

No attribution writes, order linking, payment verification or intent preparation.
"""
from collections import defaultdict,Counter
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import re
from fastapi import HTTPException
from models import SalesOrder,SalesPayment,WhatsAppConversation as Conversation,WhatsAppConversationMessage as Message,WhatsAppMessageReferral as Referral
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_ads_models import MetaAdsDaily,MetaAdsSync
from meta_intelligence_models import MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent
from meta_ads_client import account_id
from meta_ads_report import period,WINDOW
from customer_lifecycle import purchase
from opportunity_identity import resolve_many
from crm_analytics_tracking import identity
from referral_preview_service import preview_candidate
import meta_phase2_service as phase2
from settings import settings

ZERO=Decimal(0)
CLASSIFICATIONS={'VERIFIED_CURRENT_ATTRIBUTION','HISTORICAL_AD_ASSOCIATION','HISTORICAL_EXACT_CONVERSATION_MATCH','HISTORICAL_OPPORTUNITY_CANDIDATE','HISTORICAL_ORDER_CANDIDATE','CONFLICTING_ATTRIBUTION','REPEATED_REFERRAL','MISSING_CLICK_IDENTIFIER','INVALID_OR_UNSUPPORTED_EVIDENCE','ADMIN_REVIEW_REQUIRED'}

def ratio(a,b):return str((Decimal(a)/Decimal(b)).quantize(Decimal('.01'))) if a is not None and b else None
def click_present(value):return bool(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',value))
def normalized(value):return identity(value)['canonical_phone'] if isinstance(value,str) else None

def bounded(query):
    rows=query.limit(10001).all()
    if len(rows)>10000:raise HTTPException(422,'Narrow reporting dates: evidence scope exceeds 10000 rows')
    return rows

def collect(db,start='',end='',date_basis='order'):
    a,b,lo,hi=period(start,end,'Asia/Colombo')
    if (b-a).days>89:raise HTTPException(422,'Select at most 90 days')
    if date_basis not in {'order','verification'}:raise HTTPException(422,'Choose order or verification date basis')
    account=account_id();sync=db.get(MetaAdsSync,account) if account else None
    facts=bounded(db.query(MetaAdsDaily).filter(MetaAdsDaily.account_id==account,MetaAdsDaily.level=='ad',MetaAdsDaily.report_date.between(a,b))) if account else []
    from sqlalchemy import or_
    order_query=db.query(SalesOrder).filter(SalesOrder.created_at<hi)
    if date_basis=='order':order_query=order_query.filter(SalesOrder.created_at>=lo)
    else:
        candidate_ids=db.query(SalesPayment.sales_order_id).filter(SalesPayment.verification_status=='VERIFIED',SalesPayment.verified_at>=lo,SalesPayment.verified_at<hi)
        order_query=order_query.filter(SalesOrder.id.in_(candidate_ids))
    orders=bounded(order_query);order_ids=[o.id for o in orders]
    linked_conversations=bounded(db.query(Conversation).filter(Conversation.id.in_([o.crm_conversation_id for o in orders if o.crm_conversation_id] or [-1])))
    ref_query=db.query(Referral,Message).join(Message,Message.id==Referral.message_id).filter(Message.direction=='inbound',Message.created_at<hi)
    if date_basis=='order':ref_query=ref_query.filter(Message.created_at>=lo-WINDOW)
    else:
        earliest=min((o.created_at for o in orders),default=lo)-WINDOW
        ref_query=ref_query.filter(or_(Message.created_at>=lo-WINDOW,(Message.phone_number.in_([c.phone_number for c in linked_conversations] or [''])) & (Message.created_at>=earliest)))
    refs=bounded(ref_query.order_by(Message.created_at,Message.id))
    convs={c.id:c for c in bounded(db.query(Conversation).filter(or_(Conversation.id.in_([c.id for c in linked_conversations] or [-1]),Conversation.phone_number.in_([m.phone_number for r,m in refs] or ['']))))}
    opps=bounded(db.query(Opportunity).filter(or_(Opportunity.order_id.in_(order_ids or [-1]),Opportunity.conversation_id.in_(list(convs) or [-1]),(Opportunity.created_at>=lo)&(Opportunity.created_at<hi))));op_by_id={o.id:o for o in opps};op_by_order=defaultdict(list);op_by_conv=defaultdict(list)
    for op in opps:
        if op.order_id:op_by_order[op.order_id].append(op)
        if op.conversation_id:op_by_conv[op.conversation_id].append(op)
    attrs=bounded(db.query(Attribution).filter(or_(Attribution.order_id.in_(order_ids or [-1]),Attribution.opportunity_id.in_(list(op_by_id) or [-1]))));attrs_by_order=defaultdict(list)
    for at in attrs:
        if at.order_id:attrs_by_order[at.order_id].append(at)
    evidence=bounded(db.query(Evidence).filter(or_(Evidence.referral_id.in_([r.id for r,m in refs] or [-1]),Evidence.id.in_([at.last_referral_id for at in attrs if at.last_referral_id] or [-1]),(Evidence.occurred_at>=lo)&(Evidence.occurred_at<hi))))
    by_capture={e.id:e for e in evidence};capture_by_ref={e.referral_id:e for e in evidence}
    attempted_orders={oid for oid, in db.query(Intent.order_id).filter(Intent.attempts>0)}
    for at in attrs:
        op=op_by_id.get(at.opportunity_id)
        if at.order_id is None and op and op.order_id and op.data.get('order_id')==op.order_id and op.order_id not in attempted_orders:attrs_by_order[op.order_id].append(at)
    identities=resolve_many(db,opps)
    payments=defaultdict(list)
    for p in bounded(db.query(SalesPayment).filter(SalesPayment.sales_order_id.in_([o.id for o in orders] or [-1]))):payments[p.sales_order_id].append(p)
    ref_by_phone=defaultdict(list);seen_messages=set();click_counts=Counter();provider_counts=Counter();provider_signatures=defaultdict(set)
    for ref,msg in refs:
        if msg.whatsapp_message_id:
            provider_counts[msg.whatsapp_message_id]+=1;provider_signatures[msg.whatsapp_message_id].add((msg.phone_number,ref.source_id,msg.created_at,ref.ctwa_clid))
    provider_conflicts={key for key,values in provider_signatures.items() if len(values)>1}
    for ref,msg in refs:
        if click_present(ref.ctwa_clid):click_counts[ref.ctwa_clid]+=1
        if (ref.source_type or '').lower()=='ad' and re.fullmatch('[0-9]{1,40}',ref.source_id or '') and msg.whatsapp_message_id and msg.whatsapp_message_id not in provider_conflicts:
            key=msg.whatsapp_message_id
            if key not in seen_messages:ref_by_phone[msg.phone_number].append((ref,msg));seen_messages.add(key)
    duplicate_shopify=Counter(o.shopify_order_id for o in orders if o.shopify_order_id)
    exact_phones=defaultdict(list)
    for c in convs.values():exact_phones[c.phone_number].append(c.id)
    details=[];preview_by_ad=defaultdict(list);historical_leads=defaultdict(set);lead_daily=defaultdict(set);ref_details=[]
    for ref,msg in refs:
        tags=[];aid=ref.source_id if re.fullmatch('[0-9]{1,40}',ref.source_id or '') else None
        valid=bool(aid and (ref.source_type or '').lower()=='ad' and msg.whatsapp_message_id)
        cs=exact_phones.get(msg.phone_number,[]);exact=cs[0] if len(cs)==1 else None
        capture=capture_by_ref.get(ref.id)
        if capture and not (capture.message_id==msg.id and capture.provider_id==msg.whatsapp_message_id and capture.conversation_id==exact and capture.data.get('source_id')==ref.source_id and capture.data.get('ctwa_clid')==ref.ctwa_clid):capture=None
        current=next((at for at in attrs if at.last_referral_id==getattr(capture,'id',None) and capture and at.classification=='PAID_META_CONFIRMED'),None)
        if valid:tags.append('HISTORICAL_AD_ASSOCIATION')
        else:tags.append('INVALID_OR_UNSUPPORTED_EVIDENCE')
        if exact:tags.append('HISTORICAL_EXACT_CONVERSATION_MATCH')
        if exact and op_by_conv.get(exact):tags.append('HISTORICAL_OPPORTUNITY_CANDIDATE')
        if current and identities.get(current.opportunity_id,{}).get('identity_conflicts'):current=None;tags.append('CONFLICTING_ATTRIBUTION')
        if current:tags.append('VERIFIED_CURRENT_ATTRIBUTION')
        if not click_present(ref.ctwa_clid):tags.append('MISSING_CLICK_IDENTIFIER')
        if (click_present(ref.ctwa_clid) and click_counts[ref.ctwa_clid]>1) or provider_counts[msg.whatsapp_message_id]>1:tags.append('REPEATED_REFERRAL')
        if msg.whatsapp_message_id in provider_conflicts:tags.append('CONFLICTING_ATTRIBUTION')
        if len(cs)>1 or any(identities[o.id]['identity_conflicts'] for o in op_by_conv.get(exact,[])):tags.append('CONFLICTING_ATTRIBUTION')
        if not current:tags.append('ADMIN_REVIEW_REQUIRED')
        if valid and exact and any(o.crm_conversation_id==exact for o in orders):tags.append('HISTORICAL_ORDER_CANDIDATE')
        if lo<=msg.created_at<hi:
            phone=normalized(msg.phone_number)
            if valid and phone:historical_leads[aid].add(phone);lead_daily[(msg.created_at.replace(tzinfo=timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Asia/Colombo')).date().isoformat(),aid)].add(phone)
            ref_details.append({'referral_id':ref.id,'message_id':msg.id,'advertisement_id':aid,'occurred_at':msg.created_at.isoformat()+'Z','conversation_id':exact,'opportunity_ids':[o.id for o in op_by_conv.get(exact,[])],'has_provider_identity':bool(msg.whatsapp_message_id),'has_retained_click':click_present(ref.ctwa_clid),'evidence_type':'SIGNED_CAPTURE' if capture else 'HISTORICAL_RETAINED','signed_capture_id':capture.id if capture else None,'classifications':tags,'classification':', '.join(tags),'historical_evidence_never_authorizes_capi':True})
        # Reuse protected reference only, never serialize a private media URL.
        if valid and cs and preview_candidate({'media_type':ref.media_type,'image_url':ref.image_url,'thumbnail_url':ref.thumbnail_url}):
            for cid in cs[:3]:
                preview_by_ad[aid].insert(0,{'conversation_id':cid,'message_id':msg.id,'referral_id':ref.id})
                del preview_by_ad[aid][3:]
    ambiguous_provider_messages=defaultdict(list)
    for ref,msg in refs:
        if msg.whatsapp_message_id in provider_conflicts:ambiguous_provider_messages[msg.phone_number].append(msg.created_at)
    for order in orders:
        receipts=[p for p in payments[order.id] if p.verification_status=='VERIFIED' and p.currency==order.currency]
        verification=None;running=ZERO
        for p in sorted([p for p in receipts if p.verified_at],key=lambda p:(p.verified_at,p.id)):
            running+=p.amount
            if running>=Decimal(order.grand_total or 0):verification=p.verified_at;break
        when=order.created_at if date_basis=='order' else verification
        if date_basis=='verification' and (when is None or not lo<=when<hi):continue
        financial,error=purchase(db,order)
        if order.shopify_order_id and duplicate_shopify[order.shopify_order_id]>1:financial=None;error='DUPLICATE_SHOPIFY_ORDER_IDENTITY'
        linked=op_by_order.get(order.id,[]);identity_conflict=any(identities[o.id]['identity_conflicts'] for o in linked)
        from settings import settings
        identity_unavailable=not settings.SALES_ORDERS_ENABLED and any(o.customer_id and order.customer_id and o.customer_id!=order.customer_id for o in linked)
        conv=convs.get(order.crm_conversation_id);hist=None;strict=None;reason=[]
        matching=ref_by_phone.get(conv.phone_number,[]) if conv else []
        prior=[(r,m) for r,m in matching if order.created_at-WINDOW<=m.created_at<=order.created_at]
        aids={r.source_id for r,m in prior}
        if conv and (not normalized(order.whatsapp_phone) or not normalized(conv.phone_number) or normalized(order.whatsapp_phone)!=normalized(conv.phone_number)):reason.append('ORDER_CONVERSATION_PHONE_INCONSISTENT')
        elif identity_conflict:reason.append('CANONICAL_IDENTITY_CONFLICT')
        elif identity_unavailable:reason.append('CANONICAL_IDENTITY_UNAVAILABLE')
        elif conv and any(order.created_at-WINDOW<=stamp<=order.created_at for stamp in ambiguous_provider_messages.get(conv.phone_number,[])):reason.append('CONFLICTING_PROVIDER_IDENTITY')
        elif len(aids)>1:reason.append('COMPETING_HISTORICAL_ADVERTISEMENTS')
        elif len(aids)==1:hist=next(iter(aids))
        else:reason.append('NO_EXACT_CONVERSATION_REFERRAL_IN_WINDOW')
        ats=attrs_by_order.get(order.id,[])
        if len(linked)==1 and len(ats)==1 and not identity_conflict and not identity_unavailable:
            op=linked[0];at=ats[0];e=by_capture.get(at.last_referral_id)
            if at.opportunity_id==op.id and op.data.get('order_id')==order.id and at.classification=='PAID_META_CONFIRMED' and e and e.conversation_id==order.crm_conversation_id==op.conversation_id and e.data.get('source_type')=='ad' and re.fullmatch('[0-9]{1,40}',e.data.get('source_id','')) and click_present(e.data.get('ctwa_clid')) and e.provider_id not in provider_conflicts:
                strict=e.data['source_id']
        if len(linked)>1:reason.append('MULTIPLE_OPPORTUNITIES_REQUIRE_REVIEW');hist=None
        if hist and strict and hist!=strict:reason.append('HISTORICAL_AND_STRICT_ATTRIBUTION_CONFLICT');hist=None
        legacy_verified=sum((p.amount for p in receipts if p.verified_at and p.verified_by),ZERO)>=Decimal(order.grand_total or 0)>0 and order.order_status in {'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'} and not ((order.shopify_total_refunded or 0)>0)
        details.append({'order_id':order.id,'reference':order.internal_order_number,'order_date':order.created_at.isoformat()+'Z','financial_verification_date':verification.isoformat()+'Z' if verification else None,'currency':order.currency,'order_total':str(order.grand_total),'status':order.order_status,'payment_status':order.payment_status,'historical_advertisement_id':hist,'strict_advertisement_id':strict,'opportunity_ids':[o.id for o in linked],'verified_receipt_amount':str(sum((p.amount for p in receipts),ZERO)),'canonical_financial_valid':bool(financial),'canonical_qualifying':bool(financial and financial['net']>0),'financial_blocker':error or ('NO_POSITIVE_NET_PURCHASE' if financial and financial['net']<=0 else None),'competing_advertisement_evidence':[{'advertisement_id':r.source_id,'referral_id':r.id,'original_message_at':m.created_at.isoformat()+'Z'} for r,m in prior[:50]],'legacy_qualifying':legacy_verified,'gross_verified':str(financial['paid']) if financial else None,'refunds':str(financial['refunded']) if financial else None,'net_verified':str(financial['net']) if financial else None,'attribution_blockers':reason,'strict_link_derived_without_persistence':bool(strict and ats and ats[0].order_id is None),'attribution_standard':'STRICT_OPPORTUNITY' if strict else 'HISTORICAL_EXACT_CONVERSATION' if hist else 'UNATTRIBUTED','capi_review_status':'STRICT_FINANCIAL_REVIEW_ONLY' if strict and financial and financial['net']>0 else 'HISTORICAL_PROVENANCE_ONLY' if hist else 'BLOCKED_OR_UNATTRIBUTED','capi_authorized_by_reporting':False})
    return {'dates':(a,b,lo,hi),'sync':sync,'facts':facts,'orders':details,'referrals':ref_details,'signed':evidence,'attributes':attrs,'opportunities':opps,'identities':identities,'previews':preview_by_ad,'leads':historical_leads,'lead_daily':lead_daily,'date_basis':date_basis}


def report_selection(db,data,*,campaign='',ad='',channel='',tracking='',q=''):
    dest=phase2.destination_map(db,account_id())
    meta={f.ad_id:f for f in sorted(data['facts'],key=lambda f:f.synced_at)}
    observed={e.data.get('source_id') for e in data['signed'] if e.data.get('source_type')=='ad'}
    def destination(aid):return dest[aid].channel if aid in dest else 'WHATSAPP_API' if aid in observed else 'UNKNOWN'
    def selected(aid):
        f=meta.get(aid)
        return bool(aid and (not ad or ad==aid) and (not campaign or f and f.campaign_id==campaign) and (not channel or destination(aid)==channel) and (not tracking or (destination(aid)=='WHATSAPP_API')==(tracking=='tracked')) and (not q or q.casefold() in ' '.join([aid,f.ad_name or '' if f else '',f.campaign_name or '' if f else '']).casefold()))
    return meta,destination,selected


def report(db,start='',end='',*,campaign='',ad='',offset=0,level='ad',sort='revenue',channel='',tracking='',q='',date_basis='order',proposed_default=None):
    if level not in {'ad','campaign','adset'} or sort not in {'revenue','spend','paid_orders','inquiries','name'} or not 0<=offset<=100000:raise HTTPException(422,'Invalid reporting grouping or page')
    data=collect(db,start,end,date_basis);a,b,lo,hi=data['dates'];rates=phase2.rate_map(db,a,b)
    import meta_ad_costs
    resolved_costs=meta_ad_costs.resolve(db,data['facts'],preview_default=proposed_default)
    meta,destination,selected=report_selection(db,data,campaign=campaign,ad=ad,channel=channel,tracking=tracking,q=q)
    all_ids=set(meta)|set(data['leads'])|{v for o in data['orders'] for v in [o['historical_advertisement_id'],o['strict_advertisement_id']]};all_ids.discard(None)
    rows={};daily=defaultdict(lambda:{'spend':None,'spend_usd':None,'historical_spend':None,'historical_revenue':ZERO,'strict_revenue':ZERO,'revenue':ZERO,'paid_orders':0,'historical_leads':0,'actual_spend':ZERO,'estimated_spend':ZERO});missing=set()
    def row(aid):
        f=meta.get(aid);key=(f.campaign_id if level=='campaign' else f.adset_id if level=='adset' else aid) if f else aid if level=='ad' else 'UNMAPPED'
        if key not in rows:rows[key]={'id':key,'name':(getattr(f,level+'_name') if f else None) or key,'campaign_id':f.campaign_id if f else None,'status':f.delivery_status if f else None,'spend_usd':None,'spend':None,'actual_spend_lkr':ZERO,'estimated_spend_lkr':ZERO,'cost_basis':'','allocation_conflict':False,'impressions':None,'clicks':None,'reach':None,'meta_messaging':None,'historical_leads':set(),'inquiries':0,'opportunities':0,'payment_pending':0,'confirmed_orders':0,'paid_orders':0,'strict_paid_orders':0,'historical_verified_revenue':ZERO,'strict_verified_revenue':ZERO,'revenue':ZERO,'gross_verified':ZERO,'refunds':ZERO,'channels':set(),'missing_fx':False,'usd_missing':False,'unavailable_metrics':set(),'preview':next(iter(data['previews'].get(aid,[])),None) if level=='ad' else None,'preview_candidates':data['previews'].get(aid,[]) if level=='ad' else []}
        return rows[key]
    for aid in all_ids:
        if selected(aid):r=row(aid);r['historical_leads'].update(data['leads'].get(aid,set()));r['channels'].add(destination(aid))
    historical_ad_ids=set(data['leads'])|{o['historical_advertisement_id'] for o in data['orders'] if o['historical_advertisement_id']}
    for fact in data['facts']:
        if not selected(fact.ad_id):continue
        r=row(fact.ad_id);day=daily[str(fact.report_date)];value=resolved_costs[fact.id]['total']
        cost=resolved_costs[fact.id];r['allocation_conflict']=r['allocation_conflict'] or cost['basis']=='CACHE_ALLOCATION_CONFLICT';day['allocation_conflict']=day.get('allocation_conflict',False) or cost['basis']=='CACHE_ALLOCATION_CONFLICT';r['actual_spend_lkr']+=cost['actual'];r['estimated_spend_lkr']+=cost['estimated'] or ZERO;day['actual_spend']+=cost['actual'];day['estimated_spend']+=cost['estimated'] or ZERO
        r['cost_basis']=cost['basis'] if not r['cost_basis'] or r['cost_basis']==cost['basis'] else 'MIXED_REPORTING_STANDARDS'
        if fact.currency=='USD' and fact.spend is not None:r['spend_usd']=(r['spend_usd'] or ZERO)+fact.spend;day['spend_usd']=(day['spend_usd'] or ZERO)+fact.spend
        if value is None:
            r['missing_fx']=True;day['missing_fx']=True
            if fact.currency=='USD' and fact.spend is not None:missing.add(str(fact.report_date))
        else:r['spend']=(r['spend'] or ZERO)+value;day['spend']=(day['spend'] or ZERO)+value
        if fact.ad_id in historical_ad_ids:
            if value is None:day['historical_missing_fx']=True
            else:day['historical_spend']=(day['historical_spend'] or ZERO)+value
        if fact.currency=='USD' and fact.spend is None:r['usd_missing']=True;day['usd_missing']=True
        for key,field in [('impressions','impressions'),('clicks','link_clicks'),('meta_messaging','messaging')]:
            v=getattr(fact,field)
            if v is not None:r[key]=(r[key] or 0)+v
            else:r['unavailable_metrics'].add(key)
        if a==b:r['reach']=fact.reach
    for e in data['signed']:
        if lo<=e.occurred_at<hi and selected(e.data.get('source_id')):row(e.data['source_id'])['inquiries']+=1
    for at in data['attributes']:
        op=next((o for o in data['opportunities'] if o.id==at.opportunity_id),None);e=next((e for e in data['signed'] if e.id==at.last_referral_id),None)
        if op and e and not data['identities'][op.id]['identity_conflicts'] and at.classification=='PAID_META_CONFIRMED' and lo<=op.created_at<hi and selected(e.data.get('source_id')):
            r=row(e.data['source_id']);r['opportunities']+=1;r['payment_pending']+=op.data.get('stage')=='PAYMENT'
    day_leads=defaultdict(set)
    for (day,aid),values in data['lead_daily'].items():
        if selected(aid):day_leads[day].update(values)
    for day,values in day_leads.items():daily[day]['historical_leads']=len(values)
    selected_orders=[]
    for order in data['orders']:
        hist=order['historical_advertisement_id'];strict=order['strict_advertisement_id']
        if any([ad,campaign,channel,tracking,q]) and not (selected(hist) or selected(strict)):continue
        selected_orders.append(order);aid=strict or hist
        if not selected(aid):continue
        r=row(aid)
        if order['status'] in {'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'}:r['confirmed_orders']+=1
        if not order['canonical_financial_valid']:continue
        net=Decimal(order['net_verified']);r['paid_orders']+=int(order['canonical_qualifying']);r['gross_verified']+=Decimal(order['gross_verified']);r['refunds']+=Decimal(order['refunds']);r['revenue']+=net
        if hist and selected(hist):row(hist)['historical_verified_revenue']+=net
        if strict and selected(strict):row(strict)['strict_verified_revenue']+=net;row(strict)['strict_paid_orders']+=int(order['canonical_qualifying'])
        when=order['order_date'] if date_basis=='order' else order['financial_verification_date'];day=datetime.fromisoformat(when.replace('Z','+00:00')).astimezone(__import__('zoneinfo').ZoneInfo('Asia/Colombo')).date().isoformat();daily[day]['revenue']+=net;daily[day]['paid_orders']+=int(order['canonical_qualifying'])
        if hist:daily[day]['historical_revenue']+=net
        if strict:daily[day]['strict_revenue']+=net
    # Counts and revenues are per order, not receipt/referral. Historical/strict layers overlap.
    financial_valid=[o for o in selected_orders if o['canonical_financial_valid']]
    qualifying=[o for o in selected_orders if o['canonical_qualifying']]
    total_net=sum((Decimal(o['net_verified']) for o in qualifying),ZERO);historical_net=sum((Decimal(o['net_verified']) for o in qualifying if o['historical_advertisement_id']),ZERO);strict_net=sum((Decimal(o['net_verified']) for o in qualifying if o['strict_advertisement_id']),ZERO)
    associated_net=sum((Decimal(o['net_verified']) for o in qualifying if o['historical_advertisement_id'] or o['strict_advertisement_id']),ZERO)
    legacy_net=sum((Decimal(o['net_verified']) for o in qualifying if o['legacy_qualifying'] and o['historical_advertisement_id']),ZERO)
    totals=list(rows.values());selected_facts=[f for f in data['facts'] if selected(f.ad_id)]
    cost_summary=meta_ad_costs.summarize(selected_facts,resolved_costs);spend=cost_summary['total']
    # Cross-destination sales are not used for an API-only ROAS.
    api_rows=[r for r in totals if r['channels']=={'WHATSAPP_API'}];api_cost_rows=[r for r in api_rows if r['spend'] is not None or r['missing_fx']];api_spend=sum((r['spend'] for r in api_cost_rows),ZERO) if api_cost_rows and all(not r['missing_fx'] and r['spend'] is not None for r in api_cost_rows) else None
    api_revenue=sum((r['strict_verified_revenue'] for r in api_rows),ZERO)
    from meta_intelligence_models import MetaIntelligencePolicy
    policy=db.get(MetaIntelligencePolicy,1);thresholds=(policy.data or {}).get('thresholds',{}) if policy else {}
    historical_ads=set(data['leads'])|{o['historical_advertisement_id'] for o in selected_orders if o['historical_advertisement_id']}
    historical_values=[resolved_costs[f.id]['total'] for f in data['facts'] if selected(f.ad_id) and f.ad_id in historical_ads]
    historical_spend=sum(historical_values,ZERO) if historical_values and all(v is not None for v in historical_values) else None
    for r in totals:
        r['historical_leads']=len(r['historical_leads']);r['destination_channel']=', '.join(sorted(r['channels']));r['crm_tracking']='STRICT_API_SCOPE' if r['channels']=={'WHATSAPP_API'} else 'HISTORICAL_OR_PARTIAL'
        for key in r['unavailable_metrics']:r[key]=None
        if r['usd_missing']:r['spend_usd']=None
        if r['missing_fx']:r['spend']=None;r['estimated_spend_lkr']=None
        if r['allocation_conflict']:r['actual_spend_lkr']=None
        r.update(historical_roas=ratio(r['historical_verified_revenue'],r['spend']),cost_per_attributed_order=ratio(r['spend'],r['paid_orders']),cost_per_historical_lead=ratio(r['spend'],r['historical_leads']),ctr=ratio(r['clicks']*100 if r['clicks'] is not None else None,r['impressions']),cpc=ratio(r['spend'],r['clicks']),cpm=ratio(r['spend']*1000 if r['spend'] is not None else None,r['impressions']),cost_per_sale=ratio(r['spend'],r['strict_paid_orders']) if r['channels']=={'WHATSAPP_API'} else None,roas=ratio(r['strict_verified_revenue'],r['spend']) if r['channels']=={'WHATSAPP_API'} else None,performance='Insufficient strict sample' if r['strict_paid_orders']<int(thresholds.get('minimum_paid_orders',30)) or r['inquiries']<int(thresholds.get('minimum_inquiries',100)) else 'Strong strict performance' if r['channels']=={'WHATSAPP_API'} and ratio(r['strict_verified_revenue'],r['spend']) and Decimal(ratio(r['strict_verified_revenue'],r['spend']))>=Decimal(str(thresholds.get('strong_roas',3))) else 'Historical/partial or moderate performance')
    totals.sort(key=lambda r:(r.get(sort) is not None,r.get(sort) or 0),reverse=sort!='name')
    encode=lambda o:{k:str(v) if isinstance(v,Decimal) else v for k,v in o.items() if k not in {'channels','missing_fx','usd_missing','unavailable_metrics'}}
    union_leads=set().union(*(data['leads'].get(aid,set()) for aid in all_ids if selected(aid)))
    from meta_intelligence_models import MetaIntelligencePolicy
    policy=db.get(MetaIntelligencePolicy,1);thresholds=(policy.data or {}).get('thresholds',{}) if policy else {}
    import meta_ads_report as legacy
    baseline=legacy.report(db,start,end,campaign=campaign,ad=ad)
    legacy_lkr=sum((Decimal(str(o['verified_revenue'])) for r in baseline['rows'] for o in r['orders'] if o['currency']=='LKR' and o['verified_revenue'] is not None),ZERO)
    intents=db.query(Intent.status).filter(Intent.event_time>=lo,Intent.event_time<hi).all();statuses=Counter(v[0] for v in intents)
    return {'unified':True,'payment_based_reporting':bool(settings.META_AD_PAYMENTS_ENABLED or settings.META_DEFAULT_FX_FALLBACK_ENABLED or any(c['actual_usd'] for c in resolved_costs.values())),'period':{'from':str(a),'to':str(b),'crm_timezone':'Asia/Colombo','meta_timezone':data['sync'].timezone_name if data['sync'] else None,'financial_basis':date_basis,'financial_state':'Current verified net status; refunds applied as of read time'},'kpis':{'historical_leads':len(union_leads),'spend_usd':str(cost_summary['usd']) if cost_summary['usd'] is not None else None,'spend':str(spend) if spend is not None else None,'inquiries':sum(r['inquiries'] for r in totals),'qualified_opportunities':sum(r['opportunities'] for r in totals),'orders_with_verified_receipts':sum(Decimal(o['verified_receipt_amount'])>0 for o in selected_orders),'confirmed_orders':sum(o['status'] in {'CONFIRMED','PROCESSING','DISPATCHED','DELIVERED'} for o in selected_orders),'verified_paid_orders':len(qualifying),'attributed_paid_orders':sum(bool(o['historical_advertisement_id'] or o['strict_advertisement_id']) for o in qualifying),'historical_observed_spend_lkr':str(historical_spend) if historical_spend is not None else None,'blended_historical_roas':ratio(historical_net,spend),'historical_roas':ratio(historical_net,historical_spend),'cost_per_attributed_order':ratio(spend,sum(bool(o['historical_advertisement_id'] or o['strict_advertisement_id']) for o in qualifying)),'historical_cpl':ratio(historical_spend,len(set().union(*(data['leads'].get(aid,set()) for aid in historical_ads if selected(aid))))),'historical_verified_revenue':str(historical_net),'strict_verified_revenue':str(strict_net),'attributed_revenue':str(associated_net),'canonical_verified_revenue':str(total_net),'unattributed_revenue':str(total_net-associated_net),'gross_verified_revenue':str(sum((Decimal(o['gross_verified']) for o in financial_valid),ZERO)),'refunds':str(sum((Decimal(o['refunds']) for o in financial_valid),ZERO)),'tracked_spend_lkr':str(api_spend) if api_spend is not None else None,'roas':ratio(api_revenue,api_spend),'cost_per_sale':ratio(api_spend,sum(r['strict_paid_orders'] for r in api_rows)),'cost_per_inquiry':ratio(api_spend,sum(r['inquiries'] for r in api_rows)),'cost_per_qualified_opportunity':ratio(api_spend,sum(r['opportunities'] for r in api_rows)),'payment_pending':sum(r['payment_pending'] for r in totals),'accepted':statuses['ACCEPTED_BY_API'],'attention':sum(v for k,v in statuses.items() if k not in {'SUPPRESSED','ACCEPTED_BY_API'}),'conversion_rate':None},'rows':[encode(r) for r in totals[offset:offset+50]],'total':len(totals),'offset':offset,'daily':[{'date':d,**encode(values),'spend_usd':None if values.get('usd_missing') else str(values['spend_usd']) if values['spend_usd'] is not None else None,'spend':None if values.get('missing_fx') else str(values['spend']) if values['spend'] is not None else None,'actual_spend':None if values.get('allocation_conflict') else str(values['actual_spend']),'historical_roas':ratio(values['historical_revenue'],values['historical_spend']) if not values.get('historical_missing_fx') else None,'roas':None,'cost_per_sale':ratio(values['spend'],values['paid_orders']) if not values.get('missing_fx') else None} for d,values in sorted(daily.items())],'cost_basis':{'total_lkr':str(spend) if spend is not None else None,'unknown_cost_facts':cost_summary['unknown_facts'],'observed_cost_facts':len(selected_facts),'actual_lkr':str(cost_summary['actual']) if cost_summary['actual'] is not None else None,'estimated_lkr':str(cost_summary['estimated']) if cost_summary['estimated'] is not None else None,'classifications':dict(Counter(resolved_costs[f.id]['basis'] for f in selected_facts)),'actual_usd':str(sum((resolved_costs[f.id]['actual_usd'] for f in selected_facts),ZERO))},'fx':{'sources':[{'effective_date':str(day),'rate':str(rate.rate),'version':rate.version,'source':rate.source,'retrieved_at':rate.retrieved_at.isoformat()+'Z'} for day,rate in rates.items()],'required_dates':sorted({str(f.report_date) for f in data['facts'] if selected(f.ad_id) and f.currency=='USD' and f.spend is not None and f.spend>0}),'missing_dates':sorted(missing),'method':'Allocated actual bank cost, then reviewed dated FX, then approved effective default; actual/estimated standards remain separate; no carry-forward'},'tracking_coverage':dict(Counter(r['crm_tracking'] for r in totals)),'spend_by_channel':[],'status_counts':dict(statuses),'stale':not data['sync'] or not data['sync'].last_success_at or datetime.utcnow()-data['sync'].last_success_at>timedelta(hours=26),'last_success':data['sync'].last_success_at.isoformat() if data['sync'] and data['sync'].last_success_at else None,'rankings':{'revenue':[{'name':r['name'],'value':str(r['revenue'])} for r in sorted(totals,key=lambda r:r['revenue'],reverse=True) if r['paid_orders']][:10],'roas':[{'name':r['name'],'value':r['roas']} for r in sorted(totals,key=lambda r:Decimal(r['roas']) if r['roas'] is not None else Decimal('-1'),reverse=True) if r['roas'] is not None and r['strict_paid_orders']>=int(thresholds.get('minimum_paid_orders',30)) and r['inquiries']>=int(thresholds.get('minimum_inquiries',100))][:10]},'warnings':['Historical exact-conversation association is not contemporaneous signed capture or CAPI eligibility.','Financial reporting never creates or requires purchase intents. Historical and strict revenue overlap; do not add them.','ROAS uses strictly attributed API revenue and comparable API LKR spend only. Missing FX remains N/A.','Orders and verified-purchase views use explicitly selected dates; these are period metrics, not cohort conversion rates.','Shopify ownership/privacy/contract and live/backfill gates remain unchanged.'],'orders':selected_orders,'reconciliation':{'legacy_ad_associated_verified_lkr':str(legacy_lkr),'legacy_confirmed_orders':baseline['summary']['confirmed_orders'],'legacy_verified_orders':baseline['summary']['verified_orders'],'legacy_period':baseline['period'],'difference_canonical_historical_vs_legacy':str(historical_net-legacy_lkr),'legacy_canonical_overlap_net':str(legacy_net),'canonical_orders':len(qualifying),'legacy_normalized_leads':baseline['summary']['leads'],'historical_referral_records':len(data['referrals']),'retained_historical_clicks':sum(r['has_retained_click'] for r in data['referrals']),'financial_pending_orders':sum(o['financial_blocker'] in {'PAYMENT_NOT_VERIFIED','UNCERTAIN_OPERATION','UNCERTAIN_ORDER','PAYMENT_RECONCILIATION_REQUIRED','REFUND_EVIDENCE_UNAVAILABLE'} for o in selected_orders),'excluded_reasons':dict(Counter(o['financial_blocker'] for o in selected_orders if o['financial_blocker']))},'thresholds':{'minimum_paid_orders':int(thresholds.get('minimum_paid_orders',30)),'minimum_inquiries':int(thresholds.get('minimum_inquiries',100)),'strong_roas':str(thresholds.get('strong_roas',3))}}
