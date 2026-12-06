"""Shared account/day cost projection; settle once, split cents deterministically."""
from collections import defaultdict
from decimal import Decimal,ROUND_HALF_UP,ROUND_DOWN
from sqlalchemy import inspect,and_
from meta_ad_payments_models import AdPayment as Payment,AdPaymentVersion as Version,AdAllocation as Allocation,AdDefaultRate as Default
from settings import settings
import meta_phase2_service as phase2
Z=Decimal(0)
def rounded(v,unit='.01'):return Decimal(v).quantize(Decimal(unit),rounding=ROUND_HALF_UP)
def split(total,weights,unit='.01'):
    """Largest remainder with stable keys; total is already in target units."""
    if not weights:return {}
    amount=Decimal(total);u=Decimal(unit);den=sum(weights.values(),Z)
    if not den:return {k:Z for k in weights}
    raw={k:amount*w/den for k,w in weights.items()};out={k:(v/u).to_integral_value(rounding=ROUND_DOWN)*u for k,v in raw.items()}
    remaining=int((amount-sum(out.values(),Z))/u)
    for k in sorted(raw,key=lambda k:(-(raw[k]-out[k]),str(k)))[:remaining]:out[k]+=u
    return out

def ready(db):return {'meta_ad_payments','meta_ad_payment_versions','meta_ad_allocations','meta_ad_default_rates'}.issubset(inspect(db.connection()).get_table_names())
def active(db,account,start=None,end=None):
    q=db.query(Allocation).join(Payment,Payment.id==Allocation.payment_id).join(Version,and_(Version.payment_id==Payment.id,Version.version==Payment.current_version)).filter(Allocation.account_id==account,Allocation.payment_version==Version.version,Version.status=='APPROVED')
    if start:q=q.filter(Allocation.spend_date>=start)
    if end:q=q.filter(Allocation.spend_date<=end)
    rows=q.limit(10001).all()
    if len(rows)>10000:raise __import__('fastapi').HTTPException(422,'Narrow settlement reporting scope')
    return rows

def defaults(db,account):
    rows=db.query(Default).filter_by(account_id=account).order_by(Default.version).limit(1001).all()
    if len(rows)>1000:raise __import__('fastapi').HTTPException(422,'Default history exceeds bounded policy scope')
    return rows
def default_for(rows,day):return next((r for r in reversed(rows) if r.effective_from<=day and (not r.effective_to or day<=r.effective_to)),None)

def resolve(db,facts,*,preview_default=None,extra_allocations=()):
    if not facts:return {}
    account=facts[0].account_id
    if any(f.account_id!=account or f.level!='ad' for f in facts):raise ValueError('One account/ad-level scope required')
    a=min(f.report_date for f in facts);b=max(f.report_date for f in facts);rates=phase2.rate_map(db,a,b);enabled=ready(db)
    ds=defaults(db,account) if enabled and settings.META_DEFAULT_FX_FALLBACK_ENABLED else []
    if preview_default:ds=[*ds,preview_default]
    allocated=defaultdict(lambda:[Z,Z,set()]);out={};by_day=defaultdict(list)
    if enabled:  # Capture flag cannot erase already approved settlement history.
        for r in [*active(db,account,a,b),*extra_allocations]:allocated[r.spend_date][0]+=r.usd;allocated[r.spend_date][1]+=r.lkr;allocated[r.spend_date][2].add(getattr(r,'kind','PAYMENT'))
    for f in facts:by_day[f.report_date].append(f)
    for day,rows in by_day.items():
        usd_rows=[f for f in rows if f.currency=='USD'];weights={f.id:Decimal(f.spend) for f in usd_rows if f.spend is not None and f.spend>0};total=sum(weights.values(),Z);au,al,funding=allocated[day]
        conflict=bool(au>total or au and any(f.spend is None for f in usd_rows))
        shares=split(al,weights) if not conflict else {};usd_shares=split(au,weights,'.0001') if not conflict else {}
        for f in rows:
            actual=shares.get(f.id,Z);actual_usd=usd_shares.get(f.id,Z);estimated=None;value=None;basis='INCOMPLETE_COVERAGE';rate=None
            if f.spend is not None and f.spend==0 and f.currency in {'USD','LKR'}:value=estimated=Z;basis='ZERO_SPEND'
            elif f.currency=='LKR' and f.spend is not None:value=estimated=rounded(f.spend);basis='REVIEWED_DATED_ORIGINAL_CURRENCY'
            elif f.currency=='USD' and f.spend is not None and f.spend>0 and not conflict:
                remaining=Decimal(f.spend)-actual_usd;dated=rates.get(day);default=default_for(ds,day)
                if dated:rate=dated.rate;basis='REVIEWED_DATED_FX'
                elif default and default.enabled:rate=default.rate;basis='ESTIMATED_ADMINISTRATOR_DEFAULT'
                if remaining==0:value=actual;estimated=Z;basis=('APPROVED_NONCASH_CREDIT' if funding=={'BILLING_CREDIT'} else 'MIXED_BANK_AND_NONCASH_CREDIT' if 'BILLING_CREDIT' in funding else 'ACTUAL_RECONCILED') if actual_usd else 'ZERO_SPEND'
                elif rate is not None:estimated=rounded(remaining*rate);value=actual+estimated;basis=('MIXED_CREDIT_AND_ESTIMATED' if funding=={'BILLING_CREDIT'} else 'MIXED_ACTUAL_ESTIMATED') if actual_usd else basis
            out[f.id]={'total':value,'actual':actual,'actual_usd':actual_usd,'estimated':estimated,'basis':'CACHE_ALLOCATION_CONFLICT' if conflict and f.currency=='USD' else basis,'rate':rate,'variance':value-rounded(Decimal(f.spend)*rate) if actual_usd and rate is not None and value is not None else Z if not actual_usd else None,'unreconciled_usd':Decimal(f.spend)-actual_usd if f.currency=='USD' and f.spend is not None and not conflict else None}
    return out


def summarize(facts,resolved):
    """Aggregate observed cost facts, never activity-only display rows.

    No observations is unknown, an observed zero is known, and any unresolved
    observation keeps the whole selected denominator unavailable.
    """
    values=[resolved[f.id] for f in facts]
    complete=bool(values) and all(v['total'] is not None for v in values)
    usd=[f for f in facts if f.currency=='USD']
    return {'total':sum((v['total'] for v in values),Z) if complete else None,
            'usd':sum((Decimal(f.spend) for f in usd),Z) if usd and all(f.spend is not None for f in usd) else None,
            'actual':sum((v['actual'] for v in values),Z) if values and all(v['basis']!='CACHE_ALLOCATION_CONFLICT' for v in values) else None,
            'estimated':sum((v['estimated'] for v in values),Z) if complete else None,
            'unknown_facts':sum(v['total'] is None for v in values)}
