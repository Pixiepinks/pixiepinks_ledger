# External Sales Phase 1.1

Base: main `c414a5c5cbd96ee90ffd3016bc39f7e7fe21e177` (merged PR #233). Branch: `feature/external-sales-ui-refinement`.

## Confirmed defects and corrections

- The manual quote handler wrote successful totals but never cleared an earlier quote validation error. Quote requests had no response sequencing. Automatic repricing now debounces product/quantity/shipping/discount changes, invalidates prior requests immediately, and accepts only the newest response. Successful validation clears obsolete **quote** errors; current submission errors remain distinct. Product, quantity, customer, shipping and discount errors have associated inline feedback and an accessible summary. Empty messages render no banner.
- Overview obligations and Payment Pending previously included DRAFT orders. Both now use the established confirmed-order status set (`CONFIRMED`, `PROCESSING`, `DISPATCHED`, `DELIVERED`). Drafts have a separate count and explicit non-receivable balance label. Pending payment claims remain unverified. Confirmed value and verified collections remain different metrics.
- The production validator hardcoded Amanda and Dananjali. It now derives staff from active assignments to enabled external capture accounts, checks active users and existing permissions, and reports configuration/staff/schema/active capture separately from optional reporting and targets. `--expected-staff NAME` is an optional repeatable assertion, not a grant or configuration operation. Account metadata, user IDs and readiness booleans are returned, not credentials or customer content. The PostgreSQL query selects users through an ID subquery; DISTINCT on a JSON permissions column is intentionally avoided.
- Canonical order detail rendered naive UTC using `strftime`, while External Sales correctly used Colombo. Business-facing detail timestamps now reuse `customer_local_time`, interpreting naive stored timestamps as UTC and converting to Asia/Colombo. UTC persistence and audit records are unchanged. `_order_number()` still embeds the **UTC creation date**; a Colombo display after midnight may legitimately show the next local date. No references are regenerated.
- “Not registered” in the loyalty summary meant no membership number, not no registered purchasing customer. The wording now distinguishes the registered customer from membership pending a first qualifying completed purchase. No membership, lifecycle, loyalty configuration or eligibility rules change.
- Start fulfilment was displayed for drafts even though `create_full_fulfillment` already rejected them. The button now follows the canonical eligible status set and excludes POS. Backend eligibility is unchanged: an eligible confirmed unpaid COD order still works; no new paid-only requirement was added.

## Interface and operations

The overview shows seven operational cards, expandable secondary metrics, prominent order/opportunity actions and recent assigned records. Optional report and target navigation still follows its independent flag.

The order editor retains explicit registered customer selection and separate local delivery fields. It adds named sales information, compact product cards, SKU/stock, image enlargement, debounce for name/SKU (barcode stays explicit), bounded result counts, collapsed results with Continue searching, quantity controls and duplicate variant quantity consolidation. A sole Default Title is hidden; meaningful variants remain. Server quotes return verified per-line prices/totals. Browser multiplication is not used as financial authority. Final save revalidates canonical prices and identity.

Draft editing shows the existing reference and Save Changes. It uses the original order ID, creator and optimistic timestamp. Confirmation is a separate explicit action on the saved canonical detail, requires capture permission and an enabled assigned account, locks the order, checks its timestamp and applies existing canonical transitions/pricing checks. Repeated stale confirmation cannot produce another transition. Saving drafts never invokes this action. Canonical details link to My Orders and Create another order.

My Orders uses a desktop table and mobile cards. Search (including purchaser mobile), business dates, channel/account, order/payment/fulfilment statuses, sort and 25-row pagination run server-side after row visibility restrictions. Page-scoped payment and commitment queries are batched. Draft edit and payment evidence actions reflect permissions. Future Buyers shows the customer, interest, owner and dates, with edits collapsed under commitments/follow-up. No standalone customer messaging integration is introduced.

## Evidence and limitations

**349 distinct test cases passed** across retrieved runs. Initial failures and conditional skips were corrected or rerun in their required configurations; no unresolved failures/skips remain. This is a deduplicated total, not a claim that every invocation was clean. See [retrieved test manifest](verification/external-sales-refinement-results.json) for actual test outcomes, including initial failures and subsequent verified reruns. Tests use synthetic customers, mocked providers and disposable local SQLite/PostgreSQL. Current benchmark JSON files record the rerun's actual measurements; they are single-run synthetic measurements, not a production SLA. The new list regression verifies the same SQL count at one and 27 orders and checks pagination/scope.

The real production acceptance order was not read or changed. Its LKR 350 × 3 → LKR 1,050 and same draft × 2 → LKR 700 scenario was reproduced synthetically with one ID/reference/original creator and no payments, fulfilments, journals, Shopify draft or messages.

No production diagnostics, mutations, environment edits, staff assignments, migrations, Shopify calls, messages, merges or deployments were performed. Production migration/flag state remains user-reported, not newly established by these tests. Real Android/PWA keyboard, camera, file picker, clipboard sharing and production latency remain manual acceptance steps.

## Security and integrity review

All added filters use SQLAlchemy expressions after existing row-scope conditions; sorting uses an explicit allowlist. Payment/due/owner lookups are page-batched and product rendering uses text nodes, not customer-controlled HTML. Confirmation requires CSRF, authenticated capture permission, assigned enabled account, the canonical sales-order gate, a row lock, optimistic timestamp and explicit intent; failed pricing validation rolls back intermediate transitions. Customer ID and immutable original attribution remain protected. No schema migration, independent financial ledger, provider write path, stored timestamp rewrite or loyalty enrollment was added.

## Synthetic visual comparison

Baseline captures are the committed PR #233 synthetic screenshots, retained unchanged; they were not recaptured against production. Updated captures use the final local implementation and synthetic fixtures. Tablet equivalents use `768-` prefixes.

| Interface | Baseline desktop | Updated desktop | Updated mobile |
| --- | --- | --- | --- |
| Overview | [Before](images/external-sales/1366-overview.png) | [After](images/external-sales-refinement/1366-overview.png) | [After](images/external-sales-refinement/412-overview.png) |
| Customer lookup | [Before](images/external-sales/1366-customer-search.png) | [After](images/external-sales-refinement/1366-customer-search.png) | [After](images/external-sales-refinement/412-customer-search.png) |
| Registration / delivery | [Before](images/external-sales/1366-customer-registration.png) | [After](images/external-sales-refinement/1366-customer-registration.png) | [After](images/external-sales-refinement/412-customer-registration.png) |
| Product grid | [Before](images/external-sales/1366-product-selection.png) | [After](images/external-sales-refinement/1366-product-selection.png) | [After](images/external-sales-refinement/412-product-selection.png) |
| Selected products / server total | [Before](images/external-sales/1366-financial-summary.png) | [LKR 1,050](images/external-sales-refinement/1366-selected-products-1050.png) | [LKR 1,050](images/external-sales-refinement/412-selected-products-1050.png) |
| Same draft editing | — | [LKR 700](images/external-sales-refinement/1366-edit-draft-700.png) | [LKR 700](images/external-sales-refinement/412-edit-draft-700.png) |
| My Orders | [Before](images/external-sales/1366-mine.png) | [After](images/external-sales-refinement/1366-mine.png) | [After](images/external-sales-refinement/412-mine.png) |
| Payment Pending | [Before](images/external-sales/1366-payment.png) | [After](images/external-sales-refinement/1366-payment.png) | [After](images/external-sales-refinement/412-payment.png) |
| Future Buyers | [Before](images/external-sales/1366-future.png) | [After](images/external-sales-refinement/1366-future.png) | [After](images/external-sales-refinement/412-future.png) |
| Canonical detail | — | [After](images/external-sales-refinement/1366-canonical-detail.png) | [After](images/external-sales-refinement/412-canonical-detail.png) |
| Validation error | — | [Current error](images/external-sales-refinement/1366-validation-error.png) | Tested responsive form; no separate mobile error capture |
| Settings | [Before](images/external-sales/1366-settings.png) | [After](images/external-sales-refinement/1366-settings.png) | [After](images/external-sales-refinement/412-settings.png) |

Full-page captures include the application's existing fixed header/sidebar while scrolling; no real customer data is present.

## Deployment after separate approval

1. Review the draft PR, test manifest and screenshots. Obtain separate merge/deployment approval.
2. Deploy the reviewed commit using the existing build. **No migration is added or required**; retain `20261202_66`. Do not downgrade the populated Phase 1 schema.
3. Preserve `EXTERNAL_SALES_ENABLED=true`, `MULTI_CHANNEL_REPORTING_ENABLED=false`, `SALES_TARGETS_ENABLED=false`. Preserve all other flags, credentials, settings and approved channel assignments. Amanda is the only currently approved representative; do not create/assign Dananjali.
4. Run `python -m scripts.validate_external_sales_readonly` in Railway. Optionally add `--expected-staff amanda` only after confirming the exact existing username. Expect READ_ONLY, transaction_read_only=true, zero writes/provider requests, enabled audit trigger and independent optional-gate readiness. Review anomalies; do not run automatic corrections.
5. Complete the acceptance checklist with explicitly approved prospective test records. Do not edit the existing production acceptance order or treat a draft as a payment obligation.

## Rollback after separate approval

Redeploy the preceding application commit `c414a5c5cbd96ee90ffd3016bc39f7e7fe21e177`. Leave migration 66, existing orders, attribution, audits, payments, assignments and flags intact. There is no schema/data rollback. Orders confirmed through explicit approval remain canonical orders; do not automatically reverse them or delete history. Clear only obsolete browser draft cache through an approved operator action if it obstructs recovery; never delete server records.

## Desktop and real Android acceptance

- Verify existing Amanda login, approved account, original sales credit and no unrelated staff access.
- Find an existing registered customer by name/international mobile; confirm duplicate handling and local recipient independence. Verify registration wording without activating loyalty.
- Search by name/SKU and explicit barcode, inspect stock/current price and enlarged image. Select duplicate variant, adjust whole/fractional quantities, remove, continue search; verify no duplicate rows or lost selections.
- Review automatic server totals, delivery/discount permission, invalid quantity/price errors, recovery and rapid input changes; no stale total/error should override current input.
- Save a prospective draft, reload/edit it, verify the same reference/creator and no confirmation/stock/Shopify/payment/fulfilment/message/loyalty side effects. Confirm only through a separate explicit authorized action if approved.
- Check My Orders filters, sort, pagination, midnight Colombo timestamps, original creator/current owner, copy summary and navigation. Drafts must be separate from confirmed receivables.
- Check Payment Pending commitment dates and manual follow-up, Future Buyers dates/owner and read-only users' available actions.
- Check desktop, tablet and actual Android/PWA portrait/landscape, keyboard, scrolling, refresh recovery and clipboard. Browser emulation is not real-device acceptance.
- Verify genuine customer Inbox, POS, courier, payments and existing reports remain operational. Do not send messages or perform Shopify/fulfilment tests without their separate operational approval.
