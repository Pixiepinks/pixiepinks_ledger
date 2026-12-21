# Legacy saved bicycle flow compatibility

## Confirmed cause and correction

PR #271 enrolled only flows with standard preference-key patterns. The supplied production `Bicycles` structure has `product`, `boyage`, `girlage` and eight `sendboysize*` / `sendgirlsize*` leaves. Its product leaves qualify, but none of its preference keys were recognized. Independent duplicated key checks in older-answer mapping and cart dimensions would also have rejected or lost the legacy preferences after an enrollment-only fix.

Preference classification now has one shared entry point used by enrollment, original delivered-question receipts, retained answers, correction, active branch routing, age/gender/size navigation and cart dimensions. `boyage` and `girlage` are age keys; existing standard patterns remain supported.

`product` is not globally a gender key. It must be a buttons/list question in an explicitly bicycle-titled flow, have exactly two unambiguous boy/girl options, route each option to its matching age branch, and have complete age routes to eligible selectable/delivery-collecting product steps. English and common Sinhala boy/girl labels are recognized; ambiguous mixed labels and reversed, missing or unsupported routes are rejected. A genuine product *step* named `product` remains an ordinary product step. No question keys or saved definitions are renamed.

The production-key regression fixture uses the exact eleven supplied keys and synthetic Sinhala boy/girl and age labels. Tests use signed synthetic webhooks and mocked catalogue, WhatsApp and S3 transports, not production records.

## Read-only enrollment evidence

```sh
python -m scripts.validate_bicycle_shopping_readonly
```

The diagnostic retains PostgreSQL repeatable-read READ ONLY enforcement and zero API requests/writes. `enrollment.flows` lists only non-archived saved-flow IDs, structural eligibility, preference/product counts, reason codes and whether any shopping flag enables new enrollment. It never prints flow titles, question text, answer labels, child details or customer identifiers.

For the supplied qualifying structure expect one gender question, two age questions, eight product steps and an empty rejection list. Identify the relevant saved-flow ID rather than assuming a fixed ID or eligible-flow total. `eligible` describes structure; `enrollment_enabled` additionally checks the shopping flags. Other existing master-flow, permission and run-start guards still apply. A schema failure is reported separately.

Rejection codes distinguish:

- `NOT_BICYCLE_FLOW`, `NO_RECOGNIZED_PREFERENCES`, `NO_PRODUCT_STEPS`, `UNSUPPORTED_PRODUCT_STEP`.
- `LEGACY_GENDER_REQUIRES_BICYCLE_FLOW`.
- `LEGACY_GENDER_REQUIRES_TWO_OPTIONS_AND_ROUTES`.
- `LEGACY_GENDER_OPTIONS_NOT_BOY_GIRL` (also covers ambiguous or repeated gender options).
- `LEGACY_GENDER_ROUTE_NOT_MATCHING_AGE`.
- `LEGACY_AGE_ROUTES_INCOMPLETE`.
- `LEGACY_AGE_ROUTE_NOT_ELIGIBLE_PRODUCT`.

More than one structural problem may be reported. This check does not enroll old runs or prove live provider delivery.

## Deployment and operator acceptance

1. Merge/deploy only after normal review, using the same reviewed release for the web/question worker processes. This patch adds **no migration**; the schema head remains `20261222_75`. No historical enrollment or backfill is included.
2. Preserve current production flags, invoice/archive credentials and settings. The three shopping flags are already enabled according to the administrator; this patch does not toggle them or enable any invoice automation.
3. Run the diagnostic above. Confirm the intended saved flow is structurally eligible and enrollment enabled. If it is rejected, inspect its actual saved options/routes against the reason; do not rename keys or weaken identity/token checks.
4. Use a supervised **new run** on the existing reviewed `Bicycles` flow. Old pre-patch runs are intentionally not enrolled or automatically restarted. Do not restart a staff-taken-over or confirmed checkout without reviewed staff action.
5. Select Boy and over 11, then select age 4 from the earlier delivered age question. It should change the recommendation group, not add a product. Repeat the identical answer: no duplicate batch should appear.
6. Add an explicitly selected bicycle with greasing, switch to Girl, choose another age and add a second bicycle without greasing. Check child labels, quantities, product sizes, prices and total. Visit history: cached product cards must not be sent again.
7. Check one shared delivery address with separate original purchaser/local recipient. Pause or take over: automation must remain stopped until authorized resume. Old or unrelated product controls must not add products.
8. Where existing invoice automation is already separately approved, confirm one combined PI is archived, sent once, followed by the existing payment voice and administrator-selected bank-image behavior. Do not enable those flags or record a fake verified payment merely for this hotfix acceptance.
9. Rerun the diagnostic: a new cart and recommendation groups should now be counted. Do not expect the prior zero-count history to be backfilled.

The signed webhook, original token/provider context, timestamp, active cart capability, duplicate webhook, concurrency, staff takeover and uncertain-send protections are unchanged.

## Rollback

Pause/review affected shopping runs and in-flight/uncertain claims before reverting application code. An operator may disarm the existing shopping flags under the normal incident procedure; this development task does not change them. Preserve all migration-75 state, original definitions, cart history, issued PDFs, orders and verified payments. Do not resume a newly enrolled legacy-key cart on older code that cannot interpret its preferences, replay uncertain sends, or reconstruct it as an implicit single-bicycle order. Use reviewed staff recovery.

## Actual validation

**Broader affected regression: 509 passed, no skips; 38112 warnings; 339.55 seconds.** Commands and focused results follow. The broader regression suite covers standard-key and unrelated flow compatibility, original reply protections, delivery, payment, invoices/archive, PostgreSQL migration/read-only/concurrency and ad-flow guards. No live WhatsApp/Shopify/storage acceptance or production database inspection is claimed.

Validation uses the repository virtualenv and a disposable local PostgreSQL database. The Cloud runtime injects an unavailable AWS profile; `env -u` removes it **only in mocked test processes**, whose storage keys/transports are synthetic. It does not change application or production configuration.

```sh
export AD_FLOW_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55439/pixiepinks_test
export TEST_POSTGRESQL_URL="$AD_FLOW_TEST_DATABASE_URL"
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE python -m pytest -q \
  tests/test_bicycle_shopping.py tests/test_bicycle_shopping_postgres.py \
  tests/test_customer_questions.py tests/test_question_products.py \
  tests/test_product_choice_list.py tests/test_greasing_followup.py \
  tests/test_question_delivery_details.py tests/test_bicycle_flow_reliability.py \
  tests/test_question_payment_followup.py tests/test_question_payment_review.py \
  tests/test_bicycle_recommendation.py tests/test_crm_invoices.py \
  tests/test_crm_invoice_phase2.py tests/test_crm_invoice_postgres.py \
  tests/test_ad_flows.py tests/test_whatsapp_referrals.py \
  tests/test_media_archive_outbound.py tests/test_railway_media_archive.py \
  tests/test_reusable_product_flows.py --disable-warnings -rs
```

Final legacy-specific checks:

```sh
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE python -m pytest -q \
  tests/test_bicycle_shopping.py tests/test_bicycle_shopping_postgres.py \
  -k legacy --disable-warnings -rs
# 9 passed, 39 deselected, no skips; 2410 warnings; 18.00 seconds.
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE python -m pytest -q \
  tests/test_bicycle_shopping_postgres.py --disable-warnings -rs
# 4 passed, no skips; 106 warnings; 7.74 seconds.
```

Unrelated reusable workflows with all three shopping flags enabled **only in the test process**: **10 passed, no skips; 962 warnings; 18.14 seconds**. Command:

```sh
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
  BICYCLE_FLOW_SMART_BROWSING_ENABLED=true \
  BICYCLE_FLOW_ANSWER_CORRECTION_ENABLED=true \
  BICYCLE_FLOW_MULTI_CART_ENABLED=true \
  python -m pytest -q tests/test_reusable_product_flows.py --disable-warnings -rs
```

These suites overlap; do not add the counts as unique tests. Python compilation and `git diff --check` pass. Existing test-stack warnings remain. No UI code changed, so no new browser/screenshot acceptance is claimed for this compatibility patch; PR #271's desktop/Android staff UI artifacts remain available.
