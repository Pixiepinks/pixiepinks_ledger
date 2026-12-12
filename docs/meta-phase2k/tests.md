# Phase 2K actual validation

Base: latest main `c27608a` (merged Phase 2J PR #262). Existing pytest, mocked services, Chromium and disposable PostgreSQL 17 fixtures were reused. No production data or live conversion was used. Runs overlap; do not sum counts as unique coverage.

## Final core + PostgreSQL safety

With dedicated localhost `TEST_POSTGRESQL_URL` set:

```bash
python -m pytest tests/test_meta_phase2k.py tests/test_meta_phase2k_postgres.py tests/test_meta_intelligence.py tests/test_meta_phase2.py tests/test_meta_capi_readiness.py -q --disable-warnings --maxfail=1
```

**146 passed**, 113.74 seconds. Covers separate immutable commercial acceptance, no exclusive claim, admin/CSRF/version/payload checks, current contract remaining blocked, expiry, changed material scope, withdrawal/revocation, original claim fencing, pre-HTTP revocation with zero requests, HTTP transport markers, financial/attribution invariance, first accepted/current-dataset LIVE receipt plus later operational review, prospective watermarks, backdated-payment rejection, latest authorization/revocation, no direct adapter bypass, future eligible purchase dispatch and no local replay. Missing local readiness defers only an unattempted prospective record without creating a provider attempt; fresh untouched records are prioritized over deferred rechecks.

The PostgreSQL cases demonstrate immutable risk/rollout evidence, repeated-read-only monitoring with UPDATE rejected, concurrent single claim, restart-safe approval persistence, full first accepted → operational review → prospective new purchase flow and zero repeat submission under concurrent later ticks. This is mocked acceptance, not real Meta acceptance.

An earlier broad functional run also passed **166 tests** across Phase 2K, worker, transport, readiness, customer permission and Phase 2I.1. Later added cases are included in the final checks above or the targeted new suite below.

## Broader PostgreSQL compatibility

With the same dedicated test URL:

```bash
python -m pytest tests/test_meta_phase2k_postgres.py tests/test_meta_intelligence_postgres.py tests/test_meta_capi_readiness_postgres.py tests/test_meta_customer_permission_postgres.py tests/test_meta_phase2i1_postgres.py -q --disable-warnings --maxfail=1
```

**14 passed**, 18.48 seconds at that revision; the subsequently added fourth Phase 2K PostgreSQL case is included in the final 146-test run. Includes actual existing diagnostic CLI subprocess, immutable evidence, customer permission/withdrawal, concurrent preparation/claiming and enforced PostgreSQL read-only output privacy. A final dedicated new PostgreSQL-file run also passed **4 tests**, 10.08 seconds.

## Financial and business workflow regression

```bash
python -m pytest tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_order_canonical_phone.py tests/test_inventory_adapter.py tests/test_inventory_phase3.py tests/test_shopify_draft_order_sync.py tests/test_shopify_payment_sync_phase4c.py tests/test_shopify_order_lifecycle.py tests/test_ad_flows.py tests/test_customer_questions.py tests/test_meta_phase2c.py tests/test_meta_ad_payments.py tests/test_meta_fx_period_consistency.py -q -rs --disable-warnings --maxfail=1
```

**305 passed, 2 skipped**, 118.41 seconds. Skips: existing Shopify draft concurrency test requiring a PostgreSQL-backed global fixture, and existing Shopify lifecycle PostgreSQL test without TEST_POSTGRESQL_URL in that invocation. These skipped cases are not claimed as run. No financial calculation, Shopify data-sharing configuration or business integration was changed.

The new mocked acceptance invariance test compares all persisted order fields, verified payment rows, frozen attribution columns and all financial/count/value/ROAS KPIs in both legacy and unified reports. Only technical accepted/attention counters differ. It also asserts one intent/attempt/receipt and exact risk-evidence linkage with exclusive ownership false.

## Existing workspace browser verification

```bash
python -m pytest tests/test_meta_phase2k_browser.py tests/test_meta_capi_readiness_browser.py tests/test_meta_customer_permission_browser.py -q --disable-warnings --maxfail=1
```

**14 passed**, 40.06 seconds. Actual existing readiness dialog records a separate risk review and remains first-party-contract blocked, with no submit request, JS errors or page overflow. Desktop 1440×1000 and Android-sized 390×844 Chromium viewports; existing H/H1 tests also cover tablet. Screenshots are synthetic fixtures, not physical Android or real customer evidence.

A subsequent new-safety + screenshot capture run passed **23 tests**, 28.73 seconds. A final targeted new-safety run passed **22 tests**, 23.00 seconds; later mode visibility/ordering checks are included in the final 146-test run. Old phase screenshots generated incidentally by regression tests are restored and not part of this PR.

## Static and limits

Python compilation of changed/new application/diagnostic modules, `node --check static/meta_capi_readiness.js`, and `git diff --check` passed. Existing application/SQLAlchemy deprecation warnings remain.

No production SQL, live Purchase, authenticated Meta/Shopify request, campaign change, environment mutation or physical device test was performed. Official documentation retrieval was public read-only HTTP. The original alleged Meta response remains unavailable for provenance verification. Meta purchase conversion value is not present in the current Insights publication and is shown as unavailable; no substitute value is fabricated. Actual API acceptance, native dataset reception and Ads Manager attribution/duplication effects remain unverified and are not implied by these tests.
