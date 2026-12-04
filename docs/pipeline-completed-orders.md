# Completed orders and Lead Details overlay

The Pipeline now has six columns. Completed Orders is a read-only display outcome for a confirmed opportunity with an exact canonical linked order, conflict-free identity, DELIVERED order status, PAID status, and full payment supported by the existing customer lifecycle financial verifier. Local verified receipts or matching imported Shopify evidence qualify; labels alone do not. Refunds, returned/cancelled orders, identity conflicts, POS orders and uncertain reconciliation do not qualify. Delivered but unpaid purchases stay in Confirmed Orders.

Completion is not saved as an opportunity/lead status and cannot be manually selected or dragged into. No existing records, order associations, receipts, lifecycle classifications, loyalty or reminder permissions change. Inbox opportunity history continues using its established confirmed/closed semantics and actual order fulfillment display. A later refund or corrected evidence removes the completion projection on refresh. A new purchase uses the existing new opportunity workflow; completed history is retained.

Completed purchases are excluded from Open Leads and use existing authorized search, filters and per-column pagination (50 initially, Load more). Default completed ordering uses order updated time, newest first; this is a recency proxy, not a courier delivery timestamp. Existing dataset safety limit of 10,000 scoped opportunities remains.

Lead Details uses a native modal dialog on desktop and a full-screen dialog on mobile. Escape or close returns to the board without resetting filters, column scroll or selected-card highlighting. Auto-refresh does not reopen a dismissed dialog. Existing payment reminder context, forms, permissions and exact opportunity selection are retained.

Deploy the reviewed commit normally, then reopen the Pipeline to load versioned CSS/JavaScript. No migrations, production flag changes, backfills or sends. Rollback: revert commit and redeploy; because completion is derived, there is no data rollback. Synthetic desktop/mobile captures are in screenshots/pipeline-completed. Physical Android/PWA testing remains outstanding.
