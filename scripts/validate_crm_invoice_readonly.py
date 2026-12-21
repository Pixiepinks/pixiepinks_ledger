"""Invoice readiness/counts only. No startup, rendering, external requests or writes."""
import json
import sys
from datetime import datetime,timedelta
from sqlalchemy import inspect,text,func,or_
from database import SessionLocal
from settings import settings
from crm_invoice_models import Invoice,InvoiceArtifact,InvoiceSend,InvoiceAssociation,InvoicePolicy,InvoiceCheckoutJob
from models import SalesOrder,CustomerQuestionRun

FLAGS=['CRM_INVOICE_ENABLED','CRM_INVOICE_AUTO_GENERATE_ENABLED','CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED','CRM_INVOICE_FINAL_ENABLED','CRM_INVOICE_ARCHIVE_ENABLED']
TABLES=['crm_invoice_policy','crm_invoice_sequences','crm_invoices','crm_invoice_artifacts','crm_invoice_associations','crm_invoice_sends','crm_invoice_checkout_jobs','crm_invoice_audit']


def report(db):
    from crm_invoice_service import policy,binding
    from crm_invoice_pdf import LOGO,FONTS,binding as template_binding
    from media_archive_config import resolve
    import os
    present={name:inspect(db.connection()).has_table(name) for name in TABLES}
    p=policy(db)[1] if present['crm_invoice_policy'] else {}
    pdf_ready=LOGO.is_file() and all((FONTS/f).is_file() for f in ['NotoSans-Regular.ttf','NotoSans-Bold.ttf','NotoSansSinhala-Regular.ttf','NotoSansTamil-Regular.ttf'])
    try:cfg=resolve(vars(settings));storage_ready=cfg.provider=='railway' and cfg.keys is not None
    except Exception:storage_ready=False
    approvals=p.get('approved_samples',{})
    approved={kind:bool(pdf_ready and approvals.get(kind,{}).get('binding')==binding(p) and approvals.get(kind,{}).get('template')==template_binding()) for kind in ['PI','INV']}
    result={'schema_ready':all(present.values()),'tables':present,'flags':{name:bool(getattr(settings,name)) for name in FLAGS},
        'company_settings_ready':bool(p and db.get(InvoicePolicy,1)),'bank_details_verified':bool(p.get('bank_verified')),
        'logo_ready':LOGO.is_file(),'pdf_generation_ready':pdf_ready,'owner_pdf_approval_current':approved,
        'private_storage_configuration_ready':storage_ready,'separate_worker_write_credentials_present':bool(os.getenv('CRM_INVOICE_STORAGE_WRITE_ACCESS_KEY_ID') and os.getenv('CRM_INVOICE_STORAGE_WRITE_SECRET_ACCESS_KEY')),
        'shared_media_worker_supported':True,'invoice_prefix':'invoice/v1/','temporary_media_cleanup_excluded':True,
        'final_requires_verified_full_payment':True,'write_credential_scope_requires_operator_review':True,'database_write_count':0,'external_api_request_count':0}
    if result['schema_ready']:
        result.update(checkout_jobs={state:count for state,count in db.query(InvoiceCheckoutJob.state,func.count()).group_by(InvoiceCheckoutJob.state)},
            stale_archive_jobs=db.query(InvoiceArtifact).filter(InvoiceArtifact.state=='PROCESSING',InvoiceArtifact.updated_at<datetime.utcnow()-timedelta(minutes=30)).count(),
            retained_failed_archive_jobs=db.query(InvoiceArtifact).filter_by(state='FAILED').count(),
            legacy_final_documents_with_balance=sum(1 for (snapshot,) in db.query(Invoice.snapshot).filter_by(kind='INV') if __import__('decimal').Decimal(snapshot.get('outstanding','0'))>0),
            total_invoices=db.query(Invoice).count(),proforma_invoices=db.query(Invoice).filter_by(kind='PI').count(),final_invoices=db.query(Invoice).filter_by(kind='INV').count(),
            issued_documents=db.query(Invoice).filter_by(state='ISSUED').count(),failed_documents=db.query(Invoice).filter_by(state='FAILED').count(),
            whatsapp_transmissions={state:count for state,count in db.query(InvoiceSend.state,func.count()).group_by(InvoiceSend.state)},
            storage_states={state:count for state,count in db.query(InvoiceArtifact.state,func.count()).group_by(InvoiceArtifact.state)},
            duplicate_invoice_numbers=db.query(Invoice.number).group_by(Invoice.number).having(func.count()>1).count(),
            duplicate_source_revisions=db.query(Invoice.kind,Invoice.source_key,Invoice.revision).group_by(Invoice.kind,Invoice.source_key,Invoice.revision).having(func.count()>1).count(),
            orphaned_invoice_records=db.query(Invoice).outerjoin(SalesOrder,SalesOrder.id==Invoice.order_id).outerjoin(CustomerQuestionRun,CustomerQuestionRun.id==Invoice.checkout_run_id).filter(or_((Invoice.order_id.isnot(None)) & SalesOrder.id.is_(None),(Invoice.checkout_run_id.isnot(None)) & CustomerQuestionRun.id.is_(None),(Invoice.order_id.is_(None)) & Invoice.checkout_run_id.is_(None))).count())
    return result


def main():
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
        out={'status':'READ_ONLY_CHECK_COMPLETE','transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on',
            'migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),**report(db)}
        print(json.dumps(out,indent=2));db.rollback()
if __name__=='__main__':
    try:main()
    except Exception:
        print(json.dumps({'status':'READ_ONLY_CHECK_UNAVAILABLE','database_write_count':0,'external_api_request_count':0}));sys.exit(1)
