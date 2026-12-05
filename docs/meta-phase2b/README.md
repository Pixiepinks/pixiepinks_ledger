# Phase 2B — Meta configuration persistence hotfix

Base: main `1aeb32e`, merged PR246. No production operations were performed. No new migration: `MetaIntelligencePolicy.data` is already JSON and migration stays `20261205_69`.

## Root cause and correction

The form and read-only verifier supported Page ID and API Number, but POST `/api/meta-intelligence/settings` still allowed only six identifiers plus thresholds. The form always submitted both optional keys; the backend rejected the whole save before persistence with a generic numeric error. Reproduced against the unmodified main handler through the real browser form at all three viewports: HTTP422.

The explicit allowlist now includes `page_id` and `api_number`. Page ID and other Meta identifiers require string values with 1–40 ASCII digits when nonempty. API Number is separately validated by the existing E.164 rule `\+[1-9][0-9]{7,14}`; no normalization or arbitrary telephone strings. Empty strings explicitly clear optional values. Unexpected fields and credential keys are rejected without echoing submitted values. Error messages name the relevant field. A successful save shows a clear confirmation.

Settings writes preserve omitted existing configuration fields. Existing identifiers and thresholds survive a partial optional-field update. Audit, admin authorization, CSRF, row locking, expected version and concurrent-write conflict behavior remain intact. Existing verifier code already includes Page ID and API Number in the HMAC binding and signed asset map, and checks the configured API number against Meta's actual display_phone_number. No production IDs or phone numbers were added to runtime defaults.

Inspected all Phase 2 forms: FX (date, rate, expected version, source/reason), destination (account/ad/channel/version/reason), ownership (order/decision/version/evidence), privacy/ad-account reviews (kind/reference), signed artifact import and Events Manager review. Their submitted field names match the respective handlers. No additional mismatch was reproduced.

## End-to-end evidence

`tests/test_meta_phase2b.py` starts with six persisted IDs, uses the actual rendered settings form and TestClient-backed HTTP routes, enters the supplied Page ID and API Number on synthetic records, clicks Save, asserts HTTP200, refreshes, and checks persisted field values. It generates fresh signed evidence using GET-only mocked Meta responses, checks all eight asset fields, imports it through the actual form, and confirms API association readiness true while live readiness/enabled remain false. Previous six-field evidence is rejected after the change.

The PostgreSQL test uses the actual settings and evidence-import endpoints backed by disposable local PostgreSQL17, then independently reads the committed policy. It verifies preservation of thresholds/IDs, updated version, audit records and readiness after import. No production credential or endpoint is used.

Browser captures `before-{1440,768,390}.png` show the original rejection. `after-{1440,768,390}.png` show saved settings and fresh evidence. Viewports: 1440×900, 768×1024, Android-sized 390×844. All images are watermarked synthetic tests. The before reproduction command uses `META2B_REPRODUCE_BEFORE=1` against the pre-fix handler only; normal regression execution always requires successful persistence.

Additional tests reject invalid IDs, non-string identifiers, invalid API numbers, unexpected keys, credential injection, unauthorized staff, missing CSRF, stale versions and stale signed evidence. Existing Phase 1, Phase 2, Phase 2A, PostgreSQL and responsive browser suites run alongside these cases. Actual results are recorded in the attached JUnit reports and validation summary below.

## Later approved deployment

1. Deploy the reviewed commit using the normal release process. No Alembic upgrade is needed beyond existing `20261205_69`.
2. Keep `META_CONVERSIONS_LIVE_SEND_ENABLED=false` and `META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false`. Preserve all other configuration, tokens and assets.
3. As administrator, enter Page ID and E.164 API Number in Meta Integration Settings, save, confirm success, refresh and verify both remain. This is an explicit operator action; this task changes no production record.
4. Run `python -m scripts.verify_meta_capi_readonly --verify-capi-read` under the existing authorized read-only procedure. Confirm eight asset fields and exact Meta phone match. Separately import its fresh signed artifact through settings. Old evidence is expected to become stale when either field changes.
5. Run `python -m scripts.validate_meta_conversions_readonly`. Required association verification may be true, while full contract, privacy/ad-account/ownership and live activation blockers remain as applicable. No conversion submission is part of this rollout.

Rollback through the existing code deployment process. Do not delete the policy, signed evidence or audits. Older code will again reject saves containing these fields; it cannot make old verification valid for a different binding. No schema rollback is required. All purchase eligibility, local deduplication, Shopify ownership, private-data and uncertain-delivery safeguards remain unchanged.

## Actual validation results

**114 distinct regression tests passed; zero failures or skips.**

- `regression.xml`: 110 passed — Phase 1/2/2A suites, actual form persistence/import at three widths, validation/stale versions, PostgreSQL and existing responsive browser coverage.
- `postgres-persistence.xml`: 2 passed — actual endpoint PostgreSQL persistence/import and unauthorized staff rejection.
- `invalidation.xml`: 2 passed — changing Page ID or API Number independently invalidates previously imported readiness and rejects old evidence.
- `browser-final.xml`: repeated final captures of the same three successful end-to-end browser cases; not added to the distinct total.
- Original-handler reproduction: 3 passed assertions of the expected HTTP422 defect before applying the fix. These are defect reproduction checks, not counted as corrected regression cases.

All provider responses were mocked and all database fixtures disposable. Existing datetime deprecation warnings remain. `summary.json` lists final distinct results. Six before/after screenshots accompany the end-to-end evidence.
