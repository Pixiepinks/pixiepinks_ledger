"""Production-safe aggregate evidence only; no startup, external calls or writes."""
import argparse,json,sys
from sqlalchemy import text
from database import SessionLocal
from customer_lifecycle import diagnostics
from settings import settings

def main(argv=()):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details",action="store_true",help="Include sanitized opportunity IDs, identity groups, sources and active stages")
    args=parser.parse_args(argv)
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
        out={'status':'READ_ONLY_CHECK_COMPLETE','transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on','flags':{'lifecycle':settings.CUSTOMER_LIFECYCLE_ENABLED,'multiple_opportunities':settings.MULTIPLE_SALES_OPPORTUNITIES_ENABLED,'reporting':settings.CUSTOMER_LIFECYCLE_REPORTING_ENABLED},'immutable_audit_ready':bool(db.execute(text("SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='customer_lifecycle_immutable' AND NOT tgisinternal)")).scalar()),'migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),**diagnostics(db,details=args.details)}
        print(json.dumps(out,default=str,indent=2));db.rollback()
if __name__=='__main__':
    try:main(sys.argv[1:])
    except Exception:
        print(json.dumps({'status':'READ_ONLY_CHECK_UNAVAILABLE','database_write_count':0,'shopify_request_count':0}));raise SystemExit(1)
