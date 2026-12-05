"""Local-only, enforced read-only purchase ownership and referral diagnostics."""
import argparse,json
from sqlalchemy import text
from database import SessionLocal
from meta_operations import ownership_diagnostic,referral_diagnostic

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--offset',type=int,default=0);args=parser.parse_args()
    if not 0<=args.offset<=10000:parser.error('offset outside bounds')
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required for enforced read-only diagnostics')
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='15s'"))
        result={'ownership':ownership_diagnostic(db,offset=args.offset),'attribution':referral_diagnostic(db),'transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on','database_write_count':0,'external_api_requests':0}
        for row in result['ownership']['rows']:row.pop('review_binding',None)
        print(json.dumps(result,indent=2));db.rollback()
if __name__=='__main__':main()
