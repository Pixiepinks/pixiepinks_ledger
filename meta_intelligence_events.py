"""Atomic local intent creation; disabled hooks do no database work or network IO."""
from datetime import datetime,timedelta
from sqlalchemy import event,inspect
from sqlalchemy.orm import Session
from models import SalesOrder,SalesPayment
from sales_pipeline_models import SalesOpportunity
from settings import settings

@event.listens_for(Session,'before_flush')
def collect(db,context,instances):
    if not settings.META_AD_ATTRIBUTION_ENABLED:return
    objects=[r for r in db.new|db.dirty if isinstance(r,(SalesOrder,SalesPayment,SalesOpportunity))]
    if not objects:return
    db.info.setdefault('meta_attribution_objects',[]).extend(objects)
    if not (settings.META_CONVERSIONS_API_ENABLED and settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED):return
    for row in objects:
        state=inspect(row)
        if isinstance(row,SalesPayment) and row.verification_status=='VERIFIED' and (row in db.new or state.attrs.verification_status.history.has_changes()):
            # Imported old evidence is analytics-only; never retimestamp it as today.
            when=row.verified_at
            if when and datetime.utcnow()-timedelta(minutes=5)<=when<=datetime.utcnow()+timedelta(minutes=1):db.info.setdefault('meta_purchase_objects',[]).append((row,when))
        if isinstance(row,SalesOrder) and row not in db.new and row.payment_status=='PAID' and state.attrs.payment_status.history.has_changes():
            db.info.setdefault('meta_purchase_objects',[]).append((row,datetime.utcnow()))

@event.listens_for(Session,'after_flush_postexec')
def local_outbox(db,context):
    objects=db.info.pop('meta_attribution_objects',[]);purchases=db.info.pop('meta_purchase_objects',[])
    if not objects:return
    import meta_intelligence_service as svc
    if not svc.ready(db):return
    ids={r.id if isinstance(r,SalesOrder) else r.sales_order_id for r in objects if isinstance(r,(SalesOrder,SalesPayment))}
    opportunities={r.id:r for r in objects if isinstance(r,SalesOpportunity)}
    for row in db.query(SalesOpportunity).filter(SalesOpportunity.order_id.in_(ids or [-1])):opportunities[row.id]=row
    for o in opportunities.values():svc.attribution(db,o)
    from customer_lifecycle import purchase
    for row,when in purchases:
        order=db.get(SalesOrder,row.sales_order_id) if isinstance(row,SalesPayment) else row
        if not order or order.sales_channel in {'POS','EXTERNAL'}:continue
        if isinstance(row,SalesOrder):
            from sqlalchemy import func
            latest=db.query(func.max(SalesPayment.verified_at)).filter_by(sales_order_id=order.id,verification_status='VERIFIED',currency=order.currency).scalar()
            if not latest or latest<datetime.utcnow()-timedelta(minutes=5):
                svc.audit(db,None,'PURCHASE_TIMESTAMP_UNAVAILABLE',order_id=order.id)
                continue
            when=latest
        data,error=purchase(db,order)
        if not error and data['refunded']==0 and order.payment_status=='PAID':
            intent=svc.prepare_intent(db,order.id,when)
            if intent.snapshot is None:
                intent.snapshot={'order_id':order.id,'reference':order.internal_order_number,'currency':order.currency,'value':str(data['net'])}
    # Reversals/refunds invalidate reporting without sending an invented negative Purchase.
    from meta_intelligence_models import MetaPurchaseIntent
    for oid in ids:
        intent=db.query(MetaPurchaseIntent).filter_by(order_id=oid).first()
        if not intent:continue
        order=db.get(SalesOrder,oid)
        data,error=purchase(db,order)
        if error or data['refunded']:
            intent.status='REQUIRES_RECONCILIATION' if intent.attempts else 'SUPPRESSED'
            intent.reason='FINANCIAL_EVIDENCE_CHANGED'


@event.listens_for(Session,'after_rollback')
def clear(db):
    db.info.pop('meta_attribution_objects',None);db.info.pop('meta_purchase_objects',None)
