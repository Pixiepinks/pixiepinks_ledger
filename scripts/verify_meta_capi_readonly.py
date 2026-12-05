"""Explicit GET-only CAPI verification. No database writes, assets or event submission."""
import argparse,json
from sqlalchemy import text
from database import SessionLocal
from meta_intelligence_models import MetaIntelligencePolicy
from meta_capi_verification import verify,VerificationError

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--verify-capi-read',action='store_true');args=parser.parse_args()
    if not args.verify_capi_read:
        print(json.dumps({'status':'NO_EXTERNAL_REQUEST_AUTHORIZED','database_write_count':0,'external_api_requests':0}));return
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('Enforced PostgreSQL read-only transaction required')
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='15s'"))
        row=db.get(MetaIntelligencePolicy,1);configuration=dict(row.data) if row else {}
        db.rollback()
    try:result=verify(configuration)
    except VerificationError as e:result={'status':'UNVERIFIED','code':str(e),'database_write_count':0,'external_api_requests':e.requests,'stages':e.stages}
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
