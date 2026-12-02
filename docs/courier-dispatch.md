# Courier Dispatch & WhatsApp Utility Template Integration

> Locale correction: the approved API locale is `si_LK`. See [the hotfix runbook](courier-sinhala-locale-hotfix.md) for operator-confirmed production metadata, legacy-policy compatibility and fresh verification steps. The initial development results below describe PR #230, not an independent production verification.

## Scope and architecture

Built from main `ed137f2` on `feature/courier-dispatch-whatsapp-utility`. All newly introduced operational/sending/Shopify flags default OFF. No production setting, database, Meta subscription, webhook URL, live message or Shopify inventory/order/fulfillment mutation was changed during development.

The shared Courier Dispatch page is linked from order details, the fulfillment dashboard and the Inbox order panel. When a conversation has multiple orders, the Inbox action opens an explicit order chooser. It does not infer the intended order from the most recent purchase, customer name or phone match. An individual order and its products, recipient and selected fulfillment remain visible throughout review.

The service reuses existing SalesOrder/SalesFulfillment associations, sales action grants, conversation visibility/reply grants, verified-payment dispatch checks, fulfillment transitions, Meta Graph version/configuration, private media upload transport, Inbox attachments and delivery analytics. It never uses the local delivery recipient telephone as the WhatsApp purchaser's number. Direct order and reviewed customer identity conflicts block the action; no customer or loyalty associations are rewritten.

New persistent records:

| Table | Purpose |
|---|---|
| `courier_images` | Private oriented image bytes, checksum, dimensions, exact order and actor |
| `courier_slips` | Exact order/shipment/customer/conversation/recipient, tracking, revision and active attempt |
| `courier_sends` | Expiring reviewed snapshot, sender/WABA binding, staff approval intent, durable upload/send state, provider IDs and delivery evidence |
| `courier_policy` | Administrator-reviewed WABA/care number, version and last verification |
| `courier_events` | Append-only audit enforced by database triggers |

Images use private database BLOB storage, following existing private-audio storage conventions. The existing bounded Meta upload implementation supplies the provider media ID. No permanent public image URL is created. Both the courier image endpoint and Inbox attachment endpoint recheck authenticated order/conversation visibility. Image versions and prior notification snapshots remain accessible as historical evidence after tracking or image corrections.

## Staff operation

1. Open **Send Courier Slip** from the exact order, fulfillment or Inbox panel. With multiple orders, choose the exact reference and products first.
2. Select the relevant existing shipment, or explicitly create a separate slip without claiming a fulfillment association. Enter the actual tracking number and save. Saving never sends a message or changes dispatch/payment/inventory state.
3. Use **Take Photo** for native rear-camera capture where the browser supports it, or **Upload Image** for gallery/desktop files. Capture requires a saved slip. JPEG/PNG sources are supported, with a 12 MB input bound.
4. Enlarge the private preview and verify the printed tracking number, barcode and address are readable. Rotate clockwise/counterclockwise as needed, or replace/remove the image. No OCR or barcode-readability claim is made; retake blurred images.
5. Check actual fulfillment state. **Record actual dispatch** is a separate, explicitly confirmed action through existing fulfillment transitions and verified-payment controls. It never sends a WhatsApp message. A notification alone never marks an order dispatched.
6. Choose **Preview Message**. Review the actual photograph, order reference, tracking number, recipient and message method. Tick the explicit approval, then **Send Courier Slip** once.
7. Inspect submission and delivery separately. **SUBMITTED** means the API accepted a message; it is not a delivery/read claim. Check the original request after connection loss, refresh or restart. Never create a replacement notification to bypass an uncertain attempt.

Existing slips can be selected and sent later. A confirmed failure or deliberate resend requires the separate retry/resend checkbox, a reason and a new preview/approval. Another staff member's reviewed intent cannot be confirmed as if it were yours. Tracking corrections create audit evidence and invalidate old previews. The unique order/tracking constraint and historical-notification checks prevent recording another copy of the same parcel to bypass send protection.

## Messaging routing and safety

The authoritative latest inbound customer timestamp, with the existing inbound-history fallback for legacy rows, determines the service window. A normal image is allowed only inside the window. Closed-window messages use the exact approved Utility image template. The window, live staff permissions, order/customer association, recipient and settings are revalidated after upload and before the customer request.

If a window closes after preview, confirmation fails and requires a new Utility preview, including the charge warning. If Meta explicitly rejects a normal message with window error 131047, the next explicitly approved retry uses the Utility template even if the local clock still considers the window open. No unrestricted image/text fallback is attempted outside the window.

Both methods require live read-only verification of the configured phone-number ID and exact template WABA before sending. Closed-window preview uses the approved template body obtained by verification; a changed body requires fresh review. Provider review sample images/references are never used as customer content. The actual persisted CRM reference and tracking string populate the two body parameters, in order.

The template contract is pinned:

- `_order_dispatched_courier_slip_si` (leading underscore retained)
- ID `2235536914067313`, language `si_LK`, category `UTILITY`, API status `APPROVED`
- One IMAGE header; body placeholders `{{1}}`, `{{2}}` in that order
- Footer `PixiePinks Customer Care`
- One static URL button, `පාර්සලය Track කරන්න`
- `https://web.promptxpress.lk/PublicTracking/TrackingStatus`

No dynamic button component or invented tracking query parameter is supplied. The module supports Prompt Xpress only; a fulfillment already assigned to another courier is blocked. The legacy prepaid-dispatch helper has a different tracking URL and remains unchanged. Only this module's new notifications and separately approved local Shopify preparation use the new pinned URL.

### Durable state and reconciliation

`PREVIEWED → UPLOADING → SENDING → SUBMITTED / FAILED / UNKNOWN`

The review is actor-bound and expires after ten minutes. A locked slip and compare-and-set claim precede external work. Every confirmation of the same intent observes its original durable state. Competing previews cannot bypass the slip's active attempt. Successful submissions are recorded in the corresponding Inbox conversation, with an authenticated thumbnail/enlargement, order/tracking details, staff and Sri Lanka timestamps.

Upload failure is safe to explicitly retry because no customer message was attempted. Definitive provider rejection is FAILED. Timeout, 408, 429, 5xx, missing provider acknowledgement or interrupted persistence is never automatically retried. Interrupted UPLOADING/SENDING is displayed as requiring review, even if the final provider outcome could not be saved. Signed `biz_opaque_callback_data` evidence can reconcile an accepted but locally unrecorded attempt without resending.

Courier callbacks require the existing valid signature plus matching snapshotted sender phone-number ID, WABA and recipient. Generic status updates are bypassed for courier messages; their own handler enforces duplicate-safe, timestamp/rank-monotonic progression. A later `sent`/`failed` cannot overwrite delivered/read evidence. Other message handlers and Meta read semantics remain unchanged.

### Image handling

The JPEG/PNG decoder runs in a credential-free isolated subprocess, with CPU/memory/time/output bounds. EXIF orientation is applied, GPS/EXIF metadata is removed, quarter-turn rotation is supported, and a new private version is saved. No forced downscaling is performed. JPEG quality is reduced only from 95 to 90/85; if the image still cannot fit the current configured image limit, it is rejected for retake/cropping rather than silently made unreadable. The absolute provider cap is 5,000,000 bytes; a lower existing `WHATSAPP_OUTBOUND_IMAGE_MAX_BYTES` is honored at upload and send time. The input pixel guard is 40 million pixels; decoder limits can reject costly images earlier. A private anonymous temporary output file is size-bounded and closed after conversion.

The default retained-image budget is 200,000,000 bytes. Revisions count toward it; reaching the budget blocks new images. There is no automatic destructive retention cleanup. Review capacity/retention with the owner before high-volume use; never delete notification/audit history to free space.

## Permissions

| Operation | Required access |
|---|---|
| View order/slip/private image/history | Active authorized role, Sales Orders and Inbox sections, visible exact conversation/order |
| Create/upload/rotate/correct/preview/send/retry | Above plus existing `dispatch` and `fulfill_operate` action grants and conversation reply permission |
| Record actual dispatch | Above, fulfillment feature enabled, valid existing transition/version and verified-payment checks |
| Manage policy / run verification / view metrics | Administrator |
| Prepare Shopify tracking | Administrator, both separate Shopify gates, exact reviewed slip/fulfillment versions, explicit confirmation and existing preflight protections |

Read-only viewers see disabled mutation controls. Every check is repeated server-side. Customer names, numbers, images, raw upstream errors and credentials are not emitted in public diagnostics/logs. Published captures use synthetic records and a visibly invalid synthetic slip only.

## Meta verification result and activation blockers

**Live account/template compatibility is NOT established in this development environment.** No authorized production credentials or runtime connection were available, so provider responses were mocked. Production sending remains NO-GO until the read-only preflight succeeds and the owner approves a controlled first message.

The verifier reads the actual WABA name/ID, its phone-number directory and its template directory. It requires the configured phone-number ID and exact approved template to belong to the same WABA. Incomplete pagination, wrong IDs, missing permissions, unapproved status, incorrect header/body/button/footer or unsupported Graph fields fail closed. A name such as **Spiral Learning** is reported for owner review; names alone are never treated as proof that accounts are interchangeable. Confirm the numeric asset relationship and actual account ownership before approval. Do not change credentials or webhook URLs as an unreviewed workaround.

Run this in an authorized Railway Console only after migration, without exposing credentials:

```sh
cd /app
python -m scripts.validate_courier_readonly
# Optional explicit read-only Meta GETs; no database writes, uploads or messages:
python -m scripts.validate_courier_readonly --verify-meta
```

The script starts a PostgreSQL READ ONLY transaction, does not start the application, reports only configuration booleans/counts and safe verification evidence, and performs no provider request unless `--verify-meta` is requested. Missing migration/configuration yields an unavailable/blocked result, not an automatic fix. Keep tokens and raw customer payloads out of shared output.

## Approved deployment sequence

1. Review the draft PR, dependency change and migration; obtain separate deployment/migration approval and the normal database backup. Migration `20261201_65` follows `20261130_64`; it is additive, with no seeds or historical backfill.
2. Deploy through the existing approved release process, using `python -m alembic upgrade head`. Include `Pillow==13.0.0` from the normal requirements installation. There is no Windows/POS print-agent change.
3. Keep these defaults initially:

   ```text
   COURIER_DISPATCH_ENABLED=false
   COURIER_WHATSAPP_SEND_ENABLED=false
   COURIER_SHOPIFY_TRACKING_SYNC_ENABLED=false
   ```

   Optional capacity setting: `COURIER_IMAGE_STORAGE_MAX_BYTES=200000000`. Do not change unrelated production variables.
4. After explicit approval, enable only `COURIER_DISPATCH_ENABLED` for UI/local recording. Keep sending and Shopify OFF. Existing Sales Orders/fulfillment and staff grants must already be authorized; this module does not enable them.
5. In Courier Dispatch Settings, save the actual WABA ID and customer-care number. Template name/ID/language/company/button remain pinned to this approved contract. Saving is versioned, idempotent and audited; it does not change Railway variables, tokens or subscriptions.
6. Verify account, configured API phone and template through the admin action and/or optional read-only Console preflight. Existing token permissions must permit the required WABA reads and messaging. A configured `META_APP_SECRET` and working signed callbacks are required. Missing permissions or a Spiral Learning/PixiePinks ownership uncertainty is a blocker requiring owner review.
7. Complete real Android camera/gallery/orientation/readability acceptance with synthetic local evidence while sending remains OFF. Confirm decoder resource/capacity suitability on the deployed runtime.
8. Obtain explicit approval for the exact controlled recipient/order/image. Only then enable `COURIER_WHATSAPP_SEND_ENABLED` and manually confirm one message. Verify its Inbox entry and signed delivery/read progression; API acceptance alone is insufficient. Separately accept open-window and closed-window routing.
9. Approve daily use and staff grants only after acceptance. No step above was performed against production during implementation.

## Shopify preparation

New Shopify functionality is preparation-only and independently disabled. With separate authorization, an administrator can enable `COURIER_SHOPIFY_TRACKING_SYNC_ENABLED` alongside the existing `SHOPIFY_FULFILLMENT_SYNC_ENABLED`. Explicit **Prepare Shopify tracking** checks reviewed versions, rejects existing/unresolved operations and copies tracking into the local delivery detail through existing audited fulfillment controls. It creates the existing read-only preflight with `notifyCustomer=false`; it never executes a Shopify mutation. The pinned URL is retained despite the legacy helper's different URL.

Execution remains in the existing independently approved fulfillment UI, with its reconciliation/expiry/identity protections. An already-linked remote fulfillment is blocked for supervised review: the existing integration does not provide a safe tracking-update-only operation, and this feature does not invent a second fulfillment. Do not enable a flag to bypass that limitation. No payment/draft/order creation, inventory adjustment or automatic Shopify customer notification is introduced.

## Reporting

Courier Dispatch Settings includes administrator-only counts for actual dispatched orders/fulfillments, slips with images, private image versions, notification states, delivery/read/failure states, normal-image/Utility submissions and staff activity. The executive interface links to this reporting/settings section. Counts cover all retained records, not the executive dashboard's filtered revenue cohort. Read is a later delivery state; no messaging charge or courier tracking status is inferred. Customer profiles and order history expose tracking only for records the viewer is authorized to access.

## Rollback and incident handling

- To stop new customer requests, disable only `COURIER_WHATSAPP_SEND_ENABLED`; leave the operational feature available for private history and signed reconciliation. Keep the new Shopify gate OFF. Do not reset an in-flight/unknown attempt or click another Send to test recovery.
- Inspect the original notification ID and signed evidence. If a customer request might have reached Meta, retain UPLOADING/SENDING/UNKNOWN history and request supervisor/provider reconciliation. No automatic replay/recovery job exists. An accepted message cannot be recalled by disabling a flag.
- Whole-feature disable also hides courier data and stops courier callback handling; it does not erase records. Prefer stopping sending alone during investigation.
- Revert application behavior using a compatible code rollback that retains migration 65, its models and audit history. An older binary that cannot resolve revision 65 is not a safe blind rollback.
- In an empty disposable database only, `python -m alembic downgrade 20261130_64` removes the new tables. Downgrade refuses if any courier evidence/settings/audit exists. Preserve schema/data in production; do not bypass the guard or drop immutable audit triggers.
- Actual dispatch, verified payments and inventory remain intact after notification failure. Never cancel/recreate an order/fulfillment to recover a WhatsApp notification.

## Manual desktop / Android acceptance

- Verify all three entry points. With multiple orders, explicitly choose the correct order; check products/quantities and shipment association. Check an unassigned or read-only staff account cannot upload/send/edit.
- On a real Android browser, test rear-camera capture, camera cancellation and gallery fallback; use portrait EXIF images, both rotation directions, replace/remove and enlargement. Verify a real printed slip remains readable; automated viewport emulation does not validate camera hardware or barcode scanning.
- Save without sending, refresh and select the same saved record. Correct tracking and verify revision/audit history and old previews being rejected. Multiple shipments retain independent records.
- Test open/closed-window previews, real approved body/footer/static button, recipient and possible-charge warning. Expire a window between preview/upload/send and verify no unrestricted fallback.
- Under separate live approval, submit once, confirm the customer receives the actual intended image and verify sent/delivered/read callbacks separately. Test a known rejection and explicit retry, and verify uncertain outcomes remain blocked.
- Confirm failed notifications do not reverse actual dispatch or change payments/stock. Verify no Shopify mutation/notification occurs from normal courier use.
- Verify order/customer tracking visibility, history, staff attribution and Sri Lanka timestamps. Inspect reporting without treating submission as delivery or fabricating cost.

## Automated verification and known test-harness limitation

Retrieved run counts are in `courier-dispatch-results.json`; synthetic desktop/tablet/Android-size screenshots are indexed under `images/courier/README.md`. All mutation tests use mocked Meta/Shopify clients and disposable SQLite/PostgreSQL databases. No live message, upload, Shopify write or production migration was performed.

A legacy combined run of fulfillment and recipient suites fails because their global SQLite cleanup leaves old fulfillment allocations while reusing order/line IDs. The identical failure was reproduced on untouched main `ed137f2`. The unmodified recipient suite passes all 26 cases in its own fresh database; it is therefore run separately. The legacy fulfillment concurrency case is intentionally skipped on SQLite and was separately retrieved passing on disposable PostgreSQL. These observations are recorded transparently, not hidden by weakening product assertions or changing unrelated services.

### Retrieved final results

**443 distinct cases passed** across the committed JUnit reports, with no unresolved failed/error/skipped case. This consists of 371 existing cases (344 in the broad SQLite run, 26 recipient cases in a separate database, and the legacy concurrency case on PostgreSQL), plus 72 new courier cases. The new full courier run passed 70, with two later delivery/concurrency cases verified in focused reruns; repeated cases are counted once. Existing deprecation warnings remain visible in the retrieved summaries.

The final PostgreSQL race test also verifies that HTTP completion and a simultaneously arriving signed callback share one Inbox record. The webhook and HTTP paths lock the same notification before recording provider acceptance. A confirmed asynchronous window-expiry failure offers a new explicitly approved Utility preview, without replaying the original normal image. Transparent PNGs are composited on white before encoding to protect printed text visibility.

Verification commands (use disposable databases only; paths below match this development environment):

```sh
# All new courier cases, including PostgreSQL and Chromium:
TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test \
python -m pytest tests/test_courier.py tests/test_courier_browser.py -q

# Recipient tests need their own clean database because of the legacy fixture issue:
DATABASE_URL=sqlite:////tmp/courier-recipient-isolated.sqlite3 \
python -m pytest tests/test_order_recipient.py -q

# Existing regression group; run recipient tests separately as above:
DATABASE_URL=sqlite:////tmp/courier-regressions-final.sqlite3 \
TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test \
python -m pytest tests/test_crm_whatsapp_inbox.py tests/test_whatsapp_attachment_access.py tests/test_whatsapp_attachment_metadata.py tests/test_media_delivery_status.py tests/test_whatsapp_incoming_media.py tests/test_whatsapp_outbound_media.py tests/test_whatsapp_outbound_media_formats.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_sales_fulfillment_phase4d.py tests/test_prompt_xpress_delivery.py tests/test_prompt_xpress_delivery_ui.py tests/test_customer_lifecycle.py tests/test_customer_lifecycle_browser.py tests/test_pos_daily.py tests/test_pos_daily_postgres.py tests/test_inventory_phase3.py -q
```

The SQLite-skipped legacy concurrency case was run with `DATABASE_URL` pointing to a separate schema (`PGOPTIONS='-c search_path=courier_legacy_fulfillment_test'`) inside the disposable PostgreSQL database. Create/drop that schema through your local test operator, never a production database. The test is `tests/test_sales_fulfillment_phase4d.py::test_postgresql_concurrent_expired_preflight_replacement_creates_one_active_operation`.

### Changed-file map

- `courier_models.py`, migration 65 and `models.py`: additive private evidence, intent, policy and audit tables.
- `courier_service.py`, `courier_meta.py`, `courier_images.py`: authorization/identity, versioned review, durable claims, strict template/account contract, existing transport reuse, safe image conversion and callback reconciliation.
- `courier_routes.py`, `scripts/validate_courier_readonly.py`: authenticated page/API/operator diagnostics and separately gated Shopify preparation.
- `settings.py`, `requirements.txt`, `staff_access.py`: default-off flags, image capacity, pinned Pillow dependency and existing section mapping.
- `main.py`: router registration, courier-only signed status dispatch and private Inbox attachment retrieval; existing non-courier handlers remain in place.
- `templates/courier*.html`, `static/courier*.js`, `static/courier.css`: shared interface, explicit order chooser, admin configuration/reporting and order-history summary.
- Existing order/fulfillment/Inbox/customer lifecycle templates and two associated scripts: scoped entry points and authorized customer tracking visibility.
- Two new test modules, this runbook, result manifest/JUnit evidence, development preflight result and synthetic screenshots.

[Development preflight result](courier-development-preflight.json) explicitly records absent local Meta credentials and the resulting live-activation block. It is not a production account verification result.
