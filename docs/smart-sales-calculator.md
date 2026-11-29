# Smart Sales Calculator — WhatsApp Inbox

## Implementation and scope

Baseline main `dfe8261` includes deployed Customer Management PR #226.
Branch: `feature/smart-sales-calculator`.

The Calculator button is immediately after Product in the existing Inbox composer
DOM. It uses the existing secondary button style, a local SVG calculator icon and
`Smart Sales Calculator` tooltip. On mobile it follows Product into the existing
More message actions sheet. No other composer control is removed or replaced.
The floating region is non-modal: it does not make the conversation inert, trap
focus or submit the message form. Drag the header, minimize/restore or close it.
Position is clamped to the current visual viewport, including keyboard resize and
orientation changes. At narrow sizes the panel scrolls internally and uses a
bounded fraction of available height, leaving the conversation/composer usable.

Only the Inbox mounts this component. There are no new Python endpoints,
dependencies, database migrations or environment variables. Existing activated
feature flags remain unchanged; migration `20261129_63` is retained.

## Component boundaries

| File | Responsibility |
| --- | --- |
| `static/calculator/engine.js` | Bounded decimal arithmetic, immediate-execution standard calculator state, retail totals and three-language quotation formatting. Reusable without DOM or network. |
| `static/calculator/storage.js` | Validated, bounded per-staff arithmetic history and position/mode preferences. Product labels and conversation data are excluded. |
| `static/calculator/panel.js` | Floating UI, independent standard/sales state, memory, keyboard, dragging, viewport handling, clipboard and history presentation. Composer integration is an injected adapter. |
| `static/calculator/inbox.js` | Current Inbox context, fresh permission checks, draft insertion, logout/account fences and keyboard shortcut. No outbound send or commerce calls. |
| `static/calculator/calculator.css`, `templates/_smart_calculator.html` | Scoped accessible presentation and native inputs/buttons; no externally hosted assets or framework. |
| `templates/whatsapp_inbox.html` | Button and component mount. |
| `static/mobile_chat_layout.js` | Add the calculator to the existing ordered action-sheet relocation list. |

Existing business services, payment verification, order capture, catalog pricing,
financial posting, POS, loyalty, opportunities and WhatsApp send logic are unchanged.

## Arithmetic rules and limits

The engine uses signed `BigInt` fixed-point arithmetic at eight decimal places,
not binary floating-point financial arithmetic. Input has at most 12 integer and
8 fractional digits. Scientific notation, malformed grouping, nonnumeric input,
non-finite values and overflowing results fail visibly. No `eval`, dynamic
function execution, external calculation service or paid API is used.

Standard mode uses commercial immediate execution (left to right), not algebraic
operator precedence. Addition/subtraction percentages are relative to the pending
left operand; multiplication/division percentages convert the entered percentage
into a fraction. Examples: `10000 + 10% = 11000`, `10000 − 10% = 9000`,
`10000 × 10% = 1000`. Relative percentages are applied before rounding so tiny
percentages on large amounts do not silently disappear. Multiplication/division
or standalone percentage conversion requiring more than eight fractional places
is rejected explicitly (at most six fractional places in the percentage input),
rather than silently rounding that fraction before applying a large amount.
Division and other nonrepresentable arithmetic results round half away from zero
at eight places. Division by zero and excessive precision show an error and block
insertion until a valid calculation is made. AC resets standard calculation state;
MC separately clears calculator memory. CE clears the current operand. Backspace
removes the last entered/result digit; decimal entry preserves visible trailing
zeros. Memory is transient and belongs only to this loaded staff page.

Sales mode supports 1–50 manual product lines, optional descriptions (120 characters),
positive quantities (up to four decimal places), nonnegative unit prices, fixed or
percentage line discounts, and a fixed or percentage additional discount. No
Shopify product selection is required or inferred.

All sales monetary values use round-half-away-from-zero to cents. Unit prices are
rounded to cents before multiplication so the displayed quotation price and line
arithmetic agree. Gross lines round after multiplying by quantity. Percentage
line discounts round after applying their percentage to that gross line.

| Metric | Rule |
| --- | --- |
| Gross product subtotal | Sum of rounded unit-price × quantity gross lines. |
| Total line discounts | Sum of valid fixed/percentage discounts on each gross line. |
| Additional discount | Fixed amount, or percentage of gross less line discounts, rounded to cents. |
| Total discount | Line discounts + additional discount. |
| Net product subtotal | Gross − total discount. |
| Delivery | Zero when Free Delivery is selected; otherwise rounded nonnegative charge. |
| Final selling price | Net products + delivery. |
| Advance | Rounded nonnegative hypothetical quotation amount. |
| Outstanding | Maximum of final − advance and zero. |
| Overpayment | Maximum of advance − final and zero; prominently warned, never a negative balance or recorded credit. |

Discounts cannot exceed their applicable subtotals; percentage discounts cannot
exceed 100%. Invalid inputs disable quotation/total actions. An excessive advance
is permitted only as an explicitly warned hypothetical overpayment; it does not
verify a receipt or create customer credit. All currency displays use LKR/Rs.,
commas and two decimal places.

## Quotation and daily operation

1. Select an authorized conversation. Click Calculator after Product (Android:
   open the existing + actions sheet) or use Ctrl+Shift+K on desktop.
2. Standard: use buttons or numeric keypad; Equals/Enter records arithmetic history.
   Copy Result uses the browser clipboard. Insert Result inserts into the draft.
3. Sales: enter descriptions, prices and quantities; choose line/additional discounts,
   delivery and hypothetical advance. Check totals and any overpayment warning.
4. Select English, Sinhala or Tamil. Preview the quotation. Only applicable discounts
   and advance/balance fields appear. Multiple lines show their own discount in the
   arithmetic, rather than equating undiscounted multiplication to a discounted total.
5. Copy Total, Copy Outstanding, Copy Quotation or Insert Quotation. Insertion always
   means draft insertion only. Review the recipient, language and figures before
   using the existing Send action yourself.
6. Save Calculation to History explicitly saves only arithmetic and numeric sales
   inputs. Restoring a sales calculation deliberately restores generic item labels;
   product descriptions were never persisted. Clear Calculator clears sales inputs;
   clear history is a separate per-account browser action.

The quotation explicitly identifies advances as quotation figures, not verified
receipts. It does not import or reconcile real payments. Language wording and
pronunciation are not AI-generated; all three templates are local static text.

## Composer safety and permissions

The component reads the selected conversation from the existing Inbox context at
insertion time. Each insertion performs a fresh, authenticated **GET** to the existing
`/crm/whatsapp/api/conversations/{id}?limit=1` endpoint, checking the current viewer,
conversation and reply permission. It does not use cached customer identity to
choose a recipient. A missing initial context event can be recovered with the
same existing read-only endpoint when opening the panel; no recurring calculator
poll or new endpoint is introduced.

The adapter checks its conversation-generation fence, current account, draft text
and cursor/selection again after the asynchronous permission response. Switching
conversation, losing permission, account changes, typing during the check, failed
or invalid responses all prevent insertion. A ten-second timeout releases pending
state for safe retry. No selected/reply-authorized conversation means insertion is
disabled, including when the mobile chat pane is hidden behind the conversation list. Read-only shared chats retain their existing hidden composer; Ctrl+Shift+K
can still open the informational calculator, with insertion disabled.

Insertion uses the existing textarea selection, preserving text before and after
it. If range insertion is unsupported, it appends safely. Combined text exceeding
the existing 2,000-character composer limit is rejected without truncation or
splitting. An `input` event refreshes existing composer sizing/draft behavior.
No `submit`, synthetic Enter, send-button click or outbound API request is made.
Existing sender/window/assignment validation still applies when staff later Send.

Switching conversations preserves numeric inputs, product descriptions, mode,
open/minimized state and position. It never transfers text on its own. The existing
Inbox per-conversation draft restoration remains authoritative. Normal typing,
Enter and Backspace in the WhatsApp composer are not intercepted.

## Local privacy and lifecycle

Storage namespace: `pixiepinks-calculator:v1:{authenticated-staff-id}`.
Each browser/staff history is limited to 50 validated entries containing numeric
expression, numeric result, UTC timestamp, mode and (for sales) numeric restorable
inputs. Histories render timestamps in Sri Lankan time. A strict schema excludes
product names, customer names, phone numbers, message drafts and conversation IDs.
The component does not pull such identifiers into calculations or history.
Staff should use arithmetic inputs for amounts, not personal identifiers.

Only position, mode and sanitized history persist. Sales descriptions, ongoing
calculations, standard memory and message contents do not persist across reload.
Logout clicks, page exit and account changes clear transient calculator state and
DOM content. A same-origin cross-tab staff-session marker fences out older-account
panels; fresh insertion also checks the server viewer. BFCache restoration reloads
the authorized Inbox rather than resurrecting stale calculator state.

This is per-account UI isolation, not cryptographic protection from someone with
browser/devtools or same-origin script access. Browser storage is not a financial
record store or secure vault. Clipboard contents are controlled by the browser/OS.
Storage denial/quota errors are visible and calculations continue in the current
tab; the UI does not falsely claim saving/clearing succeeded. No credentials,
server sessions or hardware identity are stored under calculator keys.

## Keyboard and device behavior

- Ctrl+Shift+K opens/restores. Repository shortcut inspection found no existing
  conflicting binding. Chrome/Edge Chromium is covered; browsers such as Firefox
  may reserve this combination for browser tools, so the toolbar button remains
  the primary fallback.
- Escape closes only when calculator focus is active. Enter calculates in standard
  mode; sales inputs retain normal editing and Enter refreshes totals.
- Backspace, digits, decimal, operators, percentage and numeric keypad work only
  inside the standard calculator's own focus region. Text-input Backspace remains
  normal editing. IME composing events and unrelated modifiers are ignored.
- Minimize leaves a compact movable header; Restore reopens the selected mode.
  Header dragging uses pointer capture. Position is clamped after dragging,
  resize, panel size changes and `visualViewport` keyboard/orientation events.
- Small panels intentionally scroll internally rather than covering the whole
  conversation. On narrow desktops staff can drag/minimize to expose more chat.

## Verification and visual evidence

Tests execute the actual JavaScript engine/storage under Node and real headless
Chromium with synthetic Inbox APIs. No calculator financial mutation, paid call,
live WhatsApp send or Shopify write was used. Existing regression providers and
hardware remain mocked; PostgreSQL tests use disposable local `pixiepinks_test`.

[Screenshot index](images/smart-calculator/README.md) covers the toolbar, standard,
sales, multiple-product quotation, discount/advance totals, inserted drafts,
history, minimized and switched-conversation states. Layouts include desktop
1920/1366, tablet 768, Android portrait 412/360 and landscape 860×412.
Physical Android/keyboard/clipboard acceptance is still an operator task.

The fake-domain browser harness cannot follow an actual network redirect to its
nonexistent `/login` origin. Logout coverage executes the real server logout and
serves the actual local login landing document through the harness. Application
logout code and redirects are unchanged. Browser clipboard payloads are verified
with a controlled local clipboard adapter; actual OS permissions are checked manually.

**460 distinct cases passed**, with no remaining failures or skips after retrieved
reruns. [JUnit-derived results](test-results/smart-calculator.json) record report
counts and module totals: 49 actual Node engine/storage cases, 19 calculator browser
cases, 158 retained Inbox/composer/order cases and 234 retained management/pipeline/
lifecycle/loyalty cases. Overlapping reruns are deduplicated.

```bash
python -m pytest tests/test_smart_calculator.py tests/test_smart_calculator_browser.py -q
python -m pytest tests/test_crm_whatsapp_inbox.py tests/test_whatsapp_quick_messages.py tests/test_whatsapp_reply_context.py tests/test_whatsapp_outbound_media.py tests/test_whatsapp_inbox_lead_status.py tests/test_manual_unread.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_customer_registration_browser.py tests/test_order_recipient_identity.py -q
python -m pytest tests/test_customer_workspace.py tests/test_customer_workspace_browser.py tests/test_sales_pipeline.py tests/test_sales_pipeline_reconciliation.py tests/test_customer_lifecycle.py tests/test_active_opportunity_diagnostics.py tests/test_loyalty.py tests/test_loyalty_postgres.py -q
```

Use the project's existing Python environment, Node runtime, Chromium and a dedicated
local `TEST_POSTGRESQL_URL` for the PostgreSQL suites, never a production URL.
Relevant retained regression groups include Inbox/composer, quoted replies, quick
messages, outbound media, manual unread, order capture, registration, recipients,
Customer Management, lifecycle/canonical opportunity identity, pipeline reconciliation,
loyalty and disposable PostgreSQL financial safeguards. No failing case is silently skipped.

## Setup, deployment and rollback

No installation, API key, migration, environment variable or production flag change
is required. This is a local browser utility mounted in the authorized Inbox only.
Review and merge the draft PR only with approval; then use the normal application
release pipeline. Reload the Inbox and verify the new versioned static assets load.
Do not create production test customers/orders/payments or send messages for setup.

Rollback by deploying the prior approved application revision or a revert. No
schema downgrade, data backfill, financial reversal, inventory adjustment or
Windows connector action is needed. Existing records and feature flags are intact.
Calculator-only history/preferences may remain locally but do not execute when
the component is absent. Clear them via the calculator's own history controls if
desired; do not clear unrelated application/device browser storage as a workaround.

## Manual acceptance checklist

- Authorized staff find the Calculator immediately after Product; Android actions
  show the same order. Unrelated toolbar buttons still work.
- Check `0.1 + 0.2`, all three 10,000/10% examples, division by zero, large numbers,
  CE/AC/backspace, decimal entry and MC/MR/M+/M−.
- Confirm the 60,450 − 13,350 = 47,100 bicycle quotation, free delivery, 10,000
  hypothetical advance and 37,100 outstanding; then test several products and paid
  delivery. Excess advances must warn and never show negative outstanding.
- Review all three languages; copy/paste into an external scratch editor where
  clipboard permissions allow. Check actual Sinhala/Tamil fonts and wording.
- Insert into the middle and end of a synthetic/local unsent draft. Confirm original
  content survives and nothing sends until the existing Send action is explicitly used.
- Switch conversations while open and minimized. Calculations remain, while drafts
  stay attached to their original conversations. Revoke reply access and verify
  insertion is blocked. Do not use genuine outbound messages merely for acceptance.
- Logout/login as another staff account on the same test browser; confirm no prior
  staff history is shown and transient values/descriptions are gone.
- Inspect desktop dragging, limits, minimize/restore, keyboard focus and shortcuts;
  normal composer Enter/Backspace must retain existing behavior.
- On a physical Android, test portrait, landscape, touch targets, internal scrolling,
  keyboard-open viewport clamping and access to the conversation/composer.
- Verify no calculator action creates orders, payments, accounting entries, customer
  changes, opportunity changes, Shopify writes, inventory changes, loyalty changes
  or outbound messages. Advance values remain hypothetical quotations.
