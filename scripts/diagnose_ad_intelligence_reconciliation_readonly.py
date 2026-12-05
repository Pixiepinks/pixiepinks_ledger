"""ISOLATED INVESTIGATION DELIVERABLE. No app/worker registration or external I/O."""
import argparse,json,re,sys
from datetime import timedelta
from collections import defaultdict
from unittest.mock import patch
from decimal import Decimal
from sqlalchemy import text
from models import (SalesOrder,SalesPayment,WhatsAppMessageReferral as Referral,
                    WhatsAppConversationMessage as Message,WhatsAppConversation as Conversation)
from sales_pipeline_models import SalesOpportunity as Opportunity
from meta_intelligence_models import MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent
from meta_ads_models import MetaAdsDaily,MetaAdsSync
import meta_ads_report as legacy
import meta_intelligence_report as intelligence
from referral_preview_service import preview_candidate


def safe_reference(value):
    return value if isinstance(value,str) and re.fullmatch(r'(?:PP-[0-9]{6,}|SO-[A-Fa-f0-9-]+|SYNTHETIC-[A-Za-z0-9-]+)',value) else None


def safe_shopify(value):
    return value if isinstance(value,str) and re.fullmatch(r'(?:gid://shopify/(?:Order|DraftOrder)/[0-9]+|[0-9]+|#[0-9]+)',value) else None


def local_id(value):
    return value if type(value) is int and value>0 else None


def payment_preview(db,order):
    receipts=db.query(SalesPayment).filter_by(sales_order_id=order.id).all()
    verified=[p for p in receipts if p.verification_status=='VERIFIED']
    old_qualifying=[p for p in verified if p.currency==order.currency and p.verified_at and p.verified_by]
    old_amount=sum((Decimal(str(p.amount)) for p in old_qualifying),Decimal(0))
    blockers=[]
    if order.order_status not in legacy.CONFIRMED:blockers.append('ORDER_NOT_CONFIRMED_OR_LATER')
    if old_amount<Decimal(str(order.grand_total or 0)):blockers.append('LEGACY_QUALIFYING_PAYMENTS_BELOW_ORDER_TOTAL')
    if any(p.currency!=order.currency for p in verified):blockers.append('VERIFIED_RECEIPT_CURRENCY_MISMATCH')
    if any(not p.verified_at or not p.verified_by for p in verified):blockers.append('VERIFIED_LABEL_MISSING_TIMESTAMP_OR_REVIEWER')
    if order.order_status in {'CANCELLED','RETURNED'} or (order.shopify_total_refunded or 0)>0 or (order.shopify_financial_status or '').upper() in {'REFUNDED','PARTIALLY_REFUNDED','VOIDED'}:blockers.append('CANCELLED_RETURNED_OR_KNOWN_REFUND')
    from customer_lifecycle import purchase
    financial,financial_error=purchase(db,order)
    intent=db.query(Intent).filter_by(order_id=order.id).first()
    from meta_phase2_service import ownership
    reporting_owner=ownership(db,order)
    return {'canonical_financial_blocker':financial_error,'canonical_verified_net_lkr':str(financial['net']) if financial else None,
            'receipt_evidence':[{'receipt_id':p.id,'amount':str(p.amount),'currency':p.currency,'verification_status':p.verification_status,'payment_date':p.payment_date.isoformat() if p.payment_date else None,'has_verification_timestamp':bool(p.verified_at),'has_verifying_actor':bool(p.verified_by)} for p in receipts],
            'reporting_owner':reporting_owner,'capi_intent_status':intent.status if intent else None,'capi_actual_event_time':intent.event_time.isoformat() if intent else None,'capi_intent_present':intent is not None,'capi_snapshot_present':bool(intent and intent.snapshot),'capi_attempt_count':intent.attempts if intent else 0,
            'order_id':order.id,'reference':safe_reference(order.internal_order_number),'currency':order.currency,'order_total':str(order.grand_total),'order_status':order.order_status,'payment_status':order.payment_status,
            'receipt_count':len(receipts),'verified_receipt_count':len(verified),'legacy_qualifying_verified_amount':str(old_amount),'legacy_financial_blockers':blockers,
            'shopify_order_reference':safe_shopify(order.shopify_order_id),'shopify_draft_reference':safe_shopify(order.shopify_draft_order_id),'opportunities_linked_to_order':db.query(Opportunity).filter_by(order_id=order.id).count(),
            'shopify_payment_reconciliation_status':order.shopify_payment_reconciliation_status,'shopify_reporting_ownership':'NOT_PROVEN_BY_MIRRORING'}


def investigate(db,start='',end='',opportunity_id=None,ad_id=''):
    old=legacy.report(db,start,end,ad=ad_id)
    new=intelligence.report(db,start,end,ad=ad_id)
    _,_,lo,hi=legacy.period(start,end,old['period']['timezone'])
    records=db.query(Referral,Message).join(Message,Message.id==Referral.message_id).filter(Message.direction=='inbound',Message.created_at>=lo,Message.created_at<hi).all()
    records=[(r,m) for r,m in records if (r.source_type or '').lower()=='ad' and re.fullmatch('[0-9]{1,40}',r.source_id or '') and (not ad_id or r.source_id==ad_id)]
    from crm_analytics_tracking import identity
    phones={identity(m.phone_number)['canonical_phone'] for r,m in records};phones.discard(None)
    conversations=[c.id for c in db.query(Conversation) if identity(c.phone_number)['canonical_phone'] in phones]
    clicks=sum(bool(isinstance(r.ctwa_clid,str) and re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',r.ctwa_clid)) for r,m in records)
    foreign=defaultdict(Decimal)
    for row in old['rows']:
        for currency,amount in row['foreign_revenue'].items():foreign[currency]+=Decimal(str(amount))
    thumbnail_selections=[]
    for row in old['rows']:
        selection=row.get('preview') or {};ref=db.get(Referral,selection.get('referral_id')) if selection.get('referral_id') else None
        thumbnail_selections.append({'advertisement_id':row['id'],'selected_referral_present':ref is not None,'selected_preview_candidate':bool(ref and preview_candidate({'media_type':ref.media_type,'image_url':ref.image_url,'thumbnail_url':ref.thumbnail_url})),'conversation_link_present':bool(selection.get('conversation_id')),'external_fetch_tested':False})
    order_ids={o['id'] for row in old['rows'] for o in row['orders']}|{o['id'] for o in old['unattributed']}
    previews=[]
    for oid in sorted(order_ids):
        order=db.get(SalesOrder,oid);item=payment_preview(db,order)
        reported=next(((row,o) for row in old['rows'] for o in row['orders'] if o['id']==oid),None)
        item.update(legacy_ad_association=reported[0]['id'] if reported else None,legacy_verified_revenue=reported[1]['verified_revenue'] if reported else None,
                    excluded_from_account_currency_revenue=bool(reported and reported[1]['verified_revenue'] is not None and order.currency!=old['summary']['currency']))
        previews.append(item)
    target={'requested_opportunity_id':opportunity_id,'status':'NOT_REQUESTED'}
    if opportunity_id is not None:
        op=db.get(Opportunity,opportunity_id)
        if op is None:target['status']='NOT_FOUND'
        else:
            conv=db.get(Conversation,op.conversation_id) if op.conversation_id else None
            refs=db.query(Referral,Message).join(Message,Message.id==Referral.message_id).filter(Message.direction=='inbound',Message.phone_number==conv.phone_number).all() if conv else []
            refs=[(r,m) for r,m in refs if (r.source_type or '').lower()=='ad' and (not ad_id or r.source_id==ad_id)]
            candidate_query=db.query(SalesOrder)
            conditions=[]
            from opportunity_identity import resolve_many
            identity=resolve_many(db,[op])[op.id]
            canonical_customer=identity.get('customer_id') if not identity.get('identity_conflicts') else None
            if canonical_customer:conditions.append(SalesOrder.customer_id==canonical_customer)
            if type(op.data.get('order_id')) is int:conditions.append(SalesOrder.id==op.data['order_id'])
            if op.order_id:conditions.append(SalesOrder.id==op.order_id)
            if op.conversation_id:conditions.append(SalesOrder.crm_conversation_id==op.conversation_id)
            if op.lead_id:conditions.append(SalesOrder.crm_lead_id==op.lead_id)
            candidates=candidate_query.filter(__import__('sqlalchemy').or_(*conditions)).all() if conditions else []
            attr=db.get(Attribution,op.id)
            raw_click_count=sum(bool(r.ctwa_clid and re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',r.ctwa_clid)) for r,m in refs)
            from ad_flow_models import AdFlowExecution,AdFlowRule
            executions=db.query(AdFlowExecution,AdFlowRule).join(AdFlowRule,AdFlowRule.id==AdFlowExecution.rule_id).filter(AdFlowExecution.conversation_id==op.conversation_id).all() if op.conversation_id else []
            import meta_intelligence_service as svc
            snapshot,error=svc.eligibility(db,db.get(SalesOrder,op.order_id)) if op.order_id else (None,'NO_EXPLICIT_LINKED_ORDER')
            candidate_previews=[]
            for candidate in candidates:
                item=payment_preview(db,candidate);basis=[]
                if candidate.id==op.order_id:basis.append('EXPLICIT_OPPORTUNITY_ORDER')
                if candidate.id==local_id(op.data.get('order_id')):basis.append('LEGACY_JSON_ORDER_HINT')
                if op.conversation_id and candidate.crm_conversation_id==op.conversation_id:basis.append('SAME_CONVERSATION')
                if op.lead_id and candidate.crm_lead_id==op.lead_id:basis.append('SAME_LEAD')
                if canonical_customer and candidate.customer_id==canonical_customer:basis.append('SAME_CANONICAL_REGISTERED_CUSTOMER')
                item['association_basis']=basis;candidate_previews.append(item)
            retained=[]
            for r,m in refs:
                captured=db.query(Evidence).filter_by(referral_id=r.id).first()
                retained.append({'referral_id':r.id,'local_message_id':m.id,'has_provider_message_id':bool(m.whatsapp_message_id),'advertisement_id':r.source_id,'original_message_at':m.created_at.isoformat(),
                    'within_local_30_days_before_opportunity':op.created_at-timedelta(days=30)<m.created_at<=op.created_at,'formatted_click_retained':bool(r.ctwa_clid and re.fullmatch(r'[A-Za-z0-9_+/=.-]{1,1024}',r.ctwa_clid)),'new_capture_evidence_id':captured.id if captured else None})
            target={'canonical_registered_customer_resolved':bool(canonical_customer),'canonical_identity_conflict':bool(identity.get('identity_conflicts')),'retained_referral_timing':retained,'candidate_association_warning':'Same customer, conversation, lead or legacy JSON reference is a review candidate, not proof of this purchase. Multiple orders are not automatically duplicates.', 'requested_opportunity_id':op.id,'status':'LOCAL_RECORD_FOUND','created_at':op.created_at.isoformat(),'pipeline_stage':op.data.get('stage') if op.data.get('stage') in {'NEW','INTERESTED','PAYMENT','FUTURE','CONFIRMED','COMPLETED','CLOSED'} else 'UNKNOWN','channel':op.channel if op.channel in {'WHATSAPP','POS','EXTERNAL'} else 'UNKNOWN','agreed_amount_lkr':str(op.agreed) if op.agreed is not None else None,'payment_commitment_date':op.payment_date.isoformat() if op.payment_date else None,
                    'explicit_linked_order_id':op.order_id,'legacy_order_id_in_json':local_id(op.data.get('order_id')),'exact_conversation_ad_referral_count':len(refs),'retained_formatted_click_count':raw_click_count,
                    'click_signature_provenance':'HISTORICAL_ROW_ALONE_DOES_NOT_PROVE_SIGNED_CAPTURE','new_attribution':{'classification':attr.classification,'order_id':attr.order_id,'last_referral_id':attr.last_referral_id} if attr else None,
                    'flow_associations':[{'ad_id':rule.ad_id,'current_rule_flow_id':rule.flow_id,'execution_rule_version':execution.rule_version,'run_id':execution.run_id,'execution_status':execution.status} for execution,rule in executions],
                    'order_candidates':candidate_previews,'multiple_candidate_orders_require_review':len(candidates)>1,
                    'current_local_eligibility':bool(snapshot),'eligibility_blocker':error,'diagnostic_authorizes_submission':False,
                    'future_candidate_conclusion':'POTENTIAL_ONLY_REQUIRES_VERIFIED_FINANCES_EXACT_ATTRIBUTION_OWNERSHIP_PRIVACY_CONTRACT_AND_EVENT_AGE' if raw_click_count else 'CAPI_CANDIDACY_NOT_ESTABLISHED_NO_RETAINED_MATCHING_CLICK_SHOWN'}
    new_refs=db.query(Evidence).filter(Evidence.occurred_at>=lo,Evidence.occurred_at<hi).all()
    if ad_id:new_refs=[r for r in new_refs if r.data.get('source_id')==ad_id]
    original_revenue=defaultdict(Decimal)
    for row in previews:
        if row['legacy_verified_revenue'] is not None:original_revenue[row['currency']]+=Decimal(row['order_total'])
    intents=db.query(Intent).filter(Intent.event_time>=lo,Intent.event_time<hi).all()
    dependency={'period_intent_count':len(intents),'intents_with_snapshots':sum(bool(i.snapshot) for i in intents),'intents_with_financial_value_snapshots':sum(bool(i.snapshot and i.snapshot.get('value')) for i in intents),'legacy_verified_orders_with_no_intent':sum(row['legacy_verified_revenue'] is not None and not row['capi_intent_present'] for row in previews),'conclusion':'New revenue query requires intents and usable snapshots; no intents is not proof of no verified CRM revenue. Do not enable sending or historical backfill to fill reporting gaps.'}
    from settings import settings
    runtime_flags={key:getattr(settings,key) for key in ['META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED','META_CAPI_AUTO_VERIFY_ENABLED','META_CAPI_AUTO_VERIFY_INTERVAL_HOURS','META_FX_AUTO_SYNC_ENABLED']}
    return {'runtime_flags_observed_not_modified':runtime_flags,'verified_revenue_by_original_currency':{key:str(value) for key,value in original_revenue.items()},'capi_intent_revenue_dependency':dependency,'status':'READ_ONLY_INVESTIGATION_COMPLETE','period':old['period'],'advertisement_filter':ad_id or None,
            'thumbnail_selection':thumbnail_selections,'legacy_summary':old['summary'],'legacy_verified_revenue_in_other_currencies':{c:str(v) for c,v in foreign.items()},'legacy_order_reconciliation':previews,
            'historical_evidence':{'ad_referral_records_in_period':len(records),'distinct_normalized_phone_identities':len(phones),'associated_conversations_using_legacy_normalization':len(conversations),'retained_formatted_ctwa_clid_count':clicks,'missing_or_unusable_ctwa_clid_count':len(records)-clicks,'new_signed_capture_records_in_same_legacy_time_bounds':len(new_refs),
                'thumbnail_candidate_records':sum(preview_candidate({'media_type':r.media_type,'image_url':r.image_url,'thumbnail_url':r.thumbnail_url}) is not None for r,m in records),'image_urls_disclosed':False},
            'intelligence_summary':new['kpis'],'intelligence_period':new['period'],'fx_coverage':{'missing_dates':new['fx']['missing_dates'],'method':new['fx']['method']},
            'target_opportunity':target,'shared_cache':{'statistics_table':MetaAdsDaily.__tablename__,'synchronization_table':MetaAdsSync.__tablename__,'both_reports_use_same_cache':True},
            'database_write_count':0,'external_api_requests':0,'limitations':['Historical phone-normalized ad associations are not verified customer ownership or CAPI click proof.','New metrics depend on separate captured evidence, explicit opportunity attribution and transactional intents.','Order creation dates, referral dates, purchase event dates and reporting timezones differ.','Possible duplicate associations require review, not automatic order creation or linking.']}


class SafeParser(argparse.ArgumentParser):
    def error(self,message):
        self.exit(2,json.dumps({'status':'INVALID_ARGUMENTS','database_write_count':0,'external_api_requests':0})+'\n')

def main():
    parser=SafeParser();parser.add_argument('--date-from',default='');parser.add_argument('--date-to',default='');parser.add_argument('--opportunity-id',type=int);parser.add_argument('--ad-id',default='');parser.add_argument('--unified-preview',action='store_true');parser.add_argument('--fx-sync-status',action='store_true');args=parser.parse_args()
    if args.ad_id and not re.fullmatch('[0-9]{1,40}',args.ad_id):parser.error('Numeric advertisement ID required')
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
            db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
            with patch('httpx.Client.send',side_effect=RuntimeError('External HTTP disabled for diagnostic')),patch('httpx.AsyncClient.send',side_effect=RuntimeError('External HTTP disabled for diagnostic')):
                result=investigate(db,args.date_from,args.date_to,args.opportunity_id,args.ad_id)
                if args.fx_sync_status:
                    import meta_fx_sync
                    result['fx_synchronization']=meta_fx_sync.status(db)
                if args.unified_preview:
                    import unified_advertisement_report as unified
                    preview=unified.report(db,args.date_from,args.date_to,ad=args.ad_id)
                    result['unified_reporting_preview']={key:preview[key] for key in ['period','kpis','reconciliation','fx']}
                    result['unified_reporting_preview']['orders']=[{**row,'reference':safe_reference(row['reference'])} for row in preview['orders']]
            result['transaction_read_only']=db.execute(text('SHOW transaction_read_only')).scalar()=='on'
            db.rollback();print(json.dumps(result,default=str,indent=2))
    except Exception as e:
        print(json.dumps({'status':'INVESTIGATION_UNAVAILABLE','error_class':type(e).__name__,'database_write_count':0,'external_api_requests':0}));sys.exit(2)
if __name__=='__main__':main()
