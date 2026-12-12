# Phase 2J actual validation

Base main: `0709a6d` (merged PR #261, including Phase 2I.1). Existing pytest fixtures, mocked transports, PostgreSQL 17 disposable localhost test schemas and existing headless Chromium were reused. No additional automation infrastructure or real/artificial business purchase was created in production. Runs overlap; do not total them as unique tests.

| Invocation | Result |
|---|---|
| `python -m pytest tests/test_meta_intelligence.py tests/test_meta_phase2.py tests/test_meta_phase2i1_browser.py tests/test_meta_capi_readiness_browser.py -q --disable-warnings --maxfail=1` | **92 passed**, 69.58s |
| `python -m pytest tests/test_meta_capi_readiness.py tests/test_meta_customer_permission.py tests/test_meta_phase2i1.py -q --disable-warnings --maxfail=1` | **64 passed**, 54.66s |
| `python -m pytest tests/test_meta_capi_readiness.py::test_legacy_agreement_is_retained_but_first_purchase_requires_v2 -q --disable-warnings --maxfail=1` | **1 passed**, 3.66s |
| With dedicated `TEST_POSTGRESQL_URL`: `python -m pytest tests/test_meta_intelligence_postgres.py tests/test_meta_capi_readiness_postgres.py tests/test_meta_customer_permission_postgres.py tests/test_meta_phase2i1_postgres.py -q --disable-warnings --maxfail=1` | **11 passed**, 13.89s |
| With dedicated `TEST_POSTGRESQL_URL`, after adding actual CLI default-activation assertions: `python -m pytest tests/test_meta_phase2i1_postgres.py -q --disable-warnings --maxfail=1` | **1 passed**, 5.22s |

Coverage includes selected unattempted configuration-blocked purchase, another pending backlog row unchanged, zero/missing/wrong approved order, malformed/naive/expired/overlong expiry, expiry change after claim with no transport, adapter wrong-order rejection, concurrent single claiming, accepted/uncertain duplicate fencing, no automatic replay, existing original attribution/payment, Shopify mirroring blocks, V2 consent/lifecycle, withdrawal and policy/identity changes. Valid legacy agreement remains recorded and is not silently converted to V2 first-event eligibility. PostgreSQL actual CLI asserts REPEATABLE READ READ ONLY, no default activation authorization, zero writes/HTTP and privacy-safe output. Browser checks reuse existing desktop/mobile readiness workspace; incidental old screenshot artifacts were restored.

An earlier broader functional invocation also passed 148 tests before the final added cases; the table records the later targeted checks. Static Python compilation, JavaScript syntax and `git diff --check` passed. Warnings are existing application/SQLAlchemy deprecations.

Public source retrieval is the only external HTTP performed. No authenticated Meta/Shopify calls, credentials inspection, production SQL, live conversion, real Events Manager observation or proof of external first-party/native ownership contracts occurred. Mocked acceptance is not genuine Meta acceptance. No GO decision follows from these tests.
