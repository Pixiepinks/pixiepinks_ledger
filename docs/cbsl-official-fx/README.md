# Official CBSL reinvestigation and reviewed CSV fallback

Based on main `5f4a728`, including merged PR #251. Branch: `fix/cbsl-official-fx-retrieval`. Phase 2F dashboard/financial/CAPI behavior is preserved. No production setting, record, provider approval or automation flag was changed.

## Actual findings

The owner added both `www.cbsl.gov.lk` and `cbsl.gov.lk` to the Cloud network allowlist. Actual TLS GET results are in `cloud-live-probe.json`, with UTC timestamps, status, response byte counts and hashes:

| Host | Paths tested | Observed result |
| --- | --- | --- |
| www.cbsl.gov.lk | Supplied `exrates_spot_mid.php`, `exrates_results_spot_mid.php`, `/en/node/146` | HTTP 403, `Not Allowed`; headers included CloudFront |
| cbsl.gov.lk | The same supplied paths and apex homepage | HTTP 503, upstream connection timeout |

The historical result endpoint was tested directly, independently of the main website page, with the same refusal. The apex domain grant is active; its timeout must not be described as the earlier missing domain grant. These observations do **not** establish general CBSL unavailability or contradict the owner's successful desktop browser access. No cookies, user-agent disguise, alternate IP, CAPTCHA bypass or guessed POST was attempted.

No accessible search form was returned. Consequently, the real search method, parameter names/date encoding, USD selection code and CSV export request **remain unverified**. Their values were not invented from endpoint names. No genuine daily indicative spot-mid rates for November 6–December 5 have been verified by these requests. The earlier community snapshots are not CBSL evidence and are not substituted.

## Uploaded workbook assessment

Four supplied XLSX files were inspected as data, without executing workbook formulas or instructions. `uploaded-workbook-assessment.json` records source-file hashes, sheet names, dataset classifications and the decision not to import. The original workbooks and private workbook metadata are not published in the repository.

| File | Actual series | Suitability for requested daily spot-mid import |
| --- | --- | --- |
| IF_Buying_Selling_Exchange_Rates.xlsx | Commercial-bank TT buying and selling quotes | Wrong series; do not average columns into a spot midpoint |
| IF_REER.xlsx | Nominal/real effective exchange-rate indices | Index values, not USD/LKR quotations |
| IF_End_of_the_Month_Exchange_Rates.xlsx | Month-end rates | Not daily publication observations |
| IF_Monthly_Average_Exchange_Rates.xlsx | Monthly averages | Must not fill daily reporting dates |

The buying/selling workbook's latest dated row is November 30, 2026; it contains 16 dated rows in the requested window and no December 1–5 rows. Absence in this wrong series does not establish spot-rate non-publication or a holiday. None of these files was converted to FX records. No TT averages or invented daily rates were calculated.

## Separately authorized Railway connectivity probe

This task environment does not provide a production Railway shell/connection. No claim is made about Railway access until a probe is run there. After normal code review and an approved deployment, an authorized operator can run:

```bash
cd /app
python -m scripts.probe_cbsl_readonly
```

For a probe before application deployment, an authorized operator may copy the reviewed standalone `scripts/probe_cbsl_readonly.py` to a temporary file in the Railway container and run it with Python; it does not require application deployment or source activation. This investigation has not executed a Railway command.

The probe has no database import/connection, credentials or mutation code. It issues at most seven fixed official HTTPS GETs, disables redirects, bounds responses to 512 KB and requests to eight seconds, and never submits a form. It reports actual returned form methods/action paths/field names and potential CSV/export link paths if accessible; hidden input values, cookie headers and query values are not printed. External redirects are not followed. A nonzero exit code means no endpoint returned HTTP 200; inspect the JSON rather than treating connectivity as historical rate verification.

If Railway returns a form or export link, inspect the real field/method metadata and obtain an actual browser request/export before adding automatic historical submission. Successful HTML connectivity alone is not a verified rate parser or publication calendar. The supplied request dates are not silently appended as guessed parameters. Do not activate any provider based solely on a successful connectivity probe.

## CSV fallback implementation

The Settings interface now presents **Official CBSL CSV · preferred reviewed fallback** before the community sync panel. It accepts CSV text/upload only; XLSX is rejected with a clear format instruction. An administrator explicitly reads actual column names, selects the publication-date and USD/LKR midpoint columns, date format, delimiter/decimal convention and official source reference, and confirms the series identity.

The adapter is deliberately a mapped CSV converter, **not a claim to know the unseen official export contract**. It handles explicit comma/semicolon/tab delimiters, UTF-8 BOM, supported exact date formats and decimal point/comma without guessing thousands separators. Duplicate dates, monthly labels/averages, TT/buying/selling/index labels, formulas, bad rates, future dates, wrong sources and ambiguous mappings fail closed. One original publication date produces one effective-date row. No weekend, holiday or missing-date row is generated.

The preview selects current FX versions and shows existing values, immutable source reference, provenance and submitted-CSV SHA256. It performs zero database writes and zero external requests. The source is labelled operator-supplied, not authenticated server-side. Rate/date/mapping changes invalidate the displayed mapping. The output is copied into the existing reviewed historical FX import; that workflow still requires a second preview and explicit saving approval, with optimistic versions, atomicity, authorization, CSRF and immutable audit/rate history. No CSV fetch URL is executed server-side. The official source reference is restricted to the supplied HTTPS CBSL page paths, without embedded credentials or query values.

The actual daily indicative spot-mid CSV is still needed to validate this mapping against a genuine export. A user-supplied file is not automatically a verified source signature. Selecting a midpoint column is not permission to derive an average from buying/selling values.

## Acceptance and safety

1. Review the follow-up PR and deploy only through the normal approval process. No new migration or environment variable is required.
2. Keep production community-source approval and `META_FX_AUTO_SYNC_ENABLED` inactive. No activation was performed here.
3. Run the GET-only Railway probe, preserving its JSON as evidence. Do not send credentials, tokens or cookie values with the result.
4. Download the **daily indicative USD spot midpoint historical CSV** for the desired dates using the accessible desktop browser. Review the actual date/rate definitions and map its actual header names in Settings.
5. Review mapped publication dates, existing versions, source labels and all missing dates. Copy to the reviewed FX import, preview again and explicitly approve only appropriate quotes. Imported rates must retain operator provenance.
6. Use the existing PostgreSQL READ ONLY diagnostic to compare coverage without changing records:

```bash
python -m scripts.diagnose_ad_intelligence_reconciliation_readonly --date-from 2026-11-06 --date-to 2026-12-05 --unified-preview --fx-sync-status
```

No conversion event, CAPI intent, customer order, payment verification or Shopify mutation is introduced. The existing contract/privacy/ownership/duplicate safeguards remain untouched. Existing non-business-day policy remains exact-date; no authoritative publication calendar has been established, so carry-forward remains unavailable.

## Validation and remaining limitations

**154 distinct tests passed, zero failures and zero skips**: 87 mapper/FX/financial/browser/PostgreSQL tests plus 67 existing CAPI/settings regressions. The final three-case browser refresh is deduplicated. Final results are recorded in `test-summary.json` and the JUnit files. Tests distinguish synthetic mapper/form HTML fixtures from the real refused Cloud requests. They cover wrong-series rejection, unsafe values and source URLs, original publication dates, no-write preview, existing reviewed import persistence, permissions/CSRF, PostgreSQL READ ONLY/versioning and desktop/tablet/Android browser mapping. Three screenshots are synthetic UI evidence, not successful CBSL downloads. Existing Phase 2F FX, dashboard and financial regressions are included. An initial browser assertion incorrectly checked textarea text content instead of its value; this was corrected before the final run.

Remaining work depends on actual external evidence: official historical form/export contract, a genuine daily spot-mid CSV, Railway connectivity results and verified non-publication rules. If official automated retrieval is subsequently verified, CBSL should become the preferred automated provider through a reviewed parser/source change; it is not falsely marked verified by this patch. Community and production automation remain inactive pending the owner's source approval. No merge or deployment is performed automatically.

Rollback by reverting this follow-up code; Phase 2F is retained. Preserve any explicitly reviewed versioned FX/audit history. No schema rollback or data deletion is needed.
