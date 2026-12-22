# Bicycle recommendation dispatch reliability

## Investigation and scope

Branch: `fix/bicycle-shopping-product-dispatch-reliability`. Base: latest main `ba59460`, containing merged PR #272. Production's supplied examples show successful enrollment/corrections/routing followed by a product claim becoming UNCERTAIN and the remaining batch/navigation being cancelled.

Source inspection reproduced two conflations in the shopping dispatcher:

1. It committed SENDING before catalogue lookup, then ran lookup, availability validation, image transmission, snapshot construction and history commit inside one catch-all exception handler. Every failure became UNCERTAIN, even when no image request had occurred.
2. It required the shared image sender to return SENT. Both confirmed FAILED and UNKNOWN outcomes raised the same exception, losing the existing distinction. The shared sender also used FAILED for local unsafe-image/configuration checks as well as definite provider rejection.

The established `question_product_service.py` already skips definitively unavailable/unsafe/oversized cards and distinguishes FAILED from UNCERTAIN. This patch reuses its catalogue, availability, image, caption and snapshot rules for shopping, without changing the legacy dispatcher's behavior. It also validates price/history fields before crossing the image-send boundary.

The supplied historical states do **not** establish which individual exception or remote response occurred. Those claims cannot safely be reclassified retrospectively; no historical session or claim is repaired, reset, enrolled or replayed by this patch. New classified evidence is required for future failures.

## Outcome rules

| Known condition | Durable result | Customer flow |
| --- | --- | --- |
| Product missing, ID mismatch, unpublished/unavailable or out of stock | SKIPPED / AVAILABILITY / PRODUCT_UNAVAILABLE | Continue remaining cards |
| Invalid or untrusted resolved image URL, credentials/invalid port in image URL | SKIPPED / IMAGE / INVALID_IMAGE | Continue; no image request |
| Invalid product/price fields or oversized caption | SKIPPED / PRODUCT_DATA / INVALID_PRODUCT_DATA or CAPTION_TOO_LONG | Continue; no image request |
| Catalogue request/authentication/system error | FAILED / CATALOGUE / CATALOGUE_UNAVAILABLE | Pause, retain cart, cancel remaining queued work |
| Flow/window/permission/configuration or automatic authorization blocked | FAILED / GUARD | Pause; do not skip a systemic failure |
| Definite provider 4xx rejection (except 408/429), including 401/403 | FAILED / PROVIDER | Pause; cancel remainder; no automatic retry |
| HTTP 408/429/5xx, transport timeout/error, missing accepted message ID | UNCERTAIN / PROVIDER | Halt; no automatic replay |
| History/commit failure after possible acceptance | UNCERTAIN / HISTORY | Halt; no automatic replay |
| Lost acknowledgement after a successful durable SENT/SKIPPED/FAILED commit | Retain the committed result | Never repeat the claim |
| Worker restart with an unresolved SENDING claim | SENDING remains unresolved | No automatic requeue or replay |

The shared `send_whatsapp_image(..., return_reason=True)` adds a fixed reason code to its result for the shopping caller. Existing boolean, message-ID and two-value `return_outcome=True` contracts remain unchanged. A reasonless legacy adapter returning FAILED is conservatively recorded as PROVIDER_REJECTED_OR_BLOCKED and paused, rather than assumed safe to skip. No raw provider payload, error message, URL, telephone number or credential is copied into failure metadata.

Rate-limit/server responses retain the existing conservative UNKNOWN classification. This hotfix does not infer whether Meta accepted an event before producing an error, add retries, or label an uncertain transmission as a definite rejection.

## Accepted cards and empty groups

Only verified cards with an accepted provider ID and durable history enter a recommendation group's selectable snapshot. Skipped and rejected cards never enter it. New NAV/PRODUCT_CHOICES controls also prune cards whose matching history is absent or marked failed; if that removes all choices, the same pending control becomes a NAV instead of failing or looping. The existing context/token/version/consumption checks still protect old controls. Product selection and checkout retain authoritative catalogue/stock/price revalidation.

An empty group displays a localized Sinhala/Tamil/English message and existing navigation/staff controls, without a Select action. Cached empty groups are retained: identical answers/history visits do not repeatedly send or retry the same failed batch. Browsing or skipped cards never add a cart line.

Confirmed checkout snapshots, issued invoices, payments, numbering, delivery separation, staff stop/pause/takeover and uncertainty reconciliation remain unchanged. In-flight preference corrections are applied after a definitively skipped card using the existing guarded correction mechanism; genuine uncertain outcomes remain halted.

## Sanitized evidence

Failures are recorded in the existing shopping message JSON as fixed `failure.stage` and `failure.reason` values, with SHOP_SEND_SKIPPED / SHOP_SEND_FAILED / SHOP_SEND_UNCERTAIN audit events. No schema migration is needed; SKIPPED fits the existing string state column.

```sh
python -m scripts.validate_bicycle_shopping_readonly
```

The PostgreSQL repeatable-read READ ONLY diagnostic now includes:

- `dispatch_failure_categories`: counts keyed by `STATE:STAGE:REASON` from fixed whitelists.
- `unclassified_dispatch_failures`: older/unknown failure records without recognized metadata, counted without exposing their contents.
- Existing send-state, eligibility, flag, cart and recommendation counts.

SENDING claims remain visible in send-state counts; their outcome is not inferred from age. The command makes zero database writes/external requests. It never prints product selections, names, phone numbers, message contents, URLs, tokens, credentials or raw error/provider data. Standard image sender logs retain only HTTP status or exception type for correlation.

## Deployment and operator checks

1. Review/merge/deploy through the normal process, keeping web/question workers on the same release. **No migration** is added; schema head remains `20261222_75`.
2. Preserve all current production variables, three shopping flags, invoice/archive settings, private-storage permissions and historical recovery/backfill settings. This patch does not activate or reconfigure any feature.
3. Run the read-only diagnostic above. Existing historical UNCERTAIN/SENDING claims must remain unchanged; they may appear as unclassified failures.
4. For separately authorized acceptance, use a new supervised bicycle conversation. Check corrected ages/gender routing, valid cards followed by navigation, selected-cart child details and current total. A known unavailable catalogue product should be omitted while other valid cards remain selectable. Do not deliberately induce a live timeout, invalid configuration or duplicate transmission.
5. Compare new sanitized categories/audit records with fixed HTTP-status logs when a real failure occurs. A catalogue/system/authorization failure must pause. A provider timeout/uncertain result must halt and must not generate an automatic retry after worker restart.
6. An empty group should offer other browsing choices/staff assistance and should not repeat the batch on an identical answer. Existing carts/invoices must remain intact.
7. Historical failed runs require their existing reviewed staff reconciliation; do not clear SENDING/UNCERTAIN claims, restart them to replay a card, or alter payment/invoice records to test this release.

## Rollback

Pause/review affected shopping runs and in-flight outcomes under existing staff controls, then revert the application commit through normal deployment review. Preserve all outbox rows (including SKIPPED and failure JSON), cart/correction history, invoice objects, orders and verified payments. Do not reset a claim to QUEUED or bulk replay recommendation batches. The prior release lacks the improved classification and may again halt on a single invalid card; prefer staff assistance for unresolved sessions. No database downgrade or historical cleanup is required.

## Validation and limits

Focused acceptance uses synthetic ten-product batches, signed webhooks, mocked Shopify/WhatsApp/S3 transports and disposable localhost PostgreSQL schemas. It includes unavailable products first/middle/last; invalid images; malformed price/caption; explicit provider rejection/auth/configuration failure; transport timeouts; empty batches; age correction and duplicate replies; unchanged carts; worker restart; lost history writes/commit acknowledgements; combined encrypted PI/archive/payment voice and final-invoice safeguards; and read-only diagnostic redaction.

**Broader regression: 602 passed, 2 initially skipped; 44530 warnings; 401.02 seconds.** Both skipped PostgreSQL authorization-lock checks were then executed successfully: **2 passed, 25 deselected, no skips; 48 warnings; 5.58 seconds**. The separate `AUTO_PRODUCTS_TEST_DATABASE_URL` variable was required by that fixture. Commands and remaining focused results follow. No live provider send, production database change, historical recovery, deployment or configuration change was performed. No claim is made that the exact underlying Meta error in the supplied historical runs has been reconstructed.

### Actual focused results

- Cart/dispatch/PostgreSQL acceptance: **78 passed, no skips; 13398 warnings; 85.45 seconds**.
- Final expanded dispatch boundaries: **37 passed, no skips; 5740 warnings; 42.88 seconds**. This adds explicit out-of-stock/unpublished positions, malformed image URLs and the exact legacy girls-branch example to the earlier acceptance collection. Application code is unchanged between these runs.

Commands (repository virtualenv; `AD_FLOW_TEST_DATABASE_URL` is a disposable localhost `pixiepinks_test` database):

```sh
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
  python -m pytest -q tests/test_bicycle_shopping_dispatch.py \
  tests/test_bicycle_shopping.py tests/test_bicycle_shopping_postgres.py \
  --disable-warnings -rs --maxfail=1

env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
  python -m pytest -q tests/test_bicycle_shopping_dispatch.py \
  --disable-warnings -rs
```

Only the unavailable injected Cloud AWS profile is unset within test processes; the archive tests use synthetic keys, actual SDK/encryption/integrity paths and mocked transports. No production configuration is altered. Suites overlap and their counts must not be summed as unique tests. Existing test-stack warnings remain.

### Broader regression command

```sh
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
  python -m pytest -q \
  tests/test_bicycle_shopping_dispatch.py tests/test_bicycle_shopping.py \
  tests/test_bicycle_shopping_postgres.py tests/test_customer_questions.py \
  tests/test_question_products.py tests/test_product_choice_list.py \
  tests/test_greasing_followup.py tests/test_question_delivery_details.py \
  tests/test_bicycle_flow_reliability.py tests/test_question_payment_followup.py \
  tests/test_question_payment_review.py tests/test_bicycle_recommendation.py \
  tests/test_crm_invoices.py tests/test_crm_invoice_phase2.py \
  tests/test_crm_invoice_postgres.py tests/test_ad_flows.py \
  tests/test_whatsapp_referrals.py tests/test_media_archive_outbound.py \
  tests/test_railway_media_archive.py tests/test_reusable_product_flows.py \
  tests/test_shopify_collection_sends.py tests/test_global_ai_control.py \
  --disable-warnings -rs
```

The initial broader run set `AD_FLOW_TEST_DATABASE_URL` and `TEST_POSTGRESQL_URL` only to the isolated local test database. Its two optional authorization-lock checks also require `AUTO_PRODUCTS_TEST_DATABASE_URL`; both were subsequently run against that same disposable database: The existing collection suite includes actual 390px Chromium browser regression checks; it does not send live messages. Python compilation and `git diff --check` pass. No new staff UI or native-device acceptance is claimed.

```sh
AUTO_PRODUCTS_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55439/pixiepinks_test \
  env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
  python -m pytest -q tests/test_global_ai_control.py \
  -k postgresql --disable-warnings -rs
```

No required check remains unexecuted. The broader collection preceded the final expanded stock/unpublished/legacy-girl test cases; the final 37-test boundary run covers those additions using the same application code. Counts across runs overlap.
