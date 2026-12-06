# Actual validation — 6 December 2026

All records/providers are synthetic. Browser requests use the real local FastAPI routes and database through TestClient; external provider responses are mocked. PostgreSQL tests use disposable isolated schemas on localhost PostgreSQL 17, not Railway. No production data/settings or live customer/provider operations were used.

## Commands and results

Python: `/workspace/.venvs/pixiepinks-ledger/bin/python`.

Final operational/customer permission, browser, existing readiness and staff suite:

```sh
python -m pytest tests/test_meta_customer_permission.py tests/test_meta_customer_permission_browser.py tests/test_meta_capi_readiness.py tests/test_staff_access.py -q --disable-warnings --maxfail=1
```

**94 passed**, 170.46 seconds. Final browser-only recheck after adding bounded network timeouts: **8 passed**, 35.65 seconds. This includes the additional staged decline/withdrawal scenarios and updated screenshots. Across the three principal suites below/above: **411 distinct passed, 3 skipped**; repeated rechecks are not added to this total.

PostgreSQL suite:

```sh
TEST_POSTGRESQL_URL=postgresql+psycopg2://agent@127.0.0.1:55429/pixiepinks_test python -m pytest tests/test_meta_customer_permission_postgres.py tests/test_meta_capi_readiness_postgres.py tests/test_meta_phase2_postgres.py tests/test_meta_phase2a_postgres.py tests/test_meta_phase2b_postgres.py tests/test_meta_phase2c_postgres.py tests/test_meta_intelligence_postgres.py -q --disable-warnings --maxfail=1
```

**18 passed**. Subsequent final permission-only backend/PostgreSQL/browser run: **26 passed** before the additional two staged refusal/withdrawal browser scenarios were added. PostgreSQL exercises concurrent decisions (one succeeds; others reject stale context), rollback, immutable evidence, `SET TRANSACTION READ ONLY`, rejected recording attempts in read-only transactions, unchanged payment/attempt counts and the existing read-only CLI with external transport blocked. Existing Phase 2H PostgreSQL tests also cover unchanged preflight/financial snapshots and signed verification safety.

Broader existing regression suite:

```sh
python -m pytest tests/test_meta_intelligence.py tests/test_meta_phase2.py tests/test_meta_phase2a.py tests/test_meta_phase2b.py tests/test_meta_phase2c.py tests/test_meta_phase2f.py tests/test_meta_fx_period_consistency.py tests/test_meta_ad_payments.py tests/test_meta_capi_readiness_browser.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_sales_payments_phase4b.py tests/test_shopify_draft_order_sync.py tests/test_shopify_order_lifecycle.py tests/test_shopify_payment_sync_phase4c.py tests/test_pos.py tests/test_order_recipient_browser.py -q --disable-warnings --maxfail=1
```

**299 passed, 3 skipped**, 244.86 seconds. Skips are existing PostgreSQL-specific payment-claim, Shopify delivery and Shopify draft retry tests in this run's SQLite/default database configuration. The separately configured PostgreSQL suite above ran without skips. Browser tests generated incidental legacy screenshots/JSON; unrelated generated files were restored rather than included in this feature.

Initial operational/readiness/staff run: **83 passed**. Earlier browser run: **6 passed**, including create success, create failure with zero evidence, and saved-order/permission failure with explicit recovery. The final run supersedes these overlapping tests; do not add repeated runs as distinct test coverage.

JavaScript syntax checks passed for `capi_customer_permission.js`, `manual_sales_order.js`, `whatsapp_inbox.js`, `meta_capi_readiness.js`. Python compilation and `git diff --check` passed.

## Assertions and evidence

- Exact checkbox, unchecked new purchase defaults, saved status on reload, optional behavior, narrow grant and inactive staff rejection.
- Agreement, refusal, withdrawal, actual channel/notice/message/note validation; unexpected fields, malformed decision/channel, boolean policy ID and credential injection rejected.
- Unified latest-decision projection, immutable evidence/audit count and history, no future-order permission copying.
- Customer-wide withdrawal blocks rechecking; administrator renewed review requires fresh later agreement.
- Stale context/retry and inconsistent opportunity mapping rejected; repeated exact request is idempotent; failed transactions leave prior decision intact.
- Actual `/api/sales-orders` creation and separate evidence POST; creation failure produces no evidence and retains form; permission failure leaves canonical draft order saved and requires explicit recovery without a prechecked box or automatic retry.
- Original order/payment/intent snapshot retained; no conversion attempts, automated WhatsApp requests or provider sends.
- Existing Phase 2H API contract and live-readiness blockers remain active.
- Shared screenshots at 1440×900, 768×1024 and 390×844; Android-sized Inbox control lives in the scrolling body, preserving the fixed Save Draft footer.

## Production read-only validation

After approved deployment, from Railway `/app`:

```sh
python -m scripts.validate_meta_conversions_readonly
```

This existing entry point enforces PostgreSQL READ ONLY and blocks HTTP transport; it adds aggregate manual decision counts. The automated PostgreSQL CLI test confirms successful output, zero database writes/external API requests, and live readiness false. Running it is a diagnostic, not permission to enable sending. No production command was executed in this task.

## Changed files

- `docs/meta-phase2h1/README.md`
- `docs/meta-phase2h1/VALIDATION.md`
- `docs/meta-phase2h1/screenshots/create-1440.png`
- `docs/meta-phase2h1/screenshots/create-390.png`
- `docs/meta-phase2h1/screenshots/create-768.png`
- `docs/meta-phase2h1/screenshots/inbox-create-1440.png`
- `docs/meta-phase2h1/screenshots/inbox-create-390.png`
- `docs/meta-phase2h1/screenshots/inbox-create-768.png`
- `docs/meta-phase2h1/screenshots/order-payment-1440.png`
- `docs/meta-phase2h1/screenshots/order-payment-390.png`
- `docs/meta-phase2h1/screenshots/order-payment-768.png`
- `docs/meta-phase2h1/screenshots/privacy-settings-1440.png`
- `docs/meta-phase2h1/screenshots/privacy-settings-390.png`
- `docs/meta-phase2h1/screenshots/privacy-settings-768.png`
- `main.py`
- `meta_capi_readiness.py`
- `meta_customer_permission.py`
- `meta_customer_permission_routes.py`
- `scripts/validate_meta_conversions_readonly.py`
- `staff_access.py`
- `static/capi_customer_permission.css`
- `static/capi_customer_permission.js`
- `static/manual_sales_order.js`
- `static/meta_capi_readiness.js`
- `static/whatsapp_inbox.js`
- `templates/manual_sales_order.html`
- `templates/meta_intelligence.html`
- `templates/sales_order_detail.html`
- `templates/whatsapp_inbox.html`
- `tests/test_meta_customer_permission.py`
- `tests/test_meta_customer_permission_browser.py`
- `tests/test_meta_customer_permission_postgres.py`
- `tests/test_staff_access.py`
