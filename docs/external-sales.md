# External Sales and multi-channel management

## Architecture and scope

See [pre-implementation audit](external-sales-audit.md). Base main: `3cfebc2962274da9c8cf657f4f808eabeea06f1d`. The module captures **new prospective sales only**; it has no historical import/recovery/backfill or Coexistence service.

Implemented phases: External Sales capture; additive consolidated/channel/staff reporting; daily/weekly/monthly sales targets. The existing executive Customer Intelligence page links to multi-channel reporting only when its new flag and permission are enabled. Its existing calculations and defaults are unchanged.

Canonical records remain Customer, SalesOpportunity, SalesOrder, SalesPayment, SalesFulfillment and existing Shopify/inventory/accounting records. New tables contain only channel configuration, staff assignments, immutable original-creator/current-owner attribution, private attachments to canonical payment claims, targets and immutable configuration/attribution audit events. They do not contain a parallel sales, stock, cash or payment ledger.

Channel accounts have a unique `(code, account_identifier)`, name, contact, outlet, icon, palette colour, enabled flag, sequence, timestamps, first activation and optimistic version. Multiple accounts per type are supported. API/POS registry entries are descriptive metadata: they cannot use the External Sales capture endpoints, configure a provider or change the existing integrations. External channels require explicit administrator configuration/enablement and staff assignments. Nothing is seeded, activated, imported or assigned by migration.

## Staff workflow

1. Log in using an existing staff account. The authenticated user is the original creator and default owner; staff never type their own attribution.
2. Open External Sales. One assigned enabled external account auto-selects; multiple require selection. Existing API/POS entry flows remain separate.
3. Search a registered purchaser by name/mobile or explicitly register using existing international normalization, duplicate detection and audit. Registration is not marketing consent. Inquiries are not automatically registered. Purchaser identity is independent of the Sri Lankan recipient/contact/address.
4. Create an independent opportunity or canonical order. Multiple opportunities per customer are supported. Opportunities have no artificial conversations/messages, stock deduction or automated API follow-up. Record payment/purchase/follow-up dates and manual notes. Pipeline users can filter by channel and account.
5. Search the existing Shopify catalogue by name/SKU, or exact existing barcode through the existing retail catalogue with current Shopify variant verification. Missing/duplicate barcode results require review; strings and leading zeros are preserved. Images, variant selection and existing availability information are displayed. Prices are re-resolved server-side. Discounts require the existing approval permission.
6. Review authoritative server totals. Save Draft or explicitly Create confirmed order. Initial confirmation uses existing DRAFT → AWAITING_CUSTOMER_CONFIRMATION → CONFIRMED transitions and pricing checks in one transaction. It does not mark payment paid, deduct stock, send messages or create a Shopify order. Copy Summary is a clipboard action for manual Business-app sharing.
7. Process canonical orders through the existing authorized Shopify, payment, inventory and fulfilment controls. Staff do not recreate orders in Shopify. Existing role permissions and reconciliation/uncertain-response safeguards remain in force.
8. Submit a canonical pending payment claim and optional JPEG/PNG bank-slip image. Partial/multiple payments and existing payment methods use the established service. Submission is **not verification**. Finance opens the existing order and follows existing verification/accounting controls. Cash is not silently assigned to a POS session.
9. Canonical external order pages show channel/original creator/current owner and authenticated private evidence links. The registered purchaser cannot be changed through ordinary external draft editing; use existing administrator identity review. Editing requires the last retrieved updated-at value and rejects stale drafts.

## Access matrix

| Capability | Required authority |
| --- | --- |
| Assigned workspace, own order/evidence reads | `external.access` and authenticated active staff; exact record scope |
| Create/register/quote/order/opportunity/submit pending claims | `external.access` + `external.create`; active assignment and enabled account for new capture |
| Initial order confirmation | Same capture authority; existing transition/pricing services; explicit action |
| Team external lists/reporting | `external.view_all`; only assigned external accounts for non-admins |
| Other representatives' confidential performance | Management scope; ordinary staff reports retain only their original sales credit |
| Channel configuration and assignments | ADMIN only; audit reason; assignment does not grant section permissions |
| Ownership reassignment | ADMIN; existing active assigned staff; version and reason; original sales credit remains unchanged |
| Targets configuration/edit/deactivation | ADMIN; target flag; reason/version; non-overlapping same cadence/scope/metric |
| Payment verification, cancellation, financial adjustments, Shopify execution, fulfilment | Existing granular canonical permissions, plus external record visibility; no new grant implied |
| Gross profit | Not exposed: reliable order-attributed COGS is unavailable in the inspected canonical model |

Administrators retain their established administrator access. Other new permissions are explicit database grants, even for legacy users whose generic section grants are NULL. Permissions are checked on every request, not from cookies. Alternative canonical order and fulfillment endpoints enforce external row visibility; order lists filter unauthorized external rows. Representatives are not granted general order/customer/POS/finance access just by channel assignment. Existing finance/operations users who must work on these orders need reviewed External access, team visibility and channel assignment in addition to their existing operational permissions.

Disabling/removing a channel blocks new capture. Existing owners with active External access can continue viewing their obligations and submitting payment evidence even after capture is disabled. No automatic transfer of historical credit occurs. Revoking access/disabled login blocks subsequent requests; capture rechecks permissions after catalogue resolution, and image persistence rechecks after decoding.

## Feature flags

All new flags default **false**:

- `EXTERNAL_SALES_ENABLED`: navigation/new capture. Existing canonical obligations remain accessible through permitted order links. Administrator channel settings and read-only lists/reporting do not depend on new capture being ON.
- `MULTI_CHANNEL_REPORTING_ENABLED`: the additive report endpoint and executive dashboard link. Existing executive/financial reporting does not depend on it.
- `SALES_TARGETS_ENABLED`: target configuration and achievement UI/API. No effect on sales or accounting.

No existing production flag values are changed. Existing multiple-opportunity/pipeline flags still gate independent opportunity capture/editing; canonical order/payment gates remain required. There are no historical-recovery or Coexistence flags.

## Financial and reporting definitions

Currency is LKR. Reporting is SQL aggregation and bounded result pagination, not order-line or payment fan-out in Python.

- **Confirmed orders/value:** canonical local orders currently CONFIRMED/PROCESSING/DISPATCHED/DELIVERED, grouped by first recorded CONFIRMED status date. Existing orders without confirmation history use their stored creation date (including POS). Cancelled/returned/draft orders are not confirmed sales. Order value is not recognized revenue or cash.
- **Canonical identity:** one local sales order ID with the existing database-unique Shopify order association. The report never joins order lines or counts associated opportunities as additional orders. Duplicate remote associations remain rejected by the existing database constraint; rows are not edited or reassociated.
- **Verified collections:** canonical VERIFIED SalesPayment.amount applied to orders, using `verified_at` business-date boundaries. It is independent of the order-confirmation period and pending claims. Actual received amount is a separate metric, preserving existing overpayment treatment; excess is not silently added to order-applied collections.
- **Submitted claims:** current PENDING applied claims against the selected confirmed-order cohort; never collected money.
- **Outstanding:** max(order total minus current VERIFIED applied local payments, zero), for orders confirmed in the selected period. Overview additionally reports current operational obligations across all dates. These are local balances; unverified remote labels are not assumed receipts.
- **Cancelled/delivered/pending fulfilment:** current canonical order states within the reporting cohort. Current status is not an invented historical snapshot.
- **Average order value:** confirmed value / confirmed count, zero for an empty cohort.
- **New customers:** registered customers whose first recorded confirmed canonical order falls in the period; returning customers have an earlier recorded confirmation. This is an operational reporting cohort, distinct from verified-paid lifecycle and completed-purchase loyalty eligibility. Existing customer lifecycle definitions are unchanged.
- **Channel:** immutable new attribution if present; otherwise stored POS marker or stored API-conversation association. Other legacy rows remain UNKNOWN. Registry configuration never backfills legacy orders or assigns historical staff credit.
- **Staff credit:** immutable original creator ID for external sales; existing stored created_by exact account match for legacy rows, otherwise unattributed. Current ownership is operational and does not transfer sales credit.
- **Pipeline value:** opportunity estimates, never added to order value or collections. Future estimates and overdue commitments are shown separately on Overview.
- **Profit/refunds/recognized revenue:** existing general-ledger P&L remains authoritative. This additive dashboard does not infer order-level COGS, recognized revenue or refund disbursements from status labels, or subtract refunds from a collections metric with no canonical refund-date fact. Gross profit/recognized revenue are explicitly unavailable, not zero. Consult established finance reports for these amounts.

Filters: today/yesterday/current or previous week/month/year/custom, channel, account, original representative, order/payment/fulfilment status. All business-day boundaries use Asia/Colombo and stored UTC timestamps. Current-status filters are explicitly current, not historical accounting reconstruction.

## Targets

Supported scopes: individual staff, account, channel type and whole business. Supported cadences: one day; full Monday–Sunday week; full calendar month. Start/end dates are inclusive business dates. Active targets of the same cadence/scope/metric cannot overlap. Different cadences and different metrics are independent. Administrators can edit/deactivate with an audit reason and optimistic version. PostgreSQL advisory transaction locking serializes scope configuration across administrators.

Supported metrics are confirmed order value and verified applied collections, never mixed. Achievement = actual / target × 100. Remaining = max(target − actual, 0). Days remaining includes today when within the period; required daily = remaining / remaining active days (zero when no days remain). No financial records change. Listing 25 targets uses two aggregate queries for all scopes/periods rather than per-target reporting calls.

## Data and storage safety

Migration `20261202_66`, dependency `20261201_65`, is additive and repeat-safe. It creates six tables with foreign keys/unique/check constraints and indexes; immutable audit triggers protect history on PostgreSQL/SQLite. No canonical schema fields, financial balances, source values or production staff are rewritten. Empty test schemas support downgrade; populated production history deliberately refuses destructive downgrade.

Private payment images use the existing isolated JPEG/PNG validator (12 MB source, 5 MB normalized) and canonical payment references. Five images maximum per pending claim; content hashes deduplicate images. Images never become public URLs or message attachments automatically. Finance accesses authenticated `private, no-store` links. No credentials, bank images or customer message contents are logged.

Unsaved external order fields are retained in **user-scoped sessionStorage for up to four hours**, including delivery details. They are cleared after success and when the normal logout link is used; no permanent localStorage/offline customer cache is created. A shared-device user should use Logout/close the browser session. Draft values are never authoritative prices or identity. Order idempotency keys survive refresh; payment idempotency keys use a user-scoped SHA-256 payload fingerprint without storing the bank-slip payload. Files are not persisted in browser storage and must be reselected after a full reload. No automatic retry sends or Shopify execution exists.

## Deployment and activation — separate approval required

1. Review the draft PR, test evidence and migration. Merge/deploy only after authorization, with all three new flags OFF. Apply reviewed migration `20261202_66` through the established release migration process; do not downgrade unrelated modules. Deploy matching versioned assets/template together.
2. Run `python -m scripts.validate_external_sales_readonly` in Railway. It enforces PostgreSQL READ ONLY and a 15-second statement timeout, reports migration/flags/configuration/source counts, approved enabled-channel assignment/permission readiness (optional explicit `--expected-staff` assertions), anomalies and local reconciliation totals. It makes zero provider requests and never corrects records. A mismatch requires administrator review, not guessed account matching.
3. Verify existing API Inbox receiving/sending, POS/register, canonical orders/payments, barcodes and fulfilment remain operational before enabling capture.
4. As administrator, open `/crm/external-sales?tab=settings`. Configure **WA_BUSINESS / 0705755777** using the approved account/display details. Only Amanda is currently approved for this rollout. Review the existing approved assignment; do not create or assign Dananjali. Any future staff or permission change requires its own approval. Configure finance/fulfilment staff visibility separately. No production accounts, permissions or channels are created by this PR.
5. Enable External capture only after approval; restricted staff acceptance: opportunity, customer lookup/registration, international purchaser/local recipient, draft/confirmation, payment evidence and authorized verification, existing Shopify workflow and inventory, fulfilment and manual Business-app sharing. Confirm no API campaigns were scheduled for standalone external opportunities.
6. Separately validate and approve multi-channel reporting, then targets. Verify source/staff filters and canonical reconciliation before targets are configured. Configure real management-approved targets, never the test examples.
7. Actual Android device/camera, clipboard, printing, network-loss and linked-device Business-app operation remain manual acceptance. Browser viewport screenshots are not hardware acceptance. No automatic Business-app message sending, Meta account registration, webhook change or Coexistence activation is included.

PostgreSQL reporting should use normal autovacuum/ANALYZE statistics. Benchmark tables are explicitly analyzed after synthetic bulk insertion. Fresh unanalyzed 10,000-order tables exhibited substantially slower planning; benchmark evidence does not establish a production SLA. Historical bulk loading is excluded. Monitor query latency and existing dashboard performance after approved activation; any database maintenance is separately governed.

## Rollback and operational continuity

Disable External capture to stop new records; independently disable multi-channel reports/targets. Keep established order, payment, Shopify, POS, inventory and fulfilment flags unchanged. Owners/authorized operations continue canonical obligations via saved order links and permitted read-only lists. Do not delete orders, claims, verified payments, private evidence, attributions, targets or audit records. Preserve uncertain Shopify operations/reconciliation locks and use existing recovery; never create replacement transactions.

Prefer a compatible code rollback that retains the additive migration and row-level external access checks. The pre-feature application lacks external row scoping and evidence UI; do not broadly grant representatives generic permissions as a workaround. If restoring an older release, restrict external-only staff access and maintain supervised finance/fulfilment continuation until a reviewed compatible release is available. Do not perform destructive schema rollback after operational activation.

## Limitations and compatible adaptations

- The inspected canonical CRM catalogue has no authorized custom-item price-bypass entry path. This module reuses verified catalogue lines and existing discount permissions; it does not invent unverified custom products or independent pricing/stock. Any additional custom-item flow requires a separately reviewed canonical capability.
- The external workspace does not issue courier WhatsApp API messages for Business-app-only customers. The established courier module requires a real API conversation/recipient contract. Existing fulfilment/tracking remains available, and summaries are shared manually through Business. No fake conversation is created to bypass this safeguard.
- The dashboard does not fabricate order-level gross profit or refund-date accounting; existing GL reporting is authoritative. Unknown source/staff and unreliable historical confirmation dates remain explicit rather than backfilled.
- Image evidence supports validated JPEG/PNG, not arbitrary PDFs or executable uploads. Existing image-validation limits apply.
- No historical recovery, staff/channel backfill, new integration activation, WhatsApp Coexistence, production data changes, deployment or live provider mutations are part of implementation/testing.

Automated counts, performance measurements and synthetic screenshots are recorded separately in the verification report when runs complete.

### Additional operational limits

Aggregate report results are limited to 1,000 groups; larger requests fail with a narrowing instruction rather than silently truncating financial totals. Assigned-account bootstrap is limited to 100 accounts; administrator configuration loads at most 200 accounts/500 active staff. Normal order/opportunity/target lists are paginated. New capture serializes account writes to make disablement/assignment checks atomic; catalogue latency can increase per-account queue time and should be reviewed before expanding to large teams. Financial image evidence is retained in the database, with bounded image size/count; storage capacity and an approved retention policy must be reviewed before high-volume rollout, without automatically deleting financial evidence.

`external.export` is a separate explicit permission for scoped aggregate CSV. Exports contain financial summaries and permitted staff/account labels, never customer phone numbers or bank images; formula-leading text is neutralized. Ordinary representatives receive no export permission automatically.

Phase 1.1 refinements and current acceptance: [runbook](external-sales-refinement.md).

Phase 2.1 reporting refinement: [dashboard, financial reconciliation, benchmarks and deployment runbook](multi-channel-reporting-refinement.md). Production reporting is now user-confirmed enabled; this refinement does not change any flags.
