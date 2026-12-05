# Phase 2D — Read-only Advertising Intelligence Investigation

Date: 5 December 2026 (Asia/Colombo). Repository inspected: `Pixiepinks/pixiepinks_ledger`, main **5067ba672a2f918d8e28046a26bf636374629ac8**, merged PR248.

**Evidence labels:** SOURCE = repository inspection; SYNTHETIC = isolated regression reproduction; OPERATOR = supplied production observation; UNVERIFIED = requires production or external evidence. No production database, Meta account or Shopify order was accessed. No existing application file, reporting module, navigation, environment variable, order, payment, opportunity, attribution or ownership decision was changed. The only code additions are an isolated, unregistered diagnostic and its tests.

## 1. Executive summary

1. **The two modules share their Marketing API cache already.** Both read `meta_ads_daily`/`meta_ads_sync`; the new module reuses the existing GET-only client/worker. Their differing lead/revenue numbers principally come from different CRM evidence models, dates and financial projections—not separate advertising accounts or an independent spend cache.
2. **Legacy “confirmed orders” are actual attributed CRM order records, not just customer labels.** Confirmed/processing/dispatched/delivered status does not establish payment verification. The observed 16 and 10 do not prove 16/10 paid purchases.
3. **A source-confirmed currency selection explains how real LKR revenue can become a USD 0 headline.** Legacy code keeps verified revenue in original currencies, selects the advertising account currency for its headline and excludes other currencies from ROAS without converting them. SYNTHETIC reproduction: one confirmed, fully verified LKR1,000 order → one verified order, USD0 headline, LKR1,000 in `foreign_revenue`. A separate reproduction shows a VERIFIED payment label without reviewer metadata contributes no verified legacy revenue. **Which mechanisms explain the actual 16 production orders is not yet known.** The report must not claim every one is verified, foreign-currency or defective without the diagnostic results.
4. **Thumbnails can reuse existing referral-preview infrastructure.** They are received in WhatsApp referral metadata, not fetched through new Marketing creative fields. The earlier Phase 2C investigation missed this reusable display path. Its inability to verify new creative API fields does not prevent reuse of the existing protected CDN preview service.
5. **New intelligence financial metrics currently depend on outbox intents/snapshots.** Zero attributed paid orders is not proof that all CRM sales are unpaid; it can also mean no qualifying prospective attribution/intent/snapshot exists. Verified internal sales reporting should eventually be decoupled from permission to prepare/send CAPI events, while preserving immutable attempted snapshots.
6. **OP-923 is not production-verified here.** The operator's receipt confirmation is not CRM financial verification, and neither its Bicycles flow nor ad ID proves a genuine retained click. Do not create a replacement order or alter payment/status. First inspect exact existing order candidates, receipt metadata, original referral chronology and canonical opportunity association.
7. **Shopify duplication remains credible and unresolved.** The reported 21 Shopify server events and 21 CRM-created orders are correlation, not exact order-level matching. Separate datasets and tags do not establish exclusion from Shopify's native reporting. Keep live/historical sending disabled and unresolved ownership blocked.

## 2. Existing Ad Analytics architecture

Sources below refer to the fixed main revision above. Paths and line references can be opened in that revision; no running code was edited.

| Layer | Repository source | Function / behavior |
| --- | --- | --- |
| Historical referrals | `models.py:580` | `WhatsAppMessageReferral`, table `whatsapp_message_referrals`; one per local message; source ID/type, media/source URLs, text, optional ctwa_clid and captured_at. |
| Message / conversation / lead | `models.py`; `crm_analytics_tracking.py:23` | Original message/provider ID and created_at, conversation phone identity and Lead.whatsapp_conversation_id. `identity()` normalizes historical phone identity; it is not registered-customer ownership proof. |
| Historical report | `meta_ads_report.py:37` | `report()`, private read-only joins over referrals/messages, normalized phone identities, conversations, leads, actual orders and verified payment rows. |
| Cache | `meta_ads_models.py:6`, `:34` | `MetaAdsDaily` / `MetaAdsSync`: daily account+level+entity+date unique facts, original currency, hierarchy, actions, delivery status, timestamps and synchronization diagnostics. |
| API | `meta_ads_routes.py:25` | `/crm/ad-analytics`, `/crm/ad-analytics/ads/{ad_id}`, `/crm/ad-analytics/api`, `/export`, `/diagnostics`, POST `/sync`. Viewer requires ADMIN or `ad_analytics` managed grant; financial export/admin synchronization restricted further. |
| UI | `templates/meta_ads.html`, `static/meta_ads.js:10` | Legacy KPI/grid, campaign/ad-set/ad filters, inquiry/order detail and protected referral thumbnails. |
| Capture | `main.py:395–466`, `:1551`, `:1714` | Inbound webhook validation, transactional original message/referral storage, optional prospective private capture, assignment and ad-flow hooks. |
| Assignment | `models.py:691`; `ad_assignment_service.py:85` | `ad_assignment_rules` and audit records; exact stored inbound referral/source matches, current staff ownership handling. Not a financial attribution ledger. |
| Flow | `ad_flow_models.py:14–45`; `ad_flow_service.py:103` | `ad_flow_rules`, `ad_flow_executions`, audits, message/conversation/run/rule-version relationships. Runs use the saved question engine; flow execution is not evidence of purchase or payment. |

## 3. New Advertisement Intelligence architecture

`meta_intelligence_models.py` defines `meta_referral_evidence`, `meta_opportunity_attribution`, `meta_purchase_intents`, `meta_conversion_attempts`, policy and audit. `meta_phase2_models.py` adds immutable API/readiness evidence, FX versions, reviewed destinations, exact purchase ownership, acceptance receipts, Events Manager references and metric-publication evidence.

`meta_intelligence_service.py:23` captures private evidence only prospectively when enabled and passed verified context. `attribution()` (`:46`) binds first/last actual evidence within the local 30-day opportunity-creation model, consumes selected referrals, checks canonical identity/conflicts and explicit order links. `eligibility()` (`:90–118`) requires a single exact opportunity/order relationship, canonical identity consistency, qualified financial evidence, confirmed attribution, and Shopify ownership where mirrored. The worker additionally requires explicit per-order CRM ownership and all connection/privacy/contract/live gates (`meta_conversions_worker.py:14–41`).

`meta_intelligence_report.py:20` reads the shared ad cache but separate private CRM evidence. Captured inquiries are evidence rows, not historical unique contacts (`:76`); qualified opportunities use explicit attribution and opportunity creation dates (`:103`); paid/revenue metrics join intents, orders, attributions and selected evidence, requiring a usable snapshot value and excluding changed/suppressed financial evidence (`:25–28`, `:81–102`). Main `meta_intelligence_worker.py` shares the old Marketing synchronization and adds optional connection verification. `meta_operations.py` supplies diagnostic/review projections, not historical attribution backfill.

Routes/UI: `/crm/advertisement-intelligence`, `/api/meta-intelligence/*`, `meta_intelligence_routes.py`, `templates/meta_intelligence.html`, `static/meta_intelligence.js`. Management report access is ADMIN or SALES_MANAGER with the analytics grant (`meta_intelligence_routes.py:16`); settings, exports/operations and conversion actions have additional administrator restrictions. This differs from the legacy viewer grant and must not be silently broadened or removed during consolidation.

## 4. Shared entities and actual KPI sources

| KPI | Legacy Ad Analytics | Advertisement Intelligence |
| --- | --- | --- |
| Spend / impressions | Selected daily cache facts, original account currency. | Same cache, ad-level grouping; original USD plus exact-date reviewed LKR conversion. |
| Reach | Single day/entity only; multi-day unique reach unavailable. | Same limitation. Do not sum daily or cross-ad reach into unique people. |
| Meta messaging | Cached `actions` parsed into `messaging`, official attribution windows. | Cache reusable; not equivalent to signed CRM referral count. |
| Leads / inquiries | Union of normalized phone identities with retained qualifying ad referrals in the reporting period; per-ad membership can overlap. | Captured private evidence rows in the period; not necessarily unique people or clicks. |
| Confirmed orders | Actual SalesOrder rows created in period with explicit conversation/consistent order phone, latest preceding ad touch within 30 days, confirmed-or-later status, not known cancelled/returned/refunded. | Separate paid/qualified projections; do not import legacy count as paid orders. |
| Verified revenue | Full same-currency VERIFIED receipts **with verified_at and verified_by**, positive total and confirmed-or-later non-excluded order. Capped to order grand total; grouped by original currency. | Current report uses qualified intent snapshots and explicit attribution, LKR-only financial path. |
| Headline revenue / ROAS | Selects revenue matching advertising currency; other currencies remain `foreign_revenue`. No FX. | LKR revenue / tracked API LKR spend; missing FX produces unavailable spend/ratios. ROAS is not profit. |
| CPL / CPO / conversion | Spend / normalized leads; spend / confirmed orders; confirmed orders / leads. Period activity, not a closed purchase cohort. | Cost per captured inquiry/qualified opportunity/verified attributed order, separate captured-click cohort conversion definition. |
| Accepted Meta events | Not established by lead/order counts. | Explicit delivery status/receipt; separate from Events Manager presence and ad attribution. |

OPERATOR numbers match legacy formulas arithmetically: 272.26/1165≈0.23; 272.26/16≈17.02; 16/1165≈1.37%; 122.22/1016≈0.12. That supports the reporting-definition interpretation but independently verifies none of the underlying production records.

## 5. Historical evidence availability and chronology

The referral table stores an allowlisted subset, not a complete immutable original webhook JSON blob. The historical schema **can** retain source ad ID/type, sanitized original allowlisted referral fields, ctwa_clid, local message FK, original WhatsApp provider message ID and message timestamp (`models.py:580`; `whatsapp_referral_service.py:47`). The referral table has no direct conversation/opportunity/order FK. Historical conversation association is derived through messages/phone identity; leads use an explicit conversation FK; flow executions independently link messages/conversations/runs; orders retain explicit CRM conversation/lead/customer references; new opportunity association is stored in `meta_opportunity_attribution`.

Captured_at is storage time, not necessarily original ad click or purchase time. The reports use message created_at; the webhook parses the provider timestamp when available and can fall back to receipt time (`main.py:1700–1706`). Do not assume every legacy created_at independently proves original provider chronology. A legacy ctwa_clid column being defined proves neither population nor original signature validation for every historical row. Migration `20261024_10_whatsapp_message_referrals.py` adds the column; migration `20261204_68_meta_intelligence.py` explicitly performs no seed/backfill. New evidence can therefore be a small prospective subset of extensive historical referrals. Missing new evidence is not automatically a webhook defect.

Legacy “unresolved referral identities = 0” means retained selected referrals could be normalized into the historical identity model. It does **not** prove ctwa_clid presence, canonical registered customer identity, verified payment, exact order ownership or Meta eligibility.

Five levels must stay distinct:

1. Retained advertisement association (numeric ad ID/source on a message).
2. Conversation/activity historical attribution (legacy last-touch normalized identity heuristic).
3. Exact opportunity attribution (canonical identity and bounded, selected actual evidence).
4. Verified financial attribution (exact order plus canonical receipt/refund/reconciliation evidence).
5. CAPI eligibility (real captured usable click, actual event time, per-order reporting ownership, privacy/official contract and runtime gates).

Never derive a missing click ID from an ad ID, message ID, customer number or flow.

## 6. Exact zero-revenue source mechanism and production uncertainty

`meta_ads_report.py:143–182` performs the order/receipt checks; `:174–178` selects headline revenue with `revenue_by_currency.get(currency, Decimal(0))` and places the rest into `foreign_revenue`. Summary aggregation at `:188–204` repeats same-currency selection. `static/meta_ads.js:18` labels that amount “Verified sales revenue” in account currency. `foreign_revenue` is shown only in the single-ad detail (`:23`). **There is no dated FX lookup in this path.** Adding a rate to the new module cannot fix the old headline automatically.

SOURCE/SYNTHETIC established: a verified LKR purchase and USD advertising cache can generate USD0/ROAS0 while preserving LKR revenue separately. The business-facing zero is potentially misleading: it conflates zero same-currency revenue with excluded foreign-currency revenue. Recommend showing unavailable/comparability warning plus original LKR revenue and clearly defined dated spend conversion, not inventing USD revenue.

Other possible production causes: no VERIFIED receipt; receipt lacks timestamp/reviewer; mismatched receipt currency; incomplete amount; wrong order/conversation phone relationship; referral outside the order's last-touch window; missing explicit order link; cancellations/refunds; different order/reporting dates or Meta account timezone. Confirmed status alone does not satisfy these tests. **The exact per-order production breakdown remains UNVERIFIED.** The isolated diagnostic records each relevant blocker and separates currency exclusions from absent financial qualification.

A second SOURCE finding: new report revenue is coupled to `MetaPurchaseIntent.snapshot`. An otherwise real internal sale can be absent when prospective attribution/intent creation never happened or eligibility blocked snapshot preparation. Live OFF alone does not force revenue zero: the worker can retain a valid snapshot in BLOCKED_CONFIGURATION (`meta_conversions_worker.py:40–41`). No intents/snapshots, however, means no revenue through this report query. Do not use historical backfill or fake events to repair a reporting display; design a separate read-only verified-sales projection later.

## 7. Confirmed order reconciliation findings

Actual production order references are unavailable here; the requested order-level reconciliation has not been manufactured. `synthetic-readonly.json` demonstrates the output format only and is expressly not OP-923 or the operator's 16 orders.

The prepared preview includes legacy ad association, actual order ID/reference/status/currency/amount, same-currency qualified receipt total, missing verification metadata, known refund/cancellation exclusions, original verified revenue, headline-currency exclusion, explicit opportunity counts and Shopify references/reconciliation state. Unattributed orders are listed separately. It does not change an association or select a newer order automatically.

A same registered customer/conversation/lead can have legitimate multiple orders. Multiple candidates mean “review before creating or linking,” not a finding that duplicates exist. Financial truth, historical ad association and CAPI reporting responsibility are separate reconciliation steps.

## 8. OP-923 investigation result

**OPERATOR:** agreed LKR38,550; ad52612093434849; Bicycles flow; creation 27 November; Awaiting Payment / Paid—Verification Required; no latest active order displayed; receipt received according to operator.

**UNVERIFIED:** actual canonical customer/order FK, legacy JSON order hint, original matching ad referral and timestamp, genuine retained click, new private capture/selected attribution, existing linked/unlinked order(s), receipt rows/verification, Shopify draft/completed order and per-order reporting ownership. A blank “latest active order” panel does not prove no historical or unlinked order exists.

The diagnostic inspects the requested opportunity ID, exact conversation referrals and chronology, canonical resolver conflicts, explicit opportunity order, legacy JSON order hint and exact registered-customer/conversation/lead candidate orders. Customer-wide candidates are explicitly unverified for this particular purchase. It lists flow execution/rule versions separately from current rule flow configuration and never exposes customer answers/message bodies. It reports existing local eligibility without preparing an intent.

**Conclusion now:** OP-923 is not established as currently eligible. It may be a genuine future controlled test candidate **only if** a correctly retained eligible click and exact canonical purchase can be established, genuine receipt verification is completed through the normal separately authorized workflow, actual payment time satisfies the still-unverified official submission-age contract, duplicate ownership/privacy/connection requirements are resolved and live testing is separately approved. This investigation authorizes none of those actions. If the relevant click was not retained, this historical purchase must not be made click-eligible artificially. Do not create another order just to obtain a test event, or relabel an old payment timestamp as current.

## 9. Thumbnail reuse feasibility

`static/meta_ads.js:19` builds the existing protected `/crm/whatsapp/api/conversations/{conversation}/messages/{message}/referrals/{referral}/preview` URL from `meta_ads_report.py`'s retained referral preview identity. `ad_flow_routes.py:46–54` independently reuses the same source. These are **WhatsApp referral media URLs** in `image_url`/`thumbnail_url`, not Graph API creative thumbnail fields.

`referral_preview_service.py:49` (`preview_candidate`) selects image/thumbnail; video uses its thumbnail rather than video download. `get_preview()` (`:235`) has staff/message-scoped private RAM LRU keyed by scope and URL hash, 300-second success / 60-second failure TTL, 32 entries / 8 MiB. Browser responses are private/no-store (`main.py:2598–2619`). It validates CDN hosts, pins public IP, rejects credentials/private URLs/redirects, bounds download/worker/decode resources and normalizes output to PNG. Retrieval uses no token/cookie/ambient proxy credentials. It can make a bounded CDN GET on cache miss; it is not an offline operation and is not executed by the diagnostic.

Permissions: route `require_user()` enforces staff and conversation access (`main.py:1869–1878`), then exact inbound message/referral/conversation consistency. Do not bypass these checks merely because an analytics viewer can see an ad ID. Missing/expired/denied media produces an unavailable status; UI removes failed images. No durable creative-image object store or proactive refresh is shown. The legacy report overwrites preview selection on successive retained referrals; a later referral without usable media can displace an earlier usable preview.

**Recommendation:** reuse this service and scoped reference contract in Advertisement Intelligence after separate UI approval. No new Marketing permissions or creative-field calls are needed for retained eligible previews. Preserve fallback/authorization and avoid duplicate CDN work; sharing bytes across scopes would need a deliberate privacy review. New creative discovery for ads without referrals remains a separate source/permission investigation.

## 10. Shared Marketing cache and duplicate work

`meta_ads_client.py:135–182`: GET-only `ads_read` verification, account currency/timezone, existing delivery-status ads endpoint and paginated daily insights. Supported fields already in code: campaign/ad-set/ad ID/name, spend, impressions, reach, inline_link_clicks, actions and effective delivery status. No creative-thumbnail field is requested. Original action reporting uses impression time with 7d_click/1d_view attribution windows; those are not the internal 30-day heuristic or a CAPI event-age rule.

Both modules read `MetaAdsDaily` and `MetaAdsSync`; Phase2's immutable metric-publication evidence (`meta_phase2_metrics.py`) records provenance, not another remote spend source. Both manual sync interfaces call the same `meta_ads_worker`; `meta_intelligence_worker.py:15–19` and `learning_worker.py:350` can invoke it, but its PostgreSQL advisory lock, active lease and last-success/due guards coordinate fetches. No independent second statistics cache was found. Multiple configured processes/manual refreshes can still cause sequential requests as allowed by the queue/force semantics; do not assert zero redundancy in an unobserved deployment.

Reuse campaign/ad-set/ad hierarchy, filters, spend, impressions, link clicks, messaging actions, statuses, account timezone/currency and sync health. Derive CTR/CPC/CPM consistently in the declared currency. Do not sum reach across dates or ad groups. Existing old filters also include ad-set and product-interest/current-lead-status semantics; new cached choices should not discard these silently. Biggest duplicated work is separate CRM projection/query logic (legacy scans normalized identities/messages/orders; new reads separate evidence/intent cohorts), not a requirement for another Marketing client.

## 11. Shopify duplicate ownership findings

SOURCE: `shopify_draft_order_service.py:302–304` creates CRM drafts with a Ledger note, tags and customAttributes; these are correlation/reconciliation identifiers, not an implemented native Meta exclusion. `shopify_order_lifecycle_service.py:26–30`, `:111–135`, `:237` reads existing draft→completed-order associations, handles signed Shopify order webhooks and preserves source draft identity. It explicitly does not complete/create resources in lifecycle synchronization. `shopify_payment_sync_service.py:155–179`, `:198`, `:236` separately verifies exact local/remote financial state and may perform explicitly approved orderMarkAsPaid. Neither proves how Shopify's native Meta channel reports that purchase.

Official public Shopify draftOrderCreate, DraftOrderInput and orderMarkAsPaid references were retrieved during this investigation (URLs/status/content digests in `official-reference-check.json`). They describe order metadata/payment APIs, not an established per-order native Facebook/Instagram CAPI exclusion contract. The Meta data-sharing help page was proxy-blocked. No supported exclusion mechanism was established by the accessible sources. Do not infer suppression from tags, metafields, draft origin, app/source identity or a different dataset.

OPERATOR counts (22 Purchase events; 21 Shopify server, 1 browser; 21 CRM orders) are a credible risk signal, not a one-to-one ledger. Require Shopify/Meta support confirmation of native channel reporting scope for API/draft-origin orders, supported event-level reconciliation identifiers, and any officially supported selective exclusion before assigning reporting ownership. Obtain sanitized export/evidence, not a replacement integration or disabled Shopify channel. No channel/settings/budget mutation is proposed here.

## 12. Recommended unified reporting architecture

Use shared read-only **providers**, not a shared mixed numerator:

- **Advertising facts provider:** existing Marketing client/worker/cache, hierarchy/status/actions and timestamps; shared scoped referral preview provider; no new permission requirement for these retained capabilities.
- **Historical association provider:** retain versioned legacy normalized-identity/last-touch model, original provenance/coverage and actual order/receipt checks. Clearly label “historical associated contacts/orders,” original-currency revenue and exclusions.
- **Verified sales provider:** exact canonical opportunity/order identity, verified financial/refund/reconciliation truth and original LKR amounts; independent of CAPI queue/permission state. Explicitly distinguish historical heuristic association from signed exact attribution.
- **Conversion provider:** genuine signed captured click, frozen attempted attribution, explicit ownership/privacy/contract checks, stable outbox identity, API acceptance/uncertainty and separate Events Manager/ad attribution. No historical refill by default.

A contact can appear in historical and prospective datasets. Use explicit message/referral/opportunity/order lineage and reporting-model labels to show overlaps; never add 1,165 historical contacts to 7 capture rows or interpret 6 attributions as the same measurement. No retrospective ownership inference from phone/name or synthetic click reconstruction.

## 13. UI recommendation

Initially **retain both interfaces and navigation**, share backend read-only projections and preview components. Preserve legacy staff grants, ad assignments/flows and existing filters. Add visible reporting-model, date, currency and evidence coverage labels in a separately approved change. Later consolidate into one workspace with Historical performance / Verified sales / Meta conversion operations lenses once parity and permission tests pass. Do not retire Ad Analytics just because the newer module exists.

## 14. Proposed implementation phases (not authorized/executed)

1. Separately approve and release the diagnostic only; operator runs it, review sanitized production results and OP-923 existing candidates.
2. Correct currency presentation: original LKR verified revenue, excluded foreign revenue and unavailable ROAS where currencies are not comparable; separately decide dated indicative FX policy. Do not alter payment/order records to make a KPI change.
3. Share retained referral thumbnails and cached metadata/filter providers with exact permission parity.
4. Introduce read-only verified-sales projection independent of outbox snapshots, with financial/canonical identity regression tests and clear legacy/new overlap semantics.
5. Consider interface consolidation after source/coverage/access parity. Any historical attribution reconciliation or ownership decision requires separate explicit per-record authorization and must not queue historical conversions.
6. Continue official contract/privacy/Shopify ownership investigation independently of reporting display; do not enable live or backfill to test a dashboard.

## 15. Migrations

No migration is needed for this investigation or isolated diagnostic. Current schema already contains all inspected tables/fields. Likely source-sharing/currency presentation work can reuse existing structures, but a persistent versioned historical financial attribution model would require a separately designed additive schema/lineage assessment. No migration or backfill is approved by this report.

## 16. Risks, limitations and validation

No production access means actual OP-923 row-level findings, 16-order allocation, retained click counts and currently reachable thumbnails remain unknown. Source capability is not production population. Original historical provider duplicate/message and normalization semantics differ from private evidence uniqueness; dates/timezones and report filters must match. New report's 90-day cap differs from old 366-day allowance. Statements about Shopify reporting remain unresolved despite accessible order API documentation.

Final diagnostic and existing analytics/preview service/API regression results are recorded in `validation.xml` and `validation-summary.json`. The new tests include detailed target-opportunity evidence, multiple candidates, output redaction, SQLite rejection and safe argument errors. PostgreSQL test executes the actual CLI in a disposable schema with READ ONLY enforced, asserts zero writes/external requests and checks customer phone/name redaction. Synthetic tests reproduce currency exclusion and missing verified reviewer metadata. Existing datetime/framework deprecation warnings remain. Artifacts: `validation.xml`, `validation-summary.json`, `synthetic-readonly.json`. These are not production evidence.

## 17. Production diagnostic instructions and approval boundary

The proposed command is **not deployed**, not imported by an application router/worker, and contains no application-module or reporting-behavior changes. The operator approved publishing this diagnostic-only draft PR; merge/deployment remain explicitly manual. It is isolated on approved draft-PR branch `feature/meta-intelligence-reconciliation-diagnostics` in `scripts/diagnose_ad_intelligence_reconciliation_readonly.py`, with only new investigation documents/tests. The operator will review and deploy the approved diagnostic through the normal process; no automatic merge/deployment is authorized. No automatic merge/deployment or production execution occurred.

After the operator reviews, merges and deploys this diagnostic-only change:

```sh
cd /app
python -m scripts.diagnose_ad_intelligence_reconciliation_readonly \
  --date-from 2026-11-06 --date-to 2026-12-05 \
  --opportunity-id 923
```

Then reproduce the specific ad view separately:

```sh
python -m scripts.diagnose_ad_intelligence_reconciliation_readonly \
  --date-from 2026-11-06 --date-to 2026-12-05 \
  --opportunity-id 923 --ad-id 52612093434849
```

Require `transaction_read_only=true`, `database_write_count=0`, `external_api_requests=0`. The command never calls synchronization, preview fetching, verification, attribution creation, intent preparation or Shopify/Meta clients. It uses 30-second SQL statement timeouts, returns sanitized failure class only, omits raw click/media/source URLs, message text, names, phones and credentials. Inspect secure output before sharing. Run in a low-load window: legacy report intentionally scans retained CRM evidence and the command does not silently truncate counts.

It reports historical normalized associations/click presence, selected-thumbnail candidate availability (not CDN fetch success), actual order/payment/currency exclusions, new evidence/intelligence/FX summaries, OP-923 candidate references/chronology and shared-cache findings. The new report's 90-day/report scope limits still apply. Stop if schema/date-range diagnostics fail; do not modify records to make the command succeed.

Preserve production settings exactly as supplied: live=false; historical=false; scheduled verification=true; interval=12; FX auto=false. The diagnostic neither changes these nor starts background workers. This report contains recommendations only, not permission to modify financial or ownership records.


### Diagnostic-only PR implementation notes

This approved branch adds only one standalone script, two test files and investigation documentation. No migrations or changes to existing application modules, permissions, workers, reports, routes or production configuration are included.

The final output includes receipt IDs/amounts/statuses/dates and verification-metadata **presence booleans**, never reviewer names; canonical financial blockers/net LKR where available; actual intent event time, status and snapshot presence without raw snapshots; current exact-bound reporting-owner decision; order candidate association basis; original-currency verified revenue totals and intent-dependency counts. Optional free-form legacy order hints and nonstandard order/Shopify references are not blindly serialized. The script does not treat a same-customer candidate or retained historical click format as proof of this purchase or signed capture.

The CLI guards synchronous/asynchronous HTTPX sends while investigating; existing Meta/Shopify HTTPX clients cannot make a provider request through it. It rejects SQLite before connecting and emits only static error classifications for malformed arguments/runtime failures. PostgreSQL READ ONLY enforces persistent-data safety. All runtime flags are observed, not modified. A result does not approve payment, create an order/intent, reconcile ownership, enable sending or perform backfill.

CAPI intent-dependent revenue is a production **interpretation risk**, not an instruction to create intents. Compare `verified_revenue_by_original_currency`, `legacy_order_reconciliation`, `canonical_verified_net_lkr`, `intelligence_summary` and `capi_intent_revenue_dependency`. A zero from the new snapshot-dependent query cannot establish zero real paid sales. Any future financial-projection correction needs a separate functional PR and must not populate the outbox as a reporting workaround.


### Fixed-revision source links

- [Legacy order/payment qualifications](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_ads_report.py#L143) — `meta_ads_report.py:143`.
- [Legacy currency selection](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_ads_report.py#L174) — `meta_ads_report.py:174`.
- [Legacy headline aggregation](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_ads_report.py#L188) — `meta_ads_report.py:188`.
- [New intent/snapshot revenue query](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_intelligence_report.py#L25) — `meta_intelligence_report.py:25`.
- [New paid/revenue projection](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_intelligence_report.py#L81) — `meta_intelligence_report.py:81`.
- [Prospective capture and canonical attribution](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_intelligence_service.py#L23) — `meta_intelligence_service.py:23`.
- [Original retained referral fields](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/models.py#L580) — `models.py:580`.
- [Protected preview route](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/main.py#L2598) — `main.py:2598`.
- [Scoped preview cache](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/referral_preview_service.py#L235) — `referral_preview_service.py:235`.
- [Shared Marketing insight fields](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/meta_ads_client.py#L165) — `meta_ads_client.py:165`.
- [CRM Shopify draft correlation metadata](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/shopify_draft_order_service.py#L302) — `shopify_draft_order_service.py:302`.
- [Completed-order link](https://github.com/Pixiepinks/pixiepinks_ledger/blob/5067ba672a2f918d8e28046a26bf636374629ac8/shopify_order_lifecycle_service.py#L111) — `shopify_order_lifecycle_service.py:111`.

Final approved-branch validation: **107 passed, 0 failed, 0 skipped**. No production execution. Detailed receipt, ownership and intent-dependency additions are covered by the final run.
