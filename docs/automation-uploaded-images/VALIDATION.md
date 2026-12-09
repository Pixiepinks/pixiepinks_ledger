# Validation — 9 December 2026

All uploads are synthetic PNG/JPEG files, all WhatsApp transports are mocked, all databases/storage are local test resources. No production configuration/data or real sends were used. Base main: `975a69a`.

## Actual results

**242 distinct test cases passed** across the recorded runs below. Overlapping focused rechecks are not added to this total. No migration was added or changed.

| Run | Actual outcome |
|---|---|
| Existing automation regressions plus new image tests, with the independently investigated migration fixture excluded | **144 passed, 1 deselected**, 197.96 s |
| Corrected migration fixture + image backend + desktop/Android editor tests | **14 passed**, 32.52 s |
| Existing question/payment browser regressions + image editor | **13 passed**, 62.08 s |
| PostgreSQL image concurrency + existing ad-flow PostgreSQL review | **3 passed**, 11.42 s; no skips |
| Final image backend/editor/drag-and-drop checks | **14 passed**, 34.41 s |
| Exact 10-image boundary and real Inbox retry control | **2 passed**, 10.64 s |
| Retained original/history fallback after delivery requires review | **1 passed**, 7.03 s |
| Dedicated bicycle, reusable voice/details/typed/checkout, delivery and ad-mapping UI regressions | **79 passed**, 47.52 s |
| Final safe numeric provider-diagnostic/redaction and partial-retry recheck | **3 passed**, 8.63 s (overlapping) |

The core union is 145 backend/automation cases (144 plus the separately passed migration test), 15 browser cases, and 3 PostgreSQL cases; the additional dedicated regression files contribute 79 further cases, for 242 total. The 11 image backend cases overlap the other focused rechecks. Browser coverage includes desktop 1440px, Android-sized 390px, upload/reorder/replace/remove/captions, saved reload, enlarged preview, drag-and-drop, administrator failure display and exact-run retry through the real route/CSRF checks. Chromium emulation is not physical Android acceptance.

## Commands

Use the project's test Python environment; this workspace used `/workspace/.venvs/pixiepinks-ledger/bin/python`.

```sh
python -m pytest tests/test_question_uploaded_images.py tests/test_customer_questions.py tests/test_customer_question_library.py tests/test_question_products.py tests/test_greasing_followup.py tests/test_question_payment_followup.py tests/test_ad_flows.py tests/test_ad_flows_review.py -q --disable-warnings -k 'not test_migration_defaults_off_and_preserves_conversation_and_runs'

python -m pytest tests/test_ad_flows.py::test_migration_defaults_off_and_preserves_conversation_and_runs tests/test_question_uploaded_images.py tests/test_question_uploaded_images_browser.py -q --disable-warnings --maxfail=1

python -m pytest tests/test_question_uploaded_images_browser.py tests/test_customer_question_ui.py tests/test_question_payment_ui.py -q --disable-warnings --maxfail=1

AD_FLOW_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55429/pixiepinks_test python -m pytest tests/test_question_uploaded_images_postgres.py tests/test_ad_flows_postgres_review.py -q --disable-warnings --maxfail=1

python -m pytest tests/test_question_uploaded_images.py tests/test_question_uploaded_images_browser.py -q --disable-warnings --maxfail=1

python -m pytest tests/test_question_uploaded_images.py::test_maximum_caption_refs_and_missing_persistent_file tests/test_question_uploaded_images_browser.py::test_inbox_failed_image_retry_has_exact_run_identity -q --disable-warnings --maxfail=1

python -m pytest tests/test_question_uploaded_images.py::test_save_reload_order_replace_reference_retention_and_auto_progression -q --disable-warnings

python -m pytest tests/test_bicycle_recommendation.py tests/test_reusable_product_flows.py tests/test_question_delivery_details.py tests/test_ad_flows_ui.py -q --disable-warnings --maxfail=1

python -m pytest tests/test_question_uploaded_images.py::test_partial_failure_only_safe_failed_image_retry -q --disable-warnings --maxfail=1
```

JavaScript syntax checks passed for `question_uploaded_images.js`, `customer_question_builder.js`, and `customer_questions.js`. Python compilation and `git diff --check` passed.

## Baseline migration-test correction

An initial regression run stopped at **128 passed, 1 failed**: `test_migration_defaults_off_and_preserves_conversation_and_runs` attempted to recreate SQLite `lifecycle_no_update`. The same failure was reproduced independently from a detached, untouched main checkout at `975a69a` (**1 failed**, 6.55 s).

That fixture starts with current model metadata and removes only revision 38's four ad-flow tables and conversation column. Upgrading its stamped revision 37 to the latest head therefore replays unrelated later immutable-trigger migrations over already-current tables. The test now restores **`20261110_38` twice**, which is the specific migration and idempotency behavior it asserts. Its preserved-data/default-off assertions remain unchanged. It passes after this test-only scope correction. Production migration files, application schema and migration behavior are unchanged. The earlier deselected case is covered by this separately successful check, not hidden or left failing.

## Reliability/security assertions

- Real isolated image validation rejects corrupt bytes, mismatched MIME and oversize; canonical references reject traversal; 10 images allowed, larger configurations rejected.
- Original bytes persist intact in private content-addressed files. Saved flow reload retains order/captions; draft duplication/removal does not delete another flow's references or change an already-pinned run.
- Intro precedes images; per-image order/captions and provider IDs/attachments are retained. Next question is blocked until all images are accepted and needs no customer response for progression.
- Media upload failure and explicit rejection allow only explicit failed-item retry; an earlier successful image is not replayed. Uncertain responses and crashed durable SENDING claims remain blocked.
- Closed customer-service windows produce no image sends. Existing ad triggers use the same worker and complete an image-only flow without separate execution logic.
- PostgreSQL config/run locks and unique ledger keys serialize multiple workers; each configured image sends once. Subsequent concurrent workers do not replay a crashed claim.
- Retry requires the exact latest run identity/version, authorization and CSRF; stale run identity is rejected. Actual Inbox retry UI succeeds without replaying a successful image.
- Unauthorized uploads/previews and writes without CSRF are rejected. Railway markers with no real persistent mount reject storage. Sent originals remain available to authorized history even when a delivery is marked for review.
- Existing bicycle/greasing, saved voice, product selection, typed question, checkout/payment and ad-flow regressions pass. No Shopify/CAPI/financial/FX configuration or calculations were changed.

## Infrastructure and remaining acceptance

PostgreSQL 17 was run on localhost in disposable isolated schemas. Because the system package helper was unavailable, official Debian packages were downloaded with their published package SHA-256 checks and extracted into a temporary user-owned directory; no system or production database was changed. Upload tests use private temporary directories. Browser requests are forwarded to the actual local FastAPI app/TestClient, not a display-only mock.

Real Railway mount/permissions, deployment persistence and physical Android behavior require normal operator acceptance after an approved deployment. No live API/storage probe, real WhatsApp send, production mutation, merge or deployment was performed. Uncertain-message reconciliation and reference-aware blob garbage collection are not introduced; see [operational limits and rollback](README.md).

## Changed files

- `customer_question_routes.py`
- `customer_questions.py`
- `docs/automation-uploaded-images/README.md`
- `docs/automation-uploaded-images/VALIDATION.md`
- `docs/automation-uploaded-images/screenshots/editor-1440.png`
- `docs/automation-uploaded-images/screenshots/editor-390.png`
- `docs/automation-uploaded-images/screenshots/preview-1440.png`
- `docs/automation-uploaded-images/screenshots/preview-390.png`
- `main.py`
- `question_flow_actions.py`
- `question_greasing_service.py`
- `question_uploaded_images.py`
- `static/customer_question_builder.js`
- `static/customer_questions.css`
- `static/customer_questions.js`
- `static/question_uploaded_images.js`
- `templates/customer_questions.html`
- `templates/whatsapp_inbox.html`
- `tests/test_ad_flows.py`
- `tests/test_question_uploaded_images.py`
- `tests/test_question_uploaded_images_browser.py`
- `tests/test_question_uploaded_images_postgres.py`
