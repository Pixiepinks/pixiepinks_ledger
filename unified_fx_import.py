"""Explicit reviewed CSV workflow; preview never writes, commit is all-or-nothing."""
import csv,io
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from meta_phase2_models import MetaFxRate
import meta_phase2_service as phase2

FIELDS={'date','rate','source','reason','version'}
def parse(db,value):
    if not isinstance(value,str) or len(value.encode())>14000:raise HTTPException(422,'CSV is required, at most 14000 bytes')
    reader=csv.DictReader(io.StringIO(value))
    if not reader.fieldnames or set(reader.fieldnames)!=FIELDS or len(reader.fieldnames)!=len(FIELDS):raise HTTPException(422,'CSV columns must be date,rate,source,reason,version')
    rows=[];seen=set()
    for item in reader:
        try:
            if set(item)!=FIELDS or any(not isinstance(v,str) for v in item.values()):raise ValueError()
            day=date.fromisoformat(item['date']);rate=Decimal(item['rate']);version=int(item['version'])
            if day>datetime.now(ZoneInfo('Asia/Colombo')).date() or day in seen or not rate.is_finite() or not 0<rate<=100000 or rate!=rate.quantize(Decimal('.0000000001')) or version<0:raise ValueError()
        except (ValueError,InvalidOperation,TypeError):raise HTTPException(422,'Each row needs a unique exact date, positive dated rate and current integer version') from None
        current=db.query(MetaFxRate).filter_by(currency='USD',effective_date=day).order_by(MetaFxRate.version.desc()).first()
        if (current.version if current else 0)!=version:raise HTTPException(409,'FX version changed; refresh the CSV preview')
        rows.append({'date':str(day),'rate':str(rate),'version':version,'source':phase2.reason(item['source']),'reason':phase2.reason(item['reason'])});seen.add(day)
        if len(rows)>90:raise HTTPException(422,'Import at most 90 actual dated rates')
    if not rows:raise HTTPException(422,'CSV has no rate rows')
    return rows
