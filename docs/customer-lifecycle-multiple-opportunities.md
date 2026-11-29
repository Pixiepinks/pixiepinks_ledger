# Customer lifecycle and multiple sales opportunities

## Architecture and sources

The three default-off flags are independent: `CUSTOMER_LIFECYCLE_ENABLED`,
`MULTIPLE_SALES_OPPORTUNITIES_ENABLED`, `CUSTOMER_LIFECYCLE_REPORTING_ENABLED`.
Existing `SALES_PIPELINE_ENABLED` and staff permissions remain required for pipeline
work. Reporting additionally requires lifecycle enabled and an active administrator.
Nothing in this module calls Shopify, sends WhatsApp, changes stock, posts payment,
registers a customer, or awards/reverses loyalty benefits.

Lifecycle is computed read-only from canonical registered Customer IDs and reviewed
order identities. It is not stored in the conversation's lead status or in loyalty
member balances. New=zero qualifying purchases, Paid=one, Repeat=two or more. Closing
a new opportunity does not alter those purchases. Fully refunded/invalidated purchases
are excluded, so current classification can decrease when authoritative history changes;
original records/audits are retained. This is evidence-based classification, not an
irreversible promise that someone can never become New again.

For local orders a positive LKR total, valid commercial status, fully verified local
applied receipts or existing supported remote payment evidence is required. Pending,
failed, partial and unverified payments do not qualify. Test/synthetic exclusions,
uncertain operations, reconciliation locks, cancellation, unsupported currencies and
inconsistent/missing refund evidence fail closed. Processing/dispatched CRM orders can
qualify once paid: fulfillment is not fabricated or changed. POS must satisfy its
existing COMPLETE/readback/accounting contract. Partial refunds reduce net sales;
full refunds remove the qualifying purchase. Actual excess receipts do not inflate
order value. The existing loyalty minimum-purchase threshold is intentionally not
applied to lifecycle. Loyalty enabled/disabled and membership status remain independent.

Reviewed imported Shopify history uses the existing fully paginated, approved-fingerprint,
shop-scoped payment/refund verifier and freshness limits. CRM/Shopify copies deduplicate
by exact Shopify GID; unresolved ownership conflicts are exceptions. No fuzzy names,
local recipient numbers, or unconfirmed phone suggestions establish ownership.
Unregistered inquiry remains unregistered; the Inbox shows lifecycle only for an
established association. Stale imported evidence requires renewed review, not a new order.

Loyal/VIP are independent segments. Administrator criteria require both minimum
qualifying purchase count and minimum LKR net sales. Defaults: Loyal 5 / LKR25,000;
VIP 10 / LKR100,000. These defaults are reviewable policy, not points or paid benefits.
Saving criteria is versioned, audited and idempotent. An administrator can explicitly
record a classification review snapshot; it is an immutable observation with source order
evidence and criteria, not a financial classification override or an automatic backfill. Staff cannot edit financial counts.
The current loyalty model has savings/membership rather than a points balance; UI does
not invent points. Existing authorized loyalty information remains available.

## Opportunity behavior

The existing unique `active_conversation_id` is a selection pointer, not a restriction
on the number of independently active opportunities. Creating another explicit intent
freezes the previous selected intent's stage/metadata and preserves its order, then
selects the new intent without changing shared lead status. New messages do not create
an intent. New intents start NEW; existing stage vocabulary and colors are retained.
Legacy gate-OFF paths retain their existing behavior. Independent records remain
readable with gates OFF but cannot be edited until multiple opportunities is re-enabled.

Independent stage changes never rewrite the conversation Lead or sibling opportunities.
Existing confirmed-order stages are not payment proof. Independent Won requires an
associated verified qualifying paid order. Normal verified completion targets its exact
associated intent, even if it is not selected. Closed opportunities cannot be reopened
through ordinary edits; create a separate intent. Historical stage-start times not
recorded in source history remain unknown rather than receiving invented dates.

Conversation ownership/visibility remains authoritative. Opportunity assignment never
grants conversation access. Registered-customer opportunities without a conversation
require customer-management and pipeline permissions; ordinary staff see only their
assigned standalone opportunities. Administrator visibility remains explicit. Customer
registration/recipient international identity checks are reused.

Pending historical Paid/Delivered/Confirmed opportunities without an order cannot be
silently deselected to hide their review queue. Resolve their existing administrator
order-association review first. The four supplied production mappings are not seeded,
approved, or executed by code or migration.

## Interfaces

- Inbox: independent lifecycle badges, selected OP reference, active count, opportunity
  selector and + New Opportunity. Uses existing customer-panel invalidation and explicit
  opportunity loading, not an additional recurring poll. Existing unread counters and
  manual colored dots are untouched. Language/AI/media/notification code is unchanged.
- Pipeline: one card per opportunity, lifecycle, OP reference/channel, known time in
  stage; independent edits; lifecycle/new-returning/outcome/channel filters alongside
  existing stage/staff/date filters. Historical association UI remains administrator-only.
- Customers: link to `/crm/customer-lifecycle`. Select a registered Customer ID to view
  net sales, qualification evidence, previous qualifying orders, scoped opportunities,
  lifecycle, authorized loyalty information and source activity. There is no customer merge.
- Customer master supports explicitly creating standalone CRM/ONLINE/POS opportunities.
  This does not create a sale. Existing sales-entry paths remain authoritative.
- Administrator standalone-order association: preview exact existing OP/order IDs, review
  the evidence digest, provide a reason and check confirmation before committing. It
  requires verified financial evidence and exact customer identity, rechecks versions,
  locks canonical rows, retains original history and never creates another order/payment.
  Conversation-based historical mappings continue through the original reconciliation UI.

## Reporting definitions and limits

Administrator reporting is all recorded history. Unique registered customers,
opportunities and deduplicated orders are separate denominators. Repeat rate = customers
with >=2 qualifying purchases / customers with >=1 qualifying purchase. Average order
value = net qualifying order sales / qualifying unique orders. Conversion = verified Won
opportunities / all visible opportunities; staff attribution uses currently assigned staff,
not a historical commission report. Closing duration uses only known created/closed
source timestamps and reports the known sample size. Pipeline value sums active known
estimates; it is not realized revenue or a promise of collection.

First-versus-returning revenue uses known original payment qualification times, never
current customer classification. Missing dates or excluded/conflicting history are
reported UNKNOWN rather than guessing. Imported historical records deliberately use
UNKNOWN where payment-time proof is unavailable. Current net-of-refund reporting is not
an immutable period-close accounting statement. No unsupported historical totals are
presented as audited financial accounts.

Large installations should review projection latency in staging: financial evidence
currently uses per-customer/order reads and customer-wide reports are not preaggregated.
The existing pipeline 10,000-row guard remains. Customer profile opportunity history is
bounded to 100 and activity to 50 per source. No external API call is made by projections.

## Migration and rollout — separate administrator approval

Migration `20261129_63`, parent `20261127_62`, adds optional customer/assignee/channel
and independent metadata to opportunities, allows customer-only intents with nullable
conversation/lead, and adds versioned policy plus immutable lifecycle-policy audit.
It does not associate historical customers/orders or recalculate financial rows.
Existing order uniqueness and selection uniqueness remain. All events retain their IDs.

1. Review PR, retrieved tests, backups and rollback compatibility in staging.
2. Deploy with all three new flags false, preserving every existing Railway setting.
3. Run the normal approved migration procedure. Do not run fixture/test/seed scripts
   against production. Readiness must report revision `20261129_63` or later.
4. In authorized Railway Console run:

   ```bash
   cd /app
   python -m scripts.validate_customer_lifecycle_readonly
   ```

   PostgreSQL READ ONLY transaction, 30s timeout, rollback, no startup workers.
   JSON contains internal IDs/counts/reasons, not names, phones, messages or secrets.
   Reports proposed classifications, conflicts, refunds, missing associations and
   unchanged financial/external-write counts. A proposal is not approval to reconcile.
5. Review exceptions, stale remote evidence and each historical candidate separately.
6. Separately approve lifecycle enablement; compare known customers/orders and privacy
   permissions. Separately approve multiple opportunities after staging acceptance.
7. Separately approve reporting. Admin previews and criteria changes do not activate flags.

## Acceptance checklist (synthetic/staging first)

- New/Paid/Repeat after zero/one/two verified purchases; another inquiry/lost intent
  leaves prior qualified purchases intact; partial/full refunds behave as documented.
- Two active opportunities remain distinct; select, edit, refresh and close one; confirm
  another's stage, order and financial evidence are unchanged. Lost responses recover
  using the original request identity; never create a replacement order.
- Verify unregistered, overseas purchaser/local-recipient and conflicting identities;
  unauthorized ownership and financial override attempts fail server-side.
- Verify exact-order reconciliation preview, stale evidence, uniqueness and no resend.
- Compare immutable payment/order/loyalty audits and balances before/after; zero points,
  Shopify, financial, inventory or messaging mutations from lifecycle operations.
- Desktop/Android actual device: stable panel, no repeated remounts, correct selection,
  compact unread-independent badges, scrolling, filters and accessible action labels.
- Existing receipt/barcode/POS entry and finalization safeguards remain unchanged.
- Keep all feature activation and production historical association approval separate.

## Rollback and incidents

Disable reporting and multiple-opportunity writes first using separately approved
release controls. Retain all rows/audit and preserve the additive schema. Use this
release's flags-OFF compatible code for rollback after independent records exist:
older code assumes one conversation-linked editable opportunity and is not safe to
run against standalone/independent data. Do not blindly deploy pre-migration code.
Lifecycle display may be disabled independently; existing CRM functions continue.

Schema downgrade refuses if independent opportunities or lifecycle audits exist. An
empty-feature downgrade removes only the added schema; it never deletes history to
make downgrade succeed. Do not manually close/reassign/delete records or edit order,
payment, Shopify, loyalty or inventory rows to repair a pipeline link. Investigate
source evidence and use an explicitly reviewed correction process.


## Data flow and changed areas

```mermaid
flowchart LR
  A[Canonical CRM and POS orders] --> C[Read-only payment and refund qualification]
  B[Approved imported Shopify evidence] --> C
  C --> D[Customer lifecycle projection]
  D --> E[Inbox, customer profile and management report]
  F[Explicit staff purchase intent] --> G[Independent opportunity]
  G --> H[Existing validated order creation or reviewed association]
  H --> A
  D --> I[Optional administrator observation audit]
```

New modules: customer_lifecycle.py (qualification/policy/diagnostics),
customer_lifecycle_views.py (scoped projections), customer_lifecycle_routes.py (access
and UI endpoints), multiple_opportunities.py (explicit intent/selection/edit/association).
Existing sales_pipeline service/models/routes, customer panel, Inbox and pipeline UI
are extended behind gates. Migration 63 and the read-only script are additive.
Synthetic screenshots under docs/images/customer-lifecycle cover desktop and Android
viewport sizes; physical Android acceptance remains an administrator task.

## Retrieved validation

503 distinct automated cases passed across the relevant retrieved reports; overlapping
reruns are counted once. See customer-lifecycle-validation-results.json for exact run
counts. The earlier SQLite rollback failure was corrected and passed in a later suite;
the SQLite-conditional fulfillment case passed explicitly on local PostgreSQL. There
are no remaining known failures or skips in this combined verification set. Existing
SQLAlchemy/datetime deprecation warnings remain. Tests include existing Inbox/manual
unread/customer matching, registration/recipient identity, financial/Shopify/POS/loyalty,
receipt and barcode contracts, plus new concurrency, migration, diagnostics and UI cases.

No production tests, real Shopify requests, WhatsApp sends, financial changes or physical
printing were performed. Test screenshots use synthetic records and real Chromium at
1366px and 412px widths; they are not physical Android-device verification.
