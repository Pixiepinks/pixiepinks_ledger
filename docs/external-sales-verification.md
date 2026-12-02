# External Sales verification and acceptance

## Retrieved results

**881 distinct current test cases passed**, deduplicated from retrieved JUnit outputs in [the results manifest](verification/external-sales-results.json). The manifest preserves initial failures/skips and their resolutions; it does not equate a failed initial run with a clean single run.

- Broad existing regression run: 639 passed, 5 failed and 2 skipped initially. Three newly generated legacy-section assumptions were removed from the generic helper because external permissions are granular/feature-gated, with explicit new permission tests. Two old migration fixtures were corrected and rerun successfully. Both conditional skips passed in their required disposable PostgreSQL configurations.
- Final combined feature/shared-entry/scaling run: 60 passed, including PostgreSQL migration/audit/read-only/concurrency checks and responsive workflows. Later focused checks cover the finalized selectors, CSV export, report bounds, two distinct representatives, canonical clipboard summary and Payment Pending visibility during verification.
- Existing pipeline, lifecycle, POS, loyalty and courier browser regressions: 29 passed.
- Incoming WhatsApp media plus original/compact Shopify barcode label regressions: 134 passed.
- No unresolved current test failures or skips. Existing deprecation warnings remain; they are visible in test output and are not proof of production compatibility.

PostgreSQL tests used disposable localhost databases/schemas. External providers were mocked. No production records, feature flags, permissions, accounts, Shopify resources or WhatsApp messages were mutated. Actual Android camera/hardware, manual Business-app sharing, production finance/Shopify acceptance and deployment remain separately approved steps.

## Measured scaling

The benchmark uses 100 workload customers (plus fixture setup), 3 representatives, 3 channel accounts, two VERIFIED payments per order and 25 targets. PostgreSQL tables were analyzed after synthetic insertion, as normal database statistics are essential. These measurements exercise service aggregation rather than end-to-end HTTP/network time.

| Workload | Reporting SQL | Reporting time | Targets SQL | Targets time |
| --- | ---: | ---: | ---: | ---: |
| 1,000 orders / 2,000 payments | 11 | 0.084 s | 4 | 0.036 s |
| 10,000 orders / 20,000 payments | 11 | 0.243 s | 4 | 0.112 s |

[1,000-order measurement](verification/external-sales-1000.json) · [10,000-order measurement](verification/external-sales-10000.json)

Target timing above is 25 business targets; mixed staff/account targets add at most two fixed name lookups, not one query per target. An HTTP report including optional targets adds those target queries and authentication to the service reporting count. Fresh unanalyzed tables showed substantially slower planning (35–63 seconds before statistics/optimization); no production SLA or automatic production ANALYZE is claimed. Existing reporting defaults remain unchanged when the new gate is OFF.

## Synthetic visual evidence

46 captures cover 1366×900 desktop, 768×1024 tablet and 412×915 Android-sized viewports, plus the additive executive-dashboard entry. These are Chromium viewport tests, **not physical Android acceptance**.

| Interface / workflow | Desktop | Android |
| --- | --- | --- |
| Overview | [Capture](images/external-sales/1366-overview.png) | [Capture](images/external-sales/412-overview.png) |
| Create Order / financial summary | [Capture](images/external-sales/1366-financial-summary.png) | [Capture](images/external-sales/412-financial-summary.png) |
| Customer search | [Capture](images/external-sales/1366-customer-search.png) | [Capture](images/external-sales/412-customer-search.png) |
| Registration | [Capture](images/external-sales/1366-customer-registration.png) | [Capture](images/external-sales/412-customer-registration.png) |
| Product selection | [Capture](images/external-sales/1366-product-selection.png) | [Capture](images/external-sales/412-product-selection.png) |
| Payment evidence | [Capture](images/external-sales/1366-payment-evidence.png) | [Capture](images/external-sales/412-payment-evidence.png) |
| My Orders | [Capture](images/external-sales/1366-mine.png) | [Capture](images/external-sales/412-mine.png) |
| Payment Pending | [Capture](images/external-sales/1366-payment.png) | [Capture](images/external-sales/412-payment.png) |
| Future Buyers | [Capture](images/external-sales/1366-future.png) | [Capture](images/external-sales/412-future.png) |
| All External Orders | [Capture](images/external-sales/1366-all.png) | [Capture](images/external-sales/412-all.png) |
| Settings | [Capture](images/external-sales/1366-settings.png) | [Capture](images/external-sales/412-settings.png) |
| Staff assignments | [Capture](images/external-sales/1366-staff-assignment.png) | [Capture](images/external-sales/412-staff-assignment.png) |
| Management KPIs / channel comparison | [Capture](images/external-sales/1366-reports.png) | [Capture](images/external-sales/412-reports.png) |
| Representative performance | [Capture](images/external-sales/1366-performance.png) | [Capture](images/external-sales/412-performance.png) |
| Sales targets | [Capture](images/external-sales/1366-targets.png) | [Capture](images/external-sales/412-targets.png) |

[Existing executive entry](images/external-sales/1366-consolidated-management-entry.png). Equivalent tablet captures use prefix `768-` in the same directory. Full-page screenshots include normal sticky-header behavior during scroll.

## Required manual acceptance after separate deployment approval

- Confirm actual production migration and all flag states using `python -m scripts.validate_external_sales_readonly` before activation; source revision is not proof of production migration.
- Review only approved current staff assignments (Amanda for this rollout); do not create/assign Dananjali. Verify row-level confidentiality using separately authorized acceptance accounts.
- Confirm an existing customer is reused across channels; check an international purchaser/local recipient and current Shopify product price/stock.
- Create an authorized prospective opportunity and draft/confirmed order. Verify canonical reference, original creator, subsequent reassignment and independent prior customer classification.
- Submit real authorized payment evidence; confirm verification remains restricted, partial payments/receipts/accounting are correct and submitted claims stay visible until verified.
- Run existing Shopify processing and fulfilment under explicit approval. Verify stock integrity, uncertain-outcome recovery and no duplicate orders/customer notifications.
- Verify real Android camera/file selection, refresh recovery, mobile forms and clipboard sharing in the Business app. No automatic Business-app messages or Coexistence activity should occur.
- Reconcile management order value vs verified collections vs outstanding and targets; review unknown source/staff and intentionally unavailable profit/recognized-revenue fields.
- Confirm Inbox/unread/courier, POS/register, inventory, purchases, loyalty and established reports remain operational. Keep all newly introduced flags OFF until the relevant acceptance stage is approved.

[Architecture, permissions, metric definitions, deployment and rollback](external-sales.md)

Phase 1.1 current verification and visual comparisons: [refinement runbook](external-sales-refinement.md). The 881-case results above describe the prior Phase 1 implementation, not this refinement run.
