# Phase 2G — Advertising payments and reviewed management FX

This branch builds on main `5f4a728` (merged PR #251). PR #252 is not merged and is not included. No production access, deployment, settings changes, payment creation or Meta sends were performed. Screenshots and test evidence use disposable synthetic records. The operator's production totals are acceptance references, not verified production results.

## Behavior and accounting boundaries

Payments & FX is the seventh-tab layout's fifth tab, between Sales Attribution and Conversion Events. It is administrator-only and requires both `META_AD_PAYMENTS_ENABLED` and existing unified reporting. Advertising payments never create customer receipts, order payments, stock changes, loyalty entries or CAPI intents.

The shared cost projection applies approved allocations first, approved dated FX second, approved effective administrator defaults third, then reports missing coverage. It resolves the complete account/date facts before campaign/ad filtering so partial allocations cannot be counted twice. Allocation cents use deterministic proportional largest remainders; the final cumulative bank allocation preserves the exact recorded LKR deduction. Remaining estimated costs preserve existing per-ad HALF_UP rounding. Consequently a period's sum may differ by cents from a single multiplication of its aggregate USD.

Cash-flow totals follow payment dates; performance costs follow explicitly approved spend dates. Weighted bank rates use approved bank deductions divided by approved bank USD, never an average of rates. Bank fees and taxes are included in the entered total deduction and never added twice. The separately labeled FX-only rate subtracts only explicitly identified LKR charges. Optional non-ad USD charges reduce eligible ad allocation USD; the actual total bank deduction remains the all-in funding cost of eligible ad spend. Review these classifications against the real invoice before approval.

Prepayments stay unallocated until the administrator reviews eligible cached spend. A non-cash Meta billing credit has USD value, zero bank LKR and no implied exchange rate. Approval explicitly attests it has not already been netted out of cached spend. It reduces funded expense only through reviewed allocations; it is excluded from bank cash flow and weighted FX. No billing API silently verifies this attestation.

Estimated and actual portions, coverage gaps, variance, cash-flow trends and versioned default rates are separately labeled. Historical observed-ad ROAS remains available. Blended historical ROAS uses historical associated net revenue over selected advertising cost. Strict API ROAS preserves its strict revenue and matching spend scope; attribution categories are not combined. Canonical revenue and CAPI eligibility remain unchanged. Negative variances remain signed. Missing costs never become a zero-cost ROAS claim.

## Persistence and security

Additive migration `20261206_70`, parent `20261205_69`, creates:

- `meta_ad_payments`: scoped identity and concurrency counters.
- `meta_ad_payment_versions`: immutable amount, classification, reason and actor snapshots.
- `meta_ad_allocations`: immutable reviewed spend-date allocations and request digests.
- `meta_ad_default_rates`: immutable effective-dated management assumptions.
- `meta_ad_payment_evidence`: private receipt/bank evidence bytes and hashes.

It creates no default policy or payment records. PostgreSQL triggers enforce immutability, current-version integrity, payment/account consistency, allocation budgets and daily cached-spend limits. Account advisory locks serialize competing allocations. Failed batches roll back atomically. Corrections create a new draft version, invalidate the prior active allocations and require new approval/reallocation; reversal retains all historical evidence. Superseded versions remain downloadable. Impact digests, revision checks and idempotent request keys reject stale or changed retries.

Existing administrator authorization and CSRF checks apply to every mutation. Other account identities return not found. Evidence uses the existing bounded PDF validator or JPEG/PNG normalization; responses are private attachment downloads with no-store, nosniff and sandbox headers. No public upload URLs are generated. Full card numbers, CVV, PIN and passwords must not be entered. Last-four input is exactly four digits. Source uploads are capped at 12 MB (normalizer may impose a smaller output limit), five per draft and 100 MB per account. Evidence and version/audit downloads are administrator-only. There is no automatic retention deletion.

Payment capture being disabled does not erase already approved actual costs from the new reporting code. The default-fallback gate controls use of management estimates. Payment mode prevents existing scheduled/manual external FX synchronization even if the old synchronization flag was accidentally enabled; diagnostics still flag that configuration for correction.

## Operator workflow

1. Open Advertisement Intelligence → Payments & FX → Record Meta Payment.
2. Enter the genuine Meta reference, payment date, USD paid and complete LKR bank deduction. Review the live all-in and FX-only calculation. Identify included fees, taxes or non-ad USD charges where known. Add optional bank/method/last four, posting date, billing period and factual notes.
3. Save the draft, upload private Meta receipt and bank evidence as appropriate, review, submit and explicitly approve. The same authorized administrator may create and approve. Saving or previewing does not approve allocations.
4. Open the approved payment → Preview allocation. Select the actual billing/spend interval and optionally specific dates. Preview oldest eligible outstanding spend and a USD amount no greater than the payment's eligible balance. Future dates, absent spend, stale cache, excessive budgets and billing-period mismatches are rejected.
5. Review remaining credit, each date, outstanding balances and affected advertisement/campaign costs. Tick the review approval and confirm allocation. Repeat for partial/multiple-date settlement. Retry the same request safely; do not invent a new payment for a network retry.
6. For errors use Correct through a new draft or Reverse with a factual reason and explicit impact review. Existing approved allocations are retained as history but no longer active. Approve a corrected draft and reconcile again if appropriate.
7. For a genuine promotional/billing credit use Record reviewed Meta billing credit. Verify it is absent from already netted cached expense before approval. Do not record it as a bank payment or fabricate an FX rate.

Default-rate management is independent of bank payment approval. Use Manage Default USD/LKR Exchange Rate → rate, effective interval and reason → read-only preview → explicit approval. Past effective dates additionally require retrospective approval. Reviewed dated quotes and actual settlements retain priority. Changing a future effective rate does not rewrite previous intervals. Disabling a default is a new reviewed version, not deletion. Use an approved bank payment's future-default shortcut only after reviewing the proposed future scope.

## Deployment and activation (operator actions only)

1. Review and merge through GitHub, then deploy code with both new flags **false**. Preserve all other production flags/configuration and credentials.
2. Run the normal approved migration process in Railway `/app`:

   ```bash
   python -m alembic upgrade 20261206_70
   ```

3. Run the PostgreSQL read-only diagnostic before activation:

   ```bash
   python -m scripts.validate_meta_ad_payments_readonly --date-from 2026-11-06 --date-to 2026-12-05 --preview-default-350
   ```

   This requires PostgreSQL, starts `SET TRANSACTION READ ONLY`, limits statement time, blocks HTTP clients, rolls back and emits no private payment references, customer identities or credentials. The 350 projection is explicitly unsaved and unapproved. Missing schema is a blocker; no migration runs from the diagnostic.

4. After schema acceptance, the owner may enable `META_AD_PAYMENTS_ENABLED=true`. Keep `META_DEFAULT_FX_FALLBACK_ENABLED=false` while reviewing. Existing `META_UNIFIED_REPORTING_ENABLED=true` stays unchanged. Keep `META_FX_AUTO_SYNC_ENABLED=false`, `META_CONVERSIONS_LIVE_SEND_ENABLED=false`, `META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false`. Preserve `META_CAPI_AUTO_VERIFY_ENABLED=true` and its existing 12-hour interval. No flags are changed by this patch or migrations.
5. Use Preview historical LKR 350 policy. Review the proposed **2026-11-06 through 2026-12-05** interval, classification as a management assumption, preserved dated quotes and impacted costs. Explicitly approve retrospective reporting and save one versioned policy. No 29 manual daily entries are required.
6. Separately review a prospective default of 350 from the current Colombo business date, with no end if desired. The closed historical policy alone intentionally does not cover future spend.
7. After owner acceptance enable `META_DEFAULT_FX_FALLBACK_ENABLED=true`. Rerun the same diagnostic without and with `--preview-default-350`; check default history, missing dates, overallocations, source basis and canonical revenue. No automatic production synchronization or community provider is activated.

### Acceptance

A: compare against the operator's baseline (USD 272.26; canonical LKR 375,194; historical LKR 290,964). An all-350 counterfactual is approximately LKR 95,291, blended ROAS 3.05 and cost per 14 attributed orders LKR 6,806.50. Existing approved dated FX and per-ad rounding may legitimately change the result; investigate rather than overwrite them. These figures are not assertions about an uninspected production database. Revenue must remain unchanged.

B: USD 100 / LKR 32,850 is **synthetic only** in tests/staging. Live-browser tests demonstrate 328.5000, reviewed allocation, actual LKR 32,850 and remaining estimated LKR 35,000 on USD 200 synthetic spend. Never create that fictitious payment in production. Record only actual bank evidence.

C: preview a future default of 330, preserve earlier intervals and actual costs, then approve only when the owner intends that assumption. D: verify zero new CAPI intents and no Meta requests from these workflows. All existing CAPI blockers remain enforced.

## Rollback and limits

Prefer disabling payment capture to stop new writes. Approved actual reporting remains readable by this code; disabling default fallback deliberately returns unresolved portions to dated FX or missing coverage. Preserve the additive tables/evidence. The migration refuses downgrade when ledger data exists. A full code rollback returns to the old cost projection, which cannot read this ledger; compare financial reports and retain the ledger for compatible forward deployment. Do not delete financial history to force a downgrade.

This is a single configured Meta-account workspace with account-isolated history, not a simultaneous cross-account bank feed. Evidence is reviewed manually; there is no bank/invoice API, OCR, automatic payment approval or automatic allocation. Scope is at most 366 days and 10,000 cached facts/active allocation rows per operation, 1,000 payment records in a selected period and 1,000 default versions. Excess bounds fail explicitly; narrower periods are required. Lists paginate payments by 25 and history/evidence/audit by 100; private CSV exports the selected payment page. No production baseline or Railway connectivity was tested. Browser screenshots show synthetic application behavior, not production or a physical Android device.

## Review artifacts

See [test-results.md](test-results.md), [changed-files.txt](changed-files.txt) and [screenshots](screenshots). The automated browser run covers 1440×900 desktop, 768×1024 tablet and 390×844 Android-sized layouts, plus a non-cash credit approval workflow. Source evidence in attachments is private; committed screenshots use synthetic values only.
