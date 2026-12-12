# Phase 2I.1 — purchase eligibility and Shopify ownership

**NO-GO for live Purchase transmission.** This revision fixes a reproduced internal permission-scope defect and adds read-only investigation. It does not resolve Meta's remaining first-party contract or establish exclusive native Shopify reporting ownership. No production orders, consent evidence, flags, credentials, assets, inventory or financial records were changed. No live events were sent. No migration: the existing immutable structured evidence data stores a version marker and opaque component fingerprints for newly recorded evidence.

## Production findings versus limits

The administrator supplied this 12 December baseline: migration `20261206_70`, 398 captures, 381 valid retained linkages, 1,476 opportunities, 336 attributions, 316 selected captures, seven attribution-linked orders, 29 CRM candidates, two intents, zero eligible/accepted/uncertain/duplicate event groups, API/privacy approved, live disabled. Those are operator observations, not newly queried production results.

Orders 39 and 40 have no captured referral in the associated opportunity conversation and no selected original capture. Their blocked attribution is consistent with missing historical evidence, not a reason to attach another click. They remain ineligible and untouched. Both are paid/dispatched and mirrored; their ownership is also unverified. Order 39's manual approval evidence 10 under current policy evidence 6 reports a changed mixed binding. A Shopify association change is a **reproduced cause** of that error, but its exact historical difference cannot be recovered from the old hash alone. No claim is made that we have reconstructed that particular production transition.

The existing aggregate seven-order count cannot determine seven individual causes. The new `phase2i1.attribution_linked_orders.rows` enumerates distinct retained attribution order associations, not merely the latest candidate list. It reports dangling/multiple associations, retained attribution opportunities, current exact opportunity, reference/classification, original capture/click booleans, identity checks, opportunity/order/receipt/intent times, permission component results, mirror/ownership classification and current blockers. It scans at most 200 distinct orders and 200 attribution rows per order and reports truncation. No customer names, phones, addresses, message bodies, credentials or original click values are emitted by the new section.

Actual individual explanations for the seven production orders remain pending administrator execution after reviewed deployment. No seven records or expected count are hardcoded. Missing-intent explanations distinguish current failed financial qualification, missing original timestamp, excluded channel and currently disabled capture flags. Current records cannot prove historical flags, hook execution or flush timing. A currently qualified historical receipt is not authorization to create/replay an intent; no historical intent creation is performed.

## Confirmed permission defect and correction

The old `scope_binding` is a digest of:

- `ownership_binding`: order ID, conversation ID, customer ID, sales channel, **Shopify order ID and draft ID**, dataset, WABA and phone ID.
- Resolved opportunity customer/conflicts and current global policy evidence ID.

Consequently, normal Shopify draft/order linking changed customer sharing validity. Payment amount verification, order confirmation, fulfillment/dispatch/delivery statuses and purchase ownership review versions are not directly included. Automatic API verification refresh IDs are not included either. `asset_binding` separately covers eight configured integration asset fields, Graph version and dedicated credential; the global privacy approval still uses that binding. A refreshed verification artifact without configuration changes does not itself change customer consent.

New manual **and administrator sharing** records use `CAPI_CUSTOMER_PURCHASE_V2` and immutable component fingerprints:

| Component | Bound fields | Revalidation |
|---|---|---|
| Canonical purchase | Registered customer, exact order, conversation and selected opportunity through existing canonical resolver | Identity/conflict/association changes require new genuine review |
| Purchase context | Sales channel, currency, agreed total and canonical line IDs/products/variants/quantities/prices/totals | Material purchase changes invalidate old approval; open form context also becomes stale |
| Sharing purpose | WhatsApp Purchase measurement and published notice reference | Purpose/notice changes require review |
| Policy | Current structured policy evidence ID and version | Replacement, revocation or expiry retains existing block |
| Asset scope | Eight configured identifiers including Page/API number; no token or refreshed verification record ID | Scope changes require review; credential/API readiness stays independently checked |

Shopify mirror IDs, payment/order/fulfillment statuses, verification refresh and ownership review are excluded from **new consent** scope. They remain fully applicable to technical transmission eligibility. The original `scope_binding` is retained for technical ownership and legacy evidence; this does not relax preview digests, ownership or pre-send checks. Existing live/controlled contract, age, payment, duplicate, uncertain outcome and no-replay gates are preserved.

No old record is rewritten or interpreted as V2. Legacy evidence remains subject to its exact original mixed hash. If invalidated, a new actual customer decision must be recorded through the existing authorized workflow; this patch does not automatically restore it. Legacy component differences are explicitly marked unreconstructable. No automatic grant, copied permission, re-attribution or order repair occurs. New hashes store no plain customer/contact details beyond the pre-existing protected evidence schema.

Customer-wide withdrawal/reopen restrictions, latest decisions, active staff grants, policy approval/expiry, canonical identity and review concurrency remain enforced. A recorded permission is distinct from currently verified permission and neither authorizes transmission alone.

## Normal future workflow

Preserve the original signed inbound click and explicitly selected opportunity, create its canonical order, obtain genuine explicit measurement permission and record the customer's decision, then verify full payment. Existing payment hooks create a unique intent using original verified completion time **without requiring physical delivery**. Shopify synchronization and fulfillment proceed normally; V2 permission survives those operational changes. Mirroring/uncertain sync still fails ownership/technical readiness. A repeat purchase needs its own original attribution, exact order and genuine permission; older permission is not copied to a new purchase.

Tests cover a real signed synthetic webhook through order creation in the existing Phase 2I regression and newly recorded permission before payment through actual local Shopify service entrypoints with mocked remote responses and real local fulfillment transitions. The future path is tested with fresh fixture customers and existing conversations/new opportunities. This is synthetic behavior, not production acceptance or proof of native Meta events.

The readiness dialog now separately shows permission recorded/currently verified, referral available, signed purchase attribution, Shopify ownership, eligibility except external contract and full transmission readiness. Sanitized explanations provide exact rejection/component codes and retain the twelve-item checklist. See synthetic [screenshots](screenshots/) and [tests](tests.md).

## Shopify architecture and unresolved contract

See [ownership-architecture.md](ownership-architecture.md) for current official sources, six-path findings, architecture comparison and a secured Shopify/Events Manager acceptance procedure. Recommended now: **D**, preserve native Shopify unchanged and block CRM conversions where ownership cannot be established. Target A/B only after supported exclusive ownership/selective exclusion can be established. Do not infer that every synced order fires Purchase, or that separate datasets deduplicate it. No replacement engine or speculative suppression mechanism is introduced.

First-party `partner_agent`, WhatsApp-specific controlled testing, optional IDs and safe reconciliation remain external questions documented in Phase 2I. No repeated broad connectivity/Meta development was performed. No new live submission mechanism is added. The existing no-automatic-replay fence remains unchanged.

## Deployment, diagnostic and rollback

After review, merge/deploy through the normal process. Do not run a migration or data repair; preserve all existing production assets and variables, especially live sending/historical backfill/FX automation disabled and existing automatic verification unchanged.

Run in the deployed Railway application directory:

```bash
python -m scripts.validate_meta_conversions_readonly
```

Confirm `transaction_read_only: true`, `transaction_isolation: repeatable read`, zero writes and zero external requests. Inspect `phase2i1.attribution_linked_orders` and existing `phase2i.intents`/manual evidence rows. The diagnostic keeps its 15-second statement timeout, no application startup and HTTP transport prohibition. A failed/timeout run is not a complete production finding. No production diagnostic was run during development.

Rollback redeploys the previous approved application version; no DB downgrade/deletion. Old evaluators do not understand V2. Manual V2 decisions fail their mixed-hash check; administrator V2 decisions may be skipped in favor of older legacy evidence, including an older approval. Therefore rollback is safe only with sending/backfill disabled and no reliance on the old consent display. Restore this compatible evaluator before any renewed readiness review; never rewrite evidence to force compatibility. Keep live/backfill disabled throughout. Preserve financial and consent history and normal Shopify processing.

## Administrator acceptance

1. Review the new scheme and confirm no legacy evidence, Orders 39/40, flags or associations were modified.
2. Execute the read-only diagnostic; inspect every actual linked-order row and explain each missing intent without generating historical intents.
3. Review Order 39 evidence 10 against actual current canonical/policy context; acknowledge that exact old component difference is unavailable. Obtain fresh genuine permission only where appropriate, never grant it automatically.
4. Observe a normal genuine prospective lifecycle with live sending off: signed referral, explicit opportunity/order, recorded permission, original verified payment, unique intent, Shopify sync and fulfillment. Confirm V2 permission remains verified and mirror ownership remains blocked.
5. Confirm withdrawal, policy/identity/purchase scope changes still invalidate permission; recorded versus verified versus technical readiness are distinct in the interface.
6. Complete the separate Shopify/Meta native ownership investigation using secured actual evidence and authoritative support; preserve website integration and ordinary fulfillment.
7. Keep **NO-GO** until official contract, current genuine purchase eligibility, exclusive ownership and separate administrator transmission authorization are all established. Synthetic tests are not Meta API acceptance.
