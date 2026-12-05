"""Explicit operator mapping, not an invented CBSL export contract or signature."""
import csv,io,re,hashlib
from datetime import datetime,date
from decimal import Decimal,InvalidOperation
from urllib.parse import urlsplit
from fastapi import HTTPException
from meta_phase2_models import MetaFxRate
import unified_fx_import

PATHS={'/cbsl_custom/exrates/exrates_spot_mid.php','/cbsl_custom/exrates/exrates_results_spot_mid.php','/en/node/146'}
FORMATS={'ISO':'%Y-%m-%d','DAY_FIRST':'%d/%m/%Y','MONTH_FIRST':'%m/%d/%Y','DAY_DASH':'%d-%m-%Y','DAY_MONTH_NAME':'%d-%b-%Y'}

def convert(db,p):
    fields={'csv','date_column','rate_column','date_format','delimiter','decimal_separator','source_reference','series'}
    if not isinstance(p,dict) or set(p)!=fields or any(not isinstance(v,str) for v in p.values()):raise HTTPException(422,'CSV, explicit column/date/decimal mapping and source reference required')
    value=p['csv'].lstrip('\ufeff')
    if len(value.encode())>14000 or not value.strip():raise HTTPException(422,'Upload at most 14000 bytes of CSV text')
    if value.startswith('PK\x03\x04'):raise HTTPException(422,'Excel archives are not CSV; export the indicative spot-mid dataset as CSV')
    if re.search(r'\b(buying|selling|telegraphic|TT rates|monthly|month.end|NEER|REER|indices)\b',value,re.I):raise HTTPException(422,'Buying/selling, TT, monthly or index data is not the daily indicative spot midpoint series; no averaging is permitted')
    if p['series']!='USD_LKR_INDICATIVE_SPOT_MID':raise HTTPException(422,'Confirm the actual USD/LKR indicative spot midpoint series')
    try:
        url=urlsplit(p['source_reference']);port=url.port
    except ValueError:raise HTTPException(422,'Invalid official source reference') from None
    if url.scheme!='https' or url.hostname not in {'cbsl.gov.lk','www.cbsl.gov.lk'} or url.path not in PATHS or url.query or url.fragment or url.username or url.password or port not in {None,443}:raise HTTPException(422,'Use the exact official HTTPS spot-mid search/page reference without credentials or query values')
    if p['date_format'] not in FORMATS or p['delimiter'] not in {',',';','\t'} or p['decimal_separator'] not in {'.',','}:raise HTTPException(422,'Select an explicit supported date, delimiter and decimal format')
    try:
        reader=csv.DictReader(io.StringIO(value),delimiter=p['delimiter'])
        headers=reader.fieldnames
        if not headers or len(headers)>30 or len(set(headers))!=len(headers) or any(not h.strip() or len(h)>100 for h in headers) or p['date_column']==p['rate_column'] or any(c not in headers for c in [p['date_column'],p['rate_column']]):raise ValueError()
        rows=[];seen=set();normalized=io.StringIO();writer=csv.writer(normalized);writer.writerow(['date','rate','source','reason','version'])
        digest=hashlib.sha256(p['csv'].encode()).hexdigest()
        for row in reader:
            if None in row or any(v is None for v in row.values()):raise ValueError()
            day=datetime.strptime(row[p['date_column']].strip(),FORMATS[p['date_format']]).date()
            raw=row[p['rate_column']].strip()
            sep=re.escape(p['decimal_separator'])
            if not re.fullmatch(r'[0-9]+(?:'+sep+r'[0-9]{1,10})?',raw):raise ValueError()
            rate=Decimal(raw.replace(p['decimal_separator'],'.'))
            if day in seen or not rate.is_finite() or not 0<rate<=100000:raise ValueError()
            current=db.query(MetaFxRate).filter_by(currency='USD',effective_date=day).order_by(MetaFxRate.version.desc()).first()
            version=current.version if current else 0
            reason='Operator-reviewed CBSL spot-mid CSV; dates '+p['date_column']+' ('+p['date_format']+'); rate '+p['rate_column']+'; original dates, no carry-forward; origin not server verified; submitted CSV SHA256 '+digest
            writer.writerow([str(day),str(rate),'Operator-supplied CBSL CSV reference: '+p['source_reference'],reason,version]);seen.add(day)
            rows.append({'date':str(day),'rate':str(rate),'version':version,'existing_rate':str(current.rate) if current else None,'published_date':str(day),'classification':'OPERATOR_SUPPLIED_CBSL_SPOT_MID_CSV_NOT_SERVER_VERIFIED'})
            if len(rows)>90:raise ValueError()
    except (ValueError,InvalidOperation,KeyError,csv.Error,TypeError):raise HTTPException(422,'CSV mapping failed: use exact publication dates and one positive USD/LKR spot-mid rate per date, at most 90 rows; monthly averages and duplicate dates are rejected') from None
    output=normalized.getvalue();unified_fx_import.parse(db,output)
    return {'csv':output,'preview':rows,'submitted_csv_sha256':digest,'source_reference':p['source_reference'],'source_authenticity':'OPERATOR_REVIEW_REQUIRED_NOT_SERVER_VERIFIED','database_write_count':0,'external_api_requests':0,'derived_rates':[],'publication_dates_preserved':True}


def columns(p):
    if not isinstance(p,dict) or set(p)!={'csv','delimiter'} or not isinstance(p['csv'],str) or not isinstance(p['delimiter'],str) or p['delimiter'] not in {',',';','\t'} or len(p['csv'].encode())>14000:raise HTTPException(422,'CSV text and explicit delimiter required; at most 14000 bytes')
    if re.search(r'\b(buying|selling|telegraphic|monthly|month.end|NEER|REER|indices)\b',p['csv'],re.I):raise HTTPException(422,'This is a buying/selling, monthly or index dataset, not the daily spot midpoint export')
    try:
        reader=csv.reader(io.StringIO(p['csv'].lstrip('\ufeff')),delimiter=p['delimiter']);names=next(reader)
        if not 2<=len(names)<=30 or len(set(names))!=len(names) or any(not n.strip() or len(n)>100 for n in names):raise ValueError()
    except (ValueError,StopIteration,csv.Error):raise HTTPException(422,'CSV needs a unique header row; export the exact spot-mid data as CSV') from None
    return {'columns':names,'database_write_count':0,'external_api_requests':0}
