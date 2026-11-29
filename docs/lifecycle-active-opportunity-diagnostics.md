# Canonical active-opportunity diagnostics

## Problem and evidence

Baseline: main `127faf5` (merged PR #224). The validator grouped a row with a
`customer_id` under `(customer, id)` but a legacy row without that field under
`(conversation, id)`. PR #224's display resolution already recognized the latter
through its exact conversation's existing CRM order and canonical customer mapping.
The two rows therefore appeared together in the UI but could never make a single
multiple-active diagnostic group.

Synthetic legacy INTERESTED + new direct-customer NEW records reproduced the
reported pattern before the fix: diagnostic groups 0 instead of 1. A second red
regression reproduced the customer management profile's related omission: active
summary 1 instead of 2. Both failures were retrieved before implementation. No
production records were queried or corrected in this workspace.

## Resolution rules

`opportunity_identity.resolve_many` shares read-only identity resolution between
opportunity card enrichment, diagnostics and customer profile membership. It uses
the existing `inbox_customer_panel.confirmed_customer_id` resolver and its reviewed
historical mapping precedence. Identity precedence remains:

1. Explicit opportunity customer.
2. Its own linked order's canonical customer.
3. The latest existing order for the exact conversation, ordered by updated time
   and ID, as in PR #224.
4. Separate exact-conversation group when no registered association exists.
5. Separate opportunity group when neither identity nor conversation exists.

Names, phone numbers, suggested matches and message contents are never identity
evidence. An explicit different customer overrides a mere conversation fallback.
Contradictory strong links (own linked order customer/conversation or inconsistent
typed/JSON order IDs), missing linked orders and missing customers are reported
as conflicts and excluded from multiple-customer grouping. Reviewed historical
mapping precedence is respected even when it overrides an old order customer field.
Nothing backfills those fields or changes financial qualification.

Active means projected stage other than CLOSED or CONFIRMED. `projected_stage`
extracts the existing UI's legacy confirmed-stage safety projection; independent
stages remain independent. Selection is not closure. Malformed/unresolvable stages
are reported separately instead of making a false active group. Inbox summary
stages now use the same projection. This does not approve a sale, payment or order.

Management Reporting inspection: global report totals already count both active
rows and have no raw customer/conversation grouping; their math and feature gate
are unchanged. The reproduced customer management profile omission is fixed using
the same resolver, preserving existing staff scope and 100-row display limit.
When the separate Sales Orders UI flag is off, the customer profile retains its
existing explicit-customer/explicit-linked-order scope; conversation-order fallback
is not introduced through a disabled feature.
No frontend template changes, new flags, dependencies or migration are required.

## Read-only production verification after separately approved deployment

Keep all existing flags unchanged:

```text
SALES_PIPELINE_ENABLED=true
CUSTOMER_LIFECYCLE_ENABLED=true
MULTIPLE_SALES_OPPORTUNITIES_ENABLED=true
CUSTOMER_LIFECYCLE_REPORTING_ENABLED=false
```

Run in Railway Console:

```bash
cd /app
python -m scripts.validate_customer_lifecycle_readonly
python -m scripts.validate_customer_lifecycle_readonly --details
```

The script enforces PostgreSQL repeatable-read and READ ONLY before querying,
sets a 30-second statement timeout and rolls back. It performs no startup,
association repair, provider call or record mutation. `--details` adds only
opportunity/conversation/customer IDs, resolved group, allowlisted identity source,
conflict codes, projected stage, stage issue and active boolean. Treat internal IDs
as operational data; share sanitized output only. Default output omits row details.

Compare each reported group to the independently selected Inbox opportunities.
For the reported mixed legacy/new scenario, both must resolve to the same canonical
customer and active stages. Do not hardcode an expected production total: other
customers may also qualify. Inspect nonzero conflict/stage-exception aggregates
rather than changing associations to make a count match. Confirm genuine financial
classifications, order links and loyalty state remain unchanged. Counts are not
verification of payments, Shopify state or customer message delivery.

## Tests

Use a dedicated disposable local PostgreSQL database named `pixiepinks_test`, never
Railway's production URL. Set `TEST_POSTGRESQL_URL` to that local test database.

```bash
python -m pytest tests/test_active_opportunity_diagnostics.py tests/test_customer_lifecycle.py tests/test_sales_pipeline.py tests/test_sales_pipeline_reconciliation.py tests/test_sales_pipeline_refinement.py tests/test_inbox_customer_panel.py tests/test_lifecycle_ui_refinement.py tests/test_customer_lifecycle_browser.py tests/test_sales_pipeline_browser.py tests/test_sales_pipeline_refinement_browser.py tests/test_sales_pipeline_reconciliation_browser.py -q
```

Coverage includes canonical/legacy identity, reviewed overrides, independent
customers, cross-conversation association, unregistered separation, conflicting
strong links, terminal stages, UI projection, sanitized details, default omission,
unchanged database snapshots and lifecycle classification, global report counts,
reporting gate, and a real PostgreSQL rejected UPDATE in a read-only transaction.
Existing suites cover migration/rollback, concurrent opportunity creation,
authorization, reconciliation, Inbox and responsive browser flows.

### Retrieved results

- Broad selection: 192 cases, 191 passed and one disabled-Sales-Orders compatibility
  failure. The compatibility path was corrected.
- Final affected-suite rerun: **53 passed, 0 failed, 0 skipped**, including all 18
  new diagnostics cases and all 35 existing lifecycle cases.
- Deduplicating the broad selection with the final affected rerun gives **193
  distinct passing cases**, with no remaining failures or skips. This includes real
  disposable PostgreSQL read-only, migration/rollback and concurrency tests, plus
  synthetic desktop/mobile browser regressions.
- No production validator execution, production mutation, merge or deployment was
  performed. Browser-generated baseline screenshots were not included in this fix.

## Deployment and rollback

Review and merge the draft PR only after approval, then deploy through the normal
application release process. No migration, production variable edit, data repair,
backfill or association confirmation is part of this change. Run the read-only
commands and compare results with the UI. Production verification is outstanding
until the deployed commands have been run and their results inspected.

Rollback: redeploy the previous approved application revision, or revert this PR
and deploy the revert. There is no database downgrade, record deletion or financial
reversal. Existing records and associations remain intact; the old diagnostic
under-count and customer profile omission will return until the fix is restored.
