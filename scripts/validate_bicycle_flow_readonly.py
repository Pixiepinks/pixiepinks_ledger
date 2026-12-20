"""Bicycle flow configuration/session counts only. No sends, startup or customer data."""
import argparse
import json
import sys
from collections import Counter
from sqlalchemy import text
from database import SessionLocal
from models import CustomerQuestionRun
from bicycle_flow_reliability import options, available


def inspect_runs(db, *, details=False):
    counts=Counter();stages=Counter();issues=Counter();rows=[]
    for run in db.query(CustomerQuestionRun).filter(CustomerQuestionRun.status.notin_(['STOPPED','COMPLETE'])).yield_per(100):
        for answer in (run.answers or {}).values():
            d=answer.get('delivery_details') if isinstance(answer,dict) else None
            if not isinstance(d,dict):continue
            counts['enrolled' if d.get('reliability') else 'legacy']+=1
            if not d.get('reliability'):continue
            stages[d.get('stage','UNKNOWN')]+=1
            if not available(d):issues['PINNED_FEATURE_DISABLED']+=1
            if d.get('stage')=='assistance':issues['STAFF_ASSISTANCE_PENDING']+=1
            if details:rows.append({'run_id':run.id,'conversation_id':run.conversation_id,'status':run.status,'stage':d.get('stage'),
                'pinned_features':d['reliability'],'feature_configuration_available':available(d)})
    return {'session_counts':dict(counts),'enrolled_stages':dict(stages),'review_counts':dict(issues),
        'details':rows if details else None,'external_requests':0,'database_writes':0}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--details',action='store_true',help='Include run IDs/stages only; no customer information')
    args=parser.parse_args(argv)
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
        result={'status':'READ_ONLY_CHECK_COMPLETE','transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on',
            'migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),'flags':options(),**inspect_runs(db,details=args.details)}
        print(json.dumps(result,indent=2));db.rollback()

if __name__=='__main__':
    try:main(sys.argv[1:])
    except Exception:
        print(json.dumps({'status':'READ_ONLY_CHECK_UNAVAILABLE','database_writes':0,'external_requests':0}));raise SystemExit(1)
