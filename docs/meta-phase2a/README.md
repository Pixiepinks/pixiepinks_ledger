# Phase 2A: WhatsApp verification and contract review

Base: merged PR245, main `9689a96`. No migration required. No production API calls, writes, sends, asset changes or environment changes were performed.

## Confirmed root cause

The Phase 2 verifier unconditionally required a fourth GET of the dataset node. The operator reports that required permission, WABA dataset and phone checks succeed, while direct dataset metadata returns HTTP400, code100 Missing Permission. The supplied WhatsApp guide retrieves the dataset via **GET /v27.0/{WABA}/dataset**, then submits events to **POST /v27.0/{DATASET}/events**; it does not establish direct dataset-node metadata access as a prerequisite. Reproduced with synthetic responses.

The fourth request remains an explicit optional diagnostic. Only its HTTP400/error100 is recorded as `DIRECT_DATASET_METADATA_UNAVAILABLE` without blocking required association verification. This is not marked verified and does not establish event submission authorization. Credential190, other permission errors, timeouts, malformed/unexpected responses and wrong IDs still fail. Mandatory checks never tolerate error100. Stage results expose only fixed classifications, numeric HTTP/error codes, sanitized trace IDs, required/optional and success states; provider error messages and response bodies are never returned.

New signed evidence schema2 records scopes, WABA access, exact dataset association, exact phone and optional metadata separately. It states Purchase authorization UNTESTED and actual acceptance UNVERIFIED. Old artifacts require fresh read-only verification. Existing HMAC integrity, exact asset/credential/version binding, 24-hour validity and credential-rejection invalidation remain. The database evidence schema does not change.

## Reviewed documentation and provenance

Source: operator-supplied text titled **Conversions API for Business Messaging: Onboarding Guide**, attached 5 December 2026, preserved byte-for-byte in `operator-supplied-onboarding-guide.txt.gz` (gzip decompression reproduces the original). The adjacent `.txt` is a whitespace-normalized readable copy.

SHA256: `be04399b75ac0bcf4913753cd225a4a2f9645728b32159a7f6505082c8251eae`.

This is an operator-provided copy of Meta documentation, not an independently authenticated fresh web retrieval. Read completely, including WhatsApp, clickless path, Events Manager and FAQ. Public official references were attempted without credentials; environment proxy returned ProxyError for both. `reference-check.json` records the attempted URLs and outcome. No generic website documentation was substituted.

| Contract item | Evidence and conclusion |
| --- | --- |
| Required token scopes | WhatsApp integration step1 lists whatsapp_business_management and whatsapp_business_manage_events. No broader scope requested. |
| Dataset retrieval | WhatsApp step3 explicitly describes WABA/dataset GET. No direct dataset-node GET requirement established. |
| Purchase endpoint and version | WhatsApp Send Events gives v27.0/{DATASET_ID}/events POST. Marketing stays v26.0. |
| Required messaging identifiers | Captured genuine ctwa_clid and whatsapp_business_account_id in user_data. No clickless fallback added. |
| Action/channel | business_messaging / whatsapp in WhatsApp sample. |
| Timestamp | Actual event_time in Purchase example and real-time notification guidance. Never use processing time to make an old purchase appear recent. |
| Currency/value | custom_data currency and numeric value shown. Example is USD; this copy does not enumerate allowed currency codes or independently establish LKR support. Existing LKR-only financial guard and Decimal serialization preserved; complete submission contract stays blocked. |
| First-party/partner_agent | Guide is partner-oriented, sample includes PARTNER_NAME, FAQ addresses assigned partner agent. It does not establish a first-party requirement or authorize inventing a partner name. No partner_agent fabricated; first-party requirements remain unresolved. |
| event_id / order_id | Not specified in WhatsApp sample or FAQ. Optional fields remain disabled. Stable local outbox identity remains authoritative. |
| Deduplication | FAQ explicitly states Meta does not assist in Business Messaging deduplication. Local exact order/intent uniqueness, frozen snapshots, Shopify ownership and uncertain-delivery protection must remain. |
| Submission age | Not specified. Seven days is **clickless ad-interaction attribution**, not a maximum event submission age. No seven-day submission rule introduced. |
| Test Events | Events Manager observation is described after successful sending; no WhatsApp test_event_code workflow is specified. Test submissions remain blocked. |

`ONBOARDING_GUIDE_REVIEWED` and the actual source SHA are recorded independently of `DOCUMENTATION_VERIFIED`. The latter and runtime `reviewed_contract()` stay blocked because submission age and first-party contract details remain unresolved. This resolves the unnecessary metadata prerequisite without falsely declaring the entire sending contract verified.

## Later approved rollout

1. Deploy this reviewed commit using the existing process. Migration remains `20261205_69`; no database migration is needed.
2. Keep `META_CONVERSIONS_LIVE_SEND_ENABLED=false` and `META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false`; preserve dedicated token, CAPIv27.0, Marketingv26.0 and all existing configured IDs. No token regeneration or broader permission request is required for the optional metadata check.
3. Operator runs `python -m scripts.verify_meta_capi_readonly --verify-capi-read`. Database is PostgreSQL READ ONLY; four GETs, zero database writes. Inspect mandatory stages, optional metadata unavailable/verified and untested Purchase authorization separately.
4. Import the fresh signed schema2 artifact through the existing authorized settings form. This is a separate explicit audit write, never performed by the diagnostic. Settings display the stage results. Existing privacy, ad-account association and per-order Shopify ownership reviews remain required.
5. Run the existing `python -m scripts.validate_meta_conversions_readonly`. API association may now be verified while official contract/live readiness remain false. Actual API acceptance and Events Manager evidence stay independent.

Rollback code through the normal process if needed; never delete verification history. No live sends or test submissions are authorized by this hotfix. Remaining blockers include maximum submission age, first-party/partner contract details and LKR support confirmation, supported Test Events procedure, current API evidence, privacy/ad-account reviews and exact Shopify reporting ownership.

## Actual validation

**99 passed, 0 failed, 0 skipped** across three non-overlapping JUnit suites:

- `regression.xml`: 86 passed — new verification cases plus existing Phase 2 and Phase 1 intelligence regressions, secret redaction, signed evidence, expiry/binding, real adapter mock transport and live gates.
- `postgres-browser.xml`: 12 passed — PostgreSQL migrations, immutability, concurrent evidence versions, enforced read-only validation and three responsive browser viewports.
- `optional-readonly.xml`: 1 passed — exact optional error100 scenario under PostgreSQL READ ONLY, zero diagnostic writes, separate artifact import, API association verified while live readiness remains false.

PostgreSQL17 used disposable local schemas. All Graph transports were mocked. Production credentials were neither read nor used. Existing datetime deprecation warnings remain. Three new settings screenshots are synthetic and watermarked, at 1440×900, 768×1024 and 390×844.
