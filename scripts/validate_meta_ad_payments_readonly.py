"""PostgreSQL-only local financial projection; no payments, FX writes or HTTP."""
import argparse,json,sys
from types import SimpleNamespace
from decimal import Decimal
from datetime import date
from unittest.mock import patch
from sqlalchemy import text,func
from settings import settings
import meta_ad_costs as costs
import meta_ad_payments as service
from meta_ad_payments_models import AdPayment,AdPaymentVersion,AdAllocation


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--date-from',default='');parser.add_argument('--date-to',default='');parser.add_argument('--preview-default-350',action='store_true');args=parser.parse_args()
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
            db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
            with patch('httpx.Client.send',side_effect=RuntimeError('HTTP disabled')),patch('httpx.AsyncClient.send',side_effect=RuntimeError('HTTP disabled')):
                from sqlalchemy import inspect
                result={'schema_ready':costs.ready(db),'migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar() if 'alembic_version' in inspect(db.connection()).get_table_names() else 'UNSTAMPED_TEST_SCHEMA','flags':{k:getattr(settings,k) for k in ['META_AD_PAYMENTS_ENABLED','META_DEFAULT_FX_FALLBACK_ENABLED','META_UNIFIED_REPORTING_ENABLED','META_FX_AUTO_SYNC_ENABLED','META_CONVERSIONS_LIVE_SEND_ENABLED','META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED','META_CAPI_AUTO_VERIFY_ENABLED','META_CAPI_AUTO_VERIFY_INTERVAL_HOURS']},'database_write_count':0,'external_api_requests':0,'private_identifiers_disclosed':False}
                account=service.scope();a=service.day(args.date_from) if args.date_from else service.today();b=service.day(args.date_to) if args.date_to else service.today();fs=service.facts(db,account,a,b)
                if result['schema_ready']:
                    w=service.workspace(db,str(a),str(b));result.update(current_default_rate=w['default_rate'],default_fallback_enabled=w['default_enabled'],payment_records=db.query(AdPayment).filter_by(account_id=account).count(),totals=w['kpis'],default_history=[{k:r[k] for k in ['version','rate','from','to','enabled']} for r in w['default_history']],duplicate_references=db.query(AdPayment.reference).filter_by(account_id=account).group_by(AdPayment.reference).having(func.count()>1).count())
                    active=costs.active(db,account,a,b);sums={}
                    for r in active:sums[r.spend_date]=sums.get(r.spend_date,Decimal(0))+r.usd
                    daily={}
                    for f in fs:
                        if f.currency=='USD' and f.spend is not None:daily[f.report_date]=daily.get(f.report_date,Decimal(0))+f.spend
                    from meta_phase2_models import MetaFxRate
                    result['existing_dated_fx_records']=db.query(MetaFxRate).filter(MetaFxRate.currency=='USD',MetaFxRate.effective_date.between(a,b)).count()
                    result['management_policies_in_period']=[r for r in result['default_history'] if r['from']<=str(b) and (not r['to'] or r['to']>=str(a))]
                    result['default_fallback_ready']=bool(settings.META_DEFAULT_FX_FALLBACK_ENABLED and any(r['enabled'] for r in result['management_policies_in_period']))
                    result['missing_cache_settlement_dates']=sum(d not in daily for d in sums)
                    result['overallocated_payments']=db.query(AdPayment.id).join(AdPaymentVersion,(AdPaymentVersion.payment_id==AdPayment.id)&(AdPaymentVersion.version==AdPayment.current_version)).join(AdAllocation,(AdAllocation.payment_id==AdPayment.id)&(AdAllocation.payment_version==AdPayment.current_version)).filter(AdPayment.account_id==account,AdPaymentVersion.status=='APPROVED').group_by(AdPayment.id,AdPaymentVersion.usd,AdPaymentVersion.non_ad_usd).having(func.sum(AdAllocation.usd)>AdPaymentVersion.usd-AdPaymentVersion.non_ad_usd).count()
                    result['overallocated_dates']=sum(sums.get(d,0)>amount for d,amount in daily.items())
                result['blockers']=([] if result['schema_ready'] else ['MIGRATION_REQUIRED'])+(['EXTERNAL_FX_SYNC_MUST_REMAIN_DISABLED'] if settings.META_FX_AUTO_SYNC_ENABLED else [])+(['LIVE_CAPI_MUST_REMAIN_DISABLED'] if settings.META_CONVERSIONS_LIVE_SEND_ENABLED else [])+(['HISTORICAL_BACKFILL_MUST_REMAIN_DISABLED'] if settings.META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED else [])
                import unified_advertisement_report as unified
                report=unified.report(db,str(a),str(b));result['report']={'kpis':report['kpis'],'cost_basis':report['cost_basis'],'fx_coverage':{'required_dates':report['fx']['required_dates'],'missing_dates':report['fx']['missing_dates']}}
                total=report['cost_basis']['total_lkr'];kpi=report['kpis']['spend']
                result['kpi_cost_consistency']={'status':'PASS' if total is not None and total==kpi else 'NO_COMPLETE_COST' if total is None and kpi is None else 'FAIL','observed_cost_facts':report['cost_basis']['observed_cost_facts'],'unknown_cost_facts':report['cost_basis']['unknown_cost_facts'],'date_from':str(a),'date_to':str(b)}
                if args.preview_default_350:
                    proposed=SimpleNamespace(effective_from=a,effective_to=b,rate=Decimal('350.0000'),enabled=True)
                    preview=unified.report(db,str(a),str(b),proposed_default=proposed)
                    result['nonpersisting_350_preview']={'classification':'ESTIMATED_MANAGEMENT_ASSUMPTION_NOT_APPROVED_OR_SAVED','period':preview['period'],'kpis':preview['kpis'],'cost_basis':preview['cost_basis'],'missing_dates':preview['fx']['missing_dates']}
            result['transaction_read_only']=db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback();result['status']='READ_ONLY_CHECK_COMPLETE';print(json.dumps(result,default=str,indent=2));return 0
    except Exception as e:print(json.dumps({'status':'READ_ONLY_CHECK_UNAVAILABLE','error_class':type(e).__name__,'database_write_count':0,'external_api_requests':0}));return 2
if __name__=='__main__':sys.exit(main())
