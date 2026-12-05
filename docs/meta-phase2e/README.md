# Phase 2E — Unified Advertisement Intelligence

## Review and activation status

The new workspace is opt-in: `META_UNIFIED_REPORTING_ENABLED=false` by default. Legacy Ad Analytics remains available with its existing permissions and behavior. No production access, reconciliation, sends, environment changes, Shopify mutations or deployment were performed. No migration is required: policy configuration, versioned FX records, audit records and immutable evidence already have the required structured storage.

Financial reporting now reads canonical CRM orders and payment evidence independently of conversion intents. Historical advertisement association, current strict attribution and CAPI authorization are separate standards. Opening reports never creates purchase intents, updates attribution, links orders, verifies payments or changes customer lifecycle/loyalty records.

## Architecture and evidence

`unified_advertisement_report.py` provides a bounded read-only projection over the shared `MetaAdsDaily` / `MetaAdsSync` cache, original referrals, canonical opportunity identities and CRM financial evidence. The existing sync worker and Graph versions are unchanged; the workspace does not create an additional Marketing API sync. Each query is bounded to 10,000 rows and reporting periods to 90 days; oversized scopes fail explicitly.

Historical association requires an existing order-to-conversation association, consistent identity evidence, a real provider message identity, an original inbound advertisement referral preceding order creation within the existing 30-day window, and one unambiguous advertisement. Phone normalization is supplemental consistency evidence, never authority to assign customer ownership. Conflicting customers, contradictory provider identities and competing advertisement candidates are quarantined. Identical provider records are deduplicated. Original timestamps are preserved.

A retained, syntactically valid `ctwa_clid` is not authenticated webhook evidence. Historical rows are never inserted into the signed-capture ledger. Existing signed captures are checked against their original message, provider, conversation, advertisement and click evidence. Current strict financial association requires canonical opportunity/order linkage and current confirmed attribution. A missing attribution order link can be derived read-only from the exact opportunity linkage only where no conversion attempt has frozen the order; it is not persisted or used to authorize sending.

Evidence classifications (multiple can apply):

| Classification | Meaning |
| --- | --- |
| VERIFIED_CURRENT_ATTRIBUTION | Existing confirmed current attribution with consistent identity |
| HISTORICAL_AD_ASSOCIATION | Original supported advertisement referral, not signed-capture certification |
| HISTORICAL_EXACT_CONVERSATION_MATCH | One exact existing conversation association |
| HISTORICAL_OPPORTUNITY_CANDIDATE | Existing opportunity in that conversation; review candidate only |
| HISTORICAL_ORDER_CANDIDATE | Existing order in that conversation; review candidate only |
| CONFLICTING_ATTRIBUTION | Contradictory identities, provider evidence or ambiguous associations |
| REPEATED_REFERRAL | Repeated click/provider evidence; not another unique lead |
| MISSING_CLICK_IDENTIFIER | No usable retained click identifier |
| INVALID_OR_UNSUPPORTED_EVIDENCE | Missing provider identity or unsupported advertisement evidence |
| ADMIN_REVIEW_REQUIRED | No confirmed current attribution |

Administrator review stores an immutable **analytics-only note** with a digest of the reviewed context, actor, reference and time. It requires CSRF, explicit confirmation and fresh context. It does not certify a historical signature, change ownership or authorize CAPI. Historical mapping writes and retrospective capture certification are intentionally not provided without independent original signed provenance.

## Financial methodology and dates

Canonical financial qualification reuses customer lifecycle purchase assessment: real qualifying orders and verified local or authoritative canonical Shopify payment evidence, with existing exclusions for test, uncertain and refund reconciliation cases. Paid labels and opportunity estimates are not revenue. Multiple receipts are capped at the order amount; refunds reduce net revenue. Fully refunded orders retain gross/refund visibility but do not count as positive-net paid purchases. Existing unique order/opportunity and Shopify order constraints remain enforced.

Historical and strict revenue can overlap. Their union counts each order once; canonical unattributed revenue remains visible. CAPI intent snapshots are not the financial source of truth. Strict API ROAS/CPS uses the corresponding API-classified advertisement spend and strict revenue. Historical-association ROAS/CPL is separately labelled as heuristic and uses the observed historical advertisement scope. Unknown metrics remain unavailable, rather than silently summing incomplete data. Period activity is not a closed acquisition cohort: cohort conversion rate remains unavailable. Existing policy sample thresholds are preserved.

Default dates are order creation dates in Asia/Colombo with current financial status at read time. The alternative verification view dates completion of cumulative verified local receipts, not CAPI event time or an invented payment date. Remote-only payment proof can qualify an order in the order-date view while having no local receipt-completion date for the verification view. Legacy reconciliation is an order-date baseline; interpret comparison carefully when selecting receipt-verification dates.

Original USD spend is retained. LKR conversion requires an approved exact-date, versioned FX record. Missing FX yields unavailable converted metrics and explicit date coverage. Zero known spend needs no rate. Rates are indicative reporting conversions, not settlement values. Optional CSV import uses `date,rate,source,reason,version`, a 14,000-byte/90-row limit, finite positive rates and current versions. Preview writes nothing. Explicit confirmation appends all reviewed rates atomically with actor/audit provenance. No provider or rate is invented.

## Interface, thumbnails and controls

The enabled workspace has Overview, Campaigns, Advertisements, Sales Attribution, Conversion Events and Settings. Existing event/settings operations retain their permissions and protections. Sales Attribution is administrator-only and supports current evidence investigation, order reconciliation and read-only opportunity previews. Exports remain administrator-only.

Thumbnails reuse original referral references through the existing protected conversation/message/referral preview endpoint and scoped cache. Private media URLs, raw click identifiers, credentials and customer contents are not emitted by diagnostic output. Browser fixtures use synthetic records. Existing signed delivery, conversion eligibility, duplicate prevention, ownership, cooldown, CSRF and concurrency controls are unchanged.

## Production baseline and OP-923 acceptance

The operator supplied a November 6–December 5 baseline of USD 272.26, 1,165 historical normalized lead identities, 1,303 referrals, 1,234 formatted retained click identifiers, 16 legacy confirmed/verified orders and LKR 346,784 legacy associated revenue. These are operator evidence, not independently verified results of this patch. Normalized lead identities are not registered customer counts. Canonical qualification and conservative conflict handling can produce differences from legacy heuristic totals; reconciliation exposes those differences rather than forcing a target total. Synthetic acceptance evidence is explicitly marked and must not be represented as production results.

In Sales Attribution, investigate opportunity 923 using its live current records. Inspect original referral, current attribution, identity conflicts, linked canonical order, verified receipts, refunds and remaining CAPI blockers. If normal business processing later creates a genuine order or payment, perform that through the existing authorized workflow. This implementation does not create/register/link/verify anything to manufacture acceptance. Neither OP-923 nor the supplied target counts are hardcoded in runtime logic.

After approved deployment, run in Railway:

```bash
cd /app
python -m scripts.diagnose_ad_intelligence_reconciliation_readonly --date-from 2026-11-06 --date-to 2026-12-05 --opportunity-id 923 --unified-preview
```

Optionally add `--ad-id 52612093434849`. The diagnostic enforces PostgreSQL READ ONLY, blocks external HTTP requests and performs zero database writes. The optional projection includes financial reconciliation, historical/current evidence coverage, FX and sanitized canonical order investigation. The default diagnostic output is preserved.

## Actual validation

748 distinct tests passed; zero final failures and zero skips. `regression.xml` records 721 existing regression tests; `release.xml` records 27 new tests. `test-summary.json` deduplicates by test class/name. PostgreSQL tests exercise READ ONLY enforcement, actual diagnostic execution and immutable notes. Browser tests run at 1440×900, 768×1024 and Android-sized 390×844, covering all six tabs, financial revenue without intents, containment and browser errors. Tests use disposable local databases and mocked service responses, not production services. Existing datetime deprecation warnings remain.

During development, synthetic uniqueness fixtures, provider-conflict handling and responsive table overflow initially failed; fixtures and implementation were corrected and final suites passed. Regression-generated screenshots from older phases were restored. Eighteen new synthetic screenshots are in `screenshots/`, named by tab and viewport. `synthetic-acceptance.json` contains local PostgreSQL diagnostic evidence.

## Deployment and rollback

1. Review and merge through the normal process; this draft does not deploy.
2. Deploy the reviewed commit with the new feature flag off and verify existing Ad Analytics and Meta Integration settings.
3. Run the read-only acceptance command and inspect genuine baseline differences and OP-923 evidence.
4. Enable `META_UNIFIED_REPORTING_ENABLED=true` separately when approved. Keep live conversion sending and historical backfill disabled. Preserve all other production identifiers, secrets, automation intervals, FX policy and flags.
5. Review missing FX and unresolved identity/financial/CAPI blockers before interpreting converted or attributed totals.

Rollback by disabling the new reporting flag or reverting the reviewed code. Do not delete immutable review notes, FX versions or audit history. No schema rollback is needed.

Remaining limitations: no production baseline reconciliation has been executed; missing approved FX remains unavailable; no automatic FX source is introduced; retrospective signed-capture certification and ambiguous mapping are unsupported; closed-cohort conversion metrics remain unavailable; remote-only payments may lack a local verification-completion date; existing CAPI contract/ownership/activation blockers remain independent and unresolved by reporting. Legacy module retirement requires separate approval.

## Changed files

- `unified_advertisement_report.py`: independent financial and historical projection.
- `historical_advertisement_review.py`: immutable analytics review notes.
- `unified_fx_import.py`: bounded reviewed CSV validation.
- `meta_intelligence_routes.py`: flagged report, export, investigation, review and FX endpoints.
- `settings.py`: default-off reporting flag.
- `templates/meta_intelligence.html`, `static/meta_intelligence.js`, `static/meta_intelligence.css`: six-tab responsive interface.
- `scripts/diagnose_ad_intelligence_reconciliation_readonly.py`: optional read-only unified projection.
- Five `tests/test_*advertisement*.py` modules: unit, API, review, PostgreSQL and browser coverage.
- `docs/meta-phase2e/`: this guide, final JUnit results, summary, synthetic diagnostic and 18 screenshots.
