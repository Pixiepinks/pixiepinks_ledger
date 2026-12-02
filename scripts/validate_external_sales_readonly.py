"""Production-safe readiness only: no startup, writes, credentials or provider calls."""
import json
from sqlalchemy import text,inspect,func
from database import SessionLocal
from settings import settings

def inspect_readiness(db, expected_staff=None):
    from models import User,SalesOrder,SalesOpportunity
    from external_sales_models import SalesChannelAccount as C,SalesChannelStaff as S,SalesAttribution as A,ExternalSalesEvent
    import staff_access
    tables=set(inspect(db.connection()).get_table_names());required={'sales_channel_accounts','sales_channel_staff','sales_attribution','sales_payment_evidence','sales_targets','external_sales_events'}
    ready=required<=tables
    out={'mode':'READ_ONLY','migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),'flags':{k:getattr(settings,k) for k in ['EXTERNAL_SALES_ENABLED','MULTI_CHANNEL_REPORTING_ENABLED','SALES_TARGETS_ENABLED','SALES_ORDERS_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','POS_ENABLED','RETAIL_ENABLED','SALES_PAYMENT_TRACKING_ENABLED','SHOPIFY_ORDER_SYNC_ENABLED','SALES_FULFILLMENT_ENABLED','COURIER_DISPATCH_ENABLED']},'schema_ready':ready,'database_write_count':0,'external_api_request_count':0,'production_activation_requires_separate_approval':True}
    out['existing_source_distribution']=[{'source':source or 'NULL_LEGACY','count':count} for source,count in db.query(SalesOrder.sales_channel,func.count()).group_by(SalesOrder.sales_channel)]
    if ready:
        out['accounts']=[{'id':c.id,'code':c.code,'enabled':c.enabled,'assigned_active_staff':count} for c,count in db.query(C,func.count(S.user_id)).outerjoin(S,(S.channel_id==C.id)&S.active.is_(True)).group_by(C.id).order_by(C.id).limit(100)]
        # Approved active assignments are the source of readiness; names are optional assertions.
        assigned=db.query(User).filter(User.id.in_(db.query(S.user_id).join(C,C.id==S.channel_id).filter(S.active.is_(True),C.enabled.is_(True),C.code.notin_(['WA_API','POS'])))).order_by(User.id).all()
        counts=dict(db.query(S.user_id,func.count()).join(C,C.id==S.channel_id).filter(S.active.is_(True),C.enabled.is_(True),C.code.notin_(['WA_API','POS'])).group_by(S.user_id).all())
        staff=[{'staff_id':u.id,'active':bool(u.is_active),'access_ready':staff_access.allowed(u,'external.access'),'capture_ready':staff_access.allowed(u,'external.create'),'active_assignments':counts.get(u.id,0)} for u in assigned]
        out['staff_readiness']=staff
        expected={n.casefold() for n in expected_staff or []}
        out['expected_staff_ready']=not expected or expected<={u.username.casefold() for u in assigned if u.is_active and staff_access.allowed(u,'external.access') and staff_access.allowed(u,'external.create')}
        out['configuration_ready']=any(a['enabled'] and a['code'] not in {'WA_API','POS'} for a in out['accounts'])
        out['staff_ready']=bool(staff) and all(s['active'] and s['access_ready'] and s['capture_ready'] and s['active_assignments'] for s in staff) and out['expected_staff_ready']
        out['reporting_enabled']=bool(settings.MULTI_CHANNEL_REPORTING_ENABLED)
        out['targets_enabled']=bool(settings.SALES_TARGETS_ENABLED)
        out['missing_source_attribution']=db.query(SalesOrder).outerjoin(A,A.order_id==SalesOrder.id).filter(A.id.is_(None),SalesOrder.sales_channel.is_(None),SalesOrder.crm_conversation_id.is_(None)).count()
        out['external_orders_without_attribution']=db.query(SalesOrder).outerjoin(A,A.order_id==SalesOrder.id).filter(SalesOrder.sales_channel=='EXTERNAL',A.id.is_(None)).count()
        out['external_opportunities_without_attribution']=db.query(SalesOpportunity).outerjoin(A,A.opportunity_id==SalesOpportunity.id).filter(SalesOpportunity.channel=='EXTERNAL',A.id.is_(None)).count()
        out['duplicate_order_associations']=db.query(A.order_id).filter(A.order_id.is_not(None)).group_by(A.order_id).having(func.count()>1).count()
        out['duplicate_opportunity_associations']=db.query(A.opportunity_id).filter(A.opportunity_id.is_not(None)).group_by(A.opportunity_id).having(func.count()>1).count()
        trigger=db.execute(text("SELECT tgenabled FROM pg_trigger WHERE tgname='external_sales_event_immutable' AND tgrelid='external_sales_events'::regclass")).scalar() if db.bind.dialect.name=='postgresql' else 'O'
        out['audit_trigger_present']=trigger is not None
        out['audit_trigger_enabled']=trigger in {'O','A'}
        from external_sales_reporting import report
        from types import SimpleNamespace
        out['reconciliation']=report(db,SimpleNamespace(id=-1,role='ADMIN',is_active=True),{'period':'year'},internal=True)['totals']
        out['external_sales_ready']=not out['external_orders_without_attribution'] and not out['external_opportunities_without_attribution'] and out['audit_trigger_enabled'] and all(out['flags'][f] for f in ['SALES_ORDERS_ENABLED','SALES_PAYMENT_TRACKING_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED']) and out['staff_ready'] and out['configuration_ready']
        out['active_capture_ready']=out['external_sales_ready'] and bool(settings.EXTERNAL_SALES_ENABLED)
    else:out['external_sales_ready']=False;out['active_capture_ready']=False
    out['readiness']={'schema':ready,'configuration':out.get('configuration_ready',False),'staff':out.get('staff_ready',False),'active_capture':out['active_capture_ready'],'reporting':{'enabled':bool(settings.MULTI_CHANNEL_REPORTING_ENABLED),'schema_ready':ready},'targets':{'enabled':bool(settings.SALES_TARGETS_ENABLED),'schema_ready':ready}}
    out['status']='READ_ONLY_CHECK_COMPLETE';return out

def main():
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('Use an enforced PostgreSQL read-only transaction')
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='15s'"))
        import argparse
        parser=argparse.ArgumentParser();parser.add_argument('--expected-staff',action='append',default=[]);args=parser.parse_args()
        out=inspect_readiness(db,args.expected_staff);out['transaction_read_only']=db.execute(text('SHOW transaction_read_only')).scalar()=='on';print(json.dumps(out,default=str,indent=2));db.rollback()
if __name__=='__main__':
    try:main()
    except Exception:
        print(json.dumps({'status':'CHECK_UNAVAILABLE','mode':'READ_ONLY','database_write_count':0,'external_api_request_count':0,'detail':'Read-only schema/runtime diagnostic unavailable; no corrections performed.'}));raise SystemExit(1)
