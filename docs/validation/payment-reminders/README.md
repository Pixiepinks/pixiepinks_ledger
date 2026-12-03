# Retrieved validation results

Latest distinct retrieved cases: **1266 passed, 0 failed, 0 errors, 0 skipped**. This is a deduplicated union of focused and regression runs, not a claim that the repository's entire test suite ran. `retrieved-tests.json` includes every case and its latest source report, as well as run-level initial failures/skips before corrections/reruns.

New focused contract/eligibility/Flow tests, PostgreSQL migration/concurrency/read-only tests, real responsive Chromium workflows, staff access, existing WhatsApp Inbox/message/media/reply/consent workflows, collection queue, courier, Sales Pipeline/reconciliation, customer lifecycle/identity, registration, payments/overpayments, order/Shopify/fulfilment, inventory, POS, loyalty and reporting suites were exercised. Conditional PostgreSQL skips in the broad/commercial runs were rerun on disposable local PostgreSQL, including the fulfilment case requiring its own database.

Checks: Python compilation, JavaScript syntax and `git diff --check` passed. Real Meta approval/Flow interoperability, provider billing, production latency and physical Android acceptance remain unverified; no live send or production mutation occurred.

## Scale measurements

See benchmark-1000.json and benchmark-5000.json for actual local timings and SQL counts. Fixtures include multiple independent obligations per customer, multiple operators/batches and a mocked accepted reminder/response. Listing is 25 rows; selection retrieves internal IDs across all eligible filtered records. Timings are single local measurements, not statistical production throughput guarantees. Dispatch and response transport are mocked. No live metadata request occurs per recipient or preview. Each 250-row projection uses batched identity/payment/permission queries; full overview and selection cost grows with candidate count and is bounded at 50,000.

## Reproduction

Use a disposable local PostgreSQL database named `pixiepinks_test` on localhost and export `TEST_POSTGRESQL_URL` to it. Never point these tests at production. Run `python -m pytest tests/test_payment_reminder_*.py tests/test_staff_access.py`; browser tests require Chromium/Playwright already used by this repository. Run the regression filenames/cases recorded in the JSON manifest for broader coverage. The legacy fulfilment concurrency test imports global `DATABASE_URL`, so it was run separately with a dedicated disposable database. Read-only Railway readiness is a separate command documented in the runbook and must not be confused with local test results.
