"""Immutable safe metric publications. No raw provider bodies/URLs/credentials."""
import hashlib,json
from datetime import date,datetime
from decimal import Decimal
from sqlalchemy import inspect
from meta_phase2_models import MetaAdsMetricEvidence
from settings import settings

def preserve(db,values,timezone_name):
    if not (settings.META_MARKETING_API_ENABLED and settings.META_AD_INSIGHTS_SYNC_ENABLED):return
    if not inspect(db.connection()).has_table(MetaAdsMetricEvidence.__tablename__):return
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert=pg_insert if db.bind.dialect.name=='postgresql' else sqlite_insert
    batch=[]
    for value in values:
        data={k:(str(v) if isinstance(v,(Decimal,date,datetime)) else v) for k,v in value.items() if k!='synced_at'}
        data['account_timezone']=timezone_name
        digest=hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        batch.append({'digest':digest,'account_id':value['account_id'],'level':value['level'],'entity_id':value['entity_id'],'report_date':value['report_date'],'currency':value['currency'],'data':data,'retrieved_at':value['synced_at']})
        if len(batch)==100:
            db.connection().execute(insert(MetaAdsMetricEvidence).values(batch).on_conflict_do_nothing(index_elements=['digest']));batch=[]
    if batch:db.connection().execute(insert(MetaAdsMetricEvidence).values(batch).on_conflict_do_nothing(index_elements=['digest']))
