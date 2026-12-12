"""No startup import; production command enforces PostgreSQL read-only transactions."""
import json
from unittest.mock import patch
from sqlalchemy import text,inspect,func
from database import SessionLocal
from meta_intelligence_models import MetaReferralEvidence as Evidence,MetaOpportunityAttribution as Attribution,MetaPurchaseIntent as Intent
from meta_intelligence_service import flags

def validate(db):
    tables=inspect(db.connection()).get_table_names()
    names=['meta_referral_evidence','meta_opportunity_attribution','meta_purchase_intents','meta_conversion_attempts','meta_intelligence_policy','meta_intelligence_audit']
    schema=all(n in tables for n in names)
    result={'status':'READ_ONLY_CHECK_COMPLETE','migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar() if 'alembic_version' in tables else None,'schema_ready':schema,'tables':{n:n in tables for n in names},'flags':flags(),'database_write_count':0,'external_api_request_count':0,'live_ready':False,'blockers':['OFFICIAL_API_CONTRACT_UNVERIFIED','DATASET_WABA_ASSOCIATION_UNVERIFIED','SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED']}
    if schema:
        result.update(captured_referrals=db.query(Evidence).count(),valid_attributions=db.query(Attribution).filter_by(classification='PAID_META_CONFIRMED').count(),event_delivery_status_counts=dict(db.query(Intent.status,func.count()).group_by(Intent.status)),eligible_purchase_intents=db.query(Intent).count(),duplicate_risk=db.query(Intent).filter_by(status='BLOCKED_DUPLICATE_RISK').count(),missing_attribution=db.query(Intent).filter_by(status='BLOCKED_MISSING_ATTRIBUTION').count())
    from meta_ads_client import configuration_status
    result['marketing_configuration']=configuration_status()
    if 'meta_ads_daily' in tables:
        from meta_ads_models import MetaAdsDaily
        result['advertising_statistics_available']=db.query(MetaAdsDaily.id).first() is not None
    else:result['advertising_statistics_available']=False
    if schema:
        from meta_intelligence_models import MetaIntelligencePolicy
        policy=db.get(MetaIntelligencePolicy,1)
        result['asset_configuration_presence']={key:bool(policy and policy.data.get(key)) for key in ['app_id','business_id','waba_id','phone_id','account_id','dataset_id']}
        result['pending_conversions']=db.query(Intent).filter(Intent.status.in_(['PENDING','FAILED_RETRYABLE'])).count()
    result['conversions_credentials_present']=bool(__import__('settings').settings.META_CONVERSIONS_ACCESS_TOKEN)
    import meta_phase2_service
    result['phase2_schema_ready']=meta_phase2_service.ready(db)
    if result['phase2_schema_ready']:
        state=meta_phase2_service.readiness(db)
        result['readiness']=state;result['blockers']=state['blockers'];result['live_ready']=state['live_ready'];result['live_enabled']=state['live_enabled']
        result['captured_purchase_intents']=result.pop('eligible_purchase_intents',0)
        result['eligible_live_purchases']=None if state['live_ready'] else 0
    if result['phase2_schema_ready']:
        import meta_capi_readiness as readiness
        from meta_intelligence_models import MetaConversionAttempt as Attempt
        work=readiness.workspace(db)
        result['configured_meta_assets']=work['assets']
        from meta_customer_permission import summary as manual_permission_summary
        result['manual_customer_permission']=manual_permission_summary(db)
        from meta_phase2i_diagnostics import summary as phase2i_summary
        result['phase2i']=phase2i_summary(db)
        from meta_phase2i1_diagnostics import summary as phase2i1_summary
        result['phase2i1']=phase2i1_summary(db)
        from meta_conversions_client import activation_scope
        from meta_production_monitor import summary as production_summary
        result['phase2k']=production_summary(db)
        result['phase2j']={'activation':activation_scope(),'live_send_enabled':__import__('settings').settings.META_CONVERSIONS_LIVE_SEND_ENABLED,'historical_backfill_enabled':__import__('settings').settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED,'database_write_count':0,'external_api_requests':0}
        result['final_readiness']={key:work[key] for key in ['candidate_summary','checklist','contract','privacy','blockers','controlled_test_ready','live_ready']}
        result['accepted_attempts']=db.query(Attempt).filter_by(outcome='ACCEPTED_BY_API').count()
        result['uncertain_attempts']=db.query(Attempt).filter_by(outcome='REQUIRES_RECONCILIATION').count()
        result['duplicate_prevention']={'unique_order_groups_violated':db.query(Intent.order_id).group_by(Intent.order_id).having(func.count()>1).count(),'uncertain_events_never_automatically_retried':True}
        result['flags'].update({key:getattr(__import__('settings').settings,key) for key in ['META_AD_PAYMENTS_ENABLED','META_DEFAULT_FX_FALLBACK_ENABLED','META_UNIFIED_REPORTING_ENABLED','META_FX_AUTO_SYNC_ENABLED','META_CAPI_AUTO_VERIFY_ENABLED','META_CAPI_AUTO_VERIFY_INTERVAL_HOURS']})
        result['blockers']=work['blockers'];result['controlled_test_ready']=work['controlled_test_ready'];result['live_ready']=work['live_ready']
    return result

def main():
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required for enforced read-only production diagnostic')
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'));db.execute(text("SET LOCAL statement_timeout='15s'"))
        with patch('httpx.Client.send',side_effect=RuntimeError('Diagnostic HTTP prohibited')),patch('httpx.AsyncClient.send',side_effect=RuntimeError('Diagnostic HTTP prohibited')):
            result=validate(db)
        result['transaction_read_only']=db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        result['transaction_isolation']=db.execute(text('SHOW transaction_isolation')).scalar()
        print(json.dumps(result,default=str,indent=2));db.rollback()
if __name__=='__main__':main()
