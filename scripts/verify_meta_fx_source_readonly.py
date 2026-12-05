"""Explicit public GET source probe. No DB connection, recording or activation."""
import argparse,json,sys
from datetime import timedelta,datetime,timezone
import meta_fx_sync as fx


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date-from',default=str(fx.today()-timedelta(days=1)))
    parser.add_argument('--date-to',default=str(fx.today()-timedelta(days=1)))
    args=parser.parse_args()
    try:days=fx.days(args.date_from,args.date_to)
    except Exception:
        print(json.dumps({'status':'INVALID_DATE_RANGE','database_write_count':0}));return 2
    rows=[fx.quote(day) for day in days]
    missing=[r['date'] for r in rows if not r['rate']]
    print(json.dumps({'status':'PARTIAL_OR_UNAVAILABLE' if missing else 'DATED_SOURCE_RETRIEVAL_COMPLETE','source':fx.DESCRIPTION,'checked_at_utc':datetime.now(timezone.utc).isoformat(),'database_write_count':0,'public_get_attempts':len(days),'missing_dates':missing,'non_publication_calendar_verified':False,'automatic_activation':False,'rows':rows},indent=2))
    return 2 if missing else 0

if __name__=='__main__':sys.exit(main())
