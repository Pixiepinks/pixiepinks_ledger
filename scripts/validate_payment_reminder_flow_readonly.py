"""Local cached readiness; no startup, provider verification, sends or corrections."""
import json
from sqlalchemy import text,inspect,func
from database import SessionLocal
from settings import settings

def inspect_readiness(db):
    from models import User
    from payment_reminder_models import PaymentReminderOperation as O,PaymentReminderPolicy as P
    import payment_reminder_service as service,payment_reminder_meta as meta,staff_access
    names={'payment_reminder_policy','payment_reminder_permissions','payment_reminder_batches','payment_reminder_operations','payment_reminder_responses','payment_reminder_events'}
    tables=set(inspect(db.connection()).get_table_names());ready=names<=tables
    out={'mode':'READ_ONLY','migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),'schema_ready':ready,'flags':{k:getattr(settings,k) for k in ['PAYMENT_REMINDER_FLOW_ENABLED','PAYMENT_REMINDER_BULK_SEND_ENABLED','PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED','SALES_PIPELINE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_ORDERS_ENABLED','EXTERNAL_SALES_ENABLED','MULTI_CHANNEL_REPORTING_ENABLED','SALES_TARGETS_ENABLED']},'database_write_count':0,'external_api_request_count':0,'whatsapp_sends':0,'shopify_mutations':0,'fresh_meta_verification':False,'automatic_repairs':False,'api_phone_configured':bool(settings.META_WHATSAPP_PHONE_NUMBER_ID),'token_configured':bool(settings.META_WHATSAPP_ACCESS_TOKEN),'signature_secret_configured':bool(settings.META_APP_SECRET)}
    if ready:
        row=db.get(P,1);c=service.policy(db)
        try:meta.validate(c);out['contract_complete']=True
        except Exception:out['contract_complete']=False
        import payment_reminder_discovery as discovery
        out['configuration_readiness']=discovery.readiness(c,row.verification if row else {})
        out['metadata_discovery_saves_or_verifies']=False
        out['cached_verification_current']=meta.current(c,row.verification if row else {})
        out['cached_verification_checked_at']=(row.verification if row else {}).get('checked_at')
        out['queue_counts']={k:n for k,n in db.query(O.status,func.count()).group_by(O.status)}
        out['uncertain_operations']=db.query(O).filter(O.status.in_(['UNKNOWN','SENDING'])).count()
        out['duplicate_active_obligations']=db.query(O.active_obligation).filter(O.active_obligation.is_not(None)).group_by(O.active_obligation).having(func.count()>1).count()
        users=db.query(User).filter(User.is_active.is_(True)).all();eligible=[u for u in users if staff_access.allowed(u,'payment_reminder.view') and staff_access.allowed(u,'whatsapp')]
        out['permitted_staff']={'view':len(eligible),'individual':sum(staff_access.allowed(u,'payment_reminder.send') for u in eligible),'bulk':sum(staff_access.allowed(u,'payment_reminder.bulk') for u in eligible)}
        actor=next((u for u in users if u.role=='ADMIN'),None)
        if actor:
            summary=service.overview(db,actor);out['eligibility']=summary['counts'];out['exclusion_reasons']=summary['exclusion_reasons']
        else:out['eligibility']='ADMIN_SCOPE_UNAVAILABLE'
        if db.bind.dialect.name=='postgresql':
            out['audit_protection']=db.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname='payment_reminder_immutable' AND tgrelid IN ('payment_reminder_events'::regclass,'payment_reminder_responses'::regclass) AND tgenabled IN ('O','A')")).scalar()==2
            out['snapshot_protection']=db.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname IN ('payment_reminder_operations_snapshot_immutable','payment_reminder_batches_snapshot_immutable') AND tgrelid IN ('payment_reminder_operations'::regclass,'payment_reminder_batches'::regclass) AND tgenabled IN ('O','A')")).scalar()==2
        else:out['audit_protection']='PostgreSQL required for production verification'
    out['status']='READ_ONLY_CHECK_COMPLETE';return out

def main():
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('Use enforced PostgreSQL read-only transaction')
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='20s'"))
        out=inspect_readiness(db);out['transaction_read_only']=db.execute(text('SHOW transaction_read_only')).scalar()=='on';print(json.dumps(out,default=str,indent=2));db.rollback()
if __name__=='__main__':
    try:main()
    except Exception:
        print(json.dumps({'status':'CHECK_UNAVAILABLE','mode':'READ_ONLY','database_write_count':0,'external_api_request_count':0,'whatsapp_sends':0,'shopify_mutations':0,'detail':'Read-only schema/runtime unavailable. No correction attempted.'}));raise SystemExit(1)
