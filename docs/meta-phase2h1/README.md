# Phase 2H.1 — Manual customer purchase-sharing decisions

Built on main `00636ca` (merged PR #255). No automated customer permission messages or conversion transport are added.

## Operational workflow

The shared, optional **Advertising Data-Sharing Permission** component appears in normal CRM Create Order, the WhatsApp Inbox order drawer, and Existing Order Details immediately before Payments (the existing payment-verification interface). The compact component starts with the current saved status and an unchecked confirmation. Expand **Evidence and decision controls** to record the actual channel, published notice version/date, and a supporting inbound message ID or factual note. Checking agreement expands the controls. Separate buttons record declined or withdrawn decisions. Unchecking an existing agreement alone does not revoke it; use the explicit withdrawal button and actual evidence.

Public notice: https://pixiepinks.shop/policies/privacy-policy. No publication date/version is invented. If the administrator has not configured a version, staff must enter the actual published version/date for agreement. Recording a decision while global privacy approval is pending is supported, but cannot authorize transmission. A later global policy approval/change requires a fresh purchase permission review; old evidence is not silently activated.

Only administrators or active staff explicitly granted `capi.permission.record` **and** Sales Orders access may record decisions. Conversation-associated purchases require existing conversation reply/ownership access; read-only visibility does not grant recording rights. Unassociated orders require the staff member to be their creator. Administrators retain their existing access. The grant does not confer Advertisement Intelligence settings, privacy-policy approval, customer-wide reopening, or conversion sending rights. POS/external order workflows are unchanged.

## Canonical evidence and safeguards

Uses existing `MetaReadinessEvidence`, kind `CAPI_ORDER_SHARING`, and immutable `MetaIntelligenceAudit`; there is no separate permission table. Server resolves the registered order purchaser and linked opportunity, rejecting ambiguous/conflicting or historical reviewed-identity disagreements. No phone/name matching is used for purchaser ownership. Message references must be actual inbound messages in the order's exact linked conversation; the picker returns only IDs/timestamps, never private message text. Notes are limited and reject credential/click-token injection. No client-supplied customer, staff, timestamp, or ownership claims are accepted.

Every record retains the canonical customer/order/conversation/opportunity, actual decision, responsible staff, server UTC timestamp, notice URL/version and global review ID, collection channel and supporting reference. Existing purchase evidence and legacy administrator reviews share one latest-decision projection, so a later refusal/withdrawal cannot fall back to an older approval. Scoped immutable decision metadata is visible in the component; administrator Phase 2H history remains available. Customer-wide withdrawals remain independent of integration assets and cannot be overridden by this checkbox. An administrator's existing renewed-review action still requires new subsequent actual agreement.

Writes serialize with Phase 2H global/privacy/withdrawal reviews, lock the canonical order, recheck active staff grants and context, and reject stale decisions. Request identities make exact retries idempotent; superseded requests cannot restore older decisions. API requires existing session authorization and CSRF. Responses are private/no-store. The read-only validator adds aggregate manual decision counts only, without notes, names, telephone numbers or message contents.

All existing signed attribution, canonical opportunity/order association, verified payments, original purchase intent/snapshot, contract, supported controlled submission, reporting ownership, duplicates, event age and disabled-live-send gates remain required. Existing contract limitations remain blocked. Evidence alone never authorizes a CAPI send. No financial, Shopify, loyalty, inventory, reporting or historical attribution mutations are performed by recording decisions.

## Explicitly recoverable creation

Unsaved decisions exist only in the form until a real order saves successfully. A snapshot binds the decision to the selected purchaser/conversation and UI generation. Failed order creation writes no permission and leaves the form available for retry. After successful order creation a separate, CSRF-protected request records against the returned canonical order. Purchaser/context changes prevent attachment.

Permission network requests have a 10-second timeout, so a stalled service cannot leave a successfully saved order waiting indefinitely. If that second request fails, **the order stays saved**. Order-specific, actor-bound recovery evidence is retained in browser session storage for explicit review, with a 30-minute recovery validity window. Order Details shows the failure and restores factual evidence without checking agreement or automatically resubmitting. Staff must check actual agreement again or explicitly choose refusal/withdrawal, then record. If a response was lost after a successful commit, the saved request identity clears the recovery without creating a duplicate. Another decision superseding the draft is never overwritten automatically. Recovery data is removed on success/expired recovery access or browser-session end; browsers that disallow session storage show an explicit saved-order/permission-not-recorded alert. Never use shared browser sessions for different staff accounts.

A new purchase starts unchecked and receives no permission copied from another purchase, even for the same registered customer. Payment verification, delivery, marketing opt-in and silence do not record permission. New permission controls do not change financial API payloads or force consent before saving an order.

## Deployment and rollback

1. Review and merge the draft PR through the normal process; deploy the approved commit using the existing Railway procedure. This work does not merge/deploy itself.
2. **No database migration**: the existing production migration `20261205_69` already provides structured immutable readiness evidence/audit storage and user grants. No schema/model change is introduced.
3. Keep all production settings unchanged, specifically:
   - `META_CONVERSIONS_LIVE_SEND_ENABLED=false`
   - `META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false`
   - `META_AD_PAYMENTS_ENABLED=true`
   - `META_DEFAULT_FX_FALLBACK_ENABLED=true`
   - `META_UNIFIED_REPORTING_ENABLED=true`
   - `META_FX_AUTO_SYNC_ENABLED=false`
   - `META_CAPI_AUTO_VERIFY_ENABLED=true`
   - `META_CAPI_AUTO_VERIFY_INTERVAL_HOURS=12`
4. Administrator reviews the actual published notice, version, legal basis, manual procedure, withdrawal, retention and supporting evidence. No approval is automatic. Assign the narrow recording grant only to appropriate sales staff, with their existing Sales Orders/Inbox access.
5. Run in Railway `/app` without changing flags:

   ```sh
   python -m scripts.validate_meta_conversions_readonly
   ```

   Expect PostgreSQL `transaction_read_only: true`, zero writes/external requests, aggregate `manual_customer_permission`, and live readiness remaining false. A permission count is evidence inventory, not a send authorization.
6. Roll back by redeploying the prior approved application revision. Do not delete/rewrite evidence or run a migration downgrade. Previously recorded manual evidence remains immutable in the shared ledger; keep live sending disabled and review readiness before any subsequent transmission changes. Clear abandoned browser recovery state if retiring this workflow. Do not remove policy or withdrawal evidence to make readiness green.

## Administrator acceptance

- Check published notice/version and complete actual structured review separately; unapproved global policy is clearly distinguished from recorded customer agreement.
- Grant a sales operator only Sales Orders/Inbox plus `capi.permission.record`; confirm they cannot edit Meta settings, approve global policy, reopen customer-wide withdrawal or send events.
- Review each exact purchase, supporting evidence and immutable audit/history. Confirm customer-wide withdrawal blocks a rechecked agreement and reopening needs fresh actual evidence.
- Confirm no flags, financial records, Shopify settings or reporting totals changed and no automated messages/conversions were sent.

## Sales staff acceptance

- On desktop, tablet and Android-sized layouts, open Create Order/Inbox drawer: checkbox is unchecked and optional; order can save without permission.
- Obtain the customer's real explicit decision manually. Select actual channel and notice version/date and an actual inbound reference or factual note. Record agreement, decline or withdrawal for this purchase only.
- Confirm saved status on Order Details beside Payments; reload and inspect decision history.
- Verify payment independently; ensure it does not check or record permission.
- Open a new order for the same customer: no copied permission. Check wrong customer, ambiguous association and stale-review rejection.
- If an order saves but permission fails, use the explicit recovery prompt; do not recreate the financial order or assume permission was recorded.

## Tests, screenshots and limits

Actual commands/results are in [VALIDATION.md](VALIDATION.md). Screenshots contain synthetic data only:

| View | Desktop | Tablet | Android-sized |
|---|---|---|---|
| Create Order | [1440](screenshots/create-1440.png) | [768](screenshots/create-768.png) | [390](screenshots/create-390.png) |
| Inbox order drawer | [1440](screenshots/inbox-create-1440.png) | [768](screenshots/inbox-create-768.png) | [390](screenshots/inbox-create-390.png) |
| Order / Payment verification | [1440](screenshots/order-payment-1440.png) | [768](screenshots/order-payment-768.png) | [390](screenshots/order-payment-390.png) |
| Privacy administration | [1440](screenshots/privacy-settings-1440.png) | [768](screenshots/privacy-settings-768.png) | [390](screenshots/privacy-settings-390.png) |

Chromium responsive emulation is not physical Android-device acceptance. Consent remains a factual human review, not a legal determination. Only the latest 20 inbound message IDs/timestamps are offered; use a factual reference note for older/other direct evidence. The compact history shows up to 25 recent matching manual records; existing administrator readiness history provides the broader audit view. No bulk retrospective approval or automated retention cleanup is added. Changes to the canonical purchaser/conversation/opportunity context require fresh permission review. Missing registration, conflicting historical mapping or ambiguous opportunity requires existing authorized identity review; this feature does not repair records. Recovery is session-local and deliberately requires explicit review; closing the session may lose an unrecorded draft, while the successfully created order remains intact. Existing Phase 2H official-contract/controlled-transmission limitations remain unchanged.
