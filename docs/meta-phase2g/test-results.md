# Actual local verification

All data was synthetic. No production mutations, live Meta sends, Shopify calls or external FX provider activation were performed.

| Run | Result | Coverage |
| --- | --- | --- |
| Broad regression | 691 passed | Meta Phases 1–2E, Phase 2B persistence/browser/PostgreSQL, read-only reconciliation, ads/referral rendering, customer lifecycle, Sales Pipeline, Payment Reminders, courier, orders/payments, loyalty, POS and external sales |
| Final focused regression | 109 passed | New payment/default/cost/API/PostgreSQL suites plus existing unified reports, Phase 2F and FX/persistence regressions |
| Final PostgreSQL diagnostic check | 6 passed | Migration up/down without seeds, immutable history, competing allocations, transaction rollback, credits/non-ad budgets, READ ONLY diagnostic and nonpersisting 350 projection |
| Existing Phase 2F browser rerun | 6 passed | Existing responsive campaign, ad, attribution and overview behavior after chart changes |
| Final Phase 2G browser check | 4 passed | Desktop, tablet, Android-sized end-to-end default/payment/approval/allocation/reporting workflow and non-cash credit approval |

These runs overlap: **786 distinct test cases passed**, counting the latest outcome per classname/name. JUnit files are in [test-results](test-results). Earlier failed exploratory runs were corrected and rerun; their results are not included in this final acceptance count.

The final browser run used Chromium at 1440×900, 768×1024 and 390×844; it checked no horizontal page overflow or browser errors. Nine screenshots cover entry, read-only allocation preview and the reconciled workspace. USD 100 / LKR 32,850 produced a displayed all-in rate 328.5000 and an exact allocated bank cost 32,850.00. Remaining USD 100 at the reviewed 350 default remained estimated at 35,000.00. The report total was 67,850.00; no purchase intents or WhatsApp sends were created. Credit-only records have no bank FX rate and require review of whether cached expenditure already includes the credit.

PostgreSQL 17 tests used a disposable local database on port 55429. The CLI subprocess confirmed `transaction_read_only=true`, zero new payments, zero API requests and an unsaved 350 projection. The adversarial batch exceeded a payment budget on its second allocation and rolled back all inserted allocations. Concurrent allocations could not consume the same cached spend twice. Populated financial history prevented destructive migration downgrade. Source customer/order/payment data was unchanged by these workflows.

JavaScript syntax checks passed for `static/meta_intelligence.js` and `static/meta_ad_payments.js`; `git diff --check` passed. Existing SQLAlchemy deprecation and fixture teardown warnings remain; they did not fail the suites. No real bank records or production baseline totals were inspected. A physical Android device and production scale were not tested.

Reproduce new suites from the repository with the project dependencies and Chromium installed:

```bash
TEST_POSTGRESQL_URL=postgresql+psycopg2://USER@HOST/DISPOSABLE_TEST_DB python -m pytest tests/test_meta_ad_payments.py tests/test_meta_ad_payments_api.py tests/test_meta_ad_payments_postgres.py tests/test_meta_ad_payments_browser.py -q
```

Never point test fixtures at production. The only production diagnostic is the explicitly read-only command documented in the [deployment guide](README.md).
