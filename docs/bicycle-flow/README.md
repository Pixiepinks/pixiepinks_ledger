# Bicycle Sales Flow — Contact Reliability

Branch: `feature/bicycle-flow-contact-reliability`. Base: latest main `f3599cbf309628375e49b8c019931a22e1cec847` (PR #267). Existing migration head: **20261215_73**. **No migration is needed**: existing question-run `answers` JSON stores the additive contact, feature snapshot, editing, attempt and assistance state. Existing order recipient columns are reused.

## Confirmed root causes

Source inspection and synthetic regressions reproduce the incident without reading production customer records:

1. `question_delivery_details.valid_text` validates the **whole phone message** against a single-number regex. Newlines, commas and labels fail; it has no tokenizer or numbering-plan validation. Its E.164 branch accepts digit lengths rather than checking country allocations.
2. Name validation uses length plus “contains a letter.” The Sinhala emergency-contact instruction is therefore accepted as a name. Address normalization also collapses line breaks.
3. The review-stage Edit Details transition replaces the collected-details dictionary with a fresh name stage. Accepted contacts, address and city are lost.
4. Confirm Order trusts retained fields and immediately queues payment or completes the request, without checking current product availability, the quote or contact validity again.
5. Payment review maps the collected recipient name into `customer_name`, while putting the delivery primary number into legacy `alternative_phone`. Dedicated local recipient phone fields already exist, but this old automated-flow mapping did not use them explicitly.
6. Existing mapped-flow staff takeover stops the run. The enhanced flow now pauses with collected fields retained; legacy and customer opt-out behavior remain unchanged.

The product recommendation, quantity-one checkout, configured product price, greasing charge, free delivery and payment safeguards are reused. No bicycle prices or service fees were added to application logic.

## Behavior

The offline parser uses the existing pinned `phonenumberslite` dependency to identify, validate, normalize and deduplicate contacts. It accepts local Sri Lankan `0`/`94`, E.164 and `00` international prefixes, spaces, hyphens, parentheses, newline/comma separation and Sinhala/Tamil/English labels. It never joins multiple numbers, infers an international country from an ambiguous national number, or treats an explicit price/order/address number as a telephone. Invalid mixed input identifies recognized valid numbers and explains the correction required.

Two local delivery mobiles are proposed as primary and secondary and require an explicit **Use these numbers** response. A foreign/landline contact requires a purpose decision before it is saved separately. Three or more numbers require purpose-labelled input, retaining every original number. For example:

```text
Primary: 0771234567
Secondary: 0712345678
Purchaser: +447911123456
Other: +971501234567
```

Every supplied number must be accounted for exactly once; another reachable primary may be added explicitly. Other contacts are retained and shown instead of silently dropped. A duplicate primary/secondary is corrected, not silently accepted.

Delivery phones and additional contacts are normalized as E.164 in the retained flow. The original inbound conversation identity is never changed. The existing sales-order service retains its established digits-only canonical WhatsApp representation; this is separate from the new normalized delivery contacts. Purchaser display name comes from the existing WhatsApp profile where available; it is not a verified customer registration. No customer lookup/merge/registration is added. Staff association decisions remain explicit.

The existing courier/order recipient service requires **Sri Lankan mobiles** for primary/secondary delivery. Valid foreign and fixed-line numbers are recognized as such, retained for another stated purpose, and accompanied by a request for the required local mobile. They are not misreported as malformed telephone numbers.

Edit Details opens an eight-row native WhatsApp list: recipient name, address, city, primary phone, secondary phone, purchaser WhatsApp contact, greasing, and return to summary. The purchaser option edits an **additional contact**, never the conversation identity. One-field edits preserve other accepted fields and return to review. Changing an address can offer a different city for explicit confirmation. Changing greasing recalculates from the pinned service configuration and selected price; it does not replay the service voice or reselect products.

Names support Unicode scripts, initials, apostrophes, hyphens and normal Sinhala/Tamil joiners. Accidental leading punctuation is removed. Obvious phone/address/instruction/conversation responses are rejected. Uncertain name syntax is proposed back to the customer for confirmation. Message text never becomes an instruction to an AI service.

Addresses retain line breaks. A recognized explicit final city name may be suggested, including Sinhala/Tamil aliases; the customer must confirm or replace it. Unknown locations are asked normally and never inferred. The initial conservative suggestion list covers Colombo, Gampaha, Kandy, Galle, Matara, Jaffna, Negombo and Kurunegala. This is not geocoding or postal verification.

After three invalid replies for a field, one durable assistance message is queued and the run pauses. Collected details remain available in the existing staff Customer Questions panel. The owner receives an existing permission-checked staff notification (or existing shared-Inbox recipients when unassigned); normal preferences and push configuration still apply. Authorized staff review and use the existing Resume control to re-ask the specific field. Uncertain/SENDING outcomes are not automatically replayed. Staff takeover pauses enhanced sessions; mapped ad flows also require Return to AI before their existing guard permits Resume. Customer Stop/opt-out continues to stop the flow.

Confirm Order validates the recipient fields, required city, local contacts, original purchaser identity, selected product/variant, fixed quantity-one checkout, finite amounts, configured greasing decision, correct total and **current** locally permitted Shopify catalogue read. A field issue routes to that field; a changed/unavailable product or quote pauses for staff review. No payment is queued first. Preparation later repeats existing catalogue/payment checks. Durable send claims, signed webhook receipt deduplication, rotating prompt tokens, context checks and PostgreSQL row locks prevent duplicate advancement or repeated instructions.

Long reviews and contact proposals are retained in full: when over the interactive 1024-character body limit, a separately claimed text message precedes a separately claimed confirmation prompt. It never truncates the saved address to make a button payload fit.

## Before / after (synthetic examples)

| Customer action | Before | After |
| --- | --- | --- |
| `0771234567, 0712345678` | Both valid numbers rejected by whole-string regex | Show `+94771234567` / `+94712345678` and ask to confirm primary/secondary |
| `0771234567, WhatsApp +44 7911 123456` | Invalid-number loop | Ask whose other contact it is, show the proposed roles, retain purchaser contact separately and request any missing local contact |
| Sinhala emergency-contact instruction in name step | Stored as name | Ask for recipient name only; after three invalid replies, pause and request staff assistance |
| Edit recipient name | Entire collection restarts | Edit that name and return to the same quote/address/contacts |
| Multiline address ending in Gampaha | Flattened and city asked again | Preserve lines, suggest Gampaha and require confirmation |
| Same confirmation repeated | Relies on engine transition without fresh field validation | Revalidate once, keep existing deduplication/claims, and queue payment only after success |

The synthetic checkout tests use product LKR 45,000 plus the fixture's configured service LKR 1,800 = LKR 46,800. These are **test values**, not production constants.

## Feature flags and session compatibility

All four flags default to `false`:

| Flag | Behavior when pinned on a new bicycle checkout |
| --- | --- |
| `BICYCLE_FLOW_SMART_CONTACT_ENABLED` | Country-aware multiple-number parsing and role/assignment confirmation |
| `BICYCLE_FLOW_FIELD_EDIT_ENABLED` | Field list and individual edits |
| `BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED` | Separate purchaser metadata and explicit local recipient order mapping |
| `BICYCLE_FLOW_VALIDATION_ENABLED` | Name/address/city checks, suggestions and final current-quote validation |

Flags are independent, but enable all four together for the complete reviewed behavior. They are snapshotted when delivery collection begins, on the existing greasing checkout or a selected bicycle product checkout. Unrelated reusable product checkouts retain their behavior. Existing in-progress collection without this snapshot stays legacy; enabling flags does not reinterpret an answer to an already-sent prompt or retroactively edit an existing order.

Turning off a capability needed by an enrolled collection pauses its next transition/send. Resume requires its pinned capabilities to be re-enabled. Already-confirmed payment processing retains existing safeguards; these contact flags are not a new payment kill switch.

## Deployment and read-only validation

1. Review and merge the draft through the normal GitHub process. Deploy with all four flags false/unset. There is no schema migration beyond the already deployed head **20261215_73**.
2. Run on Railway:

   ```sh
   python -m scripts.validate_bicycle_flow_readonly
   python -m scripts.validate_bicycle_flow_readonly --details
   ```

   The script requires PostgreSQL, explicitly uses `REPEATABLE READ` / `READ ONLY`, sets a statement timeout, prints migration/flags, legacy/enrolled counts, stages and assistance/disabled-feature counts, then rolls back. Optional details contain only run/conversation IDs, status, stage and feature metadata. No names, phones, addresses, messages, secrets, click identifiers or product/payment data are printed. It imports no application startup, performs no external requests and makes no database writes. Failure is reported as unavailable, not as successful verification.
3. After acceptance, administrators may enable the four flags for new bicycle checkouts. Keep Customer Question Automation, ad-flow mapping, staff access, reply-window and existing service/payment configuration under their existing controls.
4. Review one new customer path with an overseas purchaser and local delivery recipient. Confirm numbers/roles, edit a field, check the quote and recipient mapping, and use the existing staff order/payment review. Do not repair the incident customer's order automatically.
5. Staff still complete district/postcode where existing courier/Shopify shipping checks require them. This upgrade does not infer districts or bypass shipping readiness.

No production settings, orders, customer associations, payments, inventory, Shopify assets, live messages, media-archive flags or history flags were changed during development.

## Rollback

Disable the four flags to prevent new enrollment. Before deploying old application code, use the read-only detail report and existing staff Pause control to pause enrolled QUEUED/WAITING sessions. Let in-flight sends settle; review SENDING/UNCERTAIN claims through existing controls and keep them blocked or explicitly stop the run. Ensure no enrolled QUEUED/SENDING work remains; do not let old code interpret enhanced contact/menu stages. Keep their JSON answers and history. Staff can complete an order through existing reviewed tools, or re-enable the new code/capabilities and explicitly Resume. Do not delete/reset answers or change a customer's existing order as a rollback.

If payment instructions must also stop, use the existing per-flow Pause or Customer Question Automation master control; contact flags do not undo a confirmation already accepted. Claims in SENDING/UNCERTAIN always require staff review and are never automatically replayed. Legacy sessions and customer opt-outs retain existing behavior. Prefer retaining the new code until enhanced payment/slip reviews finish: old automated payment-review code expects the former buyer-name mapping and can safely reject a new separated order. Do not weaken matching to work around that rejection; use the reviewed new code or existing authorized manual order/payment tools.

## Screenshots and limitations

Synthetic records only: [desktop before](screenshots/before-1440.png), [desktop after](screenshots/after-1440.png), [mobile before](screenshots/before-390.png), [mobile after](screenshots/after-390.png). These show the actual staff Inbox/Customer Questions panel. Native customer WhatsApp button/list rendering is validated through its payload/state behavior and has not been tested by sending a live message or on a physical phone.

Numbering-plan validity is not proof of ownership or reachability. The existing courier mobile requirement remains. City suggestions are intentionally limited and always reviewed. The automated path retains existing quantity-one checkout; no new quantity or recommendation UI is introduced. Catalogue outages/changed prices pause for staff instead of changing the quote or sending payment instructions. Existing legacy sessions are not automatically upgraded. Production read-only diagnostics and real WhatsApp acceptance are administrator-run after review/deployment.

## Test results

Recorded below from actual local disposable runs. All WhatsApp/Shopify/media transports are mocked; PostgreSQL uses unique schemas in a localhost-only disposable database.

| Run | Actual result |
| --- | --- |
| New contact/flow, browser and PostgreSQL tests (three new modules) | **71 passed**, 4145 warnings, 36.86s |
| Existing recommendations, collection, greasing, reusable flows, payments, staff/browser controls, recipient, media archive and complete history (20 modules) | **346 passed**, 30226 warnings, 309.43s |
| PostgreSQL new concurrent confirmation plus existing ad-flow and recipient compatibility | **4 passed**, 96 warnings, 7.05s (the concurrent scenario is also covered in the new-suite total) |
| Standalone Railway diagnostic and read-only/concurrent PostgreSQL tests | **2 passed**, 43 warnings, 5.04s (included in the new-suite coverage) |
| Python compilation, JavaScript syntax and diff whitespace | Passed |

Feature/PostgreSQL command (disposable localhost database only):

```sh
AD_FLOW_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55439/pixiepinks_test \
  python -m pytest -q tests/test_bicycle_flow_reliability.py \
  tests/test_bicycle_flow_browser.py tests/test_bicycle_flow_postgres.py --disable-warnings
```

Existing PostgreSQL compatibility command:

```sh
TEST_POSTGRESQL_URL=postgresql+psycopg2://agent@127.0.0.1:55439/pixiepinks_test \
AD_FLOW_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55439/pixiepinks_test \
  python -m pytest -q tests/test_bicycle_flow_postgres.py \
  tests/test_ad_flows_postgres_review.py tests/test_order_recipient_postgres.py --disable-warnings
```

The existing suite needs installed repository dependencies (`boto3==1.38.46` is already pinned) and a **fresh disposable SQLite file per invocation**. One existing recipient fixture does not remove its synthetic POS customer binding between invocations; reusing a prior test database causes an unrelated unique-binding collision. The Cloud's unavailable AWS profile must also be excluded from the stubbed S3 test process. This is local test isolation, not a production setting change. A repeatable equivalent of the successful clean run is:

```sh
BICYCLE_TEST_FILE="$(mktemp -t bicycle-regressions-XXXXXX.db)"
env -u AWS_PROFILE -u AWS_DEFAULT_PROFILE AWS_EC2_METADATA_DISABLED=true \
  DATABASE_URL="sqlite:///${BICYCLE_TEST_FILE}" python -m pytest -q \
  tests/test_bicycle_recommendation.py tests/test_question_delivery_details.py \
  tests/test_customer_nearest_city.py tests/test_greasing_followup.py \
  tests/test_reusable_product_flows.py tests/test_question_payment_followup.py \
  tests/test_question_payment_review.py tests/test_customer_question_ui.py \
  tests/test_question_payment_review_ui.py tests/test_ad_flows.py tests/test_ad_flows_review.py \
  tests/test_customer_questions.py tests/test_sales_order_delivery_location.py \
  tests/test_order_recipient.py tests/test_product_choice_list.py \
  tests/test_media_archive.py tests/test_media_archive_outbound.py \
  tests/test_conversation_history.py tests/test_conversation_history_browser.py \
  tests/test_staff_notifications.py --disable-warnings
```

No unrelated fixture/application code was changed to hide these environment/repeat-run issues. Warnings include framework, datetime and SQLAlchemy deprecations. The final clean runs above have no failures.
