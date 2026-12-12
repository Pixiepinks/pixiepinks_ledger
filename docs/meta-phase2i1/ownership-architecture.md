# Shopify ownership assessment — 12 December 2026

## Official evidence and limits

Public official documentation only was retrieved; no shop settings, customer orders, Meta assets or Events Manager sessions were inspected. [source-retrieval.json](source-retrieval.json) records exact URLs, redirects, response hashes and UTC retrieval dates. The old channel data-sharing URL redirects to a general channel page and is not independent proof of detailed native behavior.

Relevant excerpts:

- Shopify [Meta data sharing](https://help.shopify.com/en/manual/promoting-marketing/analyze-marketing/meta-data-sharing): “The Conversions API sends the purchase event between Shopify and Facebook servers.” Enhanced and Maximum sharing use it. The page lists the Purchase event trigger as “When a visitor completes a purchase and views the thank you page in the checkout.” This establishes documented checkout behavior; it does not establish every server event's trigger or exclude off-checkout purchases.
- Shopify [draft orders](https://help.shopify.com/en/manual/fulfillment/managing-orders/create-orders): “send invoices with secure checkout links for customers to complete payment online.” A draft-origin purchase can therefore pass through normal checkout. Draft origin alone is not proof of exclusive CRM reporting ownership.
- Shopify [orderCreate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/orderCreate): supports “scenarios where orders aren't created through the standard checkout process”. An API order is not necessarily a checkout; this API contract says nothing definitive about the native Facebook & Instagram channel's events.
- Shopify [draftOrderComplete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderComplete) documents draft completion and receiving an order ID when marked paid; it does not specify native Meta Purchase transmission.
- Shopify [orderMarkAsPaid](https://shopify.dev/docs/api/admin-graphql/latest/mutations/orderMarkAsPaid) records payments received outside standard checkout. Its transaction/balance behavior is not a native Meta event contract.

| Normal business path | Supported finding | Native Meta Purchase status |
|---|---|---|
| Online checkout | Documented Purchase trigger and server sharing with Enhanced/Maximum | Expected under configured channel/privacy conditions; verify actual shop evidence |
| CRM-created open draft | A draft can later use a checkout link | Creation alone not established as a native Purchase trigger |
| Completed draft | API creates/completes the order; invoice checkout may also occur | Exact off-checkout channel behavior unverified |
| API mark paid | Creates/captures payment transactions outside checkout | Native event behavior unverified |
| Existing order payment update | Financial update is not itself proof of a conversion event | Native event behavior unverified |
| CRM order fulfilled in Shopify | Fulfillment state is operational evidence | Native Purchase transmission/non-transmission unverified |

Neither an associated Shopify ID nor an empty Meta screen proves transmission or non-transmission. Separate datasets do not deduplicate one economic purchase. No documented supported per-order native Meta exclusion switch was established by the retrieved sources. Do not invent exclusion tags, `source_name` values, metafields or notification flags; API sales-channel attribution is not proof of conversion suppression.

## Architecture recommendation

| Option | Assessment |
|---|---|
| A — Native website Purchase plus exclusive CRM WhatsApp Purchase | Sustainable target only after authoritative native off-checkout behavior/exclusion and per-purchase ownership can be established. Current local mirroring blocks remain. |
| B — Supported selective native exclusion | Preferable way to make A reliable if Shopify/Meta confirms and supports it. No such mechanism verified here; do not implement speculative suppression. |
| C — Another supported combined architecture | A supported platform/partner integration with explicit ownership could be assessed separately. No replacement conversion engine, website event parameters or cross-dataset guarantee is implemented in this phase. |
| D — Shopify unchanged; CRM blocked for uncertain ownership | **Recommended current operational architecture.** Continue normal sync, payment and fulfillment and preserve existing website measurement. |

This is not a claim that every mirrored order sends a native Purchase. The local block represents lack of independently verified ownership, not a confirmed duplicate for every order. Choose D now; pursue A/B through Shopify/Meta authoritative clarification and administrator acceptance. Do not disable the native integration, withhold ordinary fulfillment, or create artificial purchases to manufacture an eligible event.

## Administrator acceptance procedure — separate from development

1. Keep CRM live sending and historical backfill off. Record the actual Shopify Facebook & Instagram sharing level, connected dataset, channel settings, privacy/customer consent controls and relevant dates in a secured internal review. Do not export customer identifiers here.
2. Use existing genuine purchases and ordinary business operations, identifying each path in the matrix: checkout, invoice checkout, off-checkout completed draft, API paid update and fulfillment. Do not generate fake purchases or modify Orders 39/40 for testing.
3. In Meta Events Manager inspect the correct native dataset's Purchase event details, browser/server connection method, event time, order reference where available, source/URL and any deduplication information. Correlate against secured Shopify order/payment timestamps and origin. Record accepted/visible event evidence separately from advertisement attribution/optimization.
4. Allow the documented observation/processing delay and check date/time zone/filters, privacy suppression, sharing level and diagnostics. A missing event after an arbitrary wait is not proof of a durable exclusion policy. Obtain Shopify/Meta written confirmation of exact off-checkout behavior and any supported per-order exclusion mechanism.
5. Obtain separate authoritative answers for draft creation, draft completion through API versus checkout invoice, API-paid orders, subsequent payment updates and fulfillment. Ask whether behavior changes with sharing levels or channel releases, and how to monitor it.
6. Only propose a reviewed gate change after supported exclusive ownership can be established prospectively, prior reporting has been checked, privacy/withdrawal requirements pass and the unresolved WhatsApp contract is settled. The current code does not let an administrator override mirroring based on a note alone.
7. Preserve evidence IDs, observation periods and revalidation requirements in the secured administrator record. No customer phones, addresses, messages, click identifiers or credentials belong in public PRs/screenshots.

## Remaining authoritative Meta questions

Reuse Phase 2I [official contract review](../meta-phase2i/official-contract.md); no repeated broad Meta search was performed. Request explicit first-party WhatsApp confirmation of: whether `partner_agent` may be omitted; supported WhatsApp testing request/UI and measurement effects (or genuine one-event verification); optional `event_id`/`order_id` support; definitive rejection versus uncertain acceptance and safe reconciliation/replay. Existing no-automatic-replay and contract gates are unchanged.
