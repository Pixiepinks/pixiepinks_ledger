# Exact WhatsApp Flow asset host compatibility

## Change and decision

Based on main `8bbd27d` (merged PR #238), add **only `mmg.whatsapp.net`** to `FLOW_ASSET_HOSTS`. The other three entries remain `lookaside.fbsbx.com`, `lookaside.facebook.com` and `scontent.xx.fbcdn.net`. There is no `*.whatsapp.net` rule, sibling-subdomain allowance, runtime host editor or arbitrary URL bypass. This is a targeted transport compatibility change, not a redesign.

The previous block is explained by source: PR #238 correctly rejected a hostname outside that exact set. The administrator now reports that the hostname-only error from the existing authenticated Flow-assets workflow is `mmg.whatsapp.net`. Unlike the previous hotfix, the exact production hostname is supplied, not inferred or guessed.

## Legitimacy assessment and evidence limits

The security decision combines three distinct sources, rather than treating a public media-host reference as proof of Flow JSON usage:

| Evidence | What it establishes | Limit |
| --- | --- | --- |
| Administrator's current production observation: `Unrecognized Meta Flow asset host: mmg.whatsapp.net` after Retrieve Approved Template & Flow | Reported Flow-specific provenance of this exact host through the existing authenticated metadata workflow | User-reported primary provider evidence; development did not independently access production credentials or the signed asset URL |
| Official [WhatsApp Flows API Postman collection](https://github.com/WhatsApp/WhatsApp-Flows-Tools/blob/4d0a4c30e511913e2126e4f3bc692c79bb05f6bf/postman/v1/whatsapp-flows-api.postman_collection.json), “List Assets (Get Flow JSON URL)” | GET `/{flow-id}/assets` returns the Flow JSON asset's `download_url`; the collection states that FLOW_JSON is the supported asset type | Its example uses a different CDN hostname; it does not explicitly promise `mmg.whatsapp.net` for all Flow versions |
| Official [WhatsApp proxy configuration](https://github.com/WhatsApp/proxy/blob/f48d4b1271e01f61674d5e20980dd06d2e002857/proxy/src/proxy_config.cfg) and [FAQ](https://github.com/WhatsApp/proxy/blob/f48d4b1271e01f61674d5e20980dd06d2e002857/FAQ.md) | Official WhatsApp infrastructure uses the `whatsapp.net` namespace (including `whatsapp.net` and `g.whatsapp.net`) | Namespace association is not standalone evidence that a particular MMG URL is an approved Flow asset |
| Current repository call-path inspection | Only the authenticated assets response for the exact verified Flow supplies the download URL; browser input accepts candidate IDs/version, not an asset URL | No independent live Meta or TLS/asset acceptance was performed during development |

The Flow-specific trust comes from the **reported authenticated assets-response provenance**, supported by the official API contract and the code path, not merely from the hostname's general media/CDN role. Direct Meta developer documentation and WhatsApp FAQ pages were proxy-blocked (403). Official repository sources were reviewed; no directly accessible official page explicitly naming MMG as a Flow JSON host was found. This limitation is recorded rather than inventing an endorsement or claiming live verification.

Given that combined evidence, the review supports a single exact-host addition under all existing transport/content safeguards. It does **not** establish trust in arbitrary URLs or any other WhatsApp subdomain. If the production provenance differs from the administrator's report, keep sending OFF and resolve with Meta before proceeding. Actual approved-asset retrieval still needs separate production confirmation after approved deployment.

## Preserved boundaries

- The asset comes only from `payment_reminder_meta.retrieve`: authenticated Graph WABA read; configured phone membership; exact template ID/name/`si_LK`/APPROVED/UTILITY; exact associated published Flow and validation state; exactly one `flow.json` assets-response download URL. The administrator route does not accept `asset_url` or a caller-provided hostname.
- HTTPS, standard port 443, DNS label validation, no credentials/IP literals, public DNS preflight, private/mixed/reserved/multicast address rejection, TLS verification, GET-only requests, no redirects and no forwarded Graph authorization remain unchanged.
- The existing 15-second HTTP timeout, checked 20-second streaming deadline, five-second DNS preflight, 200 KB limit, JSON parser and signed-URL logging protections remain unchanged. PR #238's DNS-preflight/proxy limitations remain as documented; this patch does not alter the network stack.
- Independent verification fetches the provider asset again and compares it with the saved published Flow JSON. Changing the second download fails verification. The local operator fixture is never substituted as a production fallback.
- `screen_0______0` and the exact machine values remain unchanged: `0_ගෙවීම_කරන්නම්` → WILL_PAY; `1_පසුව_මිලදී_ගන්නම්` → LATER; `2_දැනට_අවශ්‍ය_නැහැ` → NOT_REQUIRED. No dates, payment evidence or purchase commitments are invented.
- Discovery remains an unsaved/unverified proposal. Explicit reviewed Save and independent Verify are separate. Discovery failure preserves existing configuration/version/verification. No sending, permission grant, registration or order creation is automatic.

There is no modification to the Meta template, published Flow, WABA/phone configuration, credentials, webhook subscriptions, courier settings, permissions, financial/customer/inventory records or production feature flags.

## Deployment and acceptance (separate approval)

1. Review the evidence/limitations and draft PR. Deploy only with explicit approval. **No database migration or dependency change is required**; retain `20261203_67`.
2. Keep `PAYMENT_REMINDER_FLOW_ENABLED=false`, `PAYMENT_REMINDER_BULK_SEND_ENABLED=false` and `PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED=false`. Preserve every other production setting.
3. As administrator, explicitly run Retrieve Approved Template & Flow. It should now accept this exact hostname, resolve only public destinations and download/parse the real provider Flow JSON. This step is metadata/asset retrieval only; do not click a message-send action.
4. Review the real approved Sinhala text and header/footer, actual numbered order-reference mapping, starting screen and all three exact response mappings. Do not infer successful live acceptance from synthetic fixtures or this PR.
5. Save the reviewed configuration explicitly; cached verification is invalidated. Run the separate fresh Meta verification, which must download and compare the actual provider JSON again. Keep sending policy/gates OFF; no live message is needed to accept this compatibility patch.
6. Record whether production retrieval and independent verification succeeded, without sharing signed URLs or credentials. Another hostname, DNS/TLS/redirect/JSON/contract failure stays blocked and requires its own evidence-backed review. Never widen the hostname match or use a local JSON fallback.

**Remaining acceptance:** actual live Meta asset retrieval and independent verification have not been performed in development. No live send is authorised by this patch.

## Rollback

Restore the prior PR #238 application build with all three flags OFF. No schema/data rollback is needed. The exact MMG host becomes blocked again; do not delete policy/evidence/history or replay messages. Preserve ingestion for any previously accepted reminder. No production change, merge or deployment was performed during implementation.

## Validation

Focused synthetic tests cover exact MMG retrieval and Unicode mappings, all four hosts, sibling/suffix rejection, credentials/ports, private/mixed DNS, redirects, invalid TLS, size/invalid JSON/timeouts/privacy, config preservation, guided API discovery, explicit save and independent verification. Tests reject user-supplied asset URLs and prove the second provider download must match saved JSON. Every provider/DNS/asset response is mocked; TLS tests assert verification remains enabled and transport certificate failures are rejected, rather than claiming a live TLS handshake.

Retrieved counts and regression cases are recorded in `docs/validation/payment-reminder-whatsapp-asset-host/README.md` and its manifest. Existing PR #238 security tests, courier verification, Payment Reminder, PostgreSQL and Inbox regressions are included. No new UI or dispatch behaviour is introduced.
