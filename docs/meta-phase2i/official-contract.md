# Official source review — 12 December 2026

Public documentation retrieval only; no authenticated Graph API or event requests. Hashes identify the exact response bytes; the 404 response is not contract evidence. The first seven successful hashes match the earlier Phase 2H evidence.

| Source | HTTP | SHA-256 | Retrieved UTC |
|---|---|---|---|
| [guide](https://developers.facebook.com/documentation/ads-commerce/conversions-api/business-messaging/) | 200 | `cf42d301ad5b00121008791a8cf28c25e5295f49c3cb5effe56c642b9c834dcd` | 2026-12-12T05:38:56.080148+00:00 |
| [using-api](https://developers.facebook.com/documentation/ads-commerce/conversions-api/using-the-api) | 200 | `bb4bdc3fb860a529a0e9e866d5ceb87d10c79a6bbc502d18b41245c987346afa` | 2026-12-12T05:38:57.443610+00:00 |
| [main-body](https://developers.facebook.com/documentation/ads-commerce/conversions-api/parameters/main-body) | 200 | `559a73e51f73447c21fd1296baa3d43eee79329b7d85fefed4e42c6237497e7b` | 2026-12-12T05:38:58.097156+00:00 |
| [best-practices](https://developers.facebook.com/documentation/ads-commerce/conversions-api/best-practices) | 200 | `9773c19dbbe04f1fe409e93ddf8ab0ea71c83bd47f478cc18ec27c16308d72e0` | 2026-12-12T05:38:58.722613+00:00 |
| [server-event](https://developers.facebook.com/documentation/ads-commerce/conversions-api/parameters/server-event.md) | 200 | `6fb8226605f3afbdc285a02b3420743571cc16f4ef3a7e70318e38e7459a2a31` | 2026-12-12T05:38:59.365729+00:00 |
| [custom-data](https://developers.facebook.com/documentation/ads-commerce/conversions-api/parameters/custom-data.md) | 200 | `c420d0c38bba640c2e15ef5ebd16bc641375c4ef89a256908b76cb77fed5decb` | 2026-12-12T05:39:00.014119+00:00 |
| [errors](https://developers.facebook.com/documentation/ads-commerce/marketing-api/error-reference.md) | 200 | `9337e3120e706c10ee63e629ce3d65f5bb41e3d26acfc1b18e603db3842facb3` | 2026-12-12T05:39:00.778748+00:00 |
| [platform](https://developers.facebook.com/documentation/ads-commerce/conversions-api/set-up-conversions-api-as-a-platform) | 200 | `eb91f6cc2a868d500bb43b9032ce5aebbe0403fa91bc23010408be8607a25c49` | 2026-12-12T05:42:30.323974+00:00 |
| [dataset-events](https://developers.facebook.com/docs/graph-api/reference/dataset/events/) | 404 | `8c0cbd406e95bb9d4607843fb61fb82fa9c8f1f26a7c74e40a7f17ca978e168a` | 2026-12-12T05:42:32.394091+00:00 |

## Contract matrix

| Requirement | Evidence and conclusion | Runtime decision |
|---|---|---|
| First-party partner_agent | Business Messaging guide targets partners; its WhatsApp example includes a partner placeholder. Platform and agency guidance applies to events sent for clients. None explicitly establishes omission for a first-party WhatsApp advertiser. | Unresolved; no invented identifier; official contract gate remains false. |
| WhatsApp test method | General Using API describes Pixel Test Events. It explicitly says test_event_code events are used for targeting and ads measurement. No retrieved source establishes the exact first-party WhatsApp test protocol, UI or isolation. | Unresolved; no test code added; no harmless-sandbox claim. |
| Genuine one-event submission | Guide illustrates production messaging Purchase for partners. It does not settle the first-party contract or separately authorized verification method. | NO-GO; existing preparation remains mocked/test gated. |
| event_id / order_id | Shared server-event/custom-data references describe optional identifiers, but do not settle WhatsApp support; WhatsApp example omits them. | Preserve minimal preview omission and durable local purchase identity. Omission is not claimed to prove first-party compatibility. |
| Duplicate/retry | Messaging FAQ says Meta does not assist with deduplication. Generic batch retry guidance cannot establish WhatsApp replay safety. | Rate limit/server rejection/timeout/unknown outcomes require reconciliation; attempted legacy retries fenced. |
| Validation / authorization | Error reference classifies validation/auth/permission failures; acceptance is not proof of attribution. | Existing permanent validation and configuration blocks preserved. No automatic requeue after token repair. |
| Time/value/source | Existing reviewed original event timestamp, maximum seven days, numeric actual LKR value, exact WABA/dataset and original click requirements unchanged. | No backdating, fabricated click, website parameters or historical replay. |

## Relevant excerpts

### guide

> **A**: Meta does not assist with deduplicating events for Conversions API for Business Messaging so we highly encourage advertisers to perform deduplication before sending them over Conversions API for Business Messaging.

> **A**: It is a best practice that a partner should use one app, so that Meta can identify all the events sent from the partner. If you are a partner who already has multiple apps, ensure the partner_agent is set to the partner agent name assigned to you. Speak with your Meta representative if you are unsure.

### using-api

> Events sent with `test_event_code` are not dropped. They flow into Events Manager and are used for targeting and ads measurement purposes.

### platform

> To attribute Conversions API events to your platform, use the `partner_agent` field. This allows you to set your own platform identifier when sending events on behalf of a client. Work with your Facebook Representative to agree on an identifier for your platform. Then, send it with each server event.

### best-practices

> Partners or agencies that share events on behalf of their advertisers should send a unique [`partner_agent`](https://developers.facebook.com/documentation/ads-commerce/conversions-api/set-up-conversions-api-as-a-platform#attribute-events-to-your-platform-using-the-partner_agent-field) string, including platform name as documented. If applicable, work with your dedicated Meta representative to decide on a suitable agent string.

### server-event

> | `event_name`<br><br>string | **Required.**  <br>A [standard event](https://developers.facebook.com/docs/facebook-pixel/implementation/conversion-tracking#standard-events) or [custom event](https://developers.facebook.com/docs/facebook-pixel/implementation/conversion-tracking#custom-events) name. This field is used to deduplicate events sent by both web (via Meta Pixel) or app (via SDK or App Events API) and the Conversions API. The `event_id` parameter is also used in deduplication.<br><br>For the same customer action, `event` from the browser or app event matches `event_name` from the server event. If we find a match between events sent within 48 hours of each other, we only consider the first one. If a server and browser/app event arrive at approximately the same time (that is, within 5 minutes of each other), we favor the browser/app event. Learn more about [Deduplicate Pixel and Server Events](https://developers.facebook.com/documentation/ads-commerce/conversions-api/deduplicate-pixel-and-server-events). |

### custom-data

> | `order_id` | `fb_order_id` | `order_id` | The order ID for this transaction as a string. |

