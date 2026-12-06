# Phase 2G.1 — FX reporting period and KPI consistency

Base: latest main `94029f8`, including merged #253. Branch: `fix/meta-fx-reporting-period-consistency`. This hotfix changes read-only projection/rendering only. No migrations, production queries, policy changes, financial records, environment changes or external API requests were performed.

## Confirmed root cause and reproduction

The bug is backend aggregation, not failure to resolve administrator FX defaults. `unified_advertisement_report.report` creates display rows from both cached spend facts and historical sales/referral activity. The old total required **every displayed row** to have non-null spend. A historical ad can have activity in a narrow period but cached spending only in an earlier period. Its display row correctly has no observed spend, but incorrectly vetoed the entire selected account total. Meanwhile `cost_basis.estimated_lkr` summed successfully resolved spending facts. This explains why a wide period can work and a narrower period can fail with identical approved policy coverage.

Synthetic reproduction before the fix:

- Two current spending ads: USD 200 in the narrow period, approved default 350, no dated FX records or actual payments.
- Another historically associated ad: USD 50 only ten days earlier, with a current verified synthetic LKR 1,000 order.
- Wider report: LKR 87,500 KPI expenditure.
- Narrow report: estimated cost basis LKR 70,000, no missing FX dates, **KPI expenditure null**. The regression failed on converting that null to Decimal.
- After: narrow KPI expenditure and shared cost basis both LKR 70,000; blended ROAS 0.01, cost per attributed order LKR 70,000. These are synthetic values, independent of the reported production references.

Source inspection found no memoized report cache or alternate exact-date FX veto in the unified path. The shared resolver already correctly prioritizes actual settlements, dated FX and applicable default intervals. Existing overview response generation guards already reject stale report responses. Additional inspection/testing found secondary inconsistencies: Payments & FX filters lacked a latest-response guard and entry ignored the selected date interval; Sales Attribution cost scope omitted destination/CRM/search filters and verification-date basis; unified ad tables ignored the spend-currency selector. These are corrected within this hotfix.

## Correction

`meta_ad_costs.summarize` aggregates the selected **observed facts**, after account-wide allocation apportionment. Overview USD/LKR KPIs and cost-basis metadata use this same summary. A genuinely unresolved spend fact blocks totals; an observed zero remains zero; no observed facts remains unknown. Activity-only rows retain null spend and are never fabricated as zero spend.

Strict API denominators still include only API reporting rows with observed costs; activity-only API rows no longer veto them. An actual unresolved API observation still blocks the API denominator. Observed-ad historical ROAS/CPL retain their historical-ad scope; a period with no observed historical-ad spend remains unavailable even when blended account-cost ROAS is valid. Daily, campaign, ad and partial actual/estimated amounts preserve their scoped facts and exact allocation cents.

Sales Attribution reuses the report's advertisement selection and cost summary. CSV adds the already computed historical ROAS, attributed-order/lead cost, strict order cost and CPC/CPM fields. Shared projection happens before ad/campaign filtering, preserving allocation totals. Finance remains explicitly account-wide with its own payment/bank filters; campaign/ad/destination filters do not narrow bank records. Finance entry inherits the selected report dates rather than opening its previous independent default window.

Payments & FX guards both request sequence and current main-view generation, including late responses after leaving the tab. The unified advertisement table honors USD/LKR/both spending display without changing financial calculations. Static asset versions are updated to avoid retaining the old frontend code after deployment.

## Supported periods and evidence

The actual interface supports Today, Yesterday, Last 7 days, Last 14 days, Last 30 days, This month, Last month and Custom. It does not offer This week/Last week; this hotfix does not add new presets. Browser tests assert exact Asia/Colombo preset boundaries and displayed totals at 1440×900, 768×1024 and 390×844. Backend tests additionally cover one-day/custom ranges and crossing two effective default versions (350 then 330), partial actual settlements, missing FX, null spend, unsupported currency, absent facts, zero expense and zero qualifying orders.

[Period evidence](period-verification-1440.json) contains synthetic per-preset KPI/cost/coverage results; tablet and Android-sized equivalents are alongside it. The original Meta and CRM date boundary implementations are unchanged. Screenshots depict the custom narrow reproduction, while the JSON evidence covers each preset.

| View | Before | After |
| --- | --- | --- |
| Desktop | [1440](screenshots/before-1440.png) | [1440](screenshots/after-1440.png) |
| Tablet | [768](screenshots/before-768.png) | [768](screenshots/after-768.png) |
| Android-sized | [390](screenshots/before-390.png) | [390](screenshots/after-390.png) |

See [test results](test-results.md) and [changed files](changed-files.txt).

## Deployment and production acceptance

After normal review/merge, deploy application code. **No database migration or policy reapproval is required.** Preserve enabled payment/default/unified flags and approved policies exactly as stored. Keep external FX sync, live CAPI sending and historical backfill disabled; retain current verification settings/readiness blockers.

Run these commands in Railway `/app` after deploying the reviewed code:

```bash
python -m scripts.validate_meta_ad_payments_readonly --date-from 2026-11-07 --date-to 2026-12-06
python -m scripts.validate_meta_ad_payments_readonly --date-from 2026-12-01 --date-to 2026-12-06
python -m scripts.validate_meta_ad_payments_readonly --date-from 2026-12-06 --date-to 2026-12-06
```

The existing diagnostic enforces PostgreSQL READ ONLY, blocks HTTP and rolls back. Its new `kpi_cost_consistency` reports PASS when a complete resolved fact total equals the KPI, NO_COMPLETE_COST when both are unavailable, or FAIL on disagreement. Check observed/unknown fact counts and FX coverage as well; NO_COMPLETE_COST is not a claim that expense is zero. Do not use a proposed-rate preview to substitute for the saved policy during acceptance.

For the user's unchanged Dec 1–6 production snapshot, expect expenditure LKR 30,985.50, blended historical ROAS 4.19 and cost per six attributed orders LKR 5,164.25. For the stated Nov 7–Dec 6 snapshot, expect LKR 96,012, ROAS 3.03 and cost per 14 orders LKR 6,858. These are operator-provided acceptance references, not hardcoded values or independently verified live results; later cache/order changes may legitimately change them. Canonical revenue, approved policy versions, payment/allocation/audit counts and CAPI eligibility must remain unchanged.

Check each supported selector in the UI, then campaign/ad/destination/CRM filters, currency display and CSV. Compare account finance costs using the same dates with no ad filters; payment cash flows intentionally use payment dates, not spend dates. Rapidly change filters and tabs and verify only the latest response appears.

## Rollback and limitations

Rollback the application commit through the normal deployment process; no database rollback or deletion is needed. The old reporting discrepancy will return if the code is reverted. Do not disable approved FX policies or edit ledger history as a workaround.

No live Railway data or physical Android device was inspected. Screenshots use synthetic local data in headless Chromium. Reporting still depends on the retained cache and existing scope bounds; stale or absent cache remains labeled as unavailable/stale. Activity-only row expenditure stays null and is not included as an invented zero. FX source precedence, reviewed defaults, cash-flow accounting, allocation constraints, CAPI blockers and customer financial logic are unchanged.
