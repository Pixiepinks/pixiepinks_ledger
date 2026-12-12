"""Private, read-only delivery monitoring; never substitutes Meta value for CRM money."""
from decimal import Decimal
from sqlalchemy import func
from models import SalesOrder
from meta_intelligence_models import MetaConversionAttempt as Attempt,MetaPurchaseIntent as Intent
from meta_phase2_models import MetaReadinessEvidence as Evidence,MetaCapiReceipt as Receipt
import meta_dual_reporting as dual
import meta_prospective_authorization as prospective
from customer_lifecycle import purchase


def summary(db):
    query=db.query(SalesOrder).filter(SalesOrder.crm_conversation_id.is_not(None));total=query.count();orders=query.order_by(SalesOrder.id.desc()).limit(100).all()
    rows=[];net=Decimal(0)
    for order in orders:
        risk=dual.state(db,order);financial,error=purchase(db,order)
        if financial and not error and order.currency=='LKR':net+=financial['net']
        rows.append({'order_id':order.id,'reporting_classification':risk['classification'],'commercial_risk_authorization_verified':risk['commercial_acceptance_verified'],'exclusive_ownership_claimed':False,'evidence_id':risk['evidence_id']})
    return {'scope':{'total_crm_orders':total,'examined':len(orders),'truncated':total>100},'reporting_authorizations':rows,'prospective_rollout':prospective.state(db),
            'purchase_state_counts':dict(db.query(Intent.status,func.count()).group_by(Intent.status)),
            'attempt_outcomes':dict(db.query(Attempt.outcome,func.count()).group_by(Attempt.outcome)),
            'submitted_transport_attempts':db.query(Receipt).filter(Receipt.context['transport_attempted'].as_boolean().is_(True)).count(),
            'transport_status_unknown_legacy_or_mock':db.query(Receipt).filter(Receipt.context['transport_attempted'].as_boolean().is_(None)).count(),
            'api_accepted_receipts':db.query(Receipt).filter_by(outcome='ACCEPTED',http_status=200).count(),
            'api_rejected_receipts':db.query(Receipt).filter(Receipt.outcome.in_(['INVALID_PAYLOAD','TOKEN_EXPIRED','PERMISSION_DENIED','RATE_LIMIT'])).count(),
            'uncertain_receipts':db.query(Receipt).filter_by(outcome='UNCERTAIN').count(),
            'potential_cross_dataset_duplicate_receipts':db.query(Receipt).filter(Receipt.context['potential_cross_dataset_duplicate'].as_boolean().is_(True),Receipt.context['transport_attempted'].as_boolean().is_(True)).count(),
            'financial_comparison':{'actual_qualified_crm_net_lkr_in_examined_scope':str(net),'meta_reported_conversion_value':None,'meta_value_status':'NOT_CAPTURED_BY_CURRENT_INSIGHTS_PUBLICATION; inspect Meta account currency, metric, attribution window and report date separately','meta_values_change_crm_accounting':False,'technical_acceptance_is_attribution':False},
            'database_write_count':0,'external_api_requests':0}
