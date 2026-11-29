# Customer Management and Executive Reporting Dashboard

## Scope and source findings

Built from main `b094fe5`, merged PR #225, retaining migration `20261129_63`.
The Customer Management workspace is shared by `/customers` and
`/crm/customer-lifecycle`. The former opens Customers (including existing `q` and
`offset` bookmarks); the latter defaults to Overview for administrators when
reporting is enabled, otherwise Customers. Tab hashes remain bookmarkable.
The old unused registry template/script are removed rather than retaining a
second customer-management system. Existing POST registration/editing APIs and
operational customer validation remain authoritative.

The old registry had no dedicated stylesheet or table/form component rules:
its generic `.card`, bare labels, inputs and tables relied on global styles and
the externally loaded utility runtime, which did not supply the missing custom
components. Lifecycle used a separate narrow single-column stylesheet. Both now
use local scoped CSS, native dialogs and accessible native bar visualizations,
with no new frontend framework, external chart dependency or migration. A global
mobile `.app-shell footer {display:none}` rule was reproduced hiding modal save
buttons; the workspace overrides it only for its dialog footers.

Existing configured staff grants also did not map lifecycle page/API paths in
`staff_access.section_for`, causing middleware rejection before valid router
permissions. These paths now map to the existing Customers permission. All
administrator and action-level checks remain server-side; this does not grant
reports or reconciliation to ordinary staff.

## Interface and workflows

- **Overview:** executive KPI grid, mutually exclusive lifecycle distribution,
  separate overlapping segments, revenue composition including Unknown, disjoint
  outcome composition, stage counts, current-assignment staff table, data quality.
- **Customers:** bounded 20-row server-side directory, explicit search, lifecycle,
  segment and membership filters, sorting, pagination and compact row actions.
  Full phone searches reuse existing normalization and legacy candidate lookup.
  Short numeric queries (up to six digits) mean exact Customer ID; full membership
  references use their actual stored numeric membership key. Results identify
  records; searching never establishes or repairs an ownership association.
- **Profile:** selected directly from the directory, name/mobile/reference,
  registration date, lifecycle/segments, KPIs, qualifying vs operational purchase
  history, canonical opportunities, permitted loyalty metadata and activity.
  Missing dates stay Unrecorded; evidence exceptions are disclosed.
- **Opportunities:** current authorized scope, paginated customer/staff/channel/
  stage/history/lifecycle filtering; explicit Unassigned; independent CRM, ONLINE
  and POS creation in a modal bound to an established customer. Existing channel,
  identity, CSRF, idempotency and lost-response recovery controls are reused.
  This workspace links to the existing Kanban editor; it does not duplicate it.
- **Reconciliation:** existing exact-order read-only preview, evidence digest,
  version, reason, explicit confirmation and administrator-only commit. Existing
  WhatsApp reconciliation and historical identity review remain separate links.
  Audit history remains in profile Activity and the existing reconciliation UI.
- **Settings:** actual stored segment criteria loaded before editing, both
  conditions displayed, version checking, explicit save and immutable audit.
  Classification observation snapshots live inside the selected profile.

Registration calls the existing customer-registration service. It does not infer
marketing consent, grant points, merge identities, create commercial orders or
backfill history. Identity correction retains the existing fingerprint check and
administrator audit. Unknown phone identity is not presented as verified.

## Authoritative metric definitions

The existing `/api/customer-lifecycle/report` remains authoritative. Existing
financial qualification, refund, deduplication and historical-date rules are not
rewritten. Additional metadata is read-only, derived from its same projected
customers/cards and existing audit records.

| Metric | Definition |
| --- | --- |
| Registered / New / Paid / Repeat | All registry records; 0 / exactly 1 / at least 2 qualifying purchases. Classifications are mutually exclusive. |
| Paying customers | Customers with at least one qualifying purchase. |
| Repeat purchase rate | Repeat customers / paying customers; unavailable if denominator is zero. |
| Loyal / VIP | Independently meet both actual stored order and net-sales thresholds; can overlap. No loyalty benefits created. |
| Qualifying unique orders | Existing verified registered-customer purchase projections, deduplicated by Shopify identity or CRM reference. |
| Lifetime net sales | Sum of deduplicated qualifying net purchase values after existing verified-refund treatment; not total company revenue. |
| Average order value | Lifetime net / qualifying unique orders; unavailable when no qualifying orders. |
| First / Returning / Unknown revenue | Existing historical purchase qualification/order rules, never current customer classification. Unknown is retained. |
| Active opportunities | Projected stages excluding CLOSED and CONFIRMED. Selection pointer is not closure. |
| Won | Existing projected Confirmed opportunity with qualifying positive-net purchase evidence. Confirmed without that evidence is shown separately. |
| Outcome composition | Active + Won + Lost + Confirmed not qualifying; disjoint and exhaustive for valid projected stages. |
| Conversion | Won / total opportunities, including lost; unavailable when none. |
| Estimated pipeline | Sum of known active opportunity estimates, with missing estimate count. If all active estimates are missing, primary KPI is Unavailable. Never realized revenue. |
| Closing duration | Existing average creation-to-recorded-close duration among Won/Lost with both dates. Known-duration count shown; unavailable when none. |
| Staff metrics | Current projected assignee, including independent opportunity ownership; Unassigned explicit. Assigned, active, won, lost, payment and known-estimate sums use the same cards; no commission or staff-revenue claim. |
| Verified associations | Distinct current opportunity/order links matching immutable administrator association events (historical WhatsApp ASSOCIATED or standalone CUSTOMER_ORDER_ASSOCIATED). Archived/unselected opportunities remain counted. Local approval, not fresh external Shopify/payment verification. |
| Pending historical reconciliation | Existing diagnostic categories in its current selected confirmed/dispatched/delivered/paid-lead scope: unlinked, no existing order, ambiguous, missing, ineligible or mismatched links; overlapping display-warning counters are excluded. |
| Identity / stage exceptions | PR #225 canonical diagnostics, including conflicts quarantined from grouping. |
| Duplicate / payment / refund exceptions | Existing lifecycle diagnostic reason aggregates. |
| No direct customer ID | Raw nullable order customer field; reviewed historical mappings counted separately. Neither count asserts all remaining orders are incorrectly owned. |

The financial report and quality metadata reuse the first global financial pass.
Opportunity enrichment still uses the existing lifecycle service for badges.
No report is fetched per directory row, keystroke, Inbox poll or recurring timer.
Overview makes one initial request; Refresh explicitly requests fresh data. In-flight
requests are deduplicated. The last successful report exists only in page memory,
with original timestamp retained on refresh failure. All responses use private,
no-store caching. Directory/profile/association requests have sequence protection
so late results cannot replace newer selections.

## Permissions

| Capability | Server-side authority |
| --- | --- |
| Directory and customer profile | Existing Customers section; profile preserves order/loyalty detail permissions. |
| Conversation opportunities | Existing assigned/shared conversation scope; standalone visibility retains existing owner/admin rules. |
| Independent creation | Existing lifecycle + multiple-opportunity gates and Customers permission; existing service validates identity/channel. |
| Global report and sensitive quality | Active administrator, lifecycle enabled, reporting enabled. |
| Segment policy / snapshots | Active administrator, lifecycle enabled; existing CSRF, version/idempotency rules. |
| Order association | Existing administrator/customer action checks, digest/version/unique association and transactional locks. |
| Customer profile correction | Existing administrator-only edit service and fingerprint check. |
| Registration | Existing CUSTOMER_MANAGEMENT registration channel permission, CSRF and request key. |

Reporting off does not disable the registry. Multiple-opportunities off hides
creation and existing services reject unauthorized mutations. Sidebar visibility
is not the authorization boundary. No production flags are changed by this PR.

## Performance evidence and limits

See [retrieved synthetic PostgreSQL results](customer-workspace-performance.json).
Each scale has one registered customer, paid order and standalone opportunity per
unit, increasing together at 10, 40 and 100 units. Instrumentation counts actual SQL
statements and wall time for core financial projections, opportunity cards and
report metadata. HTTP/authentication and browser rendering are excluded. These
measurements are local synthetic evidence, not production performance validation.

Existing per-customer/per-order financial evidence queries remain linear and can
become expensive with larger history. This PR does not replace verified financial
logic with a new cache or approximation. Derived directory filters/net sorting
require at most 1,000 matched candidates; larger requests get an actionable narrow-
search error. Unfiltered directory pagination stays bounded at 20 rows. Opportunity
browsing requires a narrower customer filter beyond 1,000 visible candidates.
Customer profiles preserve the existing maximum of 100 opportunities and 100
operational orders. Search options are populated from selected/visited directory
pages, rather than loading every customer into the browser.

Global reports still cover all recorded history, explicitly refreshed. For large
production volumes, a separately reviewed batched financial projection or snapshot
architecture may be needed. No decorative date filtering or growth rate is offered.

## Verification and screenshots

Automated tests use synthetic customers, mocked providers/hardware and disposable
PostgreSQL only. Desktop/tablet/Android-sized Chromium screenshots are under
[customer-workspace](images/customer-workspace/), at 1920, 1366, 768, 412 and 360 px,
covering all sections, profile and registration. Reduced-height 520 px mobile
checks ensure actions remain reachable. Physical Android acceptance remains an
operator step; no real device acceptance or production measurements are claimed.

**459 distinct test cases passed**, with no remaining failures or skips after
retrieved affected-suite reruns. See [JUnit-derived results](test-results/customer-workspace.json).
The broad existing selection initially returned 223 passed / 1 failed (the native
close-event assertion described below); the corrected UI selection returned 26
passed. The separate safeguards selection returned 202 passed. Final workspace
backend/release checks returned 23 passed (21 backend + two browser cases), and
all 12 final workspace browser cases passed. Overlaps and reruns are deduplicated.
No test success is inferred from collection or an unfinished tool call.

Reproduce with the project's existing Python test environment and a dedicated local
`TEST_POSTGRESQL_URL` pointing to disposable `pixiepinks_test`:

```bash
python -m pytest tests/test_customer_workspace.py tests/test_customer_workspace_browser.py -q
python -m pytest tests/test_customer_lifecycle.py tests/test_active_opportunity_diagnostics.py tests/test_customer_lifecycle_browser.py tests/test_lifecycle_ui_refinement.py tests/test_sales_pipeline.py tests/test_sales_pipeline_reconciliation.py tests/test_sales_pipeline_refinement.py tests/test_inbox_customer_panel.py tests/test_customer_registration.py tests/test_customer_registration_postgres.py tests/test_customer_registration_ui_fix.py tests/test_customer_registration_browser.py tests/test_order_recipient_identity.py -q
python -m pytest tests/test_loyalty.py tests/test_loyalty_postgres.py tests/test_loyalty_recovery.py tests/test_crm_whatsapp_inbox.py tests/test_manual_unread.py tests/test_pos_daily.py tests/test_pos_daily_postgres.py tests/test_pos_receipt_tests.py tests/test_print_agent.py tests/test_windows_print_backend.py -q
```
An existing Inbox modal regression now awaits the native dialog close event before
asserting scroll-lock cleanup; its immediate synchronous assertion raced that
event. Production Inbox dialog JavaScript is unchanged.

Regression coverage includes report mathematics and unknown values; canonical
legacy/direct identity; independent opportunities; permissions; registration,
international mobile and editing; pagination/filtering; audited associations;
policy versions; immutable audits; PostgreSQL read-only enforcement; report request
deduplication; stale profile results; loading/failure/retry; existing Inbox/unread,
loyalty, POS, printing and financial safeguards.

## Deployment, rollback and acceptance

No database migration, new dependency or production-variable change is required.
Retain `20261129_63` and all four activated feature flags exactly as configured.
Only after approved merge and deployment:

1. Administrator opens Customer Intelligence. Check All Recorded History and Sri
   Lankan generation time, then compare report to the read-only lifecycle validator.
   Reference production figures are comparisons, never dashboard constants.
2. Open Customers, search by name, full international mobile, exact Customer ID
   and full membership ID; test paging, sorting and lifecycle/segment filters.
3. Open an existing profile; compare qualifying vs operational history and legacy/
   direct opportunities. Confirm Paid classification and loyalty balances unchanged.
4. Check Unassigned staff, missing estimates, unknown revenue/dates and data quality.
   Raw no-customer orders must not be presented as automatically repairable.
5. Verify ordinary staff access only their authorized opportunities, cannot fetch
   `/report` or `/admin`, and cannot approve reconciliation or snapshots.
6. On desktop and a physical Android, inspect each tab, scrolling tables, chart
   labels, dialogs, keyboard-open save/cancel access and focus/Escape behavior.
7. Check registration and explicit mutations only with separately approved genuine
   operational actions. Merely opening this workspace must create no records,
   association approvals, financial entries, loyalty changes or outbound messages.
8. Verify report refresh issues one request, errors retain original timestamp, and
   opening another profile cannot be overwritten by the first request's response.

Do not repair historical orders, create fictitious production data, change segment
thresholds, trigger Shopify mutations or send WhatsApp messages for acceptance.
The production reference of 17 missing direct customer fields is outside mutation
scope. Existing approved links remain intact.

Rollback by redeploying the previous approved application revision or deploying a
revert of this PR. There is no schema downgrade, record deletion, cash reversal or
identity repair. Existing settings and data are unchanged by deployment itself;
any genuine operator-authorized mutations retain their existing immutable audits.

## Changed-file summary

| Files | Change |
| --- | --- |
| `customer_workspace.py` | Bounded directory projection, read-only reporting metadata, canonical opportunity counts and audited association aggregates. |
| `customer_lifecycle_routes.py` | Directory/opportunity APIs, profile header metadata, report aggregates and default workspace selection. |
| `customer_lifecycle.py` | Optional reuse of already-computed projections in diagnostics; default validator semantics unchanged. |
| `main.py` | Existing Customers URL renders the unified workspace, preserving existing mutation routes. |
| `staff_access.py`, `templates/base.html` | Existing Customers permission mapping and navigation; administrator-only report entry. |
| `templates/customer_lifecycle.html`, `static/customer_lifecycle.css`, `static/customer_lifecycle.js` | Workspace, native dialogs/charts, explicit request control and existing protected mutation workflows. |
| Removed `templates/customers.html`, `static/customer_management.js` | Superseded registry presentation only; no duplicate customer database or business service. |
| Workspace tests, lifecycle browser tests | Metrics, API permissions, read-only enforcement, performance, responsive flows and updated directory navigation. |
| Docs, performance JSON and screenshot index | Definitions, permission matrix, measured limits, release/rollback and acceptance evidence. |
