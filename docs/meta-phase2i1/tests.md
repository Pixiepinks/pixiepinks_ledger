# Validation results

Isolated branch `feature/meta-capi-phase2i1`, starting from merged Phase 2I main `705b7fa9d51375cd47ce7b8247c3979e285d99dd`. Python used `/workspace/.venvs/pixiepinks-ledger/bin/python`; Chromium `/usr/bin/chromium`. PostgreSQL 17 used disposable local schemas in `pixiepinks_test`, never production. All external business transports were mocked. Counts overlap and must not be added as unique coverage.

## Functional consent/readiness regression

```bash
python -m pytest tests/test_meta_phase2i1.py tests/test_meta_phase2i.py tests/test_meta_customer_permission.py tests/test_meta_capi_readiness.py -q --disable-warnings --maxfail=1
```

**70 passed**, 59.47 seconds. Actual local Shopify draft creation/refresh services with mocked GraphQL, both manual and administrator permission recording before payment, original verified payment intent before delivery, dispatch/delivery transitions, immutable historical records, customer/policy/assets/purchase changes and stale form context are checked. Existing signed-webhook → explicit opportunity → order regression, repeat purchases, withdrawal/reopen, policy expiry, refunds, missing original click, unique intent, uncertain/accepted fences and contract/kill-switch gates remain covered.

A final new-suite run adds the automatic API refresh/ownership-review independence test and regenerates screenshots:

```bash
python -m pytest tests/test_meta_phase2i1.py tests/test_meta_phase2i1_browser.py -q --disable-warnings --maxfail=1
```

**14 passed**, 17.32 seconds. Confirms fresh API verification evidence and updated ownership decisions do not rewrite or invalidate valid V2 agreement, while independent technical ownership can be blocked.

## Existing reporting, financial, workflow and retry regression

```bash
python -m pytest tests/test_meta_intelligence.py tests/test_meta_phase2.py tests/test_meta_phase2a.py tests/test_meta_phase2b.py tests/test_meta_phase2c.py tests/test_meta_phase2f.py tests/test_meta_ad_payments.py tests/test_meta_fx_period_consistency.py tests/test_ad_flows.py tests/test_customer_questions.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_inventory_adapter.py tests/test_inventory_phase3.py tests/test_shopify_draft_order_sync.py tests/test_shopify_payment_sync_phase4c.py tests/test_shopify_order_lifecycle.py tests/test_sales_pipeline.py -q -rs --disable-warnings --maxfail=1
```

**429 passed, 6 skipped**, 199.30 seconds. Skips: one Shopify draft concurrency test requiring a PostgreSQL-backed global fixture; one Shopify lifecycle and four pipeline tests requiring dedicated `TEST_POSTGRESQL_URL`. The latter five were run in the dedicated PostgreSQL invocation below. The global SQLite draft concurrency fixture remains a test limitation; no claim is made that this case ran.

## PostgreSQL persistence and read-only diagnostic

With `TEST_POSTGRESQL_URL` pointing only to the dedicated localhost test database:

```bash
python -m pytest tests/test_meta_phase2i1_postgres.py tests/test_meta_phase2i_postgres.py tests/test_meta_capi_readiness_postgres.py tests/test_meta_customer_permission_postgres.py tests/test_meta_intelligence_postgres.py tests/test_meta_phase2_postgres.py tests/test_sales_pipeline.py tests/test_shopify_order_lifecycle.py -q -rs --disable-warnings --maxfail=1
```

**57 passed**, 38.30 seconds. Includes actual diagnostic CLI subprocess, V2 permission persistence/readback, true PostgreSQL REPEATABLE READ READ ONLY, rejected UPDATE, unchanged evidence/payment/attempt counts, privacy-safe output, immutable evidence, concurrent preparation/permission and stable uniqueness. Synthetic subprocess explicitly inherits the enabled sales-order feature context from its parent fixture; production variables are untouched. An initial subprocess test exposed this fixture mismatch (default sales-order feature was off); the test environment was corrected and the full dedicated invocation passed.

## Browser

```bash
python -m pytest tests/test_meta_phase2i1_browser.py tests/test_meta_capi_readiness_browser.py tests/test_meta_customer_permission_browser.py -q --disable-warnings --maxfail=1
```

**14 passed**, 37.74 seconds. Synthetic data, no transmission, no JS errors or page overflow. Desktop 1440×1000, Android-sized 390×844; existing H/H1 suites also cover tablet. This is viewport coverage in Chromium, not a physical Android device. New screenshots were regenerated in the final new-suite run.

| Readiness view | Desktop | Android-sized |
|---|---|---|
| Candidate groups | [image](screenshots/candidate-groups-1440.png) | [image](screenshots/candidate-groups-390.png) |
| Permission / technical distinctions | [image](screenshots/purchase-checklist-1440.png) | [image](screenshots/purchase-checklist-390.png) |
| Sanitized blocker details | [image](screenshots/blocker-explanation-1440.png) | [image](screenshots/blocker-explanation-390.png) |

Static checks: Python compilation of changed application/diagnostic modules, `node --check static/meta_capi_readiness.js`, and `git diff --check` passed. Test-generated prior-phase artifacts are restored, not committed. Warnings are existing application/SQLAlchemy deprecations.

## Limits

No production SQL, Shopify administrative inspection, Events Manager observation, genuine Meta API acceptance, physical device check or seven individual production order explanations were obtained. The new read-only command provides the latter after separately reviewed deployment. Current qualified historical payment is not proof that an intent hook ran or authorization to backfill it. Source retrieval is public documentation only.
