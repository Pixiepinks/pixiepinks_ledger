# Phase 2I — genuine Purchase readiness

**Decision: NO-GO for a genuine live Purchase event.** This patch improves diagnostics and replay safety. It does not establish completed live integration or Meta acceptance. No production database, variables, Shopify assets or Meta assets were accessed or changed; no conversion was transmitted. No migration is needed: existing structured policy, evidence, attribution, intent and attempt tables are reused.

## Official contract

See [official-contract.md](official-contract.md) and the exact response hashes in [source-retrieval.json](source-retrieval.json). Eight public official documentation responses were retrieved successfully on 12 December 2026; the dataset reference returned 404. First-party `partner_agent` omission and an authoritative WhatsApp-specific controlled testing method remain unverified. The runtime documentation gate remains false and controlled method remains unset. Generic Pixel `test_event_code` guidance explicitly permits measurement use; it is not an isolated sandbox.

The existing administrator preparation path stays blocked in ordinary execution and exercised only with mocked contract/transport in tests. There is no new submission endpoint, feature gate or activation shortcut. A later separately reviewed implementation must resolve the contract before any separately authorized genuine transmission. API acceptance, Events Manager visibility, advertisement attribution and optimization are distinct outcomes; only the first could be established by a successful API response.

## Attribution investigation

The operator-provided production baseline is 396 captured referrals, 316 confirmed attribution records, 29 examined orders and two `BLOCKED_MISSING_ATTRIBUTION` intents. These are counts supplied in the request, not new production observations. They do not identify which relationship failed. We have not queried production; the precise causes for those two intents remain pending the new diagnostic output.

Source inspection traces the existing path:

1. The signed inbound webhook validates its account/phone association before referral capture in `main.py`.
2. The inbound message and raw referral retain the original `ctwa_clid`, source and provider-message association.
3. `meta_intelligence_service.capture` creates immutable evidence only through that protected path. Capture failure does not discard the customer message.
4. The retained evidence belongs to the exact conversation; names or phone suggestions do not substitute for ownership.
5. Opportunity attribution uses the original opportunity creation time, a local 30-day reporting window and previously consumed click exclusions. This local model is separate from Meta's seven-day Purchase submission limit.
6. The opportunity's selected immutable attribution is not replaced with a later click when an existing conversation receives a new advertisement referral.
7. Canonical customer association and exact opportunity selection are checked independently.
8. Order creation accepts explicit selected opportunity/version headers. Without an exact association it does not guess from the latest conversation click.
9. Genuine verified full payment drives the payment hook and stable original purchase timestamp.
10. The unique order intent retains its original financial snapshot; later labels cannot retimestamp it.
11. Final preflight rechecks original evidence, identity, payment, permission, ownership, event age, prior attempts, current configuration and official contract.

The synthetic regression submits an actual signed synthetic webhook through the application, explicitly selects a new opportunity, creates and confirms its canonical order, records a verified synthetic payment and evaluates preflight. Original signed attribution passes. This confirms the existing future-order path works in that fixture; it does not prove every production channel or explain the two production records.

New read-only explanations distinguish missing/ambiguous order mappings, missing selected capture, malformed/missing original click, broken raw/message linkage, referrals arriving after the opportunity, evidence consumed by another opportunity, and orders predating available capture. Stored linkage checks do **not** revalidate the original network HMAC; they check retained relationships produced by the signed ingestion path. No click assignment, identity repair, payment mutation or historical re-attribution occurs.

## Manual permission investigation

One manual APPROVE cannot be assumed applicable to any of the 29 candidates. The diagnostic lists its internal order/evidence IDs and whether that order is in the examined scope, then compares exact canonical customer/conversation/opportunity binding, current global policy evidence ID and notice version/reference, integration scope, current staff authorization, later decisions and customer-wide withdrawal/reopen restrictions. It emits reason codes, not customer identifiers or evidence notes.

Synthetic regressions show a matching Phase 2H.1 record is recognized. A later privacy approval with the **same notice version** but a new immutable evidence ID invalidates the old binding; changed opportunity context and superseding decline also reject it. These are reproduced explanations, **not asserted production root causes**. No confirmed evaluator defect justified changing consent behavior. Existing policy expiry checks remain active. No automatic rebinding, copied approval or manufactured permission is introduced.

## Shopify ownership

No Shopify administrative settings were accessed. Native integration behavior therefore cannot be independently verified here. Existing local checks reject mirrored orders, mirrored drafts, uncertain synchronization and absent exclusive reporting ownership. Local synthetic approval does not establish actual native selective exclusion. An administrator must independently establish that a real CRM WhatsApp purchase will not also be reported by Shopify. Do not disable website Purchase, AddToCart, InitiateCheckout or catalogue functionality, assume cross-dataset deduplication, withhold fulfillment or create artificial orders to obtain a candidate.

## Confirmed safety fix and interface

Generic automatic replay of rate-limit/server rejections was reproducible despite unverified WhatsApp replay guarantees. These results now require reconciliation. Legacy scheduled intents with a prior attempt are also fenced before eligibility/submission. Validation and authorization outcomes retain their existing permanent/configuration blocks; timeouts, process crashes and unknown acceptance retain reconciliation. No automated resend is offered.

The readiness workspace adds twelve per-purchase checks and required administrator actions, overlapping eligibility categories and sanitized attribution/permission/ownership explanations. When candidate inspection exceeds 100 orders, global category counts are null and scoped counts are explicitly labeled. Captures and historical manual/intent scans also report their bounds/truncation. These are diagnostics, not a replacement for existing eligibility gates.

## Deployment and read-only Railway verification

After normal review and approval, merge/deploy this application revision through the existing process. Do not change variables or run a data repair. Preserve the operator's current assets and all flags, especially:

```
META_CONVERSIONS_LIVE_SEND_ENABLED=false
META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false
META_CAPI_AUTO_VERIFY_ENABLED=true
META_CAPI_AUTO_VERIFY_INTERVAL_HOURS=12
META_AD_PAYMENTS_ENABLED=true
META_DEFAULT_FX_FALLBACK_ENABLED=true
META_UNIFIED_REPORTING_ENABLED=true
META_FX_AUTO_SYNC_ENABLED=false
```

From the deployed Railway application shell in its application directory:

```bash
python -m scripts.validate_meta_conversions_readonly
```

The command imports no application startup, rejects non-PostgreSQL databases, starts `REPEATABLE READ READ ONLY`, applies a 15-second statement timeout and prohibits the application's HTTP transport. It reports `transaction_read_only: true`, `transaction_isolation: repeatable read`, and the new `phase2i` section with zero writes/requests. A timeout fails the diagnostic rather than returning incomplete counts as success. Do not run verification/import commands as part of this diagnostic. No production command was executed during development.

Inspect each row in `phase2i.intents.rows` for the two existing intents and each row in `phase2i.manual_permission_records.rows`. Treat a truncated scan as scoped evidence. Keep sanitized output for administrator review; do not export raw tables/clicks/customer messages. Existing accepted/uncertain attempt and duplicate-group counts remain in the outer diagnostic.

Rollback: redeploy the previous reviewed application revision while keeping live sending and historical backfill disabled. No database downgrade or evidence deletion is needed. Retain all financial, consent and attempt history. Rolling back removes the new retry fence; do not enable sending on an older revision on the assumption that it has WhatsApp-specific replay guarantees.

## Administrator acceptance checklist

- Review the official-source matrix; unresolved first-party/testing requirements remain visible and blocked.
- Confirm the exact existing eight asset fields, credentials and all production flags remain unchanged; no migration is required.
- Run the PostgreSQL diagnostic; confirm read-only/repeatable-read, zero writes/HTTP, actual per-intent blockers and permission matching reasons.
- Independently review original signed attribution and canonical identity; never repair historical attribution by choosing a newer click.
- Independently establish genuine verified full payment, original time, current real customer agreement and exclusive reporting ownership without disturbing Shopify.
- Review desktop and Android-sized screenshots and truthful truncated counts.
- Confirm no accepted/uncertain event can be automatically replayed, including old scheduled retries.
- Keep genuine transmission NO-GO until authoritative contract evidence, actual eligible purchase, exclusive ownership and a separate explicit authorization are available. Mocked tests are not Meta acceptance.

## Evidence and tests

See [tests.md](tests.md) for exact commands/results. Screenshots contain synthetic data only:

| Workspace | Desktop | Android size (390 × 844) |
|---|---|---|
| Candidate groups | [desktop](screenshots/candidate-groups-1440.png) | [mobile](screenshots/candidate-groups-390.png) |
| Purchase checklist | [desktop](screenshots/purchase-checklist-1440.png) | [mobile](screenshots/purchase-checklist-390.png) |
| Blocker explanation | [desktop](screenshots/blocker-explanation-1440.png) | [mobile](screenshots/blocker-explanation-390.png) |

Android screenshots use Chromium at an Android-sized viewport, not a physical Android device. External transports and evidence approvals are synthetic/mocked. Production causes, actual Shopify exclusion and genuine Meta acceptance remain unverified.
