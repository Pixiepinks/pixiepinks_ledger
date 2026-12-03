# WhatsApp payment reminder Flow

## Delivery and activation status

This change adds an operator-approved Utility-template reminder workspace at `/crm/payment-reminders`. It does not activate it. Migration `20261203_67` follows `20261202_66`, adds six isolated tables, and does not seed policies, grant staff access, backfill associations, send messages or alter financial records. All three new settings default **false**:

- `PAYMENT_REMINDER_FLOW_ENABLED`
- `PAYMENT_REMINDER_BULK_SEND_ENABLED`
- `PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED`

Preserve existing production flags and configuration, including Sales Pipeline, multiple opportunities, External Sales, reporting and Sales Targets. Production settings, permissions, data and migrations were not changed during implementation. All transport tests use mocks and synthetic customers.

**Live activation remains blocked until actual approved metadata and the published Flow contract are reviewed and verified.** Reference identifiers supplied by the operator are `payment_status_confirmation_si`, template ID `1156605697129696`, locale `si_LK`, category `UTILITY`. These identifiers do not establish current approval, button layout, variables or Flow fields. No production credentials were accessed or live Graph verification performed here.

## Existing integrations and scope

The audit found no existing payment-confirmation Flow integration. `question_payment_followup.py` handles saved audio/private bank image and slip handoff; Sales Pipeline reminders notify internal staff. Both remain separate. The new outbox runs from the existing collection queue worker lifecycle, with isolated failures and no new scheduler/dependency. Product collection jobs retain their existing dispatcher.

The implementation reuses existing authenticated/CSRF-protected routes, explicit staff grants, conversation visibility and reply ownership/sharing, canonical opportunity identity/stage resolution, sales order creation/quotes, product checks, original pipeline creation audit, customer registration and loyalty preparation. The identity resolver fetches conversation fallback orders only when that fallback can apply; its precedence/conflict rules remain unchanged.

Customer identity is never inferred from phone/name suggestions. An obligation must have one exact opportunity, API conversation, verified registered purchaser and linked local order. Order recipient/customer conflicts, ambiguous unlinked orders, External Sales/POS orders, unsupported currency, uncertain Shopify state and the external-only Business number are excluded. Nothing changes Amanda's external work, Meta Coexistence, courier dispatch, existing customer association or staff attribution.

## Verification and supported contract

Phase 1.1 adds [guided discovery, mapping review and separate verification](payment-reminder-template-configuration.md). Raw JSON remains available in collapsed Advanced Configuration; metadata discovery alone never saves or authorizes the policy.

Administrator settings require exact reviewed components, WABA ID, Flow ID, ordered body mapping, reference kind, button index, response field/mapping and Flow JSON. No Flow ID or response keys are guessed. Saving changes clears cached verification while retaining configuration. Explicit verification first invalidates previous evidence, releases the database transaction, then performs bounded read-only Graph GETs. Failure leaves sending blocked.

Verification checks exact WABA/phone association, template ID/name/locale, APPROVED/UTILITY, exact components, one published Flow in the WABA, no validation errors, and exact downloaded published JSON. The downloaded URL must use an allowlisted Meta HTTPS host; no redirects or credential forwarding. Evidence includes timestamp, contract/config hash and API phone. TTL is bounded to 24 hours. Config changes, phone changes, new verification epoch, expiration or rejection invalidate prepared authorization.

Supported initially: static text header/footer; sequential numeric body variables with exactly one explicit CRM or verified Shopify order/draft reference; one reviewed navigate Flow button at its exact index; other static URL/telephone buttons; static radio/dropdown choice IDs completed through an exact response payload. Optional explicitly mapped DatePicker promises and reviewed string entry data are supported. Named variables, dynamic URLs, data-exchange endpoints and unsupported component/response contracts fail closed and require implementation review. The real approved template may require extending this supported subset; do not edit the actual template to make a guessed fixture pass.

Choice machine IDs must map to these exact reviewed published Sinhala meanings:

- `ගෙවීම කරන්නම්` → WILL_PAY / PAYMENT; never payment received.
- `පසුව මිලදී ගන්නම්` → LATER / FUTURE when safe.
- `දැනට අවශ්‍ය නැහැ` → NOT_REQUIRED / CLOSED when safe.

Different wording, swapped meanings, unknown keys/choices, malformed or stale responses require review. No approximate Sinhala matching. No promised date is invented; missing commitment dates remain a follow-up requirement. Existing confirmed or partially paid obligations require staff review for refusal/later; no order cancellation or financial mutation occurs.

Current public Meta documentation access from this execution environment returned a proxy 403. The official `WhatsApp/WhatsApp-Flows-Tools` repository was inspected at `4d0a4c30e511913e2126e4f3bc692c79bb05f6bf`; its webhook examples establish `interactive.nfm_reply` and opaque `flow_token` correlation, not the production template contract. Review current official Meta template/Flow/messaging and utility eligibility documentation before activation, then run the administrator verification against actual metadata. Do not treat cached readiness or synthetic fixtures as this review.

## Operator workflow

1. Grant specific `payment_reminder.*` capabilities plus Inbox access; non-administrators do not inherit these from legacy unrestricted section access. View, prepare, send, bulk, drafts, responses, history, team, retry, review, settings and export are separate. Settings requires administrator role.
2. Establish genuine utility follow-up permission and a real purchase commitment with an evidence reference. This is separate from marketing consent. Existing opt-outs still block eligibility; never fabricate consent to clear an exclusion.
3. Filter Payment Pending by staff, dates, window, references, amount, product/customer, reminder history or response. Sort and paginate 25 records. Open and closed windows remain visible; this is approved template sending, not a free-form session bypass. Unknown windows are identified explicitly.
4. Select current page, all eligible filtered IDs, first/highest/lowest 20, overdue or closed-window records, with individual exclusions. Twenty is a selection shortcut, not the total cap. Selection is bounded at 50,000 candidates; dispatch defaults to 50, configurable up to 1,000. Narrow a larger selection before preview; no silent send truncation.
5. For missing orders, review each selected purchaser/product/quantity/delivery charge in the canonical editor, review its current server quote and stage it. Separate explicit Prepare Reviewed Drafts creates only local drafts, preserves original recorded staff attribution and reuses linked orders. Missing original attribution or ambiguous existing orders requires review. No auto-confirmation, stock allocation, payment, receipt, fulfilment or loyalty award. Shopify draft synchronization remains a separate existing operator action. Only an explicitly reviewed non-debt draft-confirmation contract may remind a draft; OUTSTANDING cannot be presented as a confirmed debt in that mode.
6. Generate a preview. Review exact rendered template, variables, account, locale, recipients, references, windows, exclusions and possible charges. Financial estimates, claims and confirmed balances remain separate. Approval requires an explicit checkbox/action; large batches require administrator approval.
7. Monitor queued/accepted/delivery/response outcomes separately. Pause/cancel applies only to remaining unsent operations. A provider timeout or interrupted SENDING becomes UNKNOWN and is not replayed. Signed callback evidence can reconcile acceptance without another send. Review the original outcome; do not bypass this with a new batch.
8. Follow-up cycles require a separate permission, documented reason, elapsed cooldown and a safe prior outcome. Later/refusal/review/unknown cycles cannot be silently restarted. Reapproval after stale configuration requires cancelling remaining work and preparing a fresh preview.

Authorised per-operation history follows current conversation assignment; Team access extends only existing conversation visibility. Reports use exact linked order/payment evidence, deduplicate order collections and label payment-after-reminder as temporal association, not proven impact or staff sales credit. CSV is scoped and neutralizes formula prefixes.

## Integrity and concurrency

Immutable preview/batch identity fields and append-only response/audit records are protected by database triggers. A nullable unique active-obligation key prevents overlapping cycles across individual/bulk previews. PostgreSQL order locks serialize competing previews; dispatcher claims under policy/operation locks and commits SENDING before HTTP. Provider I/O holds no database transaction and transport performs no retry.

Dispatch rechecks actor/approver activity and permissions, flags, current reply access, exact identity/order, payment/claim state, versions, opt-outs, utility evidence, verification epoch, cooldown, expiration and immutable fingerprint. Global and per-recipient pacing apply, with conservative head-of-line delay. Rejection pauses the batch and invalidates verification; uncertainty pauses remaining dispatch. There is no guarantee against a payment committing after the final eligibility transaction releases but before Meta accepts a request; do not hold financial locks across network I/O to hide this unavoidable boundary. Subsequent responses still recheck financial state.

Existing signed `/webhook` processes `interactive.nfm_reply` atomically with normal dedup, Inbox message persistence and real unread increments. Only privacy-safe labels are stored in message text; raw Flow tokens/JSON are not retained or logged. Tokens are random-nonce HMACs bound to immutable operation identity; only hashes are stored. Sender, API phone, WABA, exact keyset, timestamps, selected obligation and optional reply context are rechecked. Invalid/unbound replies are review records, not customer reassociation. AI replies/question automation are suppressed for Flow responses. Genuine Inbox read handling and independent manual markers are preserved. Signed delivery evidence is monotonic and remains ingestible when sending flags are OFF.

Automatic status updates have their own flag. OFF still captures responses and proposed actions. ON calls canonical independent/legacy pipeline transitions under a savepoint and checks management access. Neither choice nor delivery status verifies payment, generates receipts/journals, changes inventory, fulfils an order, awards loyalty or changes sales target achievement.

## Deployment and safe rollback (separate approval required)

1. Review PR and verified test artifacts. Confirm migration head and a database backup using established deployment practice; do not run a migration from this document without approval.
2. Deploy compatible code and approve additive `alembic upgrade 20261203_67`. Leave all three new flags OFF and grant no access automatically. Confirm the existing worker lifecycle is running; preserve existing production settings.
3. Run `python -m scripts.validate_payment_reminder_flow_readonly` in Railway Console. It enforces PostgreSQL READ ONLY and a 20-second statement timeout. It reports schema, trigger protection, safe counts, flags, cached verification and configured-secret booleans only. It performs no provider requests, repairs, sends or Shopify mutations. A timeout is CHECK_UNAVAILABLE, not evidence of readiness.
4. Administrator reviews real contract/current official docs, saves exact configuration and explicitly runs live read-only verification. This is metadata GET access, not a send. Review permission evidence, role grants and account/recipient identity separately.
5. With separate activation approval, enable only individual generation/sending capability and policy needed for one reviewed recipient/template test. Observe Meta acceptance, delivery and exact Flow correlation. Obtain separate approval before bulk and again before automatic status updates. No production acceptance/send was done during development.
6. Gradually review volume/pacing/cooldown against actual account limits; costs are not estimated as actual provider bills. Monitor queue age, UNKNOWN/rejection/review counts, metadata expiry and webhook persistence. Never replay uncertain operations.

For operational rollback turn all three new flags OFF and pause/cancel unsent work through the authorised UI. Retain compatible webhook ingestion and all tables/audit/history so already accepted messages can still reply. **Do not roll back to pre-feature code while any reminder is accepted, SENDING or UNKNOWN.** A code fix can retain the new ingestion with sending OFF. Migration downgrade is intentionally refused if any of the six tables contains data. Only a verified empty, unused installation can run `alembic downgrade 20261202_66`; never delete history to force it. No existing table/financial rollback is needed.

## Validation and manual acceptance

Retrieved automated results, benchmark timings/query counts and synthetic screenshots are under `docs/validation/payment-reminders` and `docs/screenshots/payment-reminders`. Browser captures are real Chromium at 412/768/1366 widths, **not physical Android-device verification**. Local transport mocks are not proof of Meta delivery or billing.

Before operational acceptance, check desktop and a physical Android device: filters/pagination, >20 selection/exclusions, refresh persistence, canonical draft staging, exact preview text/reference, explicit approval, scope restrictions, queued progress/pause/cancel, response navigation/history, and settings invalidation. Verify real approved Flow choices/optional dates and one selected recipient's reception/submission under separate approval. Confirm red unread increments/read clearing and persistent staff manual markers, no financial/loyalty/stock/target changes, and live signed status/response processing with sending OFF. Record actual device/browser, approved contract verification time, operator and observed outcomes without tokens/customer message contents.
