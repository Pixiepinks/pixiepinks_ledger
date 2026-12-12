# Phase 2K — production rollout preparation

**Final decision: NO-GO for live activation now.** The business owner's commercial decision is accepted as a distinct dual-reporting risk authorization, not exclusive CRM ownership or Meta platform permission. The precise remaining mandatory API blocker is authoritative first-party WhatsApp support/`partner_agent` omission. The original administrator-supplied Meta response/source/case has not been provided; summaries and unverified AI guidance cannot change the official contract gate.

No production variables, records, Meta/Shopify assets, orders, payment, inventory, courier, fulfillment, accounting or financial-reporting behavior was changed during development. No live event was sent. This draft reuses the worker, readiness workspace, evidence/history, event verification and existing tables. No migration or replacement conversion engine.

## Official contract and duplication review

See [source-review.json](source-review.json) for targeted official public retrieval URLs, UTC dates, HTTP statuses and SHA-256 response hashes. The three Meta responses match the earlier retained sources. The Shopify help source was also reviewed. They are documentation requests, not authenticated API verification or evidence of an actual Purchase acceptance.

| Topic | Finding and implementation |
|---|---|
| First-party advertiser | Business Messaging guide is expressly partner-oriented; examples include partner placeholders. Platform guidance covers sending on behalf of clients. No retrieved authoritative statement establishes the summarized first-party omission rule. `DOCUMENTATION_VERIFIED` remains false. Obtain the original verifiable Meta response/case or explicit current official contract. |
| Minimal Purchase | Preserve v27.0, correct configured WABA/WhatsApp dataset, Purchase, `action_source=business_messaging`, `messaging_channel=whatsapp`, original `user_data.ctwa_clid` unchanged/unhashed, actual LKR numeric value and original verified completion timestamp. No fbc/fbp, invented partner identifier, v19 example or additional customer fields. |
| Optional test and identifiers | Main-body docs mark test_event_code optional. No separate testing interface is needed for a genuine production event. Existing optional controlled-preparation status remains separate from mandatory production blockers. event_id/order_id stay omitted; shared/web documentation is not evidence for WhatsApp support. |
| Replay | Business Messaging FAQ says Meta does not assist deduplication. Preserve local stable purchase identity, one claim/attempt and uncertain-outcome fencing. Provider replay guarantees are not assumed. |
| Two datasets | Cross-dataset deduplication is not established; do not rely on it. Possible dual reception is a known commercial risk. Two received events do not establish two Ads Manager attributed conversions; different optimization signals do not prove mutually exclusive attribution. |
| Provider compatibility | Risk acceptance cannot override Meta requirements or validate an inaccurate event. No incompatibility ruling is invented; the applicable first-party submission contract remains unverified, so this draft cannot activate either exclusive or dual reporting. Contract review before enabling must cover the actual first-party dual-reporting use case, not merely connectivity. |

Sources include the official [Business Messaging guide](https://developers.facebook.com/documentation/ads-commerce/conversions-api/business-messaging/), [platform guidance](https://developers.facebook.com/documentation/ads-commerce/conversions-api/set-up-conversions-api-as-a-platform), [main-body parameters](https://developers.facebook.com/documentation/ads-commerce/conversions-api/parameters/main-body), and [Shopify Meta sharing](https://help.shopify.com/en/manual/promoting-marketing/analyze-marketing/meta-data-sharing). The guide says: “This guide is designed to support Business Messaging Partners ... on behalf of their clients.” The platform guidance says: “Work with your Facebook Representative to agree on an identifier for your platform.” Neither establishes a first-party omission rule. Preserve Shopify Enhanced/Maximum, native CAPI, catalogue, website tracking and normal sync. No source supports assuming every off-checkout sync sends Purchase, and none is needed to falsely claim exclusivity: the new commercial classification explicitly acknowledges that it may.

## Two independent duplicate concerns

**Cross-dataset risk:** immutable `CAPI_DUAL_REPORTING_RISK` evidence requires an active administrator, actual exact-order review, four affirmative boolean acknowledgements, distinct reviewed website/WhatsApp dataset references, current V2/privacy and original unattempted qualified intent. It binds the canonical/material purchase, V2 decision, original financial snapshot/time and current integration. It expires within 30 minutes and supports explicit immutable revocation. Fields state Shopify may report the same purchase; cross-dataset deduplication is unestablished; Meta attribution/ROAS may be overstated; the administrator accepts the commercial risk. `exclusive_ownership_verified` and `exclusive_ownership_claimed` remain false. Recording it never sends or flips a platform gate. Website dataset association is an administrator-reviewed reference, not a new live Shopify/Meta verification performed by this code.

**Local CRM duplicates:** unchanged stable unique order intent and durable transactional claim/attempt/receipt prevent a second send. No uncertain, accepted, permanent, suppressed or expired event can automatically replay. Both scopes recheck original eligibility, current consent/privacy, financial qualification, integration and reporting authorization immediately before HTTP. Unattempted prospective intents that fail local readiness are deferred for a one-minute readiness recheck so they cannot monopolize the queue; this creates no provider attempt and never replays an attempted event. Only the exact active first claim can use the private revalidation context; public preflight still rejects PROCESSING and all other claims. Revoked, expired or changed authorization stops HTTP and leaves a durable reconciliation fence. No global removal of mirror protection: absent valid separate risk approval or ordinary exclusive evidence, mirrors remain blocked. A per-order revocation is not overridden by prospective global risk approval.

## Prospective rollout — separate from the first event

New `CAPI_PROSPECTIVE_AUTHORIZATION` evidence can be approved only after:

- The ordinary official API contract is reviewed/verified in code and current privacy evidence is valid.
- One stable original intent has exactly one accepted attempt and an HTTP-200 ACCEPTED receipt for the current configured dataset, WABA, reviewed Graph version and LIVE mode.
- An active administrator recorded Events Manager/operational verification after that receipt, using the existing event-verification mechanism. A blocked/uncertain event, test-mode receipt, wrong dataset or assumed/mock approval cannot satisfy real production prerequisites.
- The administrator separately acknowledges all four dual-reporting risks, records an evidence reference and explicit expiry (maximum 30 days), and approves prospective scope through the existing readiness settings.

Approval captures the current maximum order ID and its own UTC creation timestamp. Only orders above that watermark whose order creation, intent creation and original payment event all occur at/after approval can enter the automatic queue. Old orders/drafts/purchases cannot be admitted by enabling the flag, changing later status or verifying a backdated event. No retrospective intent creation/reset. Every future purchase still needs original signed ad evidence, canonical association, confirmed order/full verified unrefunded payment, current V2 permission/privacy, valid original time and all current technical checks; physical delivery is not required. Revocation/expiry, changed policy/assets or invalidated first-event evidence stops the rollout. A dedicated selected authorization ID must match the latest immutable approval. Renewed approvals get new watermarks, not a backlog exception.

## Monitoring and financial truth

The existing preflight shows ordinary exclusive evidence and separate commercial dual-risk authorization. Existing history displays immutable risk/rollout reviews. Existing event outcomes/receipts include reporting classification, risk evidence ID, prospective authorization ID and potential cross-dataset duplication without asserting exclusive ownership.

`phase2k` in the existing read-only validator reports current authorization classification, prospective scope, intent/attempt outcomes, transport attempts, accepted/rejected/uncertain receipts and potential cross-dataset duplicate receipts. A local claim is distinguished from a known attempted HTTP request; older receipts with no transport marker are explicitly unknown. A request stopped before HTTP is not counted as a dual-reported event. Receipt acceptance is not advertisement attribution.

Actual qualified CRM net LKR in the examined order scope is reported separately from Meta conversion values. **The current Insights publication does not store Meta purchase conversion value; that field is explicitly null/unavailable, never replaced with CRM revenue, accepted amounts or zero.** Use secured Events Manager/Ads Manager exports to compare actual Meta values until a separately reviewed source provides them. Dates, account currency/FX, attribution window, dataset and action type must match before interpreting differences. Existing accounting, sales counts, profitability and frozen attribution are never updated from Meta values. Tests compare order/payment/attribution and both legacy/unified report financial KPIs before/after mocked acceptance; only technical accepted/attention counters change.

## Railway defaults — keep production disarmed

No variables were changed during development. After reviewed deployment these defaults are safe; absent new variables use these defaults:

```dotenv
META_CONVERSIONS_LIVE_SEND_ENABLED=false
META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false
META_CONVERSIONS_ACTIVATION_ORDER_ID=0
META_CONVERSIONS_ACTIVATION_EXPIRES_AT=
META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED=false
META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID=0
```

Preserve the existing API/attribution/auto-purchase CAPTURE flags, automatic verification, all assets/credentials/versions, Shopify/FX and financial settings. Capture is distinct from prospective transmission. Historical-backfill=true blocks these activation modes; no historical sending is implemented.

## First genuine purchase: conditional activation instructions, NOT authorized now

1. Stop until the mandatory first-party contract/provenance and applicability to this dual-reporting use case are authoritatively resolved and reviewed. There is no UI/environment override for the hardcoded official contract gate. Commercial approval alone cannot complete this step.
2. Choose one genuine naturally low-value purchase originating from an active real WhatsApp advertisement after signed capture was deployed. Do not use old Orders 39/40/41 with missing original evidence, fabricate a sale/click, or withhold normal Shopify processing. Verify exact selected opportunity/customer/order, original signed referral and valid click, confirmed order, actual fully verified LKR payment/original intent time within the supported maximum event age, current V2/privacy and no prior accepted/uncertain/terminal attempt. Confirm normally before payment; if a paid draft has no intent after later confirmation, investigate rather than re-recording payment or backfilling it.
3. In the existing Advertisement Intelligence → Conversion Events → exact purchase preflight, review evidence. Open “Separate administrator dual-reporting risk authorization”, enter the reviewed Shopify website dataset ID, factual authorization reference, expiry within 30 minutes and all four actual risk acknowledgements. Record acceptance. This records commercial risk only; exclusive ownership stays false. Changes require a fresh review; no blanket ownership override.
4. Keep live=false and prospective=false/authorization ID=0. In Railway set `META_CONVERSIONS_ACTIVATION_ORDER_ID` to that exact positive **CRM order ID** and `META_CONVERSIONS_ACTIVATION_EXPIRES_AT` to a timezone-qualified UTC instant less than 30 minutes ahead, no later than the risk authorization expiry. Use the existing Phase 2J mechanism. To calculate a 20-minute timestamp:

```bash
python -c 'from datetime import datetime,timedelta,timezone; print((datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat())'
```

5. After configuration redeploy, run in the Railway application shell:

```bash
python -m scripts.validate_meta_conversions_readonly
```

   Confirm repeatable-read/read-only, zero writes/HTTP, exact selected scope, latest risk evidence, every mandatory eligibility check and zero prior attempts. Check the actual existing dashboard preflight, not aggregate counts. Review expires/time must still be valid after redeploy.
6. Obtain separate explicit approval to transmit this exact purchase/value/time/dataset once. Only then may the administrator set `META_CONVERSIONS_LIVE_SEND_ENABLED=true`, keeping prospective=false and historical backfill=false. Use the existing worker; do not manually POST a parallel event or reset queue statuses.
7. After the first attempt of any outcome, immediately disarm: live=false, order ID=0, expiry empty; prospective remains false. Inspect the immutable intent/attempt/receipt and original source. No accepted/uncertain/rejected attempted event is automatically replayed. If acceptance is uncertain, retain reconciliation and inspect Meta evidence without resending. An unattempted configuration-blocked selected row may be reconsidered only through current exact-order approval, not bulk requeue.

## First-event operational verification

Select WhatsApp dataset **1739043604543960** in the correct Meta business; independently inspect Shopify website dataset **928559332209600**. These are supplied operational references to verify against existing actual configuration, not hardcoded routing. Use the genuine original UTC payment time, account UI timezone, source/channel and LKR amount. Confirm local one-event API response/receipt first; then Events Manager availability and Diagnostics separately. `events_received=1` means API acceptance, not attributed campaign Purchase, optimization success or accurate cross-dataset deduplication.

Use the existing event-verification control to record the exact submitted dataset and secured Events Manager/operational evidence after acceptance. The existing endpoint is `POST /api/meta-intelligence/events-manager/{original_internal_intent_id}` with the existing authenticated administrator/CSRF protections and a body containing the actual submitted `dataset_id` and factual `reference`; do not forge a receipt or call it merely to unlock automatic mode. It does not send a conversion.

In Ads Manager freeze the same reporting period, campaign/ad-set/ad level, account timezone/currency, actual click/view attribution window and metric definitions. Compare website and WhatsApp campaign Purchase counts/values with available total/placement-specific columns without summing overlapping totals. Record other sales and observation times. Two dataset events do not automatically mean two attributed conversions; no observed extra credit in a one-sale observation does not prove general safe deduplication. Transaction-level cross-dataset proof may be unavailable: optional WhatsApp order_id/event_id support is not established, and aggregated/modeled attribution, processing delay, FX and other purchases confound timing/value matches. Never invent browser IDs or expose original click/customer data to force correlation.

## Prospective automatic activation — only after first-event success and separate approval

1. Keep live=false, single-order ID=0/expiry empty, prospective=false/ID=0 after the first attempt. Confirm one actual accepted receipt for the current integration and genuine subsequent administrator operational verification. A local accepted status alone, manual customer agreement or an uncertain event does not qualify.
2. In existing Advertisement Intelligence → Meta Integration Settings open “Separate future-purchase automatic rollout”. Enter the stable **internal intent ID** of that first verified accepted event, reviewed website dataset ID, actual operational/administrator evidence reference and explicit timezone-qualified expiry within 30 days. Acknowledge all four commercial risks and record separate approval. The server rejects this now while the official contract remains unresolved or first acceptance/verification is absent.
3. Read the resulting immutable prospective **evidence ID** from existing history/`phase2k.prospective_rollout.evidence_id`. Verify its start timestamp and order watermark. Only purchases created after this approval are in scope; do not move the watermark or reset records to include earlier orders. Record approval immediately before activation. If activation is delayed or deliberately paused, obtain a fresh approval/new watermark before re-enabling so accumulated purchases are excluded; a still-active approval otherwise continues to cover its unattempted prospective cohort.
4. With live still false, set `META_CONVERSIONS_PROSPECTIVE_AUTHORIZATION_ID` to that exact numeric latest evidence ID, `META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED=true`, keep single-order ID=0 and expiry empty, and historical backfill=false. After redeploy run the same read-only diagnostic; rollout must show enabled/current matching approval, exact bounds and future-only eligibility. Single-order and prospective scopes are mutually exclusive.
5. After separate administrator go-live approval and all mandatory gates pass, set live=true. The existing worker selects only new eligible purchases above both order/time cutoffs. It rechecks current global/per-order risk, V2/privacy/withdrawal, financial state, original attribution, integration and own unique claim immediately before HTTP. No customer is automatically opted in and no past intent is fabricated. Ordinary Shopify sync and financial work continue unchanged.
6. Monitor the existing outcomes plus `phase2k` regularly and after deployments, credential/policy changes or permission withdrawal. Scope expiry/revocation/changed integration stops authorization; unauthorized old records do not regain validity by selecting an older evidence ID.

## Emergency disarming and rollback

Immediately set live=false and prospective=false; clear single-order ID/expiry and set prospective authorization ID=0. Revoke the relevant commercial risk or prospective approval using the existing readiness controls and factual reference. These actions authorize no resend and do not change business operations. Requests already handed to the provider cannot be recalled; uncertain outcomes remain reconciliation-required. Do not delete intents/attempts/evidence or copy an event into a second row.

Deploy/rollback only through normal review. No migration or DB downgrade. Before rollback disarm ALL modes: earlier revisions ignore prospective settings or the entire Phase 2J guard. Old versions also do not understand the new commercial classification; do not enable them on an assumption of dual-risk support. Keep immutable evidence and financial history intact. No merge/deploy/production setting change occurs automatically in this task.

## Acceptance evidence

[Actual tests](tests.md) and synthetic [desktop](screenshots/commercial-risk-1440.png) / [Android-sized](screenshots/commercial-risk-390.png) captures are included. Mocked acceptance, operational evidence and artificial local fixtures are not genuine Meta acceptance or authority for production activation. Financial invariance, PostgreSQL immutability/concurrency/read-only and backlog cutoffs are tested; physical Android hardware and actual Meta attribution are not verified here.
