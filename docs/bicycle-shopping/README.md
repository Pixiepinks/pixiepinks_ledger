# Smart bicycle browsing and shopping cart

Branch `feature/smart-bicycle-shopping-cart`, based on main containing PRs #268, #269 and #270 (`eecc5b9`). This is an opt-in extension of the existing signed question engine, existing bicycle delivery protections and existing invoice/archive/payment workers. It does not enable production features.

## Feature controls and enrollment

All three new settings default to **false**:

```text
BICYCLE_FLOW_SMART_BROWSING_ENABLED=false
BICYCLE_FLOW_ANSWER_CORRECTION_ENABLED=false
BICYCLE_FLOW_MULTI_CART_ENABLED=false
```

Existing invoice, media archive, historical recovery/backfill and other production settings are unchanged. New shopping state is created only for a newly started, explicitly bicycle-titled saved flow with reviewed age/gender question keys (`age`, `boy_age`, `age_boy`, `boyage`, `girlage`, `gender`, etc.; legacy `product` is gender only when its boy/girl options and branch routes validate) and product/service leaves that are all customer-selectable and collect delivery details. Mixed flows containing unsupported/unrelated product leaves remain entirely on the legacy path. Existing running sessions and unrelated products retain their existing behavior. Administrators should review the saved acyclic question routes and selected catalogue products rather than infer recommendations from unverified customer text.

The controls are independent: browsing enables new age/gender/size/history navigation; correction enables the separately validated older preference-receipt path; multi-cart enables durable lines, per-line service and quantity editing and combined checkout. Browsing without multi-cart continues the existing single-bicycle service/delivery/payment path. Disabling a capability pinned into an unconfirmed shopping session pauses unclaimed active work; stopped and unknown/SENDING outcomes are preserved rather than made resumable. It is not silently reinterpreted as a legacy flow. All three are needed for the complete requested experience. The existing recipient-separation and validation features must also be enabled before multi-cart checkout, so an overseas purchaser is never silently made the local recipient.

## Reply validation and durable state

The existing `ppq` current-token, current-step, response-type, timestamp, provider-context and product-card checks remain. A new `bicycle_preference_receipts` table retains the actual delivered preference question's run, token, provider, step and exact options. Only genuine age/gender receipts can use the correction path. It remains bound to the signed inbound WhatsApp conversation, latest run, exact provider context and original time bounds, and is forbidden after checkout confirmation or takeover. An old boy-age answer can map to the current girl's age question only by an exact retained option label; unrelated product selections are never promoted into corrections.

Identical preference answers do nothing. Genuine changes update the active route, retain cart lines and invalidate obsolete controls. If a correction arrives between a durable send claim and completion, it is retained and applied only after a known successful completion. Unknown claims are not replayed. Staff takeover retains the request for review rather than automatically applying it later.

Existing invoice jobs and delivery/payment/unrelated question work retain priority over another browsing card; their queued controls are not duplicated to achieve that priority.

New browsing/cart lists use `ppb:<opaque-message-id>:<choice-index>`, stored in `bicycle_shopping_messages`. The receiver verifies run/conversation, SENT state, actual accepted-send timestamp, exact provider context, response type, active receipt, shopping version, allowed option and single-use consumption. Reply titles never supply authoritative values. The original webhook signature and processed-message uniqueness protections are reused. Concurrent replies lock the existing question control/run and consume a capability atomically.

The cart lives in `bicycle_shopping_sessions`, scoped to the original conversation and run. Each line retains child age/gender, selected product and variant IDs, the selected product image/reference, size, quantity, verified price and an independent greasing choice/unit charge. It is distinct from a commercial order. Browsing or asking for recommendations never adds a line. Selecting a genuinely delivered product, then explicitly answering the service choice, adds it once. Quantity, remove, replacement and per-line greasing controls are versioned; replacement retains the original line until a new selection is completed.

## Browsing and customer navigation

After product cards the customer receives Select bicycle, Another age, Switch boy/girl, Previous bicycles, Choose size, Shopping cart, Complete checkout, Staff assistance and Language controls as applicable. Empty carts do not offer checkout. Language controls and new cart/navigation copy support English, Sinhala and Tamil. Saved original questions, product names and pinned audio retain their administrator-configured language; this patch does not invent translated recordings.

Recommendation groups cache the exact already delivered cards and their retained selection metadata. Returning to a group sends fresh controls, not another product batch. A genuine age change that maps to exactly the same reviewed product/variant set also reuses the accepted cards while updating child preferences. Failed product-delivery history cannot authorize a cached selection. Interrupted/uncertain sends are not replayed; history includes the cards that were actually accepted. Older unconsumed product lists become invalid after a correction or navigation change. Explicit wheel-size browsing routes only to an existing reviewed recommendation branch and keeps the child's actual age separately; age-based size guidance is not a guarantee of physical fit.

The UI supports up to eight cart lines and quantities 1–5 per line, with aggregate availability checks for repeated variants. History retains up to eight distinct groups per session and bounded message/runtime-checkout revisions; reaching a limit pauses for staff rather than entering a retry loop. Long cart summaries are sent as a separate durable text message before bounded interactive controls (at most ten rows and a 1024-character body). Free-text browsing answers do not create implicit purchases or start a parallel AI recommendation batch; delivery text remains handled by the existing validated collection path.

## Checkout, invoices and payments

Before checkout the authoritative existing catalogue resolver verifies each unique selected variant and aggregate requested quantity. Repeated variants share a verification result/client within that check. Current prices are displayed in the complete cart summary, along with quantities, per-bicycle service, free delivery and total. The final confirmation revalidates the quote; later price/stock changes pause for review rather than being silently accepted.

Delivery is collected once for a shared address using the PR #268 protections. Returning to browsing before confirmation retains delivery fields for the next review. A fresh retained runtime checkout step prevents reuse of old delivery send claims; the saved flow configuration and old snapshots are unchanged. Each line keeps its own child preferences when subsequent browsing changes the current preferences.

Customer confirmation freezes the complete checkout. New browsing answers cannot revise that quote, its issued PI or a verified payment. Changes after confirmation require staff assistance and the existing reviewed order/invoice revision process.

Cart flags do not enable invoice automation. When existing invoice automation is off, its existing manual/staff and payment path remains in force. With the separately approved invoice generation/archive/send capabilities enabled, the confirmed multi-line quote feeds the existing invoice worker: one combined PI, each selected image/quantity/child/service description, permanent encrypted `invoice/v1/*` archival/readback, one guarded purchaser WhatsApp PDF, then the existing payment voice and bank-image replacement policy. No new archive service or writer permission for the web service is introduced. See the existing [invoice operator instructions](../crm-invoices/phase2/README.md) for separately reviewed Railway credentials and acceptance requirements.

Staff slip review revalidates the existing catalogue, creates/reuses the canonical order under the existing `question-order-<run>` idempotency key, and aggregates identical variants for order lines. The original cart/PI retains child-specific lines and is linked to that order through the existing immutable invoice association. Existing payment verification remains authoritative. A final INV requires independently verified full payment; customer selection/confirmation or an uploaded slip alone never marks a purchase Paid. Neither stock nor accounting is changed by browsing or PDF generation.

## Staff controls and screenshots

The existing Customer questions dialog now shows the cart's mode, recommendation-group count and child/quantity/service lines. Existing owner/administrator Pause, Resume and Stop controls remain. A takeover during browsing also retains and pauses shopping state. Neither new replies nor a worker can automatically restart it. Unknown SENDING/UNCERTAIN outcomes remain subject to the existing review/stop policy; do not start another purchase merely to replay an uncertain message.

| State | Desktop | Android-sized Chromium |
| --- | --- | --- |
| Two-child cart | [1440px](screenshots/cart-1440.png) | [390px](screenshots/cart-390.png) |
| Staff pause | [1440px](screenshots/paused-1440.png) | [390px](screenshots/paused-390.png) |

These are synthetic CRM staff views, not screenshots of a live customer's native WhatsApp. [Conversation examples](CONVERSATIONS.md) show the customer controls and expected behavior. [Validation](VALIDATION.md) records actual tests and limits.

## Migration and diagnostic

Additive migration **20261222_75** follows **20261221_74** and creates three isolated tables: shopping sessions, durable shopping send receipts and delivered preference receipts. They are needed to retain cart state across worker restarts and validate old preference/new cart capabilities without weakening existing token checks. No existing opportunity, order, invoice, payment, inventory or loyalty rows are backfilled or changed. Downgrade intentionally retains the shopping history and references.

Read-only production diagnostic:

```sh
python -m scripts.validate_bicycle_shopping_readonly
```

It requires PostgreSQL, enforces repeatable-read READ ONLY with a bounded statement timeout, makes zero external requests and reports schema/flag/state/group/quantity counts, orphan checks and active saved-flow enrollment eligibility with safe reason codes. See [legacy compatibility](LEGACY_COMPATIBILITY.md) for the production `Bicycles` keys and deployment checks. It does not output customer names, phone numbers, age/gender answers, prices, tokens, message bodies or provider IDs. An unavailable check fails closed without connection details.

## Deployment and rollback

1. Review the draft, migration, controls/transcripts and test evidence. Use the normal backup/release process. After approval only, apply `alembic upgrade head`; verify head `20261222_75`. No production migration was executed during development.
2. Preserve all current production variables. Leave all three new flags false and do not change invoice/archive/automatic sending/final-invoice or historical recovery/backfill flags as part of this deployment.
3. Run the read-only diagnostic above. Review the actual saved bicycle routing, catalogue metadata and existing voice/image resources. No new cart is attached to an already running legacy flow.
4. Any future opt-in activation requires a separate operator decision, including existing recipient separation/validation, catalogue availability, invoice sample/bank approval and private bucket acceptance. It is not authorized by this draft. No historical media recovery or backfill is enabled here.
5. For rollback, first use existing staff controls to pause/stop affected unconfirmed shopping sessions and review any in-flight/uncertain claims. Disabling pinned capabilities pauses unclaimed unconfirmed work; it never downgrades STOPPED or unknown/SENDING outcomes into resumable states. Do not clear claims or resume them as legacy single-bicycle checkouts.
6. Roll back application code through the normal process while retaining migration 75 tables, cart/receipt history, invoice objects, numbering, associations and payment records. Review confirmed/invoice-pending carts before rolling back the multi-line adapter; leave them paused for staff if the older code cannot process their retained quote. Never rewrite an issued invoice or verified payment to roll back.

No merge, deployment, production data/variable mutation, live WhatsApp transmission or Shopify mutation is performed by this work. Real provider delivery and bucket-policy acceptance remain separately authorized operational checks.

Dispatch failure classification, safe skips, read-only evidence and operator deployment/rollback: [Dispatch reliability](DISPATCH_RELIABILITY.md).

## Optional one-tap selection from recommendation cards

Set `BICYCLE_FLOW_DIRECT_SELECTION_ENABLED=true` in the main CRM service
only after deploying and reviewing the change. It defaults to false and
applies to newly enrolled cart-enabled bicycle flows. The existing selection
list, navigation, greasing, multi-bicycle cart, checkout and invoices remain.
Each new recommendation has a Select bicycle reply button and its existing
product-details URL. Button labels follow the browsing language, with Sinhala
and Tamil detection for configured preferences.

The signed reply must match the exact provider message, product, variant,
session and current recommendation group. A tap during recommendation
delivery is retained until navigation is ready; only a single choice is
retained. An accepted card choice is consumed once, and stale/forged replies
are ignored. Selection rechecks current catalogue price, availability and
message history before the existing greasing question. It does not place
an order or issue an invoice by itself. Staff review is required for a
changed price, missing stock or failed delivery.

Test using an authorized test conversation before enabling in production:
select directly on the image, choose greasing, add another bicycle,
complete the existing cart review without sending a live invoice to an
unintended recipient; verify old-group and repeated taps do not add items.
Also verify that the fallback list continues to work when the flag is off.
The read-only diagnostic reports the flag without contacting Meta or Shopify.

Rollback: set the new flag to false. No database migration is needed.
Existing sessions remain usable through the list; previously issued card
buttons won't make selections while disabled. Do not re-send uncertain
provider outcomes.

## Optional swipeable media carousel

Meta's [interactive media carousel API](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-media-carousel-messages/)
supports 2–10 image cards in one service-window message. The customer can
swipe horizontally and tap Select bicycle. Unlike a native catalog cart,
this keeps the existing CRM selection, greasing, quote, cart and checkout.

Activation (main CRM service only):

```env
BICYCLE_FLOW_DIRECT_SELECTION_ENABLED=true
BICYCLE_FLOW_CAROUSEL_ENABLED=true
```

Applies to all new eligible cart sessions. The carousel quick-reply payload
follows Meta's official example; live provider acceptance and rendering have
not been independently verified. Set CAROUSEL_ENABLED=false to roll back
to ordinary selectable cards.

Invalid or unavailable products are skipped before sending; if just one
survives, send a normal selectable image instead. Two or more valid bikes
send as one carousel, with one actual provider message receipt and exact card
indexes. A signed selection binds to that receipt, conversation, group, index
and retained Shopify variant. No double-add by repeated taps. Same carousel
can select different cards sequentially. Fallback list, navigation and pricing
checks remain available. Each carousel is a single history message with the
full product detail links in CRM; exact image and variant snapshots are retained.
A provider rejection pauses for staff; an uncertain outcome is never replayed
as individual messages. No migration or change to production settings required.

### Sinhala navigation and direct carousel selection

A saved Sinhala or Tamil preference flow automatically uses that language for
shopping menus, cart and checkout controls; an explicit customer language
choice takes precedence. Existing sessions with the old implicit English
default localize on the next newly sent control. Product names and configured
preference labels are preserved, and the approved Sinhala staff-chat wording
is shortened to fit the list row without a second description.

The fresh navigation menu following an accepted, fully selectable multi-card
carousel no longer repeats the Select bicycle row. Single images, old groups
opened from Previous bicycles, consumed cards and non-selectable recommendations
retain the existing list fallback. Existing delivered messages are not edited.

### Optional smart reply recovery

Enable `BICYCLE_FLOW_SMART_REPLY_RECOVERY_ENABLED=true` in the main CRM service.
Defaults off; applies to enrolled bicycle shopping sessions, including active
sessions. No migration.

* A signed, still-unconsumed individual bicycle or carousel card from an older
  group in the same shopping run prompts the customer to confirm or decline.
  Confirm revalidates the exact product, variant, price, stock and delivery
  history before using the old group's age/size preferences and continuing
  to greasing. Decline restores the current menu. The cart remains intact.
* Old age/gender preference replies with genuine retained receipts continue
  through existing answer-correction logic.
* Other verified older button/list replies (including greasing, quantities,
  navigation and checkout/payment-screen choices during an active WAITING
  step) receive localized guidance to use the latest question. They do not
  reapply the old answer. One guidance message per active question prevents
  spam. The notice does not invalidate the current question. If the customer
  moves forward before the notice sends, it is cancelled.
* Stopped, staff-owned, uncertain, frozen/finished or window-closed flows
  never resume from an old response. Checkout confirmation, payment and
  issued invoices are never replayed. No action is taken on unknown/forged
  context, and an uncertain guidance send is not retried.
* The feature does not change unrelated non-bicycle flows.

### Carousel quick-reply callbacks

The inbound webhook supports native interactive button replies and the
top-level Meta `type: button` callback (`button.payload` and `button.text`)
for this application's opaque carousel card tokens. The latter is recorded in
conversation history before advancing the flow. Exact card index, active
shopping run, sender, timestamp, delivered product evidence, stock and price
remain validated. A card-specific or absent parent reference in a signed
quick-reply callback is resolved by the unguessable receipt token, while a
reference to a different known message is rejected. Normal interactive
buttons and list replies keep their existing strict context checks.

No additional feature flag or migration is required. Previously processed
callbacks are not replayed. After deployment, start a fresh internal test
conversation and tap a carousel card; the selection should appear in the CRM
and the greasing question should follow.

### CRM carousel history

The CRM inbox renders retained outbound carousel receipts as a horizontal
strip of image cards with the original title, variant, quoted price and
storefront link. Existing sent carousels are rendered from the same historical
snapshot, including older messages loaded through history pagination. Missing
or invalid receipts use the original text instead. The original message text
and delivery metadata are retained for search and audit; the display does not
read live catalogue prices, expose button tokens, or send any messages.

Customer replies to carousel cards now show the exact selected bicycle in
the CRM quote (photo, title, variant and originally offered price). The
signed callback's receipt/index is recorded as immutable internal evidence
even when the flow is paused; it does not imply an order was accepted. For
older replies that predate this record, exact historical accepted events
can be matched only if the carousel's consumed indexes and the accepted
replies quoting that same carousel correspond one-to-one in order. An
ambiguous reply stays generic rather than displaying the wrong product.

### Live Customer Cart in the CRM

The conversation's Customer & order panel includes the latest enrolled
bicycle cart, separately identifies a selection waiting for a greasing
choice, and shows quantities, original quoted prices, greasing totals,
overall total, status and last update. This is a read-only projection, not a
sales order. It refreshes with the conversation.

For staff-controlled cart reminders, enable
`BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED=true` in the main CRM service.
The conversation owner or administrator can preview the exact photo
captions, total and three localized continuation choices. Confirming
queues the snapshot through the existing durable shopping worker. Changed
cart/question versions, closed WhatsApp windows, active edits or delivery
checkout, staff access changes and disarmed features block sending.
No automatic reminders, duplicate retry or live catalogue reprice occur.
A failed/uncertain transport pauses the flow for staff review.

The three customer options are Complete order, Change selections, and
Staff assistance. Checkout uses the existing cart and existing stock,
price, delivery and final confirmation safeguards. Change selections opens
the cart for edits; staff assistance pauses the automatic flow and alerts
staff. The CRM also has an explicitly confirmed internal staff-assistance
action that preserves the cart and sends no customer message.

No schema migration. The existing confirmed payment/order workflow remains
unchanged. Existing sent summaries remain usable after disabling new staff
summary sends; new sends require the flag and explicit preview confirmation.
