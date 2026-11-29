# Customer Lifecycle and Multiple Sales Opportunities UI/UX refinement

## Scope and root causes

Built from merged PR #223 on main `c83eaeb`; retain migration `20261129_63`.
There is **no migration, new dependency, feature flag or financial-service change**.

The previous popup was generated in JavaScript with native controls, a browser prompt,
a 540px inline maximum width and no component stylesheet. Its first control was a
plain “Close opportunities” button, while sidebar rules such as `.details-panel button`
affected the same dynamically moved panel. Moving that panel between parents changed
its CSS context. The refinement replaces it with a static, accessible native dialog,
a dedicated scoped stylesheet and a separate compact sidebar summary. No arbitrary
inline styles or replacement UI framework are introduced.

The previous conversation list collected only direct order/opportunity customer IDs.
The existing customer sidebar instead resolved the latest established order through
`loyalty.order_customer`, including explicitly reviewed `LoyaltyOrderIdentity` rows.
An order with no direct customer ID but an approved mapping therefore produced sidebar
lifecycle data and no list badge. This mismatch was reproduced with synthetic records.
The list, sidebar, dialog and pipeline display now reuse that established order/reviewed
identity precedence. Older opportunity fields are not backfilled. The actual production
customer's precise records were not accessed here; this is a source-supported and
regression-reproduced explanation, not a claim of live database verification.

No phone/name inference establishes a lifecycle badge. Suggested/unregistered identities
remain unconfirmed. Explicit opportunity customer associations keep their precedence;
existing reviewed order identity is a read-only fallback for missing display metadata.
No customer, order, opportunity, payment or review association is written by projection.

## Interface

- Desktop dialog: 780px maximum width, pink PixiePinks primary actions, customer name,
  authorised customer reference, independent lifecycle/segment pills and three summary
  cards. Native dialog focus/Escape semantics, a 44px close target, accessible status and
  field errors, scroll-contained body and consistently accessible header/footer.
- Narrow viewports: near-full-height dialog, no horizontal scrolling, 16px inputs,
  sticky creation actions. Summary cards rearrange so monetary values do not split.
- Active and Previous sections use the existing returned stage and active-count rules.
  Selected does not mean active. Historical Confirmed is not relabelled Won. Payment,
  fulfillment, opportunity estimate and recorded order value remain separate.
- Unknown descriptions, estimates and closing dates are explicit; no missing amount is
  replaced with zero. Internal follow-up is labelled separately from customer commitments.
- A real form replaces the browser prompt. It submits only supported `product` and
  optional `estimated` fields. Assignee and initial New Inquiry are informational and
  remain server-controlled. Notes/stage editing uses the existing View / edit route;
  no new persistent fields or initial-stage bypass are introduced.
- Selection and creation reuse existing CSRF, permissions, actor/conversation-scoped
  request keys and recovery endpoints. Double clicks admit one POST; an interrupted
  successful response is recovered before another creation POST is considered.
- Stale GET/POST results are bound to the original conversation/generation. Same-
  conversation background refresh does not close the modal, reset a form or rebuild
  unchanged cards. Component initialization is guarded against duplicate listeners.
- Sidebar order: Customer Profile → Customer Lifecycle → Sales Opportunities → Loyalty
  → existing order/consent sections. Lifecycle and loyalty retain separate eligibility
  labels/tooltips; membership information and View Membership permissions are unchanged.
- Conversation badges have one reserved compact line to avoid clipping, wrapping and
  repeated height shifts. Genuine unread counters, staff-coloured manual markers,
  ownership, AI/waiting/window and original conversation-status indicators are retained.
- Pipeline cards always identify their opportunity reference, with canonical lifecycle,
  existing stage colours, assignment, values and reliable stage age. Column scrolling,
  filters, sort/pagination, commitment editing and reporting math are untouched.

The dialogue and sidebar expose no new customer detail beyond existing conversation,
order/loyalty permissions. View Order appears only for existing authorised order access.
A failed customer lookup does not grant access or create an association.

## Safety boundaries

The lifecycle qualification/refund rules, financial/Shopify/POS services, stock, loyalty
benefits, registration and recipient handling, hardware agents and receipt/barcode
renderers are unchanged. Normal Inbox opening still performs its existing automatic
read behavior; manual unread markers remain independent. No extra message/read operation
is introduced by the opportunity component. Successful opportunity changes invalidate
the existing list/customer views without adding a timer or changing polling intervals.

The seven supplied production associations remain outside mutation scope. OP-645's
WhatsApp Dispatched versus CRM Confirmed discrepancy is displayed honestly; no fulfillment
correction is attempted. The 17 separately unassociated historical customer orders are
not reconciled. Do not seed fixture mappings, recreate orders, reset requests or edit
financial rows to obtain matching visuals.

## Verification and performance

See `lifecycle-ui-validation-results.json` for retrieved, deduplicated test outcomes.
Coverage includes desktop widths 1920/1366, tablet 768 and Android-sized 412/360; modal
style/open/close/history/selection, validation, duplicate submit, missing values, actual
fulfillment, repeated initialization, unchanged-card stability, conversation switching,
interrupted-response recovery, canonical badges, permissions, PostgreSQL READ ONLY,
feature gates and existing business/Inbox/printing regressions.

Synthetic Chromium captures live in `images/lifecycle-ui-refinement/`: each width has
opportunities, previous opportunities, new-opportunity form and pipeline captures.
`1920-lifecycle-and-badges.png` shows the independent sidebar and conversation badges.
These are generated from real application templates with synthetic records, not design
mockups. No physical Android/device keyboard or production browser test is claimed.

`lifecycle-ui-performance.json` measures local disposable SQLite display projections
with 9 qualifying registered purchasers at 100 and 500 conversations. The statement
count remains constant for that fixed purchaser/history set; financial evidence still
uses the existing per-customer/order reads. Timing varies with warm caches and the test
host and is not a production latency/SLA claim. See the measured numbers in that file.
`images/lifecycle-ui-refinement/browser-request-metrics.json` records one initial
opportunity GET, zero additional opportunity GETs for four unchanged refresh events,
one creation POST for a rapid double click and no modal horizontal overflow at each
required width. These are component counts, not total Inbox network traffic.

## Deployment — owner approval required

1. Review the PR, synthetic screenshots, exact test evidence and backup/release controls.
2. Stage the same application bundle with revision 63. Run synthetic interaction and
   role acceptance before any production release. Do not run fixtures against Railway.
3. Deploy only the reviewed commit through the normal owner-approved process. No
   migration or variable change is needed. Preserve the supplied production settings:

   ```ini
   SALES_PIPELINE_ENABLED=true
   CUSTOMER_LIFECYCLE_ENABLED=true
   MULTIPLE_SALES_OPPORTUNITIES_ENABLED=true
   CUSTOMER_LIFECYCLE_REPORTING_ENABLED=false
   ```

   These are preservation instructions, not permission to set/toggle variables. No
   printing, Shopify, AI, notification or loyalty flags need changing.
4. Reload the CRM/desktop application page to receive the matching templates and
   `sales_opportunities.css` / `multiple_opportunities.js` versioned assets. Do not
   clear local credentials, financial data, connector journals or pending request keys.
5. An authorised operator can run the existing strictly read-only Railway check:

   ```bash
   cd /app
   python -m scripts.validate_customer_lifecycle_readonly
   ```

   Retain migration 63, current flags and audit readiness. Compare fresh results to the
   owner-supplied baseline, accounting for legitimate new sales. Do not force counts
   to 9/1/8/0 or reconcile the 17 unassociated orders because numbers differ.

## Manual production acceptance

Use an already-read, authorised conversation for visual smoke checks. Use staging for
synthetic creation, failures, rapid clicks and financial edge cases; do not create a
live dummy order/payment or historical link as an acceptance shortcut.

- [ ] Stylesheet and script load successfully; one dialog/launch control exists.
- [ ] Existing customer reference/classification agree in list, sidebar, modal and
      pipeline where an established association exists; a suggestion is not a binding.
- [ ] Lifecycle displays independently for a non-member with the loyalty programme off.
- [ ] Active count excludes selected closed/confirmed history. Estimates and actual
      order/payment/fulfillment values are correctly labelled; unknowns remain unknown.
- [ ] Protected seven associations and OP-645's differing status evidence remain unchanged.
- [ ] Desktop/tablet/actual Android: touch/keyboard focus, Escape/close/cancel/save,
      soft keyboard, independently scrolling dialog, no overflow or background scroll.
- [ ] Refresh leaves the selected opportunity/form stable; no extra recurring polling.
- [ ] Ordinary staff, shared viewers and administrators retain their original scopes.
- [ ] Genuine red unread and staff manual markers behave exactly as before.
- [ ] Stage/new-opportunity acceptance is tested only in staging or as a separately
      authorised genuine business action; there is no new order/payment merely to test UI.
- [ ] Existing POS, WhatsApp, receipts and barcode workflows continue normally.

If data show an identity conflict or financial discrepancy, stop that case for the
existing authorised review process rather than changing associations in this UI task.

## Rollback

Redeploy the previous accepted PR #223 application bundle, retaining migration 63,
all current feature flags, independent opportunity records, selections, requests and
immutable history. This rollback is compatible with existing independent records;
it is not a downgrade to pre-223 single-opportunity code. No database rollback,
backfill, deletion, re-pairing, stock operation or Shopify retry is required.

Reload the page so old templates use their matching assets. Inspect the original
request identity if a creation response was interrupted; do not create a replacement
order/opportunity as a rollback workaround. The previous plain UI and missing badge
presentation may return, but the underlying financial/customer records remain intact.

## Changed files and retrieved validation

- `templates/_sales_opportunities*.html`, `static/sales_opportunities.css` and
  `static/multiple_opportunities.js`: scoped modal, compact sidebar, supported form,
  stable rendering, recovery, accessibility and responsive controls.
- `templates/whatsapp_inbox.html`, `static/inbox_customer_panel.js` and
  `static/whatsapp_inbox.js`: independent lifecycle section, canonical badge presentation,
  existing-event invalidation and versioned assets.
- `inbox_customer_panel.py` / `customer_lifecycle_views.py`: shared, read-only established
  customer display identity and additive authorised modal metadata. No writer changes.
- `static/sales_pipeline.js`, `static/sales_pipeline.css`, `templates/sales_pipeline.html`:
  readable opportunity/lifecycle card references and cache-versioned assets.
- `tests/test_lifecycle_ui_refinement.py`: focused regression/interaction/performance
  coverage; `tests/test_customer_lifecycle_browser.py` now exercises the new form
  instead of the removed browser prompt.

**406 distinct cases passed**, including PostgreSQL and real Chromium; overlaps are
counted once. Retrieved individual runs and resolved findings are in the validation JSON.
There are no remaining known failures/skips in the combined final evidence. Existing
SQLAlchemy/datetime deprecation warnings remain. The reduced 360×550 viewport verifies
reachable dialog actions after the global mobile footer rule was corrected; it does
not simulate a physical Android keyboard completely.

Local measured summary projections: 100 conversations / 9 purchasers used 111 SQL
statements in 0.13013s; 500 / 9 used 111 in 0.10374s in this run. The later/warm run
being faster is not evidence that larger production datasets are faster. Production
latency and physical Android acceptance remain unverified.

For local reproduction, use existing development dependencies/Chromium and disposable
fixtures only. Set `TEST_POSTGRESQL_URL` to a local `pixiepinks_test` database; the
PostgreSQL fixture rejects other hosts/databases. A focused run is:

```bash
DATABASE_URL=sqlite:////tmp/lifecycle-ui-local.db \
TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test \
python -m pytest tests/test_lifecycle_ui_refinement.py tests/test_customer_lifecycle_browser.py
```

This is a developer example, not a command for Railway production. The 406-case evidence
combines the retrieved focused and relevant broader runs listed in the validation JSON.
