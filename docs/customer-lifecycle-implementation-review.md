# Customer lifecycle and multiple opportunities: preliminary implementation review

## Recovered request and scope

Prepared on `feature/customer-lifecycle-multiple-opportunities` from main `ad9aef3`
(28 November 2026). The uploaded specification is truncated during section 15:
“Maintain an immutable audit trail for relevant transitions and”. The complete 20-section specification was received on 29 November 2026.
See customer-lifecycle-multiple-opportunities.md for the resulting implementation.
No production changes or historical associations are authorized by this inspection.

## Existing implementations inspected

- Customer registration: `models.Customer`, `customer_registration.py` and routes.
  Explicit selection protects purchaser identity; recipient phone must never establish
  customer ownership. Unregistered inquiry does not authorize registration.
- Pipeline: `sales_pipeline_models.SalesOpportunity` and `sales_pipeline.py`.
  `active_conversation_id` is currently unique and means selected/current opportunity,
  not financial completion. `stage()` derives current stage from shared lead status.
  `update()` rejects non-current opportunities. These are the main architectural
  constraints against simultaneous independently managed opportunities.
- Pipeline create route archives the prior intent only when closed/confirmed and
  resets lead status to NEW. It cannot be reused unchanged for parallel opportunities.
- Assignment is currently conversation-level. Independent opportunity staff assignment
  must never grant access outside canonical conversation visibility.
- Order dispatch and reconciliation retain a unique `order_id`, exact conversation
  matching, optimistic versions, request fingerprints and immutable pipeline events.
  Existing conversion means confirmed order, not necessarily fully paid/won.
- `loyalty_service.financial()` verifies completed/paid orders, test exclusions,
  canonical POS completion and refund evidence without writing financial data.
  `history()` additionally applies loyalty minimum-purchase rules and remote recovery
  data. Lifecycle must not inherit loyalty-specific eligibility/minimum thresholds
  blindly. Processing-but-verified-payment semantics require an explicit documented
  lifecycle rule; payment alone must never fabricate fulfillment or completion.
- `LoyaltyOrderIdentity` can override local order/customer ownership. Conflicting
  canonical and reviewed identities must be surfaced, never silently merged.
- `inbox_customer_panel.snapshot()` distinguishes confirmed order association from
  phone-based SUGGESTED identities. Lifecycle badges must preserve this distinction.
  Its client already uses bounded refresh, stale-response guards, stable DOM and
  explicit invalidation. Reuse that mechanism rather than adding a polling loop.
- POS links canonical SalesOrder to unique POSCheckout. Reuse that association for
  cross-channel counts; do not count checkout and SalesOrder separately.
- Main migration head is `20261127_62`; lifecycle schema is not yet introduced.
- PR #217 is merged. Live operator evidence separately identifies four candidate
  mappings, not approved writes: 165→17, 503→18, 653→19, 828→20. Do not hardcode them
  into implementation, migration, backfill or production mutation scripts.

## Proposed boundaries to validate against remaining requirements

1. Default-off lifecycle/multiple-opportunity feature gate. Existing gate-OFF behavior
   and legacy clients retain their current contracts.
2. Keep one unique selected opportunity per conversation while allowing multiple
   independently active records. Selection must not imply closing other records.
   Persist typed customer, owner, channel, stage and closing metadata additively.
3. Read-only lifecycle projection sourced from verified canonical financial evidence,
   independent of loyalty membership settings. No recalc writes to payments, orders,
   points, Shopify or stock. Fully refunded orders must not remain qualifying net sales.
4. Customer segmentation policy requires versioned administrator configuration and
   immutable audit. Ordinary staff cannot override qualifying purchase evidence.
5. Preserve historical immutable events, order uniqueness and all idempotency keys.
   Legacy audit snapshots require careful interpretation; do not invent historical
   purchase dates, historic lifecycle labels, assignment attribution or missing stages.
6. An explicit selected-opportunity bridge must control which legacy lead edits affect
   which opportunity. Order completion must target its exact associated opportunity,
   including when it is no longer selected, without advancing sibling opportunities.
7. Read-only PostgreSQL utility must import no app startup and report sanitized counts,
   unresolved evidence and proposed classifications, not mutate historical rows.
8. Regression verification must cover legacy gates, financial/refund exclusions,
   independent stages, identity/access, concurrency, migration, rollback and stable UI.

This file is inspection evidence and a proposed design, not completed implementation,
production readiness certification, or permission to enable any feature.
