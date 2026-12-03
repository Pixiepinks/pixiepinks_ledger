# Multi-Channel Reporting Phase 2.1

Branch: `feature/multi-channel-reporting-refinement`. Base: main `a06a37254bc2ea6c32220e67d3630cbdd367132a`, merged PR #234, including PR #233. No database migration is added; retain `20261202_66`.

## Audit and implementation

Reviewed the existing SQL aggregation service, External Sales adapters/access controls, reporting/target services, templates/scripts/styles, CSV escaping and prior verification documents. The executive Customer Intelligence entry in `templates/customer_lifecycle.html` already links to the reporting workspace behind reporting + External access gates; it is preserved. Existing canonical purchase/lifecycle/loyalty/accounting definitions are not reused as interchangeable sales metrics.

The old interface exposed a large KPI collection, raw channel labels, unformatted amounts and large free-text filter forms. The new isolated reporting partial, stylesheet and JavaScript module provide:

- Eight primary KPIs; expandable existing secondary measures; consistent `Rs. 262,540.00` money and whole count formatting.
- Explicit My Performance, Assigned Team Performance or All Business Channels scope, business dates and Asia/Colombo indicator.
- Compact quick-period selection, collapsed advanced filters, established status dropdowns, apply/reset, removable filter indicators, loading/error/empty states and sequence checks. Old response results cannot overwrite a later request. Prior data/export links are hidden during loading or a failed query. Invalid statuses and unsupported extreme dates return 422, without changing normal date boundaries.
- Accessible labeled aggregate bar comparisons for four metrics and a numerical comparison table. Shares use eligible **confirmed sales value**, not collections or opportunity estimates; zero denominator is Not applicable. Zero-sales configured channels can appear at zero. Future configured codes are displayed dynamically without relaxing channel configuration rules or reattributing records.
- Scoped staff performance with original-creator credit, actual scoped order/commitment channel/account labels, sorting and future values. Unknown opportunity estimates are explicitly identified as unknown, not invented amounts.
- Configured account comparison, including existing source/no configured account wording. No retrospective associations are created.
- Fulfilment counts shown independently; no overlapping pie-chart percentages. Cancelled orders remain separate from confirmed orders.
- Compact unavailable-finance and Understanding These Figures disclosures. Gross profit and recognized revenue remain unavailable, not zero; general-ledger/accounting reports remain authoritative.
- Authorized export using the same filters, existing scoped CSV service and formula-injection protection. Amanda receives no new export permission.
- Target display only if its existing independent gate is enabled, explicitly labeled with its configured scope/period. No sample production targets or activation.

Charts and staff sorting update their own DOM sections without fetching again or rebuilding the whole report. Shared External Sales script assets have a new cache identifier. No new runtime dependencies, chart services, integrations, financial databases or migrations are introduced.

## Financial and identity integrity

Financial aggregation expressions are unchanged. Drafts remain excluded from confirmed sales and confirmed receivables. Verified collections use verification date; confirmed order value uses first confirmation with creation fallback; outstanding uses current applied payments against the selected order cohort. Actual received amounts, applied amounts, pending claims, excess and future estimates remain separate.

Canonical attribution and row visibility are unchanged. Representatives retain their own permitted legacy POS/API and External creator-attributed records; authorized supervisors retain assigned-account team scope plus their existing own legacy scope; administrators retain consolidated scope. Current operational reassignment does not transfer original sales credit. No phone/name matching or historical recovery is introduced.

One bounded query adds distinct **authorized** staff/channel/account context from the same scoped facts and future commitments. It returns no orders or customer contact details to the browser. Account names are batch-loaded through the existing account lookup. Source metadata has a 1,000-group bound and fails with an actionable narrowing error rather than silently truncating. Existing financial group bounds remain unchanged. This adds one fixed report query, not one query per staff/account.

## Retrieved numerical reconciliation

Tests contain a frozen test-only reporting reference from main `a06a372` in `tests/fixtures/reporting_pre_phase21.py`; it is never imported by runtime code. Both implementations run against identical synthetic data, filters and permissions. Comparisons include every existing monetary/count field by channel, account and staff, plus totals.

The synthetic illustrative fixture deliberately reproduces the supplied global baseline; these are **not freshly verified production figures**:

| Metric | Before | After |
| --- | ---: | ---: |
| Confirmed orders | 27 | 27 |
| Confirmed sales | Rs. 262,540.00 | Rs. 262,540.00 |
| Verified applied collections | Rs. 262,540.00 | Rs. 262,540.00 |
| Actual received | Rs. 265,152.00 | Rs. 265,152.00 |
| Outstanding | Rs. 0.00 | Rs. 0.00 |
| Delivered | 18 | 18 |
| Pending fulfilment | 9 | 9 |
| Personal POS orders/value | 5 / Rs. 1,750.00 | 5 / Rs. 1,750.00 |

An additional ordinary draft is excluded. The personal fixture represents Amanda's approved reporting pattern using synthetic `quick-staff`; it is not her real account or a permission change. The existing production acceptance draft was never read or modified.

[Machine-readable before/after reconciliation](verification/reporting-phase21-reconciliation.json) · [Retrieved test runs and deduplicated outcomes](verification/reporting-phase21-results.json).

**227 distinct test cases passed**, deduplicated across retrieved runs; no unresolved failures/skips remain. Initial failures and conditional skips are preserved with their verified resolutions in the manifest. This is not a claim that every initial invocation passed.

Coverage includes numerical equivalence across date/channel/account/staff/order/payment/fulfilment filters, Colombo midnight, invalid statuses/dates, private representative/team scopes, manipulations, authorized/unauthorized exports, draft/claim exclusion, duplicate-safe aggregation, original creator, targets/reporting/capture gate independence, PostgreSQL read-only/migration/concurrency, existing External Sales workflows, POS/finance/pipeline/loyalty compatibility, all chart metrics, zero/future channels and stale request responses. Existing deprecation warnings remain visible in retrieved outputs.

## Performance

[1,000 orders / 2,000 payments](verification/reporting-phase21-1000.json) · [10,000 orders / 20,000 payments](verification/reporting-phase21-10000.json).

Both datasets include 100 workload customers, three representatives, three accounts and 25 targets. PostgreSQL tables are analyzed after insertion. Baseline/refined totals are compared exactly on every benchmark iteration. Report queries increase from **11 to 12** for bounded source labels; target queries stay at four for business targets. Three alternating warm runs are recorded for each implementation, in addition to first-use timings. The metadata query has measurable overhead; inspect the JSON rather than interpreting one noisy first-use measurement as a speed gain. These are local service measurements under test load, not HTTP latency or a production SLA. No order lists are downloaded to calculate business totals.

| Synthetic Orders | Baseline Warm Median | Refined Warm Median | Report Queries |
| --- | ---: | ---: | ---: |
| 1,000 | 0.0389 s | 0.0422 s | 11 → 12 |
| 10,000 | 0.1889 s | 0.2044 s | 11 → 12 |

The 10,000-order warm median adds about 15.5 ms (8.2%) for source context in this run; the query increase is deliberate and fixed. Individual first-use samples vary, so no speedup is claimed.

## Synthetic visual evidence

Before screenshots serve the original main template/script against the same local synthetic dataset and permission scope. The backend's numeric equivalence is independently checked against the frozen reference. After captures use the refined interface. No production customer data is used. Full-page captures include the existing fixed sidebar/header behavior while scrolling.

| View | Desktop | Android-sized mobile |
| --- | --- | --- |
| Administrator before | [Before](images/reporting-phase21/1366-before-admin.png) | [Before](images/reporting-phase21/412-before-admin.png) |
| Administrator after / channels | [After](images/reporting-phase21/1366-after-admin.png) | [After](images/reporting-phase21/412-after-admin.png) |
| Personal before | [Before](images/reporting-phase21/1366-before-personal.png) | [Before](images/reporting-phase21/412-before-personal.png) |
| Personal after | [After](images/reporting-phase21/1366-personal-performance.png) | [After](images/reporting-phase21/412-personal-performance.png) |
| Advanced filters | [Capture](images/reporting-phase21/1366-advanced-filters.png) | [Capture](images/reporting-phase21/412-advanced-filters.png) |
| Staff performance | [Capture](images/reporting-phase21/1366-staff.png) | [Capture](images/reporting-phase21/412-staff.png) |
| Account comparison | [Capture](images/reporting-phase21/1366-accounts.png) | [Capture](images/reporting-phase21/412-accounts.png) |
| Fulfilment | [Capture](images/reporting-phase21/1366-fulfillment.png) | [Capture](images/reporting-phase21/412-fulfillment.png) |
| Empty results | [Capture](images/reporting-phase21/1366-empty.png) | [Capture](images/reporting-phase21/412-empty.png) |
| Unavailable metrics | [Capture](images/reporting-phase21/1366-unavailable.png) | [Capture](images/reporting-phase21/412-unavailable.png) |
| Definitions | [Capture](images/reporting-phase21/1366-definitions.png) | [Capture](images/reporting-phase21/412-definitions.png) |

Tablet equivalents use `768-` prefixes. These are Chromium responsive simulations, not actual Android/PWA acceptance.

## Changed implementation files

- `external_sales_reporting.py`: validated filters/extreme dates and bounded source metadata; financial expressions unchanged.
- `templates/multi_channel_reporting.html`, `static/multi_channel_reporting.js`, `static/multi_channel_reporting.css`: isolated report interface.
- `templates/external_sales.html`, `static/external_sales.js`: report integration and cache identifier; existing capture workflows retained.
- `tests/test_multi_channel_reporting_refinement.py`, `tests/test_multi_channel_reporting_browser.py`, `tests/fixtures/reporting_pre_phase21.py`: synthetic numerical, security and browser acceptance.
- Existing External Sales browser/performance tests: revised intentional controls and measured before/after query/timing comparison.
- This runbook, JSON verification artifacts and responsive screenshots.

## Deployment after separate approval

1. Review the draft PR, exact reconciliation, test manifest and screenshots. Obtain separate merge/deployment approval. This work does not merge or deploy itself.
2. Deploy the reviewed application commit. **No migration is required**; retain `20261202_66`. Do not downgrade the populated External Sales schema.
3. Preserve `EXTERNAL_SALES_ENABLED=true`, `MULTI_CHANNEL_REPORTING_ENABLED=true`, `SALES_TARGETS_ENABLED=false`. Preserve all other flags, settings, channel assignments, finance permissions and Amanda's existing access. Do not add Dananjali.
4. Run `python -m scripts.validate_external_sales_readonly` in Railway. Optional `--expected-staff amanda` is only an assertion after checking her actual existing username. Expect READ_ONLY, `transaction_read_only=true`, zero writes/provider requests, enabled immutable audit trigger, reporting enabled and targets disabled. Review actual deployment migration/flags/readiness; do not run automatic corrections.
5. Using the same scopes and business-date filters, compare live aggregates immediately before and after deployment. Figures can change with real operations, so document concurrent activity rather than forcing the historical illustrative baseline. Use read-only reporting/export only; never alter orders to match expected totals.
6. Complete desktop and actual Android/PWA acceptance below. No production orders, payments, targets, assignments, Shopify changes or messages are needed for this UI acceptance.

## Rollback after separate approval

Redeploy the prior application commit `a06a37254bc2ea6c32220e67d3630cbdd367132a`. Keep migration 66, all data, feature flags, assignments and permissions intact. There is no data/schema rollback. Confirm the old report script is served with its original asset version; refresh the client if necessary. Do not reverse orders, remove audits, reset balances or disable reporting as an automatic rollback action.

## Manual acceptance and remaining limits

- Admin: verify All Business Channels, figures, channel/account tables, source labels, chart metrics, staff sorting, independent fulfilment counts, unavailable finance and definitions.
- Amanda: verify My Performance, her existing POS/External figures and absence of unrelated confidential staff data. Export must remain absent unless separately authorized; no permissions are granted by this change.
- Authorized supervisor, if one already exists: verify Assigned Team Performance stays within existing assigned-account scope. Do not create or grant a supervisor account for this implementation.
- Filter all quick periods, custom dates, statuses/channel/account/staff; reset/clear filters; verify active export filters. Try zero-result ranges, rapid changes, network failure and session expiry. Confirm no stale values or exports after a failed query.
- Verify eight primary cards, readable LKR/count formatting, controlled table scrolling, compact mobile filters, keyboard focus, portrait/landscape and actual installed Android CRM. Actual hardware/PWA tests have not been performed here.
- Verify disabled targets show no target figures; do not activate targets or create production samples.
- Spot-check existing order editing, Inbox, POS, payments, inventory, loyalty, courier, Shopify and finance navigation using normal approved operations. Historical recovery and WhatsApp Coexistence remain excluded.

Production migration/flags are user-reported, not newly verified by this environment. No live production records, credentials, configuration, transactions, WhatsApp messages or Shopify resources were changed. Outstanding acceptance: actual Android/PWA, production latency and same-scope live read-only reconciliation after separately approved deployment. No new runtime dependency or schema blocker is expected.
