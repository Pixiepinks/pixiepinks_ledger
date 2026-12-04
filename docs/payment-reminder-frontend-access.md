# PR #240 — Payment Reminder front-end access

## History and scope

Continue the existing branch `feature/payment-reminder-frontend-access` and draft PR #240; no separate PR, rebase, squash or force push. These original five commits are preserved unchanged:

- `2f79b0b8ab722d121fe543e09aafc411b97091b0`
- `fca76bd53473f8a9763293ab69b754015601edab`
- `8abe5d783013b1a92b16b525fb2219fbc9acf87e`
- `37d804ab6c776362e3ceedc898bfb04d7f4a7f9a`
- `1e9a7866c4bf88bf3481d27a43238e4865fdadac`

The continuation fixes access/identity refresh gaps and adds verification/artifacts. No migration, permission grant, production variable, Meta setting, provider request, Shopify mutation or live send is involved. Existing migration remains `20261203_67`. All databases/orders/customers in automated checks are disposable synthetic fixtures.

## Four access points

| Access point | Result |
| --- | --- |
| Main sidebar | Payment Reminders is visible to users with existing `payment_reminder.view` **and** companion WhatsApp Inbox permission, independent of sending flags |
| Sales Pipeline header | Permanent Payment Reminders link remains visible with those grants; it does not depend on a selected lead, permission evidence, policy enablement or Meta verification |
| WhatsApp Inbox | Payment Reminder is next to Create Order on desktop; on Android-sized screens both controls are adjacent in the existing `+` Message actions sheet. Resizing restores the same controls to their desktop locations |
| Pipeline Lead Details | Individual Review Payment Reminder shortcut resolves the explicitly selected opportunity, rather than the most recent order/customer by name/phone |

Context links stay visible but have no href and are aria-disabled while loading, unavailable, ambiguous or identity-conflicted. No selection is guessed to make a button active. Mobile action-sheet handling supports anchors and does not dismiss the sheet for a disabled shortcut. Changed assets have cache identifiers updated.

## Review access and sending remain separate

The read-only context API requires the existing active-user/view/Inbox grants and existing owner/team/conversation visibility scope. It accepts only positive exact conversation/opportunity/order IDs. A conversation uses its existing selected-opportunity pointer. An order requires one exact canonical opportunity association. Explicit combinations must agree; no query means an error, not a guess from the first available row. Canonical identity conflicts or wrong order/conversation associations fail closed. Unique database constraints continue to prevent duplicate current pointers/order associations.

`review_available` can be true when customer utility permission/commitment, a draft/reference, a Payment stage or sending configuration is incomplete. The API returns exact registered customer/opportunity/conversation/linked-order IDs and existing exclusion reasons. Missing links stay null; this does not associate an unlinked order automatically. An explicitly opened opportunity can be reviewed outside Payment Pending while the ordinary workspace list retains its existing default stage filter.

`eligible` still includes all sending readiness gates in addition to business eligibility. Review access grants **no** prepare/send/bulk/retry capability and bypasses no write gate. Evidence editing, previews, policy verification/expiry, explicit approval, cooldown, duplicate protection, dispatch-time checks, recipient identity and financial safeguards remain authoritative on the server. Flags OFF allow inspection only; no flag must be enabled merely to make navigation visible. No new staff access is assigned by this PR.

## Freshness and stale-selection protection

The context script clears old href/identity state immediately, aborts obsolete requests, checks a monotonically increasing request generation and verifies that returned context IDs still match the current selector. It reacts to initial selection, switching/clearing a chat, same-customer data updates, selected-opportunity/status/customer updates and completed order saves. A slower old response cannot replace the new customer or re-enable an obsolete shortcut.

Canonical Inbox order creation/editing, shared order entry and delivery-detail save publish a local `sales-order-saved` notification **only after success**. Other already-open same-origin tabs receive an invalidation marker via `localStorage`; it contains a random marker, not customer/order/message data. Each tab refetches its own authorised current context rather than trusting IDs from another tab. Pageshow, focus and returning visibility also refresh, covering normal navigation/back-cache and storage-unavailable cases.

The existing canonical save-and-navigate/reload behaviour is intentionally retained. This PR does not redesign order entry into an inline editor. An already-open Inbox can refresh in place when a draft is saved elsewhere; the saving tab navigates as before. The two-tab Chromium test performs a real synthetic canonical draft save and proves that the receiving Inbox gets the exact new order while retaining its URL and an in-memory sentinel, demonstrating no reload. A real canonical draft-edit test verifies the emitted success notification and preserved save navigation. Direct same-page invalidation and storage events also have browser assertions.

Opening a **different** opportunity deep link resets the previous selected IDs/filters, cached preview, preview identity and approval checkbox. A previous customer's prepared batch is not silently restored into the new selection. Matching unchanged context may retain its existing reviewed preview, subject to all server version/verification checks.

## Findings corrected during continuation

The starting commits moved the Inbox button into the composer but not into the mobile action sheet. The context script cached by conversation ID, missed selection clearing/order-save changes and could expose a new context before the old Lead Details display finished loading. The API exposed reviewable ineligible rows but still hid review behind sending flags/prepare/send/configuration gates. These are corrected as described above. The cached preview issue was found during the stale-selection review and is covered by a separate browser case.

The only broad-suite failure was an existing assertion pinned to the previous CRM CSS cache version. It was updated to the new required version, then the affected Inbox/editor/browser suites were rerun. Initial local PostgreSQL startup and test-fixture constraint/multi-tab-runner issues were resolved before retrieving final passing checks; no production schema guard was weakened.

## Deployment and rollback

1. Review PR #240, the retrieved results and eight synthetic screenshots. Deploy only with separate authorisation. No migration/dependency is needed; retain `20261203_67`.
2. Preserve every existing production variable and staff grant. Do not enable Payment Reminder sending/bulk/auto-status flags for front-end access. This continuation does not change their defaults or any Meta settings.
3. Check each access point with an authorised account and with a denied account. Review an opportunity missing permission/commitment, verify exact linked identifiers, then switch/clear selections and exercise an existing draft-create/edit workflow. Confirm context refresh on the receiving tab and on return from editing.
4. Review eligibility with flags OFF. Preparing/sending/recording evidence still follows its existing separate flags, permissions and explicit approval. Do not perform a live send or Shopify sync as a navigation acceptance step.

Rollback to the previously approved application build before PR #240. There is no schema or data rollback. Retain existing reminder policy/audit/history and compatible ingestion for accepted messages. Do not delete records, replay messages or alter flags to undo navigation changes.

## Manual acceptance and remaining limitations

Desktop Chromium and Android-sized Chromium (412 px) automated captures cover all four access points. A physical Android device/PWA/keyboard was not tested. On Android use `+` to reach the adjacent Create Order/Payment Reminder controls, consistent with the current compact Inbox layout. Storage invalidation is same-origin/best-effort; blocked storage falls back to same-page events and focus/pageshow/visibility refresh, without requiring a manual reload.

A conversation without an explicit selected opportunity, an ambiguous order association or a canonical identity conflict intentionally cannot auto-open an individual reminder. Use existing opportunity selection/canonical review workflows. Existing unlinked orders are not repaired or linked by this feature. Live Meta retrieval/verification and live sending are outside this task and are not claimed.

See `docs/validation/payment-reminder-frontend-access/README.md` for actual retrieved test results and `docs/screenshots/payment-reminder-frontend-access/README.md` for the screenshot index.
