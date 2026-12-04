# Meta Conversions and Advertisement Intelligence — administrator guide

## Delivery boundary

This branch implements prospective local evidence, deterministic attribution, transactional Purchase intent capture, an outbox state machine exercised with mocks, cached intelligence UI and read-only diagnostics. **It is not approved for live conversion submission.** The official Business Messaging contract, windows, dataset association, permission scope, Terms and cross-source deduplication could not be verified because the environment proxy denied the official documentation. The real transport deliberately raises before loading secrets or opening HTTP. Code-level DOCUMENTATION_VERIFIED=false and an unsatisfied server-side configuration-verification gate cannot be overridden by any environment/UI flag. Completing the real adapter and dataset verification requires a subsequent reviewed implementation using current official evidence; this is not just an environment activation task.

Existing Ad Analytics, WhatsApp media cards, Meta Ads GET-only client/daily worker, customer identity and financial services remain authoritative. No new Meta assets or duplicate analytics/identity subsystem are created. Existing merchant Pixel/CAPI configuration is unknown. A Shopify-mirrored order remains blocked for duplicate risk. Do not disable Shopify integration to work around this.

## Architecture and actual schema

Additive Alembic revision `20261204_68`, parent `20261203_67`. Six tables:

* meta_referral_evidence: immutable copy of allowlisted original referral, source Message/Referral IDs, exact provider ID, conversation, canonical registered customer when available, signed WABA/phone context, original inbound time and capture time. Original message contents and delivery-recipient details are excluded.
* meta_opportunity_attribution: one opportunity and at most one canonical order; frozen first/last evidence references, classification, local model reason and version. Unique consumed last click prevents cross-purchase reuse.
* meta_purchase_intents: one stable UUID5 per canonical order, true local qualifying time, private financial/payload snapshot, processing state, attempt count and next retry. Once attempted, snapshot/identity/time cannot change.
* meta_conversion_attempts: append-only sanitized outcome codes, not provider raw responses.
* meta_intelligence_policy: versioned nonsecret asset identifiers and reporting thresholds. Cannot self-attest live dataset verification.
* meta_intelligence_audit: immutable administrative/configuration/reconciliation history, without click identifiers or credentials.

Session flush hooks run only with relevant new flags enabled. Local intents join the same payment transaction; rollback rolls back both. Core unique inserts handle concurrent duplicate creation. Worker locks canonical order then intent, claims and commits PROCESSING before any mocked provider operation. PostgreSQL tests verify these guarantees. Meta IO never runs in a payment flush.

Existing WhatsApp signature verification, processed provider-message deduplication, ingestion timestamps, unread counts, 24-hour window and replies are retained. Optional capture uses a savepoint and sanitized warning so a capture failure does not lose an inbound message. Existing referral capture remains operational independently of new flags.

## Local attribution rules

At opportunity creation, use signed, retained referrals from the exact conversation only. Eligible local evidence occurs within the preceding 30 days and after the preceding opportunity's creation. This is a **CRM heuristic, not a verified Meta attribution/submission window**. Do not use phone/name/product similarity or a suggested customer match. The canonical identity resolver quarantines contradictory strong mappings. Latest exact ad with numeric source ID and retained CTWA identifier becomes local last touch; earliest eligible evidence is first touch. Different ads at the same latest timestamp, missing click IDs, excessive evidence or contradictory identity remain unresolved. A later click never rewrites a frozen earlier purchase. A second opportunity without a new click cannot reuse a previous purchase's first touch.

Automatic attribution applies to observed opportunity/order changes after activation. It does not mutate historical commercial associations or backfill old referrals. Unknown evidence remains UNKNOWN_SOURCE rather than invented Organic/Paid facts. Explicit external and standalone direct channels retain their own classification. Organic WhatsApp/website/POS labels must be supported by established source evidence; missing historical clicks are not proof of organic acquisition. POS/external sales are excluded from the conversion outbox. The existing reporting system continues to report other channels independently.

Administrator-only reconciliation selects retained evidence for the exact conversation/creation window, requires optimistic version and a factual audit reason, and rejects consumed clicks or attempted/uncertain submissions. It does not permit arbitrary click IDs or cross-customer reassignment. The Conversion Events review opens a guarded picker of retained signed evidence and requires explicit review and an audit reason.

## Purchase rules, timestamps and money

Reuse customer_lifecycle.purchase and its established financial/refund/reconciliation guards. A genuine confirmed/processing/dispatched/delivered CRM order must be fully paid with supported local VERIFIED receipts or matching imported evidence. Drafts, proofs, partial payments, Inbox Paid labels, payment attempts and order creation alone cannot emit Purchase. Initial automatic capture requires a fresh authoritative local payment transition with actual verified_at; old receipts or imported unknown transaction timestamps are never rewritten to now. Unsupported remote-only historical transitions are audit/preview-only.

One order owns one Purchase intent across all instalments/retries. The snapshot uses exact Decimal order net value after discounts, including the existing grand total's shipping/service/tax; overpayments do not inflate it. Refund/reversal/cancellation changes suppress unsubmitted intents or require reconciliation after any attempt. No invented negative Purchase is sent. Existing accepted API state is not proof of ad attribution, Events Manager acceptance or refund correction.

The provisional masked preview has Purchase, event_time, stable event_id, business_messaging/whatsapp, WABA/CTWA fields and currency/value. It is explicitly tagged NOT_FOR_SUBMISSION; identifier field names, numeric wire format, supported product/order fields and timing requirements must be finalized against official documentation. No message body, bank/payment proof, address, child details, staff notes or delivery-recipient phone enters it. Purchaser attribution always follows canonical conversation/order evidence.

## Delivery states and emergency stop

PENDING → PROCESSING → ACCEPTED_BY_API or FAILED_RETRYABLE / FAILED_PERMANENT / BLOCKED_CONFIGURATION / REQUIRES_RECONCILIATION. Other preflight states: BLOCKED_MISSING_ATTRIBUTION, BLOCKED_DUPLICATE_RISK, SUPPRESSED, EXPIRED. SUBMITTED is not independently claimed without verified provider semantics. API acceptance and ad attribution are separate.

Only explicit known rejection/rate-limit outcomes are safely retryable in mock contract tests; exponential delay plus jitter, maximum five attempts. Timeout, unrecognized result, crash after claim and uncertain outcome require reconciliation and cannot be replayed through the UI. Supported submission window is deliberately unset until official verification. Tests inject a synthetic window/contract; production cannot. Suppression/recheck/retry actions require admin/CSRF/audit reason, and cannot replay accepted/uncertain purchases.

Emergency stop: set `META_CONVERSIONS_LIVE_SEND_ENABLED=false` using your separately authorized deployment process. It stops outgoing submissions without stopping WhatsApp, orders or financial processing. This implementation has never enabled or changed production flags.

## Flags and credentials

All new flags default false:

```
META_AD_REFERRAL_CAPTURE_ENABLED
META_AD_ATTRIBUTION_ENABLED
META_CONVERSIONS_API_ENABLED
META_CONVERSIONS_LIVE_SEND_ENABLED
META_CONVERSIONS_AUTO_PURCHASE_ENABLED
META_MARKETING_API_ENABLED
META_AD_INSIGHTS_SYNC_ENABLED
META_AD_INTELLIGENCE_DASHBOARD_ENABLED
META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED
```

No historical submission path is enabled even when the historical flag is accidentally true. Default validation and previews remain read-only.

Reuse existing secret storage: META_WHATSAPP_ACCESS_TOKEN, META_APP_SECRET, META_WHATSAPP_PHONE_NUMBER_ID, META_GRAPH_API_VERSION; Ads uses META_ADS_ACCESS_TOKEN, META_ADS_ACCOUNT_ID, META_ADS_GRAPH_VERSION, META_ADS_SYNC_ENABLED, META_ADS_LOOKBACK_DAYS. Do not expose or paste tokens into dashboard fields. New policy accepts only numeric app/business/WABA/phone/account/dataset IDs and bounded performance thresholds. The app must already own/be authorized for the assets. No asset creation is automatic. Least-privilege Ads verification uses the existing ads_read client; no ads_management permission or campaign write endpoint is introduced.

## Reporting definitions and clocks

The five-tab dashboard reads local cached daily MetaAdsDaily/MetaAdsSync; no provider requests occur on page refresh. Daily synchronization reuses the existing worker/locks/pagination/date bounds and old credential gate. A dedicated default-off thread follows the existing in-process worker convention without enabling or invoking retail/loyalty jobs. Its optional Ads tick is throttled to five minutes and leaves the existing cron intact. Administrator refresh queues the existing sync only when both new Marketing gates and old valid configuration permit it.

CRM dates use Asia/Colombo and payment event time. Meta facts keep the advertising account's reporting date/timezone. Do not silently align different clocks. Reports are bounded to 90 days and 10,000 scoped evidence rows; 50 entities/events per page. Missing spend, incompatible account currency, absent metrics and unknown metadata are unavailable, not zero. No currency conversion is invented. Reach/frequency/objective/Meta purchases/value/ROAS are unavailable where the existing cache/verified contract cannot establish them.

Cost per inquiry = LKR spend / captured ad-referral events. Cost per sale = spend / attributed verified paid orders. CRM ROAS = currently qualifying attributed revenue / spend, never profit. Inquiry-cohort conversion = selected-period retained ad-referral clicks with subsequently captured verified purchases through now / retained ad-referral clicks; this is not a period payment/spend ratio. Repeated clicks are events, not proof of newly initiated sessions. Qualified opportunities use actual INTERESTED/PAYMENT/FUTURE/CONFIRMED stages, and payment-pending order counts require linked canonical orders.

Gross captured attributed value, known refunds, current qualifying revenue and net availability are separate. Current qualifying revenue excludes cancelled/reversed/refunded purchases. Net revenue is withheld when refund evidence needs reconciliation; it is not fabricated as zero. These initial snapshots cover prospective capture only, not all historic CRM sales. Reported refunds use retained canonical refund evidence; historical Meta-attributed ROAS remains unavailable. Missing data/coverage and stale (>26h) caches are labeled. Performance defaults require at least 30 paid orders and 100 inquiry events before strong/moderate indicators; default strong CRM ROAS threshold is 3. These are configurable review aids, descriptive heuristics, not statistically proven profit recommendations and never trigger budget/target changes.

## Routes and access

`/crm/advertisement-intelligence`: admin or explicitly ad_analytics-authorized Sales Manager; staff cannot access financial reports. Five tabs: Executive Overview, Campaign Performance, Advertisement Performance, Conversion Events, Meta Integration Settings. Last two are admin-only on server and UI. Source cards use existing conversation visibility/ownership, never the financial-report grant. The sidebar is feature-gated.

GET `/api/meta-intelligence/report`: date_from/date_to, campaign/ad, level campaign/adset/ad, sort, offset. GET events and event details are admin-only with masked preview and sanitized attempts. POST settings is versioned/CSRF. POST events/{id}/retry|recheck|suppress requires reason and server-state eligibility. POST attribution/{opportunity_id} requires retained referral_id, version and reason; no freeform click IDs. GET backfill-preview is counts/reasons only and never creates events. GET conversations/{id}/source supports an optional exact opportunity ID and returns no raw click identifiers. POST ads-refresh and verify-ads-read are explicitly invoked administrator read-only Meta operations; no conversion or asset mutation occurs.

Source history is bounded to 20 records, UI uses textContent, selected-conversation generations/abort protect against stale responses, and identical data does not replace the source card. Existing media previews remain the only private thumbnail path; the new compact source panel is text-only to avoid introducing another media fetcher.

## Diagnostics, retention and security review

`python -m scripts.validate_meta_conversions_readonly` requires PostgreSQL and enforces SET TRANSACTION READ ONLY plus a statement timeout; reports migration/schema, flags, nonsecret configuration presence, evidence/attribution/intent counts, status/duplicate/missing-source counts, cache availability and blockers. Zero writes and zero external requests. Do not infer eligible live event volume from candidate counts. `python -m scripts.diagnose_meta_intelligence_connection` defaults to zero requests; only an explicit --verify-ads-read invokes the existing GET-only permission/account diagnostic. This does not verify dataset/WABA or authorize live conversion sending.

Raw CTWA values remain private in immutable evidence and existing referral storage; never export/log them. New public payloads expose only safe display fields. Audit reason fields are private to administrators and must contain factual references, not credentials. Retention expiry/deletion across existing referral, outbox and immutable audit records requires an approved data-retention policy and compatible redaction migration; automatic purge is intentionally not implemented in this draft. Do not enable long-term production collection without agreeing that policy. This limitation is independent of the blocked live contract.

No developer diagnostic queries production records in this task. Synthetic captures/tests never represent production business results. Backend authorizations are independent of navigation, no send button bypasses payment checks, and current Meta terms/privacy obligations need administrator review before activation.

Authorized aggregate report export uses `/api/meta-intelligence/export` for the selected 50-row page, with existing CSV formula-injection protection and no raw identifiers. Administrator event diagnostics export is limited to the most recent 50 sanitized event summaries through `/api/meta-intelligence/events-export`; it excludes payload identifiers and raw provider responses.
