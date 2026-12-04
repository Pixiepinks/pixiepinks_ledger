"""Read-only, batched opportunity identity and active-stage projection.

No phone/name matching, association writes, financial qualification or app startup.
"""
from sqlalchemy import or_
from models import Customer, Lead, SalesOrder
from loyalty_models import LoyaltyOrderIdentity
from inbox_customer_panel import confirmed_customer_id


def resolve_many(db, rows):
    """Reuse PR #224 precedence; quarantine contradictory strong associations.

    Explicit opportunity customer > own linked order > latest conversation order.
    A direct customer is not contradicted merely by a different conversation fallback:
    an explicit opportunity can legitimately belong to another registered purchaser.
    """
    import sales_pipeline as pipeline

    rows = list(rows)
    if not rows:
        return {}
    # Only records lacking both explicit customer and own order need the
    # established conversation fallback. Fetching every prior order for all
    # other conversations wastes work without changing identity precedence.
    conversation_ids = {o.conversation_id for o in rows if o.conversation_id is not None and o.customer_id is None and o.order_id is None}
    order_ids = {o.order_id for o in rows if o.order_id is not None}
    order_ids.update(o.data['order_id'] for o in rows if type(o.data.get('order_id')) is int)
    orders = db.query(SalesOrder).filter(or_(
        SalesOrder.crm_conversation_id.in_(conversation_ids or [-1]),
        SalesOrder.id.in_(order_ids or [-1]),
    )).order_by(SalesOrder.updated_at.desc(), SalesOrder.id.desc()).all()
    by_id = {o.id: o for o in orders}
    latest = {}
    for order in orders:
        if order.crm_conversation_id in conversation_ids:
            latest.setdefault(order.crm_conversation_id, order)
    reviewed = {r.order_id: r for r in db.query(LoyaltyOrderIdentity).filter(
        LoyaltyOrderIdentity.order_id.in_(list(by_id) or [-1]))}
    customer_ids = {o.customer_id for o in rows if o.customer_id is not None}
    customer_ids.update(o.customer_id for o in orders if o.customer_id is not None)
    customer_ids.update(r.customer_id for r in reviewed.values())
    existing_customers = {cid for cid, in db.query(Customer.id).filter(
        Customer.id.in_(customer_ids or [-1]))}
    leads = {l.id: l for l in db.query(Lead).filter(
        Lead.id.in_([o.lead_id for o in rows if o.lead_id is not None] or [-1]))}
    result = {}
    for o in rows:
        issues = []
        linked = by_id.get(o.order_id)
        if o.order_id is not None and linked is None:
            issues.append('LINKED_ORDER_NOT_FOUND')
        if linked and o.conversation_id is not None and linked.crm_conversation_id != o.conversation_id:
            issues.append('ORDER_CONVERSATION_CONFLICT')
        json_order = o.data.get('order_id')
        if o.order_id is not None and json_order is not None and json_order != o.order_id:
            issues.append('ORDER_ASSOCIATION_CONFLICT')

        candidate = o.customer_id
        source = 'OPPORTUNITY_CUSTOMER' if candidate is not None else None
        evidence = linked if linked is not None else latest.get(o.conversation_id)
        # Only inspect conversation fallback when explicit identity is absent.
        if evidence is not None and (linked is not None or candidate is None):
            canonical = confirmed_customer_id(db, evidence, reviewed)
            mapping = reviewed.get(evidence.id)
            if candidate is not None and canonical is not None and candidate != canonical:
                issues.append('OPPORTUNITY_ORDER_CUSTOMER_CONFLICT')
            if candidate is None and canonical is not None:
                candidate = canonical
                source = ('LINKED_ORDER_' if linked is not None else 'CONVERSATION_ORDER_') + (
                    'REVIEWED_IDENTITY' if mapping is not None else 'CUSTOMER')
        if candidate is not None and candidate not in existing_customers:
            issues.append('CUSTOMER_NOT_FOUND')

        lead = leads.get(o.lead_id)
        stage_issue = None
        if not o.independent and o.active_conversation_id is not None and lead is None:
            stage = None
            stage_issue = 'LEAD_NOT_FOUND'
        else:
            # Match the existing UI projection, not a legacy conversation label.
            stage = pipeline.projected_stage(o, lead, by_id.get(json_order) if type(json_order) is int else None)
            if not isinstance(stage, str) or stage not in pipeline.CANONICAL:
                stage = None
                stage_issue = 'UNKNOWN_STAGE'
        if issues:
            candidate = None
            source = 'CONFLICT'
            group = ('opportunity', o.id)
        elif candidate is not None:
            group = ('customer', candidate)
        elif o.conversation_id is not None:
            group = ('conversation', o.conversation_id)
            source = 'UNREGISTERED_CONVERSATION'
        else:
            group = ('opportunity', o.id)
            source = 'UNASSOCIATED_OPPORTUNITY'
        result[o.id] = {
            'opportunity_id': o.id,
            'conversation_id': o.conversation_id,
            'customer_id': candidate,
            'identity_group': {'kind': group[0], 'id': group[1]},
            'identity_source': source,
            'identity_conflicts': issues,
            'stage': stage,
            'stage_issue': stage_issue,
            'active': stage is not None and stage not in {'CLOSED', 'CONFIRMED'},
        }
    return result


def active_groups(resolved):
    groups = {}
    for value in resolved.values():
        if value['active'] and not value['identity_conflicts']:
            group = value['identity_group']
            groups.setdefault((group['kind'], group['id']), []).append(value['opportunity_id'])
    return groups


def customer_opportunities(db, scoped, customer_id, limit=100):
    """Candidate SQL stays within caller visibility; canonical resolution is final.

    Include legacy exact-conversation records and reviewed order mappings without
    backfilling their nullable customer fields. No unrelated customer is inferred.
    """
    from sales_pipeline_models import SalesOpportunity as O
    from settings import settings
    if not settings.SALES_ORDERS_ENABLED:
        # Preserve the pre-existing customer-profile scope when order UI is off.
        # Do not expose conversation-order fallback through a disabled feature.
        direct_orders = db.query(SalesOrder.id).filter(SalesOrder.customer_id == customer_id)
        return scoped.filter(or_(
            O.customer_id == customer_id,
            O.customer_id.is_(None) & O.order_id.in_(direct_orders),
        )).order_by(O.id.desc()).limit(limit).all()
    associated_orders = db.query(SalesOrder.id).outerjoin(
        LoyaltyOrderIdentity, LoyaltyOrderIdentity.order_id == SalesOrder.id).filter(or_(
            SalesOrder.customer_id == customer_id,
            LoyaltyOrderIdentity.customer_id == customer_id,
        ))
    associated_conversations = db.query(SalesOrder.crm_conversation_id).filter(
        SalesOrder.id.in_(associated_orders), SalesOrder.crm_conversation_id.isnot(None))
    candidates = scoped.filter(or_(
        O.customer_id == customer_id,
        (O.customer_id.is_(None)) & or_(
            O.order_id.in_(associated_orders),
            O.conversation_id.in_(associated_conversations),
        ),
    )).order_by(O.id.desc()).all()
    identities = resolve_many(db, candidates)
    return [o for o in candidates if identities[o.id]['customer_id'] == customer_id][:limit]
