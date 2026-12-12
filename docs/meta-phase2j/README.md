# Phase 2J — final activation review

**Decision: NO-GO for live transmission.** Source review did not establish the remaining first-party WhatsApp contract or native Shopify exclusive ownership. No live purchase, artificial business purchase, production configuration change, authenticated Meta request or shop mutation was performed. No separate controlled-testing dashboard, replacement sender, migration or new test infrastructure was built. Existing local mocked tests were extended only for necessary activation safeguards.

## Confirmed requirements and source findings

Targeted public official sources were retrieved on 12 December 2026. Exact URLs, HTTP statuses, response hashes and UTC dates are in [source-review.json](source-review.json). Meta guide/platform/main-body response hashes match Phase 2I. Shopify data-sharing content was reviewed again; changing rendered HTML hashes do not imply a change to a particular native event contract.

| Requirement | Confirmed finding | Remaining action |
|---|---|---|
| First-party WhatsApp Purchase | Guide explicitly supports Business Messaging Partners acting for clients. It permits business-owned datasets/direct Events Manager creation but its Purchase examples include partner placeholders. | Meta must explicitly establish first-party advertiser support, required permissions and whether partner_agent can be omitted or must use an assigned value. Do not invent a partner name or flip the documentation constant on assumption. |
| Optional identifiers | Existing WhatsApp sample omits event_id/order_id. Generic references are not proof of WhatsApp-specific deduplication support. | Preserve omission and local stable order identity; obtain WhatsApp-specific confirmation before adding fields. This review does not declare the whole first-party contract verified from a minimal sample. |
| Submission/reconciliation | Business Messaging FAQ: “Meta does not assist with deduplicating events for Conversions API for Business Messaging”. | Local durable single-order claim, attempts and unknown-outcome fence remain. Rate/server/timeout/ambiguous response is not authorization to replay; no provider replay guarantee is assumed. |
| Genuine-event verification | Ordinary real Purchase is a production measurement event. General test_event_code is optional and may affect measurement. | No test_event_code, fake order or separate testing dashboard. A real one-event verification is appropriate only once the ordinary first-party production contract and ownership are established and separately authorized. |
| Shopify ownership | Enhanced/Maximum sharing includes server Purchase. Documented checkout trigger and invoice checkout exist. Retrieved docs do not establish native event behavior for every off-checkout draft/API-paid/fulfillment path or supported per-order exclusion. | Keep normal catalogue, website tracking, sync and fulfillment. No assumption that all mirrored orders send, or that none do. Require prospective exclusive ownership before CRM reporting. |

Relevant official excerpts:

- Meta onboarding guide: “This guide is designed to support Business Messaging Partners ... on behalf of their clients.”
- Meta platform guide: “This allows you to set your own platform identifier when sending events on behalf of a client. Work with your Facebook Representative to agree on an identifier for your platform.”
- Meta main-body table marks `test_event_code` **Optional**; it is not evidence of harmless WhatsApp sandbox behavior.
- Shopify data-sharing page: “The Conversions API sends the purchase event between Shopify and Facebook servers.” Its listed Purchase trigger refers to completing a purchase and viewing the checkout thank-you page. That does not establish exclusion of all server-created orders.

See the existing [Shopify six-path assessment and acceptance procedure](../meta-phase2i1/ownership-architecture.md). Recommended architecture remains native website reporting unchanged, CRM blocked for uncertain ownership (D); target split ownership (A/B) only after supported selective exclusion/exclusive origin behavior is established. Separate datasets do not deduplicate an economic purchase. An unsynced order now is not proof that later normal Shopify processing cannot also report it. Do not withhold fulfillment or required Shopify sync merely to make a candidate pass.

### Exact clarification to obtain

Provide Meta support the actual first-party use case (advertiser's own CRM, signed original WhatsApp ad referral, business-owned WABA/dataset), not tokens/clicks/customer data. Request the current authoritative first-party request contract, whether partner_agent omission is supported, supported optional IDs and how to reconcile an ambiguous accepted request without replay. Ask for ordinary genuine Purchase observation instructions, rather than a new sandbox UI. Provide Shopify support the actual native channel and normal API paths; request documented behavior for draft creation/completion, invoice checkout, API-mark-paid, later payment updates and fulfillment, plus any supported per-order exclusion and its persistence through later updates. Absence of an event on a screen alone cannot establish durable ownership. These questions cannot be settled by local tests or a connectivity GET.

No remaining contract constant or Shopify mirror guard was removed. The existing optional controlled-preparation feature remains unused; a separate controlled testing UI is not required by this procedure. Official support evidence sufficient for the ordinary production contract still requires reviewed code verification before the hardcoded contract gate can be changed. There is no environment switch to bypass it.

## Necessary application change: prevent backlog activation

The old live worker selected all pending orders. Merely enabling sending after contract approval could drain eligible backlog. This patch adds a **mandatory exact-order, expiring activation scope** to the same worker and HTTP adapter:

```
META_CONVERSIONS_ACTIVATION_ORDER_ID=0
META_CONVERSIONS_ACTIVATION_EXPIRES_AT=
```

Defaults block all live purchases. A positive existing CRM order ID and timezone-qualified expiry within the next 30 minutes are required. The worker filters the live queue to that single order. The HTTP adapter independently rejects a different/missing order and rechecks expiry immediately before HTTP. The worker checks again after claim. No selection can authorize a batch. An already attempted event cannot be resent; a claim that loses approval becomes reconciliation-required. A selected **unattempted** configuration-blocked order may be evaluated again because the explicit scope is the authorization to reconsider that one row; attempted authorization failures cannot auto-retry. No bulk outbox reset is introduced.

Ordinary original timestamp/value, signed click, canonical identity, current consent/withdrawal, dataset and ownership checks still run. The guard does not override them. Existing disabled-mode local preparation remains as before and cannot send. Readiness includes the scope and does not report a non-approved purchase live-ready; the diagnostic adds `phase2j`. This remains explicit purchase-by-purchase operation, not unrestricted automatic reporting. Do not remove the scope to enable a backlog.

## Current Railway configuration — keep disabled

Do not change production variables during this development review. After normal reviewed deployment, these are the safe activation defaults (new variables may simply remain absent):

```dotenv
META_CONVERSIONS_LIVE_SEND_ENABLED=false
META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false
META_CONVERSIONS_ACTIVATION_ORDER_ID=0
META_CONVERSIONS_ACTIVATION_EXPIRES_AT=
```

Preserve existing API/attribution/automatic-purchase capture, dedicated credentials, v27 CAPI/v26 Marketing, all eight configured identifiers, automatic API verification and all Shopify/financial/FX settings. Do not recreate datasets or alter campaigns. No migration.

## Conditional administrator activation runbook — NOT authorized now

1. Obtain and review the authoritative first-party contract and exclusive ownership evidence described above. All existing contract/ownership requirements must pass; do not edit a runtime constant or record ownership merely to make a red indicator green. Until this step passes, stop. This patch alone cannot make it pass.
2. Use one genuine naturally low-value customer purchase from an active real advertisement after signed capture was enabled. Do not create a fake purchase, manipulate its value, reuse historical Orders 39/40/41, or attach a newer click to an older opportunity. Confirm the original provider referral and retained click without exposing it.
3. Use the existing exact opportunity selection and canonical registered purchaser/order. Complete the normal order confirmation process **before** verifying payment; the original receipt/full payment must qualify without requiring delivery. Do not record the same payment twice to generate an intent. If a paid draft was confirmed later and its intent is absent, stop for investigation rather than backfilling or retimestamping it.
4. Record actual V2 customer sharing permission for the exact material purchase and current policy; verify it, not just its checkbox. Preserve customer-wide withdrawal and active staff grants. Continue normal Shopify processing; exclusive ownership must cover current and future normal operations, not only absence of a mirror today.
5. Keep live off. Run the existing PostgreSQL read-only command and use the existing readiness preflight for the exact order:

```bash
python -m scripts.validate_meta_conversions_readonly
```

   Confirm original signed attribution/click, canonical linkage, verified full LKR payment, original intent/event timestamp within seven days, unchanged frozen value, correct WABA and dedicated dataset, current V2 agreement/privacy, exclusive reporting ownership, zero prior attempts/acceptance/uncertainty and no terminal state. A historical missing intent is not a candidate. No truncated aggregate substitutes for the exact order check.
6. Once all evidence passes, obtain separate explicit administrator approval to transmit **that exact order**, original amount/time and destination once. Set `META_CONVERSIONS_ACTIVATION_ORDER_ID` to that actual positive order ID, never a customer/opportunity/Shopify ID. Set `META_CONVERSIONS_ACTIVATION_EXPIRES_AT` to a UTC timestamp less than 30 minutes ahead (20 minutes recommended). To calculate a timestamp in a terminal:

```bash
python -c 'from datetime import datetime,timedelta,timezone; print((datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat())'
```

   Paste only the timestamp into that Railway variable. Do not reuse an expired value. Set the scope first while live remains false, wait for Railway configuration deployment, and rerun the read-only diagnostic: `phase2j.activation.valid` must be true with only the reviewed order. Recheck evidence and event age after redeploy. Historical backfill remains false.
7. Only after the separate approval and all gates pass may the administrator set `META_CONVERSIONS_LIVE_SEND_ENABLED=true`. Preserve the existing API/attribution/auto-purchase capture flags. The existing worker is the sole sender; no manual curl, new dashboard or direct adapter invocation. No live command was run during development.
8. Observe the exact intent/attempt/receipt through existing Conversion Events/read-only diagnostic. After one attempt, immediately return live=false, activation order=0 and expiry empty. Expiry is an additional guard, not a substitute for disarming. Accepted, rejected, timed-out, crashed or uncertain attempts never authorize automatic resubmission. A token/permission failure after an attempt also requires review rather than requeue.
9. If the selected row is still unattempted/configuration-blocked, inspect its exact blocker; do not reset statuses or expand selection. If acceptance is uncertain, keep sending off, preserve the durable attempt/trace and reconcile with Meta. Do not infer failure from lack of immediate Events Manager visibility.

This is configuration guidance for a future approved state, not instructions to bypass the current NO-GO. No general automatic activation or historical reporting is authorized by this runbook.

## Verify the genuine Purchase in Meta Events Manager

Open Events Manager under the correct business and select the **configured WhatsApp dataset**, not Shopify's website dataset. Use the genuine event's original UTC payment time with the UI's timezone/date filters; inspect Purchase event details and available server/business-messaging source information and Diagnostics. Follow the current guide's Events Manager verification steps; do not assume the generic Pixel Test Events tab must show a production WhatsApp event. No test code is sent by this runbook.

Reconcile the existing local original intent, one attempt, provider response/trace and one receipt with Meta's received event details where available. Keep click/customer details private; correlate using secured local evidence. `events_received=1` means API acceptance of one event, not confirmed attribution to an advertisement, successful optimization or sales uplift. Events Manager visibility is a separate observation, and Ads Manager attribution may depend on processing, attribution windows and other controls. Lack of immediate visibility is not permission to resend. Inspect the native Shopify dataset separately for the same economic purchase under the secured ownership acceptance procedure.

## Deployment and rollback

Review the draft application patch and deploy normally only after approval. No migration/data mutation command. Keep all live/backfill settings off. Existing `python -m scripts.validate_meta_conversions_readonly` remains REPEATABLE READ READ ONLY with zero HTTP; `phase2j` reports scope and flags. No production diagnostic was executed here.

Rollback to the prior app with live sending/backfill disabled and clear the new scope variables first. The prior app ignores the new guard and can process a general queue if enabled, so do not roll back with live=true. Keep intents/attempts/evidence/financial records intact; no database downgrade or deletion. This work does not merge or deploy automatically.

## Actual validation

See [tests.md](tests.md): 92 worker/transport/browser tests, 64 consent/readiness/lifecycle tests, 11 PostgreSQL tests, plus final targeted legacy-V2 and actual CLI checks passed. Runs overlap. Python compilation, JavaScript syntax and whitespace checks pass. These are mocked/local verification, not Meta acceptance.
