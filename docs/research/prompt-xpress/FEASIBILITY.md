# Phase 1 — Prompt Xpress public tracking feasibility

Research date: **10 December 2026**. Repository: `Pixiepinks/pixiepinks_ledger`. Base main: **`64fd7ea`**, merged PR #257. Branch: `research/prompt-xpress-public-tracking`.

**Recommendation: CONDITIONAL GO for further authorized, read-only verification only. Automated tracking/dashboard implementation remains NO-GO until the live contract, access permission and identity/conflict gates below are verified.** Source architecture is compatible with a separate tracking dashboard, but live credential-free retrieval has **not** been established. No dashboard, adapter used by the app, scheduler, migration, application change or production mutation is included.

Evidence labels used throughout:

- **SOURCE-VERIFIED:** inspected latest-main source and relevant synthetic regression tests.
- **DEVELOPMENT-OBSERVED:** actual development connection attempts, with origin responses distinguished from proxy failures.
- **ADMINISTRATOR-REPORTED:** historical browser observations supplied in the request, not independently fetched/current values.
- **UNVERIFIED / PROPOSED:** no live evidence, or future design only.

The real shipment lookup key is intentionally omitted from these public artifacts. The operator supplies the exact administrator-provided number privately to the diagnostic; a fixed SHA-256 scope check rejects other values before any network request. The hash is a scope check, **not a secret or a substitute for authorization**. Synthetic test tracking numbers are not live probes.

## 1. Confirmed public tracking architecture

The administrator supplied the public entry route:

```text
https://web.promptxpress.lk/PublicTracking/TrackingStatus
```

with query parameter **`trackingNo`** for the single authorized shipment. This establishes the **provided entrypoint**, not its implementation or current accessibility. Development could not obtain its HTML, JavaScript or any courier-origin HTTP response. Therefore server-side vs client-side processing, initial shipment data, frontend dependencies, Fetch/XHR calls, response schema and session requirements remain **UNVERIFIED**. The URI's appearance is not proof of a server framework or JSON API.

The administrator reported In Transit, branch Avissawella, eight visible events, latest displayed update `December 10, 2026, 08:56 AM`, and no proof of delivery at that observation. These are reference observations only. Their current accuracy, time zone, pagination/completeness and underlying fields/selectors have not been verified. No POD image/signature was requested.

### Existing CRM authority map — source verified

| Business fact | Authoritative local source and qualifications |
|---|---|
| Canonical CRM order ID / displayed reference | `SalesOrder.id` / `internal_order_number`; do not substitute Shopify display names or use references to infer ownership. |
| Exact shipment ID / shipment reference | `SalesFulfillment.id` / `fulfillment_reference`, FK `sales_order_id`; one order may have multiple fulfillments and quantities. |
| Courier company | `SalesDeliveryDetail.courier_name` for the exact fulfillment; `CourierSlip.courier` is separately retained notification/slip evidence. |
| Operational tracking number / URL | `SalesDeliveryDetail.tracking_number` / `tracking_url`, unique delivery-detail row per fulfillment. They can be empty. A slip's `tracking` / `tracking_url` may disagree and cannot silently supersede them. |
| Dispatch instant | `SalesFulfillment.dispatched_at`, set using `datetime.utcnow()` by the audited transition. `SalesDeliveryDetail.dispatch_date` is date-only and not an exact instant. `CourierSlip.created_at` and `CourierSend.sent_at` are not physical dispatch times. |
| Local delivery status / recorded delivery instant | `SalesFulfillment.status` / `delivered_at`; `SalesDeliveryDetail.delivery_date` is date-only. These are CRM operational records, not verified live courier observations. |
| Order-level summaries | `SalesOrder.order_status` / `fulfillment_status`; individual transitions and the prepaid helper maintain different summaries. Do not treat an order summary as a substitute for shipment history, especially for split shipments. |
| Existing courier slip and private image | `CourierSlip.id`, `order_id`, nullable `fulfillment_id`, `image_id → CourierImage`; images live in database binary storage and may contain recipient PII. They are outside this public feasibility probe. |
| Notification state | `CourierSend.status`, `delivery_status`, `whatsapp_message_id` and snapshot are WhatsApp notification evidence. A notification marked delivered/read is **not** a delivered parcel. |
| Shopify association | `SalesOrder.shopify_order_id`, `SalesFulfillment.shopify_fulfillment_id`, separate `shopify_*` fields, `SalesFulfillmentItem` remote fulfillment-order/item IDs and `ShopifyFulfillmentOperation` reviewed requests. These do not establish courier delivery. |
| Operational audit | `SalesFulfillmentEvent` for local actions; `CourierEvent` for courier slip/notification actions. Neither currently stores an independent public-provider tracking timeline. |

Primary inspected sources: [models.py](../../../models.py), [courier_models.py](../../../courier_models.py), [courier_routes.py](../../../courier_routes.py), [courier_service.py](../../../courier_service.py), [courier_fulfillments.py](../../../courier_fulfillments.py), [prompt_xpress_delivery.py](../../../prompt_xpress_delivery.py), [sales_fulfillment_service.py](../../../sales_fulfillment_service.py), [shopify_fulfillment_service.py](../../../shopify_fulfillment_service.py).

### Tracking URL divergence and conflicts

**Both portals are still represented in current code:**

- `courier_meta.TRACKING_URL` and new slips use `https://web.promptxpress.lk/PublicTracking/TrackingStatus`. Exact approved Meta template verification pins that static URL. Existing slip URLs remain saved evidence.
- `prompt_xpress_delivery.TRACKING_URL` is still `https://www.promptxpress.lk/TrackItem.aspx#`. The prepaid helper stores/sends that legacy base URL and asks the customer to enter the tracking number. The fragment is not sent to the server.
- Generic `sales_fulfillment_service.update_delivery()` recognizes Prompt Xpress and forces the prepaid helper's legacy URL. Separately gated `courier_routes.prepare_shopify()` deliberately sets the new URL after calling that helper, before creating the existing Shopify preflight. This is a **local reviewed preparation**, not live tracking retrieval.
- The new static template base URL does not itself include a tracking query. The supplied deep link does. Appending a query to the approved Meta template or changing pinned verification values is outside this study and must not be done casually.
- The prepaid helper requires `MC` plus eight digits; `courier_service.tracking()` permits a broader tracking string. A future adapter must not assume all stored strings match the example or normalize different identifiers into the same shipment without verified rules.

`courier_fulfillments.project()` projects exact fulfillment/details and computes a review fingerprint over status/version/courier/tracking/URL/Shopify association. `selection()` automatically selects only a single eligible exact-order shipment, never a different order. `validate()` rejects a differing nonempty fulfillment tracking value unless **boolean** `tracking_reviewed=True` and the exact current review fingerprint are provided. Even after explicit review, a slip may retain its different tracking number **without updating SalesDeliveryDetail**. The UI explicitly states this. Saving/sending a slip is not dispatch; the separate actual-dispatch transition is separately confirmed. Historical notification snapshots remain independent evidence.

Synthetic tests reproduced the mismatch, explicit-review requirement, preserved fulfillment value, stale-review rejection, read-only projection, multiple shipments and cross-order rejection. **Production conflict counts and this shipment's order/fulfillment association were not queried.** A future tracking binding must quarantine disagreements and require explicit staff reconciliation. Do not poll both values or choose the newest slip by timestamp. A blank courier label is eligible for the current slip-selection UI but is not proof that Prompt Xpress owns the shipment; require an explicit reviewed provider binding. Do not identify a courier from the tracking prefix alone.

## 2. Exact verified public endpoint

**No public data API endpoint has been verified.** The only known tracking document route is the administrator-supplied entry URL above. No guessed API paths, private endpoints, alternate shipment numbers or subdomain enumeration were attempted. No public scripts/resources were available for inspection because the proxy denied the destination.

## 3. Request method and required parameters

The bounded connectivity attempt and diagnostic use **GET** on the provided document route, with only `trackingNo=<authorized number>`. This is not evidence that any internal tracking API uses GET or the same parameters. Actual form method/action, CSRF fields and Fetch/XHR method/body remain **UNVERIFIED**. No POST, booking or update request is part of this phase.

## 4. Authentication and session requirements

Merchant credentials are not configured or requested. It remains unverified whether a normal public request needs an anonymous session cookie, public form/CSRF token, JavaScript, CAPTCHA, login, signed lookup token or bot protection. The diagnostic accepts ordinary transient response cookies inside its two-request client but retains neither cookies nor values. It never supplies user credentials, follows an authentication redirect or solves a challenge. Challenge markers are structural flags only, not a declaration that access is permitted or blocked.

A public document loading in an administrator's desktop browser does not establish that server-side retrieval works, that a Fetch/XHR endpoint is unauthenticated, or that automated reuse is permitted.

## 5. Sanitized sample response / actual evidence

There is **no courier response body to sample**. The actual development evidence is a proxy failure, not courier HTTP 403:

```json
{
  "result": "PROXY_CONNECT_REJECTED",
  "proxy_connect_status": 403,
  "courier_http_status": null,
  "response_content_retained": false,
  "recipient_data_retained": false,
  "pod_requests": 0
}
```

See the complete sanitized [development evidence](evidence/development-connectivity.json). No fabricated JSON shipment response, field selector or status is presented as real.

The opt-in Railway diagnostic reports bounded structure only: response HTTP status/MIME, redirect classification without Location contents, cookie/auth-challenge **presence** without values, HTML tag/form/input/script counts, inline network-library markers and legal-link marker counts. For an unexpected JSON document response, it emits only allowlisted schema names/types and array counts; arbitrary keys and all scalar values are omitted/redacted. It does not print raw HTML, page text, resource URLs, tracking number, recipient data, event narratives, signatures or POD links/images. Synthetic fixture structures are test inputs, not verified portal contracts.

## 6. Available shipment fields

**All live fields are currently UNVERIFIED.** No field may be used as an operational source until its actual selector/key and semantics are observed.

| Requested field | Actual source key / HTML element | Current evidence and sanitized example | Type / timestamp / reliability |
|---|---|---|---|
| Tracking number | Unknown; only request parameter `trackingNo` is supplied | Request scope known; no returned number verified. | Request string; response type/normalization unknown. |
| Current status | Unknown | Administrator-reported historical `In Transit`; not current verified data. | Display text reported; underlying type/semantics unknown. |
| Current branch | Unknown | Administrator-reported historical `Avissawella`; not current verified data. | Display text reported; branch identity vs free narrative unknown. |
| Complete tracking history | Unknown | Administrator saw eight events; total completeness/pagination unknown. | Could be HTML rows/JSON list; neither established. |
| Courier event timestamps / latest update | Unknown | Administrator-reported `December 10, 2026, 08:56 AM`. | Displayed minute precision; serialization/time zone unknown. Do not assume UTC or silently apply +05:30. |
| Dispatch / acceptance timestamp | Unknown | Not established. | Unknown; not necessarily the first visible event. |
| Out-for-delivery | Unknown | Not observed independently or documented. | Unknown; no mapping supplied. |
| Delivered indicator | Unknown | Not established. | Unknown; never infer from WhatsApp message delivery. |
| Actual delivery timestamp | Unknown | Not established. | Unknown; no value/date inferred. |
| Failure reason | Unknown | Not established. | May contain free-text PII; require strict sanitization and verified categories before storage. |
| Return-to-sender / returned | Unknown | Not observed independently or documented. | Unknown; these may be distinct milestones. |
| Proof-of-delivery availability | Unknown | Administrator reported unavailable at observation; **current availability unknown**. | Boolean/marker semantics unknown. Do not retrieve POD material to determine it. |

No recipient names, addresses, signatures or POD images were retrieved or retained in the investigation. The provided number is the only intended shipment; no live shipment enumeration occurred.

## 7. Tracking history availability

An eight-event view is **administrator-reported** only. A future investigation must verify initial HTML vs dynamic loading, pagination/truncation, stable event IDs, ordering, duplicate events, timestamp precision/time zone and whether descriptions contain PII. Do not equate an array length or rendered row count with a complete shipment timeline. The probe deliberately does not extract event narratives or timestamp values.

## 8. Observed courier statuses and proposed mapping

| Courier value | Evidence | Proposed CRM candidate | Activation |
|---|---|---|---|
| `In Transit` | Administrator-reported historical view; live key/semantics unverified | `IN_TRANSIT`, subject to confirming the exact provider value/field and meaning | **Not active; not a local status update.** |
| Any other value | Neither independently observed nor officially documented here | **UNMAPPED** | None. |

Existing local fulfillment statuses include DISPATCHED, IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERED, DELIVERY_FAILED, RETURN_TO_SENDER and RETURNED, plus packing/cancellation states. Their existence is not evidence of identical courier values. Do not invent mappings, infer terminal delivery from wording, regress a terminal local record, skip invalid local transitions or copy provider status into local order/payment/loyalty/CAPI state. Courier-reported status must remain separately labeled.

## 9. Access permission and automated-retrieval options

Public terms, robots directives, API documentation, rate limits and bot/IP restrictions could not be reviewed: the Cloud proxy blocked the host before origin TLS/HTTP. There is **no evidence of courier prohibition**, but also **no verified permission for scheduled automated access**. A publicly accessible lookup is not by itself permission to scrape or synchronize.

| Option | Technical evidence now | Decision / next proof |
|---|---|---|
| A. Public structured API | No verified endpoint, schema, session contract or usage terms | Preferred **if** normal public frontend traffic demonstrates it and permitted access is established. Do not guess/private-probe endpoints. |
| B. Server-side HTML | Entry document supplied, no HTML obtained | Fallback only if the required data is in HTML, stable selectors are verified and terms/robots allow it. |
| C. Browser automation | Administrator says their browser works; Cloud browser route not established | Last resort only if permitted. Use one authorized shipment, block image/POD/media requests, observe normal frontend requests, and stop at CAPTCHA/login/access restrictions. No stealth, IP rotation or security bypass. |

An explicit prohibition or required merchant authorization makes that credential-free integration approach NO-GO. Ordinary cookies/tokens must not be harvested from the administrator's authenticated session to circumvent controls. If permission cannot be established publicly, courier confirmation or an authorized feed/export is a dependency; this study cannot promise independence from courier assistance.

## 10. Development connectivity

The actual checks, with supplied proxy/CA policy preserved:

1. Normal sandbox GET `/robots.txt`: proxy bridge unreachable, no origin response.
2. Same read-only GET outside the sandbox: **CONNECT tunnel rejected, proxy 403**, no origin response.
3. One GET to the exact supplied authorized tracking document: same **proxy CONNECT 403**, no origin response; body discarded.

Current observed/enforced Cloud policy does not include `web.promptxpress.lk`. No direct-IP/DNS route, alternate host, proxy removal, TLS disabling, browser evasion or additional shipment was attempted. This establishes a **development egress restriction**, not a courier failure, authentication requirement, TLS incompatibility, forbidden robots rule or Railway result. The origin's redirects, certificate compatibility, HTTP status and MIME remain unknown. Browser automation would not establish a permitted bypass of this managed destination policy.

If the environment owner later allows the exact host in Cloud settings, recheck observed policy and repeat a fresh, bounded normal request. Follow only publicly delivered resources/ordinary requests after access and public usage rules have been reviewed. No environment change was made by this task.

## 11. Railway verification instructions — operator only

**Do not execute against production automatically.** The diagnostic is not imported by the app and contains no database/application/settings imports, scheduler, writes, Meta or Shopify client calls. It is inert by default. A live invocation requires a private interactive terminal and the exact authorized number; other inputs are rejected before networking. No new environment variables or credentials are required.

After the diagnostic-only change has been reviewed and made available through the normal approved deployment process, from Railway `/app`:

```sh
python -m scripts.probe_prompt_xpress_public_tracking
```

Expected default: `NOT_EXECUTED`, zero requests and no database access.

For the separately authorized one-off live connectivity check:

```sh
python -m scripts.probe_prompt_xpress_public_tracking --execute
```

Enter **only the tracking number provided in the administrator's request** at the private, non-echoed prompt. Do not put it in public command logs, environment variables, shell arguments or a commit. The script fails closed if terminal echo cannot be disabled. The request still carries it to the normal public courier route; treat the number as a sensitive lookup key, not an anonymous identifier.

Limits: maximum two GET attempts (robots, then the authorized document); no automatic retries; connect timeout 5 s, read timeout 8 s, pool/write timeout 3 s; streamed body at most 256 KiB with a 20 s body-processing budget; TLS verification and supplied proxy/CA configuration retained. The body budget is not a promise of a strict two-request wall-clock deadline: individual connect/read limits still apply. Redirects are **never followed**. Unsupported compression is not decompressed. No JavaScript, CSS, images, POD or other subresources are fetched.

- An applicable robots disallow (including query-specific rules), robots authentication/redirect/error/throttle, unsupported wildcard/end-anchor rule, or crawl-delay/request-rate rule stops the probe before tracking. The operator must review access; the script does not work around it.
- Robots 404 means **not published**, not permission. Robots without a relevant disallow also does not establish permission. Terms/access review is still necessary.
- Tracking redirects, access challenges, throttling and incomplete bodies require review. A successful structure probe is not a verified shipment parser or approval for scheduling.
- Output remains sanitized; share only this output for the next investigation. Do not attach raw page/HTML, a full HAR, cookies, names, addresses, POD URLs/images or signatures.

Railway may have different connectivity from Cloud. Its result is currently **NOT TESTED**. Even if Railway can fetch the page, a structured endpoint/HTML contract and allowed use still need verification. Existing `python -m scripts.validate_courier_readonly` is a separate PostgreSQL READ ONLY inventory diagnostic; do **not** add `--verify-meta` for this study, because that would make Meta requests. Neither existing diagnostic nor any production command was executed here.

## 12. Recommended dashboard location

**PROPOSED, not implemented:** dedicated `/crm/delivery-tracking` workspace inside the existing CRM, linked from the [Fulfillments header/module](../../../templates/fulfillments.html), with exact-shipment links from [Courier Dispatch](../../../templates/courier.html) and the existing order. Reuse the [base navigation](../../../templates/base.html), SalesOrder and SalesFulfillment; do not build a duplicate order/customer system.

Columns: order/shipment reference, courier/tracking binding, local operational status, separately labeled latest courier status/branch, last successful check, freshness/error, unresolved association conflicts and explicit per-shipment refresh. Timeline uses sanitized provider events, not WhatsApp delivery receipts. Preserve existing shipment/order links and visibility; multi-shipment orders stay separate. A failure preserves the last successful observation and visibly marks it stale.

## 13. Proposed data model / migration assessment

A future **additive migration is likely necessary**, subject to separate approval after provider verification. Existing models lack an independent courier timeline, immutable observations/schema provenance, per-subject sync state and durable refresh leases. Do not overload `CourierSend.delivery_status`, notification snapshots, delivery remarks or local fulfillment status with fetched history.

Proposed entities (exact names/schema are not commitments):

1. **Tracking binding**: order/fulfillment FKs, provider, exact normalized tracking key under verified provider rules, optional reviewed slip FK, source/review fingerprint/version/actor, active/conflict flags and timestamps. Default source is the exact fulfillment's delivery detail. Missing/nullable slip association and conflicting tracking require review before polling. Never merge shipments/orders using names, phone numbers, newest slip or tracking alone. Detect cross-order reuse and quarantine ambiguity.
2. **Provider observation/events**: binding FK, source endpoint/schema/parser version, fetched-at UTC, bounded provider status/branch, verified event identifier or deterministic dedup fingerprint, provider-reported time with original precision/time-zone provenance and optional verified UTC interpretation. Keep raw provider status separate from a versioned normalized candidate; unknown values remain unmapped. No raw response, recipient narrative, address, POD file/signature or credential storage. A boolean POD availability marker may be stored only after its semantics are verified.
3. **Sync state / attempts**: binding FK, latest successful observation, last attempt/error class, next permitted attempt/backoff, durable claim token/lease and idempotent attempt key. One in-flight request per provider/tracking binding; cache compatible requests only after identity review. Never let polling change operational/payment/Shopify records as a side effect.

A provider-event source timestamp may be missing, local-time-only or backfilled. Keep source and fetched times separate; do not use fetched time as actual delivery time or assume the oldest visible event equals acceptance/dispatch. Local `SalesFulfillment.dispatched_at` remains CRM evidence, not a replacement for courier acceptance.

**Phase 1 adds none of these tables or migrations.**

## 14. Synchronization strategy

**PROPOSED and disabled; subject to permitted access/rates:** outstanding, correctly bound dispatched shipments approximately every two hours, with jitter, a cache and conservative single-request concurrency initially. This is not a verified courier SLA or permitted rate. Volume matters: N outstanding shipments at two-hour intervals implies up to **12 × N lookups/day** before caching/terminal suppression; a portal relying on HTML may add robots/asset overhead. Obtain a permitted request budget before choosing frequency.

Use a database-backed lease/claim rather than one uncoordinated thread per web replica. Follow existing durable claim patterns, but implement the provider job in an independently gated module only after approval. Check leases, conflict state, next-attempt time and global/provider switches before network work. Honor Retry-After and documented limits, exponential bounded backoff with jitter, a circuit breaker for 401/403/CAPTCHA/prohibition, and no aggressive retries. Manual administrator refresh must share cooldown/cache/claim safeguards and cannot bypass access restrictions.

Stop routine polling only after a **verified provider terminal delivery/return** under verified semantics; unknown states remain visible/unmapped, not guessed terminal. Permit separately audited manual review if the provider corrects history. Preserve last success on errors; never mark a parcel delivered because polling stopped or a notification was delivered. No local order/payment/Shopify/CAPI/loyalty status changes in the initial observational integration.

[Procfile](../../../Procfile) runs `uvicorn railway_ingress:app`; [railway_ingress.py](../../../railway_ingress.py) delegates application/lifespan to main. Existing [main.py](../../../main.py) starts question, collection, notification, retail and Meta-related workers with feature gates. [meta_intelligence_worker.py](../../../meta_intelligence_worker.py) delegates existing verification/FX/advertising work; [collection_send_queue.py](../../../collection_send_queue.py) demonstrates durable leases. These are architectural precedents, **not** a reason to attach public tracking to a financial/Meta job or assume a single Railway instance. No tracking scheduler currently exists in these inspected modules, and none was activated.

## 15. Security, privacy and permissions

- Public lookup keys can reveal shipment details; restrict UI visibility/export/logging and avoid public links containing actual customer tracking values in research artifacts.
- Future endpoint allowlist must fix HTTPS origin and verified path/method; reject arbitrary URLs, unsafe redirects, credentials in URLs and SSRF. Reverify TLS normally and retain platform network policy.
- Reuse exact order/fulfillment and conversation visibility/ownership checks. A future view/refresh/reconcile/settings grant should be explicit and least-privilege; administrators control provider access policy and conflict resolution. Do not automatically grant tracking visibility to unrelated staff.
- Store only verified operational fields; strip/free-text-redact recipient information before persistence. Do not fetch/store proof-of-delivery images/signatures. Existing courier slips contain private PII and must not be used as public tracking data samples.
- Audit manual refresh/binding changes and parser/mapping versions. Treat tracking conflicts as identity errors, not an invitation to query both shipments.
- Keep all production flags, customer privacy, Meta CAPI, reporting, Shopify and financial controls unchanged. Tracking observations must not create bookings, notifications, payments, fulfillment mutations or conversions.

## 16. Effort and dependencies

Planning estimates only; **not authorization or a delivery promise**:

| Follow-on work, after access permission | Estimated engineering effort |
|---|---|
| Verify permitted public endpoint, fields, session/rate/time-zone contract | 0.5–2 days if access/evidence is available; unknown external wait if blocked. |
| Structured adapter + fixtures/privacy/status normalization | 1–2 days; HTML 2–4 days; permitted browser-only retrieval 3–5+ days plus runtime/maintenance review. |
| Reviewed bindings, additive schema, durable sync/cache/backoff and observability | 2–4 days. |
| Dedicated dashboard, permissions and operator conflict workflow | 2–3 days. |
| Regression/security/restart/operational acceptance | 1–2 days. |

Public structured retrieval is the preferred lowest-complexity path; these ranges overlap and should not be treated as an exact sum. Provider terms, accessibility, volume budget, sample statuses, timestamp semantics, exact-shipment conflict review, future migration approval and actual Railway verification are dependencies. Browser-only retrieval requires separately reviewed sandboxing/resource blocking and lawful use; no stealth tooling is proposed.

## 17. Remaining blockers / evidence needed

1. Exact host absent from Cloud allowlist; no HTML, frontend resources or normal XHR observed.
2. Actual public usage terms, robots and rate/anti-automation rules unreviewed; technical access is not permission.
3. No verified API/HTML schema, source selectors, session contract, event completeness, timestamps/time zone, failure/return/POD semantics or status dictionary.
4. Railway result pending the administrator's one-off private-input probe; Cloud and Railway paths must not be conflated.
5. This authorized shipment's local order/fulfillment/tracking reconciliation and production conflict prevalence were not queried. Source-level conflict handling is verified with synthetic records only.
6. A future dashboard/schema/scheduler/permissions rollout needs separate approval. No production probe, status update, booking, message or synchronization has been authorized by this report.

Next useful evidence is the sanitized Railway output or restored permitted development access. If subsequent normal public access reveals a prohibition or credential requirement, stop that approach and reassess with the courier; do not bypass controls.

## 18. Final decision, deliverables and verification

**CONDITIONAL GO: continue the authorized read-only feasibility study. NO-GO: production public-tracking integration, live dashboard statuses and automatic synchronization at present.** The local architecture and safe diagnostic are ready for review, but live credential-free retrieval and allowed automation remain unproven. The administrator's historical browser observation is useful evidence of a past human interaction, not an API contract or current delivery state.

Changes are limited to this report/evidence, [an isolated opt-in diagnostic](../../../scripts/probe_prompt_xpress_public_tracking.py) and [its synthetic tests](../../../tests/test_prompt_public_tracking_probe.py). No existing application module, template, model, migration, environment variable or scheduler is changed. Rollback is simply removing/reverting these research artifacts; there is no database or live tracking state to reverse. Making the diagnostic available in Railway requires normal reviewed delivery, not automatic deployment by this task.

Actual checks:

```sh
python -m pytest tests/test_prompt_public_tracking_probe.py -q --disable-warnings
# 24 passed (0.40 seconds); all HTTP is mocked.

python -m pytest tests/test_courier_autofill.py::test_exact_projection_and_read_only_get tests/test_courier_autofill.py::test_missing_review_fails_closed_and_conflict_needs_boolean_ack tests/test_courier_autofill.py::test_stale_review_blocks_save_without_side_effects tests/test_courier_autofill.py::test_multiple_explicit_and_cross_order_selection -q --disable-warnings --maxfail=1
# 10 passed (12.74 seconds); existing tests, synthetic records/transports only.
```

**34 distinct tests passed.** Probe tests cover default inertness, private input, single-shipment scope rejection, query-specific robots exclusions, conservative wildcard/fractional-delay handling, UTF-8 BOM rules, rate/access stops, no redirects/retries/resource requests, strict TLS/supplied proxies/bounded timeouts, bounded/compressed bodies, challenge markers, JSON/HTML privacy, sanitized exceptions and no application/database imports. Existing tests confirm exact read-only shipment projection and deliberate conflict/review semantics. These tests do **not** prove live public portal parsing or permission. No application build/deployment is needed for research review. No production command, merge or deployment was performed.
