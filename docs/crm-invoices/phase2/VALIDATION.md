# Phase 2 validation

All commands below ran on local synthetic SQLite databases or isolated schemas in the explicitly configured localhost `pixiepinks_test` PostgreSQL database. Catalogue, WhatsApp and S3 transport operations were controlled fixtures/mocks; no production service was mutated or sent a message.

## Final invoice-specific run

```sh
python -m pytest -q \
  tests/test_crm_invoices.py \
  tests/test_crm_invoice_phase2.py \
  tests/test_crm_invoice_browser.py \
  tests/test_crm_invoice_postgres.py \
  --disable-warnings -rs
```

**40 passed, no skips, 3635 warnings, 68.18 seconds.** The PostgreSQL cases were enabled using the local `AD_FLOW_TEST_DATABASE_URL`; `TEST_POSTGRESQL_URL` also pointed only at that disposable local database. This final run includes the last recovery authorization, resumed-payment and staged-integrity checks.

Coverage includes:

- Unpaid and partial PI, fully verified INV eligibility/preview/manual send, idempotency and preserved canonical associations.
- Whole/fractional quantity formatting, suppressed `Default Title`, long order references/descriptions, multiple products, English/Sinhala/Tamil and repeated table headers on multipage A4 PDFs.
- Actual existing catalogue resolver fed controlled selected-variant/product-main response fixtures; bounded image handling and immutable image/PDF snapshots.
- Actual signed SDK request construction and existing AES-GCM envelope with an in-memory S3 wire transport; encrypted upload/readback, SHA-256/size integrity, authenticated download, separate read/write credentials and prefix rejection.
- Retained failed upload/manual requeue, interrupted verified upload recovery with no second PUT, two PostgreSQL workers claiming only one upload and one final invoice under concurrent requests.
- Real PostgreSQL migration 73 → 74, repeated upgrade, immutable UPDATE rejection, rollback retention and sequence preservation. There is no Phase 2 migration.
- PostgreSQL diagnostic reports inside an actual server-enforced READ ONLY transaction; a test savepoint proves a write is rejected. Normal diagnostic code performs only reads and no external requests. Private bank/account details are absent from output.
- Complete customer confirmation → PI → verified archive → accepted PDF → payment voice → bank image sequence, including explicit image replacement enabled/disabled.
- Render failures and reasoned revision recovery, staff takeover, missing automation owner, uncertain-send non-replay, restart after acceptance with no second submission, and release followed by the existing authorized resume/payment voice path.
- Conversation-owner/administrator recovery permissions: shared reply access alone is rejected. Settings/bank controls, CSRF, stale proofs and source/bank changes around media upload remain protected.
- Real headless Chromium at 1440px and Android-sized 390px: invoice workspace, backend settings save/refresh, idempotent Generate PI, retained Inbox entry and actual reviewed release action. No horizontal page overflow. Screenshots are in `screenshots/` and contain synthetic customer details only.

## Broader affected regression run

```sh
python -m pytest -q \
  tests/test_crm_invoices.py tests/test_crm_invoice_phase2.py \
  tests/test_crm_invoice_browser.py tests/test_crm_invoice_postgres.py \
  tests/test_bicycle_flow_reliability.py tests/test_question_payment_followup.py \
  tests/test_question_payment_review.py tests/test_question_delivery_details.py \
  tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py \
  tests/test_order_recipient.py tests/test_whatsapp_outbound_media.py \
  tests/test_media_archive_outbound.py tests/test_media_archive.py \
  tests/test_railway_media_archive.py --disable-warnings -rs
```

**277 passed, no skips, 20916 warnings, 205.11 seconds.** Both PostgreSQL environment variables targeted the disposable local database, so the earlier outbound-media PostgreSQL skips were exercised. This run preceded the final small recovery/integrity additions, which are covered by the final 40-test run above. These runs overlap; their totals should not be added as unique test counts.

Python compilation, JavaScript syntax checks and `git diff --check` also passed. Existing approved design, logo, settings defaults, schema models and migration 74 are unchanged by Phase 2.

## PDF and operational evidence

Generated review PDFs: unpaid PI (one page), partial PI (one page), fully paid INV (one page) and long multi-product/Unicode PI (five pages with repeated product headers). The unpaid and paid samples were rasterized and visually inspected for the revised metadata, totals and payment wording. Their product images are honestly marked unavailable; controlled fixtures separately verify embedded image bytes and actual variant/main selection rules.

The supplied approved design PDF remains byte-identical, SHA-256:

```text
9bec7092fb7dd15105f0094ff71e1b13f5804111470a582dacc74d631c98f0b6
```

The tests report many warnings in the existing stack; this is not a warning-free result. No full repository-wide regression run is claimed. Real Railway IAM/lifecycle policy, live encrypted bucket acceptance and real customer delivery still require operator acceptance. Android coverage uses Chromium with a 390px viewport, not a physical Android device. Outside-window approved document-template integration remains blocked and is not claimed complete.

## Payment reminder compatibility

```sh
python -m pytest -q tests/test_payment_reminder_frontend_access.py \
  tests/test_payment_reminder_inbox_template.py --disable-warnings -rs
```

With the dedicated localhost PostgreSQL fixture enabled: **19 passed, no skips, 1077 warnings, 27.21 seconds**. Generated refreshes of pre-existing payment-reminder screenshots were discarded; only invoice Phase 2 screenshots belong in this PR. Payment reminder source/configuration remains unchanged.
