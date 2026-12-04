# Deployment, rollback and controlled acceptance

**Current release decision: live conversion reporting NO-GO.** The draft can be reviewed/tested with all flags off. Current official CAPI documentation, real transport, dataset/WABA verification, supported submission window, Events Manager testing, purchase ownership and retention policy remain release blockers. Never toggle the code gate or fabricate verification to bypass them.

## Deployment

1. Back up the database using the existing operational process; review this draft diff and test evidence.
2. Keep every new flag false. Preserve all existing production flags/credentials and Shopify settings.
3. Apply the additive `20261204_68` Alembic migration using the normal deployment command. No seeded users, policy, clicks, intents, historical orders or budgets are changed.
4. Deploy the reviewed application with existing start/worker commands. Reopen Inbox/Pipeline for versioned assets. Existing legacy ad reporting and WhatsApp operations continue.
5. Run `python -m scripts.validate_meta_conversions_readonly`. Verify migration/schema, all gates off, live_ready false, zero writes/requests. Schema unavailable is a blocker, not a request to auto-migrate production.
6. Review the applicable Meta Business Tools Terms, privacy notices/retention handling and lawful use of advertising identifiers. Configure secrets through existing secure storage only under separate authorization.

## Acceptance stages

| Stage | Acceptance | Rollback |
|---|---|---|
| A — disabled deployment | Additive schema; validator read-only; no automatic new collection or submissions | Revert application; retain additive tables |
| B — capture only | Explicitly authorize capture flag; signed referral contains exact WABA/phone/message; organic and malformed messages still ingest; no CTWA in staff responses | Turn capture flag off; keep immutable history |
| C — real referral evidence | Operator verifies a genuine advertisement click and existing Inbox source card; no new test ad/campaign settings altered | Stop capture if evidence inconsistent |
| D — local attribution | Enable only local attribution after approval; review exact opportunity/order, repeated purchases, ambiguous identities and first/last click model | Turn attribution off; preserve history |
| E — local purchase preview | Enable API/auto-purchase local gates only after approval, live-send false; verified local payments create atomic intents, partials/proofs/POS/external do not; Shopify duplicate-risk blocked | Disable auto-purchase and API flags |
| F — Meta configuration | Implement/review official contract and real adapter; verify owned dataset/WABA/phone/permissions, permitted windows, test process and deduplication; inspect Shopify Pixel/CAPI ownership | Keep live-send off; no asset creation |
| G — controlled test | Separate explicit approval for one supported non-production/test-event submission; no unapproved real customer conversion | Emergency kill switch; reconcile uncertain outcome without replay |
| H — Events Manager | Administrator confirms correct event, dataset, match/diagnostics, no duplicate and distinction from ad attribution | Stop submissions; retain accepted evidence |
| I — automatic eligible purchases | Separately approve live gate only after F–H blockers resolved; observe accepted/blocked/unknown rates, token expiry, duplicate risks and actual verified revenue | Live-send false immediately; business workflow remains operational |
| J — Ads sync/dashboard | Authorize existing read-only Ads credentials/ads_read, new Marketing/sync/dashboard gates and existing legacy Ads gate; verify account currency/timezone/coverage and stale-data warnings | Disable new sync/dashboard gates; preserve existing legacy integration unless separately approved |
| K — sufficient sample | At least reviewed thresholds and stable verified orders; no conclusions from cheap messages alone | Show insufficient data; collect evidence |
| L — purchase optimization experiment | Administrator confirms Ads Manager eligibility; manually compare separate conversation vs purchase optimization A/B test using verified paid order cost, revenue and known profitability | Administrator ends experiment; app never changes campaigns |

No stage is automatically enabled by deployment, saving identifiers or a successful read diagnostic. Stage F currently cannot pass. Where eligibility is not exposed by an official API, an authorized administrator must check the relevant WhatsApp/Business Messaging Purchase optimization option in Ads Manager for the owned account/dataset; absence is Unconfirmed/Unavailable, never inferred from local conversion counts.

## Monitoring and troubleshooting

Review durable status counts and immutable attempt history. BLOCKED_CONFIGURATION may be expected with the code/documentation gate; do not retry it through ad hoc scripts. Missing signed context, ambiguous opportunity mapping or no new click is missing attribution, not grounds to invent one. Shopify-linked orders require separately verified purchase-reporting ownership. PROCESSING older than ten minutes becomes uncertain and cannot be automatically replayed. Failed retryable outcomes are bounded and delayed; exact provider response semantics must be verified before any real adapter uses them. Token/permission failures require secret-scope review, not broad ads_management permission.

A report with Unavailable spend or different account currency must not be interpreted as zero-cost sales. Current qualifying revenue, captured gross and unresolved refunds are distinct. The retrospective preview never retimestamps old purchases or queues old events. Raw CTWA identifiers and private media URLs must not appear in logs, exports or public previews.

## Rollback

Disable new flags through the separately authorized operational process, then revert the application commit and redeploy compatible code. Leave additive tables and immutable evidence intact. The migration permits downgrade only when all new tables are empty; a populated downgrade deliberately raises to prevent history loss. Never drop tables/CASCADE to work around the guard. No order/customer/payment/inventory/loyalty rollback is necessary because this module does not mutate those records. No Meta/Shopify/campaign rollback was performed by this task.
