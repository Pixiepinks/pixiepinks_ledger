# Short numbers for future sales orders

New non-POS sales drafts use PP- followed by the database order ID, padded to at least six digits (PP-001234). IDs above 999999 expand naturally; there is no wrap or reset. Database ID allocation handles concurrent creation; the existing unique order-number constraint remains enforced. References are identifiers, not access credentials; existing authorization remains required.

The shared create_draft path covers Inbox, manual sales, external sales and reminder-prepared drafts. An insert-only temporary number satisfies the existing non-null constraint, then the short number is finalized in the same transaction before audit, return or commit. Idempotent retries return the original number; draft edits never renumber an order. Failed transactions publish no reference.

Existing orders retain their original numbers and associations. POS retains its separate receipt reference. No alternate alias or migration is necessary: the existing canonical order-number field carries the short format for new orders, so existing receipt, delivery, reminder, search and Shopify integration consumers use it without parallel identity mappings. Already sent reminders retain their immutable original snapshots.

Deploy the reviewed change normally. No environment changes, backfill or migration. Verify one new local draft has a PP- reference and an older order retains its reference. Revert the commit and redeploy to restore old numbering for subsequent creations; retain all PP- numbers already issued. Do not renumber production records. Number sequences may have gaps; these are order references, not a gapless fiscal invoice sequence.
