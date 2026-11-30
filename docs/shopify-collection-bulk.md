# Shopify collection bulk selection and sending

## Change and architecture

The old selection cap of 20 was coupled to collection sending. This change separates the staff selection maximum (200 by default), serial worker processing quantum (20), and explicit large-send threshold (20). It extends the existing collection preview, signed review token, durable manual-send children and leased background queue. It does not add a second sender or change individual product sending.

Shopify is read only. Preview follows collection product cursors, including collections above 200 products. Cards render 25 per page while selection spans the full eligible result set. A bounded catalog read must finish within the existing 30-second deadline; more than 5,000 products or an incomplete variant result fails explicitly. There is no partial catalog silently presented as complete. The existing variant-read limit remains 50 per product.

The selection engine maintains one available variant per product independently of page/filter/sort. Price filtering/ranking uses that variant's selling price in exact decimal cents. Ties follow original collection order, then product ID. Search covers title and available variant SKUs/barcodes. Quick actions replace selection; quantity changes alone do nothing. All Matching respects filters, Entire Collection ignores them. Limit errors leave the prior selection intact. Selection order is the send order; sorting the display does not reorder an existing selection.

Confirmation shows the reviewed customer name/number, collection, image-message count, estimated serial chunks and messaging restrictions. Above the configured threshold (never higher than 20), a separate checkbox is mandatory. Neither preview nor selection sends messages.

Preparation atomically saves the parent, every selected child and the background job under an actor/conversation-bound idempotency key. The reviewed token binds current limits and recipient. Repeating the same request recovers its original batch. A browser session remembers an ambiguous preparation key and checks the saved batch before allowing a new selection. Queued work is durable across refresh/logout/restart; unsent selection drafts survive modal closure in the current page only.

Each worker claim rechecks staff access, conversation ownership/reply permission, customer-service window, collection membership, availability, selected variant and reviewed product snapshot including price. A changed price/product is skipped for fresh review. The reviewed recipient phone is frozen and rechecked; a changed number pauses pending work. Requests are serial, with at least the existing 1.1-second pacing and no unrestricted provider parallelism. Subsequent processing cycles continue automatically. The chunk count is a logical estimate, not a Meta batch API or delivery-time guarantee. Changing worker configuration affects later worker cycles; the confirmation retains the reviewed planned size.

Progress distinguishes provider acceptance from delivery/read webhooks. A provider-accepted item with a later delivery failure is not a safe automatic retry. Only definitively FAILED children can be reset using Retry Failed, followed by explicit Resume. UNKNOWN, interrupted VERIFYING/PROCESSING, and conservative transport uncertainty (including 429/5xx) remain blocked for review. No automatic replay is introduced. Existing FIFO and lease/concurrency protection remains in force.

Cancel Remaining records actor/time and cancels only QUEUED children. A verification-stage child is stopped before a provider call when cancellation is observed. An already submitted request may finish: its accepted/failed/unknown outcome is retained. An uncertain outcome keeps the job BLOCKED even after cancellation. Canceled selections cannot be resumed or reset through Retry Failed. Close — Continue Sending only closes the modal. Persistent progress is available in both desktop conversation navigation and mobile chat.

## Administrator configuration

In Inbox → Products → Send Shopify Collection, expand Administrator collection settings. Only administrators can read/change these settings. Save is explicit and audited; opening settings has no write side effect.

| Setting | Default | Allowed |
|---|---:|---|
| Maximum selected products | 200 | 1–1,000 |
| Serial processing size | 20 | 1–20 |
| Explicit large-send threshold | 20 | 1–20, no greater than maximum |

The threshold cannot be raised above 20 because larger selections always require explicit approval. Configuration uses optimistic version checking, row locking, idempotency and immutable audit records. Missing configuration reads safe defaults without seeding a row. After changing limits, refresh the collection preview. Previously queued approved work is retained; reducing a limit does not erase or truncate it.

## Migration and approved deployment

Migration `20261130_64`, following `20261129_63`, adds `collection_send_policy` and `collection_send_policy_audits`, with immutable audit triggers. It does not backfill or alter product, customer, order, message, inventory, loyalty or existing queue records.

1. Review and approve the draft PR and deployment separately. Take the normal database backup and inspect pending collection jobs before release.
2. Deploy the reviewed commit with existing configuration unchanged, running the normal migration step `python -m alembic upgrade head` through the project's approved release process. Do not run it against production during development.
3. Verify revision `20261130_64`, authenticated Inbox loading, policy defaults and worker health. No new Railway variable, Shopify write permission or automatic-print configuration is needed.
4. Perform the manual acceptance below with an explicitly approved recipient before operational sends. Real WhatsApp sending was not used in automated tests.

## Staff operation

Choose the correct conversation, open Products → Send Shopify Collection, select and preview the collection. Inspect available variants and prices. Use filters, sorting or a quick action; review the live counts across all pages. Choose Send selected products, verify recipient and message count, explicitly approve a large selection, then confirm once. Close the modal to continue CRM work and inspect Product sends for progress. A paused job needs its restriction resolved and Resume. Retry Failed does not send immediately. For an unconfirmed outcome, retain the original batch reference and request operator review; do not create an identical replacement selection to bypass the block.

## Rollback and incidents

Pause active collection jobs and inspect in-flight requests before a rollback; closing the modal does not pause the worker. Preserve all parent/child states, idempotency keys, leases and uncertain history. Do not delete or reset UNKNOWN/PROCESSING/VERIFYING records. Cancellation does not recall messages already submitted.

Prefer a compatible code revert that retains migration 64, its models and audit history, and understands expanded selections/cancellation. Do not blindly run an older binary that cannot resolve revision 64 or handle new queue states. Keep workers stopped or safely paused until compatible code is ready. Never revert configuration by deleting audit records; save an audited administrator change instead.

In a disposable database only, before any policy audit exists, `python -m alembic downgrade 20261129_63` removes the two new tables. Downgrade deliberately refuses when audit history exists; retain schema/history and use a compatible code rollback. PostgreSQL upgrade/empty downgrade/re-upgrade, read-only reads, immutable audits and concurrent updates are covered by tests. No production migration or rollback was executed.

## Manual acceptance checklist

- Desktop and real Android: open collections with 1/20/21/52/100/200 and above 200 products, verify all counts, thumbnails, available variants and limit warnings.
- Check All Matching versus Entire Collection, every quantity preset/custom, highest/lowest with equal prices and different variants, invert, search/SKU/barcode and price range. Confirm quantity-only edits do nothing and selections persist across pages/sorts/closure.
- Confirm the actual recipient, phone, selected product count, outgoing count and serial chunk estimate; >20 requires the checkbox. Cancel confirmation and verify no job/message.
- With separate live-send approval, queue a small selection to an approved recipient. Verify message order, current content, provider acceptance and eventual delivery/read separately. Then accept a larger selection and automatic continuation as operationally appropriate.
- Close/reload, sign out/in as the same staff member and restart a non-production worker: inspect the same durable job. Another account must not control it. Remove reply permission or expire the window and verify safe pause.
- In staging, change stock/price after preview; confirm skip/review. Exercise definite failure/Retry Failed/Resume and uncertainty blocking without resending accepted items.
- Cancel before send, during verification and during a request; only unsent products cancel and uncertain outcomes remain reviewable.
- Confirm administrator configuration/version conflict, ordinary staff rejection, immutable audit, mobile progress and other Inbox/individual-product workflows.

## Verification artifacts and limitations

See `test-results/collection-bulk.json` for retrieved automated counts and the PR for the exact commit. Synthetic Chromium screenshots are under `images/collection-bulk/`, covering 1920, 1366, 768, 412 and 360 pixel widths plus administrator settings. These are browser emulations, not physical Android validation or actual WhatsApp delivery acceptance.

Catalog membership is deliberately re-read before every product send, preserving the existing safety contract. Large collections therefore increase Shopify read traffic and can hit the bounded read deadline or upstream throttling; those failures require safe review/retry rather than unverified sending. Raising the maximum does not remove these safeguards. The persistent activity list retains the existing limit of 50 nonterminal jobs per staff member. No live Shopify mutation, real WhatsApp message, production database change, Railway setting change, merge or deployment was performed.

### Retrieved test results

190 distinct tests passed, zero failed/errors/skips, after merging case identities across the final runs. The broad retained/new run passed 181 cases; the additional final backend run passed 36 (including eight added policy boundary/token cases), final responsive run passed 7 after the thumbnail-grid correction, and delivery-failure separation passed 1. Repeated cases are counted once. Existing collection/background, question/product sends, Inbox, manual unread, collaboration, reply queue/context and compact list suites were included. Existing deprecation warnings remain; no warning suppression was added to product code.

Reproduce in an isolated test environment (replace the URL with your disposable local PostgreSQL database):

```sh
export TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test
python -m pytest tests/test_collection_bulk.py tests/test_collection_bulk_browser.py tests/test_shopify_collection_sends.py tests/test_background_collection_sends.py tests/test_question_product_collections.py tests/test_question_products.py tests/test_crm_whatsapp_inbox.py tests/test_manual_unread.py tests/test_inbox_collaboration.py tests/test_inbox_reply_queue.py tests/test_whatsapp_reply_context.py tests/test_compact_whatsapp_list.py -q
node --check static/collection_selection.js
node --check static/shopify_collections.js
```

Chromium and Node are required for browser/selection tests. PostgreSQL cases must run rather than be treated as passed when skipped. Test hardware/transports are mocked; do not point these tests at production.

Changed code: catalog reading (`shopify_collection_service.py`), authenticated preview/prepare/status/control endpoints (`shopify_collection_routes.py`), durable queue and policy models (`collection_send_queue.py`), policy validation (`collection_send_policy.py`), additive migration 64, selection engine and collection UI JavaScript/CSS, and the existing Inbox collection template. Three test files, this runbook, results manifest and screenshot artifacts complete the delivery.
