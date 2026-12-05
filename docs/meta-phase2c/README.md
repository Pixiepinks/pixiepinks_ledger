# Phase 2C — operational intelligence workspace

Base main: `f128886` (merged PR247). Builds on PR244–247. No production database, credential, environment variable, Meta asset, advertisement, Shopify order, message or conversion was accessed or changed. Operator-supplied production counts (7 referrals, 5 attributions, 27 ownership reviews) are not newly verified production findings.

## Delivered and safety boundary

- Administrator-only **Verify API Connection** executes the established four GET stages and records signed evidence locally as a separate explicit write. It cannot create assets or send events. Optional direct metadata HTTP400/code100 remains unavailable rather than falsely verified. Mandatory failures remain blocking. Stage/HTTP/error classifications stay sanitized.
- Opt-in background verification reuses `meta_intelligence_worker`. PostgreSQL transaction advisory locking coordinates manual and scheduled calls across processes; a policy row lock binds the complete operation to its configuration. The lock releases on restart/disconnection; replaying a GET is safe. Freshness/due time and failures survive restarts in existing immutable evidence. Successful scheduling uses 6–23 hour intervals; failure retry backoff is one hour. Manual calls have a one-minute cooldown. A failed verification conservatively invalidates previous evidence for the binding until fresh successful verification. Evidence expires after 24 hours; no stale evidence can authorize sending.
- Settings use collapsible cards, an overview, readable asset controls/copy buttons, Colombo verification times, schedule controls, saved compliance references and a factual privacy checklist. Manual command/JSON import is collapsed under Advanced diagnostics. Verification and schedule approval never activate conversion sending.
- Submission feedback includes Saving, disabled submit buttons, local accessible status/error, persistent notification, preserved input after rejected writes, current values after success, and duplicate-submit protection. Existing permission, CSRF, versions, audit and explicit approval paths remain.
- Searchable purchase review workspace with date (Asia/Colombo), order/Shopify reference, channel, payment, attribution, owner and proposed classification filters; per-order modal, actual local evidence/history and explicit administrator decisions. Bulk approval stays disabled. Saving ownership neither creates an intent nor submits historical orders.
- Local-only ownership and referral diagnostic command, enforced PostgreSQL READ ONLY. Diagnostic classification is never authorization. No customer names, private click values, telephone numbers or message text are included in its output.
- Destination evidence separates reviewed mapping, observed API referral, proposed classification, conflict and unverified creative metadata. Conflicting evidence never overwrites a reviewed mapping. Mixed destinations can be explicitly reviewed; they are not treated as fully observable API advertising.
- Operational health shows verification expiry/failure, Marketing cache status, missing exact-date FX, unreviewed destination count, review references and reconciliation backlog. Alerts are local current-state summaries, not repeated external notifications. No signatures or credentials are included.
- Dashboard retains five workspaces, adds cached campaign/ad autocomplete without new Marketing calls, spend-display currency selection, labeled chart ranges/scales, cost per qualified opportunity, and explicit indicative-FX/API-only ROAS explanations. Unsupported Meta metrics and missing rates stay unavailable.

## Feature flags and approval

New settings defaults:

| Setting | Default | Behavior |
| --- | --- | --- |
| META_CAPI_AUTO_VERIFY_ENABLED | false | Deployment gate; administrator schedule approval is also required. |
| META_CAPI_AUTO_VERIFY_INTERVAL_HOURS | 12 | Validated 6–23; administrator may choose a bounded policy interval. |
| META_FX_AUTO_SYNC_ENABLED | false | Reserved request flag; no supported source has been verified, so effective FX sync stays blocked even if requested. |

All existing production flags remain unchanged. Live and historical flags stay OFF. Existing application `meta_intelligence_worker` must be running for scheduling; no new always-on process or production cron was created. System verification evidence has null actor and an audit trigger SCHEDULED; administrator calls retain reviewer identity. Old evidence remains immutable.

## Ownership methodology and limitations

Read local order channel/conversation, canonical opportunity attribution and signed captured referral, verified payment receipts, Shopify order/draft references, current exact-bound decision/history and conversion attempt state. The UI shows receipt sums as local verified receipts, not an independently reconciled net payment certification. All existing canonical conversion/payment checks still run before submission.

Proposed overlapping tags: ALREADY_REVIEWED, NON_WHATSAPP_ORDER, NO_VALID_AD_ATTRIBUTION, PAYMENT_NOT_VERIFIED, POSSIBLE_DUPLICATE_REPORTING, SHOPIFY_CANDIDATE, CRM_WHATSAPP_CANDIDATE, INSUFFICIENT_EVIDENCE and ADMIN_REVIEW_REQUIRED. A Shopify candidate means Shopify-related investigation, **not** confirmed Shopify reporting responsibility. A CRM candidate still requires actual evidence and all existing eligibility checks.

Local models preserve Shopify draft conversion references but do not establish Facebook/Instagram sales-channel reporting configuration or whether the Purchase was independently sent. Therefore unreviewed orders stay blocked. The workspace reuses the existing explicit per-order review service; administrators must reference factual proof before assigning CRM responsibility. Synchronization/API creation and separate datasets are insufficient. No bulk or automatic approval is implemented.

The existing worker already separates global connection prerequisites from exact per-order ownership. This phase exposes that distinction and the historical diagnostic backlog. It deliberately retains the conservative existing global readiness badge/blocker rather than declaring unrelated historical orders approved. Relaxing that badge requires a separately reviewed readiness redesign; no submission gate was weakened here.

Order diagnostics scan at most 10,000 filtered local orders, return 50 per page, show a truncation flag and overlapping summary counts. Queries are batched rather than per-order provider requests. No live Shopify investigation was performed, and no optional remote Shopify mode was added. Unsupported source/creation/reporting details are explicitly unavailable.

## Attribution methodology

Referral evidence rows, distinct conversations/clicks and opportunity attribution rows are different entity types. Counts of 7 and 5 do not imply exactly two defects. Diagnostics count current selected attribution, first touch not selected as last touch, unlinked evidence, missing/unusable click values, repeated clicks, unsupported sources, unresolved attribution and references with/without existing opportunities. Unique message/provider constraints prevent duplicate evidence rows; repeated click values can still appear in separate messages. No private click is printed. The bounded local diagnostic is an operational explanation, not a reconstruction of every historical selection window; unlinked records are not automatically defects. No historical reassignment or frozen attribution edit occurs.

## External source findings: explicitly incomplete

The environment proxy blocked public CBSL exchange-rate and official Meta creative/Business Messaging documentation requests. `source-investigation.json` records the exact URLs and ProxyError results, without credentials. No endpoint, response, rate, supported field or permission was invented.

**Automatic FX retrieval is not implemented**: actual CBSL machine-readable availability, historical coverage, allowed use and publication semantics could not be established. The existing versioned administrator-reviewed exact-date rates remain authoritative for indicative reporting. No rates are seeded or fetched. Weekends/holidays with no exact-date approved rate remain missing; no silent prior-business-day or current-rate substitution. Manual corrections append versions with factual source/reason. Reporting conversion is not bank/card settlement or actual accounting spend.

**Automatic creative destination fetching and thumbnails are not implemented**: supported version26 creative/ad/ad-set fields and account access could not be independently verified. Existing cached IDs/names and signed referral provenance are used; names never establish destination. Refreshing statistics does not invent a new metadata API request. Administrator mappings and observed evidence are preserved and conflicts surfaced. No unverified thumbnails or remote images are loaded.

Official onboarding copy and original SHA256 remain in `../meta-phase2a/`:
`be04399b75ac0bcf4913753cd225a4a2f9645728b32159a7f6505082c8251eae`.

The WhatsApp section establishes v27 dataset/events endpoint, captured genuine ctwa_clid and WABA user_data, business_messaging/whatsapp action/channel; FAQ states Meta does not assist deduplication. It does not establish maximum submission age, first-party partner_agent requirements, LKR-specific support or a WhatsApp Test Events workflow. Optional event_id/order_id remain excluded. Seven-day clickless attribution is not submission age. These mandatory contract questions remain blocked; obtain exact official WhatsApp references or Meta confirmation before changing runtime contract readiness.

Privacy is never auto-approved. Checklist/reference review is administrator evidence, not a legal certification; actual privacy notice, sharing basis, Terms/restrictions, minimization, rights, access, retention and accountable approval must be established. Retention cleanup stays operator-deferred and no destructive cleanup is added.

## Later approved deployment

No migration: existing JSON policy stores schedule preferences and existing immutable evidence/audit tables store outcomes. Migration stays `20261205_69`.

1. Review/merge separately, deploy the approved commit normally. Keep all production flags and assets unchanged; live/historical false and new automation flags off.
2. Confirm settings overview/assets, use **Verify API Connection**, inspect required and optional stages, and confirm local signed evidence recorded. The Meta calls are GET-only, the evidence recording is an authorized local database write. The Railway command/manual import remain available for troubleshooting.
3. Run `python -m scripts.diagnose_meta_purchase_ownership_readonly` (optional `--offset 50`) on Railway. It enforces PostgreSQL READ ONLY and makes zero provider requests. Investigate actual production order classifications; do not assume the operator's 27 historical records are all eligible or defective.
4. Run `python -m scripts.validate_meta_conversions_readonly`. Existing contract, privacy and unresolved per-order ownership blockers remain factual; verification refresh alone cannot remove them.
5. If later separately approved, enable the deployment auto-verification flag and save the administrator schedule preference (12 hours suggested). Verify that the existing worker runs, next verification is shown, failures are visible and due refresh works. No setting here enables event sending.
6. Do not enable FX sync until a provider, terms and exact historical policy are verified and implemented. Do not enable live or historical sending based on this PR.

Rollback code through the normal release procedure; turn off any subsequently approved verification automation gate first. Preserve policy/evidence/audit history. No schema downgrade or data deletion is required. Previous code ignores the additive automation JSON preference. Rollback never revalidates evidence for a changed binding.

## Test artifacts

JUnit reports, final distinct-test summary and watermarked synthetic desktop/tablet/Android screenshots are stored beside this file. All provider transports are mocked. Local PostgreSQL17 uses disposable schemas. Mock evidence is never represented as production verification. Initial browser failures and the corrected final results are documented in the final summary; existing datetime deprecation warnings remain.

### Final validation summary

**646 distinct tests passed, 0 current failures, 0 skips.** `summary.json` selects each test's latest result by suite timestamp; repeated focused/browser runs are not added together.

- Phase 1–2C core: 121 passed.
- Broader CRM regression: 507 passed (pipeline, lifecycle, payment reminders, courier, Shopify/order/payment synchronization, loyalty, POS, external sales and Marketing cache).
- Final compact-layout checks: 36 passed, including the actual diagnostic subprocess under PostgreSQL READ ONLY.
- Final ownership/operational checks: 23 passed, including Shopify ambiguity, POS isolation and independent modal evidence reviews.
- Worker isolation: 1 passed — verification failure cannot stop the existing conversion outbox.
- Earlier focused and browser reruns overlap these totals. Initial failures were the old test's hidden manual-import expectation, Android overflow, and a disclosure-selector timing issue; all were corrected and final reruns passed. Initial XML failures are retained transparently, not presented as current failures.

Screenshots: fifteen five-workspace captures under `workspaces/`, three operational settings captures and three independent ownership-dialog captures. All are synthetic, at desktop/tablet/Android sizes. The read-only command's synthetic output is `read-only-synthetic.json`; it contains no customer phone or private click data. No live provider result is claimed.

### Changed-file inventory

Runtime: `meta_operations.py`, `meta_intelligence_routes.py`, `meta_intelligence_worker.py`, `meta_phase2_service.py`, `meta_intelligence_report.py`, `settings.py`, `static/meta_intelligence.js`, `static/meta_intelligence.css`, `templates/meta_intelligence.html`.

Diagnostic: `scripts/diagnose_meta_purchase_ownership_readonly.py`.

Tests: `tests/test_meta_phase2c.py`, `tests/test_meta_phase2c_postgres.py`, `tests/test_meta_phase2c_browser.py`; `tests/test_meta_phase2b.py` now explicitly opens the new disclosure controls while retaining its actual save/reload/backend/evidence assertions.

Documentation/evidence: this directory, including source availability findings, JUnit, summary and screenshots. No migration file or production configuration is changed.

Final order-context validation additionally passed: selected order/version are read-only in the dialog, and `expected_binding` rejects identity/mirroring/integration changes before decision save. Advanced manual entry remains the existing explicitly reviewed workflow. The CLI omits this UI-only concurrency binding.
