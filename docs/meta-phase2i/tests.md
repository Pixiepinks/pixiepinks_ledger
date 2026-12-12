# Phase 2I validation

Executed in the isolated `feature/meta-capi-phase2i` worktree based on main `64fd7ea26d256586b4e428f43248a426a766fc3d`. Python environment: `/workspace/.venvs/pixiepinks-ledger/bin/python`. External business transports were mocked; no production transactions or Meta acceptance are represented by these results. Runs overlap; do not add their counts as unique tests.

## Final functional and safety checks

```bash
python -m pytest tests/test_meta_phase2i.py tests/test_meta_phase2i_browser.py tests/test_meta_capi_readiness.py tests/test_meta_customer_permission.py -q --disable-warnings --maxfail=1
```

**61 passed**, 52.65 seconds. Covers actual signed synthetic inbound-to-canonical-order-to-verified-payment workflow, retained original attribution, current manual approval recognition, policy evidence replacement, supersession, canonical context mismatch, privacy-safe read-only explanations, truthful truncation and checklist unknown-age/conflicting-identity protection. Existing suites cover missing clicks, repeated purchases, seven-day age, refunds, withdrawal, expiry, frozen financial data, Shopify ownership, original event IDs/time, disabled sending, CSRF and stale previews. First-party payload is provisional, masked and omits unverified optional fields; this is not an official compatibility test.

## Attribution, reporting and commerce regression

```bash
python -m pytest tests/test_meta_intelligence.py tests/test_meta_phase2i.py tests/test_meta_phase2.py tests/test_meta_phase2a.py tests/test_meta_phase2b.py tests/test_meta_phase2c.py tests/test_meta_phase2f.py tests/test_meta_ad_payments.py tests/test_meta_fx_period_consistency.py tests/test_sales_pipeline.py tests/test_sales_pipeline_refinement.py tests/test_shopify_order_lifecycle.py -q --disable-warnings --maxfail=1
```

**210 passed, 7 skipped**, 140.54 seconds. Includes rate/server/unknown outcomes and legacy attempted retry fencing. Database-gated cases in this invocation were not executed against PostgreSQL; dedicated coverage below ran separately.

```bash
python -m pytest tests/test_ad_flows.py tests/test_customer_questions.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_inventory_adapter.py tests/test_inventory_phase3.py tests/test_shopify_draft_order_sync.py tests/test_shopify_payment_sync_phase4c.py -q --disable-warnings --maxfail=1
```

**235 passed, 1 skipped**, 70.69 seconds. WhatsApp automation, orders, inventory, Shopify draft and payment synchronization. The PostgreSQL-only draft concurrency case is skipped in its SQLite-backed fixture; this is a remaining test limitation, not a claim of coverage.

## PostgreSQL 17

Disposable local database, isolated test schemas; `TEST_POSTGRESQL_URL` was supplied only to test processes. No Railway database was contacted.

```bash
python -m pytest tests/test_meta_intelligence_postgres.py tests/test_meta_phase2_postgres.py tests/test_meta_phase2a_postgres.py tests/test_meta_phase2b_postgres.py tests/test_meta_phase2c_postgres.py tests/test_meta_capi_readiness_postgres.py tests/test_meta_customer_permission_postgres.py tests/test_meta_phase2i_postgres.py tests/test_shopify_order_lifecycle.py -q -rs --disable-warnings --maxfail=1
```

**30 passed**, 19.39 seconds. Includes actual CLI subprocess output, `REPEATABLE READ READ ONLY`, database rejection of attempted UPDATE, unchanged payment/evidence/attempt counts, immutable evidence, original purchase uniqueness, concurrent preparation and consent records, accepted/uncertain fences and Shopify lifecycle. There is no new live confirmation/transmission endpoint to exercise: the contract and controlled method remain unresolved.

An earlier targeted H/H1/2I PostgreSQL run also passed **5 tests**; superseded by this broader PostgreSQL run.

## Browser and static checks

Final browser command and result are recorded below after screenshot capture. Desktop viewport 1440 × 1000 and Android-sized Chromium viewport 390 × 844 use synthetic records and explicit no-transmission labels. Existing H/H1 browser suites also cover tablet widths. Assertions include disabled preparation, visible per-purchase checklist, sanitized explanations, no page overflow, no JavaScript errors and no submission requests.

`node --check static/meta_capi_readiness.js`, Python compilation of changed modules and `git diff --check` pass. Warnings are existing SQLAlchemy/application deprecations; no warnings were treated as proof of contract or live readiness.

```bash
python -m pytest tests/test_meta_phase2i_browser.py tests/test_meta_capi_readiness_browser.py tests/test_meta_customer_permission_browser.py -q --disable-warnings --maxfail=1
```

**14 passed**, 35.03 seconds. Final screenshots include the responsive stacked checklist, candidate categories and detailed blocker explanations. These screenshots supersede the earlier Phase 2I captures; pre-existing phase screenshot artifacts generated incidentally by regression tests were restored and are not part of this patch.
