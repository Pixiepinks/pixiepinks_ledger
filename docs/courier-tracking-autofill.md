# Courier shipment auto-fill

## Change and safety

Previously the order context omitted `SalesDeliveryDetail` and the page reset shipment/tracking on every refresh. The page now uses a read-only exact-order projection. Explicit eligible fulfillment wins; exactly one eligible fulfillment is selected automatically; multiple eligible fulfillments require staff choice; none retains a separate slip. No newest-shipment heuristic or customer/phone-based shipment inference is used.

Eligible means an existing shipment not CANCELLED or RETURNED with either no courier recorded or a normalized Prompt Xpress / Prompt Express courier name. Other couriers remain visible but cannot be selected for this Prompt Xpress workflow. Missing delivery details permit manual tracking. Shopify fulfillment IDs and sync status are projected without calling Shopify.

A single saved slip for the selected shipment loads automatically. Multiple saved slips require a selection or explicit **New slip**. Slip and fulfillment tracking conflicts show both values and require a fresh checkbox confirmation. Neither source is automatically rewritten. The saved source URL is displayed; the outbound tracking URL remains the approved fixed URL `https://web.promptxpress.lk/PublicTracking/TrackingStatus`.

Tracking is never generated. Read requests do not create slips/images/audits or change statuses. Authorized mutation and recipient checks remain enforced. Shipment version plus a SHA-256 fingerprint binds delivery details, tracking, company, status, ownership and Shopify association to the staff review. Linked save/image/preview actions require this review; sending checks it before claiming and again after media upload. A stale or older prepared linked preview must be replaced with a fresh review. Historical notification and audit records are not rewritten. No schema migration is required (existing courier migration `20261201_65`).

The approved template name, ID and `si_LK` locale, strict live verification, service-window routing, private image validation/storage, duplicate-send protections, signed callbacks and explicit dispatch/Shopify preflight controls remain unchanged. No payment Flow work is included.

## Staff workflow

1. Open the exact order. Review the auto-selected shipment indicator, or choose explicitly if multiple exist.
2. Review retrieved courier/tracking and the loaded saved slip. Resolve any discrepancy explicitly; manual edits affect only the saved slip when Save is pressed.
3. Capture/select a photo before or after entering tracking. The photo is retained in browser memory and previewed locally until **Save slip & photo**. No upload happens on selection.
4. Save once. A failed upload retains the local photo so Save can retry against the already created slip. Refresh history preserves local edits/photos and does not send anything. Switching shipments retains independent in-memory drafts.
5. Preview, verify recipient/image/tracking and explicitly approve sending. Normal-image preview shows the actual caption without template-only footer/button. Utility preview keeps the approved template footer/button. Android actions remain outside the scrollable preview body; tap the image to enlarge through the private authenticated endpoint.

Local drafts/photos are intentionally **not persisted** to localStorage, IndexedDB or a server before Save. A full browser reload, navigation away or tab closure loses unsaved local data. Save before leaving. A concurrently edited saved slip blocks stale saving until the latest saved slip is explicitly selected. If tracking changes during upload, the upload may exist privately at Meta but the customer notification is blocked; check original status before a fresh reviewed retry.

## Deployment (requires separate approval)

- Deploy the reviewed commit through the existing release process; **no migrations, Railway variable edits or feature-flag changes** are needed. Keep existing production flags unchanged.
- Serve the versioned `courier.js?v=autofill-1` and CSS with the matching template. Staff must reload existing courier tabs: older clients lack mandatory linked-shipment review data and fail closed.
- Use the existing read-only courier validator. Open a known order and confirm the exact shipment/tracking without pressing Save/Dispatch/Shopify/Send during the read-only check.
- Separately authorize any real save, camera or customer-message acceptance. No live Meta/Shopify requests were needed for automated acceptance.

## Rollback

Redeploy the prior application commit and matching static assets. No database downgrade or data deletion is required. Keep all saved slips, images, send outcomes and immutable audit events. Do not retry UPLOADING/SENDING/UNKNOWN outcomes; recover/check the original notification. Prepared linked previews from either code version should be discarded and freshly reviewed after an upgrade/rollback. No production records, settings or flags should be edited as part of rollback.

## Manual acceptance after approved deployment

- Desktop/tablet/Android: single shipment auto-selects, multiple require selection, explicit fulfillment URL wins, and cross-order IDs fail.
- Confirm actual locally stored tracking and Shopify association, missing tracking entry, and independent drafts across shipment switching.
- Open an order with one saved image and one with multiple slips; verify conflict review and no source overwrite.
- On a real Android camera, select/capture before Save, refresh history, save and inspect legibility. Emulator tests cannot validate camera hardware or print/photo quality.
- Compare normal-image and Utility previews with their eventual received messages only under separate sending authorization. Check recipient and signed delivery status; never retry uncertain sends automatically.

Automated results and synthetic screenshots are recorded in the PR and the verification section below.

## Retrieved automated verification — 2 December 2026

**391 distinct test cases passed; no unresolved failures or skips.** Counts are deduplicated from the actual JUnit results in [the verification manifest](courier-tracking-autofill-verification.json).

| Run | Result |
| --- | --- |
| Existing courier, locale, browser plus new API/UI tests | 110 passed |
| Final new API/UI suite, including three extra stale-record checks | 29 passed (26 overlap the preceding run) |
| Existing Inbox/attachments/media, orders, fulfillment/Shopify preparation, Prompt Xpress, inventory, lifecycle and PostgreSQL recipient migration suites | 191 passed, 1 PostgreSQL-only skip |
| Recipient identity and delivery regressions, separate fresh database | 42 passed |
| Payments, excess payments and mocked Shopify payment sync | 44 passed |
| Previously skipped fulfillment concurrency case, isolated PostgreSQL schema | 1 passed |

The courier suite includes PostgreSQL concurrent send claiming, HTTP/webhook reconciliation, enforced read-only projection and migration upgrade/downgrade/history retention tests. No new migration was added. The PostgreSQL-only skip above was retrieved as a passing result in its separate run. Existing deprecation warnings remain; they did not fail tests. `node --check`, Python compilation and `git diff --check` succeeded.

Reproduce with the project virtualenv and a **disposable local** `TEST_POSTGRESQL_URL`; the PostgreSQL fixture rejects non-localhost/non-test database URLs:

```bash
python -m pytest tests/test_courier.py tests/test_courier_locale.py tests/test_courier_browser.py tests/test_courier_autofill.py tests/test_courier_autofill_browser.py -q
```

Run order-recipient tests with their own fresh SQLite `DATABASE_URL`: the existing fulfillment fixture leaves allocations whose reused SQLite IDs otherwise contaminate recipient fixtures. No production code was changed for that pre-existing test isolation issue. Run the PostgreSQL-only fulfillment case with a separate disposable schema and PostgreSQL `DATABASE_URL`.

Synthetic captures (Chromium viewport emulation, not real device/camera acceptance):

- [Desktop shipment and tracking](images/courier-autofill/1366-autofill.png)
- [Tablet shipment and tracking](images/courier-autofill/768-autofill.png)
- [Android shipment and tracking](images/courier-autofill/412-autofill.png)
- [Android locally retained photo](images/courier-autofill/412-local-photo.png)
- [Android tracking conflict](images/courier-autofill/412-tracking-conflict.png)
- [Android normal-image preview](images/courier-autofill/412-normal-preview.png)
- [Android Utility preview](images/courier-autofill/412-utility-preview.png)
- [Desktop multiple shipments](images/courier-autofill/1366-multiple-shipments.png)

No merge, deployment, production migration, configuration edits, live WhatsApp sends or live Shopify mutations were performed. Physical Android camera acceptance remains outstanding after an approved deployment.
