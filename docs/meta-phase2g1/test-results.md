# Actual test results

**127 distinct test cases passed**, counting the latest successful result per classname/name across the overlapping runs below. Tests used synthetic local data; production was not queried or changed.

| Run | Result |
| --- | --- |
| Initial regression reproducer on main, before fix | 1 failed as expected: narrow cost basis 70,000 while KPI spend was null |
| Before browser capture on unmodified main | 3 passed, confirming the defect at desktop/tablet/Android-sized widths |
| Focused period, existing payment and payment API suites | 42 passed |
| Existing unified-report/API/PostgreSQL/browser, Phase 2F, FX sync/PostgreSQL and Phase 2G browser suites | 69 passed |
| New period PostgreSQL plus existing payment/PostgreSQL suites | 10 passed |
| Final backend period/denominator regression | 23 passed |
| Updated READ ONLY diagnostic plus period browser acceptance | 5 passed |
| Final new browser suite, including secondary filter/currency workflows | 5 passed |

JUnit evidence is in [test-results](test-results); the consolidated file contains 127 unique passing cases. Earlier exploratory browser failures identified the ignored currency selector and a test locator matching both hidden and visible date fields. The implementation and locator were corrected and the new browser suite rerun successfully. Failed exploratory runs are not presented as acceptance passes.

The source-level regression preserves unknown expenditure: null spend, unsupported currency, missing approved FX or no facts cannot become zero. Observed zero stays zero. Activity-only rows have null expenditure while observed account facts can still produce complete totals. Historical observed-ad ROAS/CPL keep their own denominator scope; strict API costs do not include non-API expenditure. Partial actual allocations preserve LKR 32,850 and leave the remaining 35,000 estimated without duplication.

The browser matrix checked all actual presets (Today, Yesterday, 7/14/30 days, This month, Last month, Custom) and exact Colombo dates at 1440×900, 768×1024 and 390×844. It also checked cross-tab date context, campaign/ad/destination/CRM filters, USD/LKR/both table display, no horizontal page overflow and no browser errors. Browser fetches were deliberately released in reverse order to verify that newer report, finance and attribution filter results win. Currency display changes leave backend financial values unchanged.

A disposable PostgreSQL 17 database exercised the new projection in a READ ONLY transaction, alongside real immutable payment/allocation/default triggers. A real diagnostic subprocess using that isolated schema returned `transaction_read_only=true`, `kpi_cost_consistency.status=PASS`, zero writes and zero API requests. Version/payment/allocation/default counts remained unchanged by reporting. Existing concurrent allocation, rollback, immutable history and migration tests passed. No migration was added by this hotfix.

JavaScript syntax checks and `git diff --check` passed. Existing SQLAlchemy/UTC deprecation warnings remain; no warnings were suppressed. Screenshots and per-period JSON are synthetic evidence, not independently verified production totals. A physical Android device was not tested.

Reproduction commands (use only a disposable test database):

```bash
python -m pytest tests/test_meta_fx_period_consistency.py tests/test_meta_ad_payments.py tests/test_meta_ad_payments_api.py -q
TEST_POSTGRESQL_URL=postgresql+psycopg2://USER@HOST/DISPOSABLE_DB python -m pytest tests/test_meta_fx_period_postgres.py tests/test_meta_ad_payments_postgres.py -q
python -m pytest tests/test_meta_fx_period_browser.py tests/test_meta_phase2f_browser.py tests/test_unified_advertisement_browser.py tests/test_meta_ad_payments_browser.py -q
```

The unchanged existing test harness uses headless `/usr/bin/chromium`. Run Railway acceptance only with the read-only commands in [README](README.md).
