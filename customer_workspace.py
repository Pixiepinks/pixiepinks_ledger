"""Bounded, authorized read-only workspace projections; no new financial rules."""
from decimal import Decimal
from datetime import datetime,timezone
from fastapi import HTTPException
from sqlalchemy import or_,cast,String,and_
from models import Customer,User,SalesOrder
from loyalty_models import LoyaltyMember,LoyaltyOrderIdentity
import customer_lifecycle as lifecycle
import customer_registration as registration
import sales_pipeline as pipeline
from opportunity_identity import resolve_many,customer_opportunities
from settings import settings


def directory(db,user,q='',classification='',segment='',membership='',sort='name',page=1):
    if len(q)>100 or page<1 or page>10000:raise HTTPException(422,'Invalid search or page')
    if classification not in {'','NEW','PAID','REPEAT'} or segment not in {'','LOYAL','VIP'} or membership not in {'','ENROLLED','NONE'} or sort not in {'name','newest','net'}:raise HTTPException(422,'Invalid directory filter')
    if not settings.CUSTOMER_LIFECYCLE_ENABLED and (classification or segment or sort=='net'):raise HTTPException(404,'Lifecycle disabled; clear lifecycle filters')
    query=db.query(Customer)
    if q.strip():
        normalized=registration.phone(q)
        legacy_ids=[c.id for c in registration.candidates(db,q)] if normalized else []
        term='%'+q.strip().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        member_number=q.strip().upper().removeprefix('PP-L-')
        members=db.query(LoyaltyMember.customer_id).filter(LoyaltyMember.id==int(member_number) if q.strip().upper().startswith('PP-L-') and member_number.isdigit() and len(member_number)<=10 else False)
        query=query.filter(Customer.id==int(q.strip()) if q.strip().isdigit() and len(q.strip())<=6 else or_(Customer.name.ilike(term,escape='\\'),Customer.phone.ilike(term,escape='\\'),cast(Customer.id,String)==q.strip(),Customer.id.in_(members),Customer.id.in_(legacy_ids or [-1])))
    if membership:
        member_ids=db.query(LoyaltyMember.customer_id)
        query=query.filter(Customer.id.in_(member_ids) if membership=='ENROLLED' else ~Customer.id.in_(member_ids))
    query=query.order_by(Customer.id.desc() if sort=='newest' else Customer.name,Customer.id)
    derived=bool(classification or segment or sort=='net')
    if derived:
        if query.count()>1000:raise HTTPException(422,'Narrow your search before applying lifecycle filters or net-sales sorting (1,000-customer limit)')
        candidates=query.all();values={c.id:lifecycle.projection(db,c.id) for c in candidates}
        candidates=[c for c in candidates if (not classification or values[c.id]['classification']==classification) and (not segment or segment in values[c.id]['segments'])]
        if sort=='net':candidates.sort(key=lambda c:(-Decimal(values[c.id]['lifetime_net']),c.id))
        total=len(candidates);customers=candidates[(page-1)*20:page*20]
    else:
        total=query.count();customers=query.offset((page-1)*20).limit(20).all();values={}
    rows=[]
    for c in customers:
        p=values.get(c.id) or (lifecycle.projection(db,c.id) if settings.CUSTOMER_LIFECYCLE_ENABLED else None)
        member=db.query(LoyaltyMember).filter_by(customer_id=c.id).one_or_none()
        opportunities=customer_opportunities(db,pipeline.scope(db,user),c.id) if settings.SALES_PIPELINE_ENABLED and settings.CUSTOMER_LIFECYCLE_ENABLED else []
        identities=resolve_many(db,opportunities)
        rows.append({'id':c.id,'name':c.name,'phone':registration.phone(c.phone),'registered_at':c.registered_at.isoformat() if c.registered_at else None,'classification':p['classification'] if p else None,'segments':p['segments'] if p else [],'qualifying_count':p['qualifying_count'] if p else None,'lifetime_net':p['lifetime_net'] if p else None,'last_purchase_at':p['last_purchase_at'] if p else None,'active_opportunities':sum(v['active'] for v in identities.values()) if settings.CUSTOMER_LIFECYCLE_ENABLED else None,'membership':({'id':member.membership_id,'status':member.status} if member else None)})
    return {'rows':rows,'total':total,'page':page,'page_size':20,'has_next':page*20<total,'opportunity_scope':'Current authorized visibility; maximum 100 opportunities per customer'}


def reporting_metadata(db,values,cards):
    """Add only aggregates of the existing authorized card/financial projections."""
    staff={};stages={key:0 for key in pipeline.LABELS};active=[]
    for card in cards:
        stages[card['stage']]+=1
        is_active=card['stage'] not in {'CLOSED','CONFIRMED'}
        if is_active:active.append(card)
        key=str(card['assigned_id']) if card['assigned_id'] is not None else 'None'
        row=staff.setdefault(key,{'name':card['assigned'] if card['assigned_id'] is not None else 'Unassigned','opportunities':0,'active':0,'won':0,'lost':0,'awaiting_payment':0,'pipeline_value_lkr':Decimal(0),'unknown_estimates':0})
        row['opportunities']+=1;row['active']+=is_active;row['won']+=bool(card.get('won'));row['lost']+=card['stage']=='CLOSED';row['awaiting_payment']+=card['stage']=='PAYMENT'
        if is_active:
            if card.get('estimated') is None:row['unknown_estimates']+=1
            else:row['pipeline_value_lkr']+=Decimal(card['estimated'])
    for row in staff.values():
        row['conversion_rate']=row['won']/row['opportunities'];row['pipeline_value_lkr']=str(row['pipeline_value_lkr'])
    quality=lifecycle.diagnostics(db,projections=values)
    from sales_pipeline_models import SalesPipelineEvent as E,SalesOpportunity as O
    audited=db.query(O.id).join(E,E.opportunity_id==O.id).filter(or_(and_(E.current['source'].as_string()=='ADMIN_ORDER_RECONCILIATION',E.current['action'].as_string()=='ASSOCIATED',E.current['order_id'].as_integer()==O.order_id),and_(E.current['_lifecycle_request']['action'].as_string()=='CUSTOMER_ORDER_ASSOCIATED',E.current['_lifecycle_request']['order_id'].as_integer()==O.order_id))).distinct().count()
    reconciliation=quality['unresolved_reconciliation']
    counts=reconciliation.get('counts',{})
    return {'generated_at':datetime.now(timezone.utc).isoformat(),'scope':'All Recorded History','staff_metrics':staff,'stage_distribution':stages,'unknown_active_estimates':sum(c.get('estimated') is None for c in active),'data_quality':{k:quality[k] for k in ['opportunity_identity_conflicts','opportunity_stage_exceptions','duplicate_or_conflicting_associations','ambiguous_payment_statuses','refund_exceptions','unassociated_orders']},'association_quality':{'verified':audited,'pending':sum(counts.get(k,0) for k in ['UNLINKED_CANDIDATE_REQUIRES_ADMIN_REVIEW','NO_EXISTING_ORDER_ASSOCIATION','AMBIGUOUS_ORDER_CANDIDATES','RECORDED_ORDER_MISSING','LINKED_ORDER_NOT_ELIGIBLE_FOR_CONVERSION','LINK_IDENTITY_MISMATCH']),'without_direct_customer':quality['unassociated_orders'],'reviewed_without_direct_customer':db.query(SalesOrder).join(LoyaltyOrderIdentity,LoyaltyOrderIdentity.order_id==SalesOrder.id).filter(SalesOrder.customer_id.is_(None)).count()},'paying_customers':sum(v['qualifying_count']>0 for v in values)}
