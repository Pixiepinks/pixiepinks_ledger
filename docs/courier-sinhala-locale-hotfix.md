# Courier Sinhala locale hotfix

## Confirmed defect and correction

PR #230 / migration `20261201_65` has been deployed, according to the operator. The operator's production Meta read-only diagnostic confirms that the approved courier template uses **`si_LK`**, while the implementation matched and sent `si`. The template name suffix `_si` is part of its approved name; it is not the API locale.

`courier_meta.LANGUAGE = 'si_LK'` is now the single runtime courier locale constant. Defaults, exact directory matching, verified metadata, template payloads and read-only diagnostics use it. The settings interface reads the effective configuration and therefore displays `si_LK`. Other modules' Sinhala language values are unchanged.

Name `_order_dispatched_courier_slip_si` and ID `2235536914067313` are unchanged. WABA/phone association, APPROVED/UTILITY, image header, ordered parameters, static tracking button/URL, footer, permissions, image access, recipient checks, duplicate protection and signed callbacks retain their strict checks. There is no alternate-locale acceptance or provider fallback.

## Saved policy compatibility and fresh evidence

A deployed policy can contain `data.language='si'`. Merely changing DEFAULT would leave that stored value overriding the fix. The effective configuration now pins the courier locale on read while preserving the saved WABA, care number, version and all persisted data. No migration or SQL rewrite is required; production migration remains `20261201_65`.

Configuration hashing uses the effective pinned contract. Old `si` hashes no longer match it. Verification validity additionally checks exact locale, template name/ID, status/category, WABA and configured phone ID. Even an old `si` evidence object with a newly computed hash is rejected. Both settings and order APIs mark stale evidence unverified and require fresh verification; the old stored evidence is retained rather than erased.

Old prepared notification hashes are rejected before upload/send. New closed-window previews require current verification, and sending still performs a fresh Meta read. Normal-image sends also retain live verification; stale cached evidence cannot replace it. Existing SENT/SUBMITTED/FAILED/UNKNOWN/in-flight records, provider IDs, images and signed delivery reconciliation are not reset or rewritten.

The PostgreSQL regression exercises the deployed policy shape in a READ ONLY transaction and proves that effective reads/diagnostics do not mutate it. Actual production policy rows were not queried or changed from this workspace; no authorized production connection was available. The compatibility fix is tested against migration-65 records with retained legacy values/hashes.

## Operator-confirmed production metadata (2 December 2026)

These facts were supplied by the operator's production diagnostic; this hotfix did not independently call the live API.

| Asset | Verified value reported by operator |
|---|---|
| WABA ID | `3310621409140914` |
| WABA name | Spiral Learning |
| Account owner | Pixie Pinks |
| Phone-number ID | `1106290692571648` |
| WhatsApp API number | `+94705735777` |
| Customer-care telephone | `+94705755777` |
| Courier template | `_order_dispatched_courier_slip_si` |
| Courier template ID | `2235536914067313` |
| Locale | `si_LK` |
| API status / category | APPROVED / UTILITY |

The API and care numbers differ. Neither is overwritten or populated automatically by this patch. Existing numeric account/phone matching is retained; account names do not replace those checks.

### Deferred payment-template metadata only

For subsequent separately scoped implementation:

| Field | Operator-confirmed value |
|---|---|
| Name | `payment_status_confirmation_si` |
| ID | `1156605697129696` |
| Locale | `si_LK` |
| Status | APPROVED |
| Category | UTILITY |

No payment handler, Flow integration, payment payload, accounting operation or new activation variable is implemented here. Future work must inspect that template's full component/Flow definition rather than assume it has the courier template's structure.

## Deployment and acceptance

1. Review and approve this focused hotfix separately, then deploy the reviewed commit through the normal process. No database migration, credential, webhook URL, WABA or Railway-variable change is required or performed by the patch. Existing flags remain unchanged.
2. Open Courier Dispatch Settings. Confirm effective `language` is `si_LK` and the saved WABA/care number remain correct. Do not re-enter/delete the policy or manually edit verification hashes.
3. Click **Verify account, phone and approved template**. This uses read-only Meta GETs, then stores the newly verified `si_LK` evidence and appends the existing verification audit. It sends no WhatsApp message. A missing/unapproved/mismatched definition must still block verification.
4. Optional authorized Railway Console checks:

   ```sh
   cd /app
   python -m scripts.validate_courier_readonly
   python -m scripts.validate_courier_readonly --verify-meta
   ```

   Expect top-level `language: si_LK`. Before fresh verification, `stored_verification` is false for stale evidence and `stored_verification_requires_refresh` is true when old evidence exists. Afterwards, stored verification should be current. The optional live preflight reports `language: si_LK` and performs no upload/send/database write. It does **not** persist evidence; the admin verification action in step 3 is required to refresh stored proof.
5. Reopen and review a fresh courier preview. Do not reuse a pre-hotfix prepared intent. Keep any in-flight/uncertain notification history intact and reconcile it through existing safeguards.
6. Any real message still requires the existing authorized staff approval and separately authorized live recipient/test. This hotfix does not automatically send, enable flags, merge or deploy.

## Rollback

Stop new courier sends through the separately authorized operational process before a code rollback. Reverting this patch reintroduces the known `si` mismatch and is not a locale fallback. Keep migration 65, saved policy, images and all attempt/audit records. Do not delete evidence or reset uncertain attempts to force a retry. Deploy a corrected forward fix if verification cannot be established.

## Validation

See `courier-locale-results.json` for retrieved counts. Existing courier tests now use `si_LK` fixtures and assert the exact outgoing language. New regressions reject `si`, `si_lk`, `SI_LK`, `si-LK` and `en`; verify canonical metadata; preserve legacy fields/version/hash in storage; invalidate old proof/previews; require live verification for normal sends; and exercise both diagnostic modes without PostgreSQL writes. Existing exact ID/name/status/category/components, permissions, private media, retry/idempotency and concurrent signed-webhook tests are retained.

The settings screenshot is refreshed with synthetic records; other historical courier screenshots are unchanged. No physical device acceptance or live provider send is claimed.

Retrieved results: **84 distinct cases passed**, with zero failures/errors/skips. The complete courier/locale/browser run passed 83; the final focused run passed 12 (including the added normal-send live-verification case), and the settings browser rerun passed 1. Repeated cases are counted once. JUnit evidence is under `test-results/courier-locale/`.

Reproduce with disposable PostgreSQL, mocked providers and Chromium:

```sh
TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test \
python -m pytest tests/test_courier.py tests/test_courier_locale.py tests/test_courier_browser.py -q
```
