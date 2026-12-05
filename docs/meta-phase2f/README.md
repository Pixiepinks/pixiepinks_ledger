# Phase 2F — FX synchronization and dashboard refinement

Branch: `feature/meta-intelligence-phase2f-fx-dashboard-refinement`, based on main `0e05db7` (merged PR #250). The initial dashboard checkpoint commit is preserved. This is a draft review change, not an automatic deployment or production activation.

## Verified source findings and limitations

The Cloud allowlist now includes `www.cbsl.gov.lk`. TLS requests reached CloudFront, which returned HTTP 403 `Not Allowed` for the supplied official rate page, the homepage and robots.txt. This does not establish that CBSL is generally unavailable or disallows all automation; its historical retrieval mechanism, response contract and publication calendar could not be verified from this environment. No CBSL endpoint, rate or holiday was invented and no access control was bypassed.

The documented alternative is **Community Currency API**, `fawazahmed0/exchange-api`, served through the fixed jsDelivr dated path documented by its author:

`https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{YYYY-MM-DD}/v1/currencies/usd.json`

The repository declares CC0-1.0 and free daily access. Its README, license and inspected revision are saved under [source-evidence](source-evidence/). This is a community indicative snapshot, **not CBSL's spot series, an official bank quotation, a settlement cost or an SLA-backed source**. Upstream aggregation methodology is not independently certified by this patch. Source connection verification is distinct from the administrator's financial-suitability approval.

Actual live TLS retrieval for November 6–December 5 produced **29 valid date-matched USD/LKR snapshots out of 30 requested dates**. December 3 consistently returned HTTP 404 (requested release unavailable). The live artifact includes exact source references, dates, Decimal rate strings, response hashes and failure status, with zero production database writes. These findings are not mocked test results. The source's workflow declares a midnight UTC daily schedule; 08:00 Asia/Colombo allows time after the nominal 05:30 local publication start, without guaranteeing completion.

The 29 successful public retrievals are not the same measure as the operator's 29 missing production reporting dates. The application dynamically queries actual required positive-USD-spend dates in the selected account, excludes dates with no required conversion from provider retrieval and preserves existing approved versions. No production dataset was accessed to force a target count.

## Exact-date and non-publication policy

Default policy is `EXACT`. The alternative publishes dated snapshots on Saturdays and Sundays as well as weekdays. Its payload date is retained as the **provider snapshot date**, not an invented CBSL publication date. New rows store effective date, exact rate, version, source URL, source response hash, policy, reviewer and immutable audit provenance.

There is no verified authoritative business-day/public-holiday calendar for this source. A missing snapshot, HTTP 404, invalid date/rate, timeout or source outage is `MISSING_UNKNOWN`, never proof of a non-publication day. The previous-business-day option is visible but disabled; forcing it through the API fails closed. No derived rates are generated. Completing that option requires separately verified publication/calendar evidence. This restriction is intentional, rather than silently filling December 3 or weekend gaps. Existing manual and CSV review remain available for genuine independently obtained quotations.

## Synchronization architecture and safety

`meta_fx_sync.py` reuses existing versioned `meta_fx_rates`, immutable `meta_readiness_evidence`, policy JSON and audit records. No duplicate table, independent worker or migration is introduced. The existing Meta worker calls the FX tick, which exits immediately while `META_FX_AUTO_SYNC_ENABLED=false`.

- Fixed HTTPS origin and date-only path: no user-supplied provider URL, redirect following, tokens or SSRF-capable source selector.
- Exact JSON date, USD base and LKR Decimal validation; finite positive bounded values and at most 10 decimal places. Response limit 64 KB, per-request timeout 8 seconds, preview deadline 45 seconds, range maximum 31 days.
- Source cache and single-flight lock avoid redundant in-process requests; successful quotes cache for an hour, failures for at least five minutes. Numeric provider `Retry-After` is honored, including explicit source checks.
- Source verification records actual date-matched GET evidence. Explicit administrator suitability approval is separately required and bound to the current source/parser contract. Changing that binding invalidates old approval.
- Historical preview writes nothing and displays required dates, available quotes, existing versions/sources, conflicts, missing values, errors, source and policy. Date changes invalidate the browser preview. Commit regenerates and compares the digest/current policy version, locks existing rate rows and atomically records only absent dates.
- Existing manual/CSV/source versions are always preserved, even when a newly fetched quote differs. Conflicts remain visible. Fresh repeated imports are idempotent; a stale digest/version requires a new preview. No silent overwrites.
- Scheduled work requires deployment flag, enabled operator policy, automatic-recording approval, source approval/verification and an active approving administrator. It uses a PostgreSQL advisory transaction lock, runs after the configured Asia/Colombo time, and checks only recent required dates. The initial older historical batch remains explicitly reviewed.
- Success/failure evidence and audit history survive restarts. Retry starts at 15 minutes and grows to six hours, respecting a longer bounded provider retry interval. Settings show failure alerts, history and next retry; unexpected worker failures use sanitized logs. No email or push-notification channel is added.

The operator's production configuration is preserved: unified reporting enabled, live conversions and historical backfill disabled, CAPI auto-verification enabled at its existing interval, FX auto-sync disabled. No production variable or record was changed. Existing CAPI contract, privacy/data-sharing, signed capture, eligibility, ownership and duplicate-prevention blockers remain independent. No Purchase event, historical intent, customer registration/order/payment processing or Shopify mutation is performed by this change.

## Dashboard, tables and thumbnails

The Executive Overview places eight primary financial cards above nine compact activity/coverage metrics. Canonical net CRM revenue, historical associated revenue and strict attributed revenue remain distinct; overlapping standards are never added. The new cost-per-attributed-order metric is selected-period converted spend divided by deduplicated attributed paid orders, labelled as a period cost rather than causal attribution. It remains missing with incomplete FX or no denominator. Existing canonical financial qualification, refunds and historical conflict rules are preserved.

Dependency-free responsive SVG charts now provide readable dates, currency axes, legends, keyboard/hover/touch value inspection, empty-state explanations and missing-data gaps. Four primary charts remain visible; additional daily paid orders, historical ROAS, cost, expenditure and overlapping attribution breakdowns are grouped under More trends. Period comparisons do not imply closed-cohort conversion. Historical ROAS uses historical observed spend; strict API ROAS remains separate.

Advertisement tables use inline protected thumbnails, sticky names/headings, optional sticky IDs on wide screens, contained scrolling, a compact default metric set, optional columns, sortable current-page headings, the existing full-report sort filter, search, pagination and an expandable detail dialog. On Android, name, revenue and historical ROAS are the first columns. CSV export retains administrator authorization and current-page scope. Exact ID entry and searchable cached campaign/ad names are supported with dependent filtering, delivery status and available previews. No new Marketing API request populates these controls.

Source inspection reproduced two differences from legacy previews: unified selection discarded alternate retained candidates, and the protected image endpoint stopped at an expired primary URL even when the same referral retained a usable thumbnail. The report now retains up to three references per advertisement; frontend fallback remains through the existing authenticated endpoint. The endpoint can try at most two validated URLs from the same referral with the same scope, host/address, MIME, size, timeout and cache controls. Busy/rate-limited media responses do not amplify requests. Account-cache dropdown candidates are bounded and restricted to the current account's advertisement IDs. No raw private media URL is sent to the browser. Actual production-specific permission/expiration outcomes still require acceptance testing.

Sales Attribution exposes competing advertisement IDs and original message times in the order review. It does not automatically allocate the operator-reported ambiguous orders PP-000035 / OP-791 and PP-000037 / OP-1139, or hardcode their identifiers/amounts. Financially valid net revenue remains canonical even when attribution is withheld. Analytics notes do not authorize CAPI or change attribution.

## Historical recovery and manual workflow

1. Deploy only after review, keeping `META_FX_AUTO_SYNC_ENABLED=false`.
2. In Meta Integration Settings → FX synchronization and reviewed import, verify the source connection. Review the non-CBSL source qualifications and accept suitability only if appropriate for your reporting policy.
3. Leave automatic synchronization disabled. Save source approval with exact-date policy.
4. Select November 6–December 5, 2026. Click **Preview historical FX synchronization** or **Sync FX Rates Now**. Both generate a read-only preview; neither silently saves rates.
5. Inspect every available rate, required date, existing approved value, conflict and missing date. Unknown December 3 remains missing when required. A source success count must not be mistaken for production FX coverage.
6. Tick the reviewed-batch approval and record the exact snapshots. Existing approved corrections are preserved. Reports use freshly read rates on opening; no page reload is required.
7. For a genuinely obtained missing/manual quote, download the CSV header template, upload or paste `date,rate,source,reason,version`, preview and explicitly approve. The input is full width, file size bounded, edits invalidate approval, and current versions prevent stale writes. CSV supports 90 reviewed rows/14,000 bytes as before.
8. Do not enable deployment automation until source suitability, missing dates, audit evidence and production acceptance are reviewed. A later, separate authorized activation can enable the deployment gate and operator/recording settings. This PR does not activate them.

## Production acceptance commands

Local evidence only; PostgreSQL enforces READ ONLY and HTTP is blocked inside this existing diagnostic:

```bash
cd /app
python -m scripts.diagnose_ad_intelligence_reconciliation_readonly --date-from 2026-11-06 --date-to 2026-12-05 --unified-preview --fx-sync-status
```

Optional focused opportunity investigation remains available with `--opportunity-id`, without creating or processing any order. Check canonical revenue against the operator-supplied LKR 375,194 baseline, historical LKR 290,964, unattributed LKR 84,230 and 28/14 verified/attributed orders. These are supplied production expectations, not independently verified test results or hardcoded runtime targets. FX recording should alter converted expenditure/ROAS availability, not canonical revenue or order eligibility.

The separate explicitly networked public-source probe performs GETs only, opens no database connection and does not record or activate anything:

```bash
python -m scripts.verify_meta_fx_source_readonly --date-from 2026-11-06 --date-to 2026-12-05
```

A partial/missing range returns exit status 2 with the full sanitized JSON evidence. This is expected while December 3 is unavailable. It is not a zero-external-request database diagnostic.

## Tests and screenshots

**757 distinct tests passed, zero failures and zero skips**: 691 broad regressions plus 66 focused release tests. A six-case final browser refresh overlaps those tests and is deduplicated in `test-summary.json`; final JUnit records are included. PostgreSQL tests exercise READ ONLY preview/CLI, all-or-nothing stale-batch rollback, immutable FX rows, distributed scheduling locks, daily idempotence and persisted failure backoff. Unit/API tests cover exact source shape, bad rates/dates, weekend/holiday non-inference, errors/redirects, retry/cache, authorization, CSRF, source approval/concurrency and manual preservation. Browser tests at 1440×900, 768×1024 and 390×844 exercise six tabs, gaps, sticky columns, visibility, dependent searchable filters, preview fallback, upload/preview invalidation, explicit CSV approval and immediate fresh dashboard values, with no sends/intents.

All browser fixtures are synthetic; public-source verification artifacts are separately labelled live retrieval evidence. Earlier development failures included stale local PostgreSQL setup, a missing required synthetic fixture timestamp and preserving original media error status; these were corrected before the final runs. Existing datetime deprecation warnings remain.

Eighteen current synthetic screenshots are under `screenshots/`. Three baseline overview images copied from main are under `before/`. Previous-phase artifacts regenerated by tests are restored before committing. No screenshot represents a production visit or actual customer record.

## Deployment, rollback and remaining limitations

No migration or new environment variable is required. The existing structured policy/rate/evidence/audit schema is sufficient. Review the draft, merge separately, deploy the reviewed commit with all existing production flags unchanged, run the database diagnostic, then perform the explicit reviewed source/import acceptance workflow. Keep FX automation off during this process. No live conversion or historical-backfill activation is part of FX acceptance.

Rollback by reverting the code or disabling unified reporting after separate approval. Keep FX auto-sync off. Do not delete or rewrite approved FX versions, source evidence or audit history. Existing approved exact rates remain usable by the previous report, so compare expenditure after rollback rather than deleting financial provenance.

Limitations remain explicit: CBSL contract/calendar inaccessible here; community source has no SLA/independently certified upstream methodology; December 3 has no retrievable snapshot; no automatic carry-forward is available without an authoritative publication calendar; no source fallback host is silently substituted; current-page heading sorts are separate from whole-report sorting; thumbnails may still be unavailable when all authorized retained references have expired; production baseline and per-ad permissions must be verified after approved deployment. The business-day policy therefore remains deliberately deferred. Existing CAPI activation blockers are unchanged.

## Complete changed-file list

See [changed-files.txt](changed-files.txt) for the complete PR inventory, including source, tests, source-verification evidence and screenshots.
