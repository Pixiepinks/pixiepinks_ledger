# Payment Reminder Flow asset hostname hotfix

## Findings and remaining blocker

Based on main `36dabce` (merged PR #237), `download_flow()` accepts only `lookaside.fbsbx.com`, `lookaside.facebook.com` and `scontent.xx.fbcdn.net`. The old single error hides the rejected hostname and also covers scheme/userinfo failures. Production's reported error is consistent with an unlisted host, but it does not establish which hostname Meta returned or prove that the URL was otherwise valid.

**The actual production hostname is still unknown. No new hostname or wildcard has been trusted in this hotfix.** A secure diagnostic is completed first, as requested. Full production asset retrieval remains pending collection and independent review of the actual hostname; this PR does not claim that unknown production compatibility is fixed.

## Changes

- Valid unknown DNS hostnames produce `Unrecognized Meta Flow asset host: hostname.example. Sending remains blocked.` followed by administrator-review guidance. Only a bounded, lowercase ASCII DNS hostname is included. No URL path, signed query, fragment, credentials, parse exception, access token or authorization header is displayed.
- Malformed URLs receive a generic error without reflected input. HTTPS, no userinfo, standard port 443 and well-formed DNS labels are mandatory. IP literals, private/loopback destinations, empty/malformed ports, control characters, fragments, suffix spoofing and URL-encoded/Unicode authority tricks are rejected before a request.
- The exact immutable `FLOW_ASSET_HOSTS` set retains the three previously reviewed hosts. No form field, provider URL, environment variable or policy can grant arbitrary host access.
- Known hosts require a five-second bounded DNS preflight using at most two lookup workers. Empty/mixed/private/link-local/loopback/reserved/multicast answers fail closed. TLS continues to verify the original hostname, using the existing HTTPS/proxy stack. DNS preflight is not connection pinning or a replacement for deployment egress controls; no proxy/network setting is changed.
- Downloads remain GET-only, TLS-verified, without redirect following or forwarded Graph credentials. The existing 15-second HTTP timeout, 20-second checked streaming deadline, 200 KB response limit, JSON parsing and independent exact downloaded Flow comparison remain.
- HTTPX INFO logging normally includes full URLs. A thread-local filter suppresses HTTPX/httpcore transport records only during this asset request, including failures, so signed URLs cannot appear there. Ordinary Inbox/courier transport logging outside that request remains unchanged. No raw transport exception is surfaced.
- Existing UI renders the safe error as text and allows an explicit retry. Discovery failure appends only safe audit events; saved configuration, its version and previous verification evidence are preserved. No automatic save, verify or activation occurs.

The exact `screen_0______0` response field, Unicode response IDs, supplied Flow JSON fixture and parser/verification rules are unchanged. No operator JSON is substituted for live provider evidence. Courier integration, eligibility, financial records and dispatch rules are untouched.

## Source review

The current official [Meta Flow Postman collection](https://github.com/WhatsApp/WhatsApp-Flows-Tools/blob/4d0a4c30e511913e2126e4f3bc692c79bb05f6bf/postman/v1/whatsapp-flows-api.postman_collection.json) documents GET `/{flow-id}/assets` and a `flow.json` download URL example using `scontent.xx.fbcdn.net`, already in the allowlist. The current official repository tree was checked during this hotfix and remained at that revision. It does not establish the unknown production hostname or justify trusting every CDN sibling. Direct Meta developer documentation remained proxy-blocked (403).

No new Graph request field or write operation is introduced. Existing `courier_meta.graph_get`, `payment_reminder_meta.retrieve`, discovery/final verification and the guided error rendering were inspected. No production credentials, live Graph requests or live asset downloads were used in development.

## Administrator-reviewed compatibility process

1. Review this draft PR and deploy only with separate approval. Keep all three flags OFF and existing migration `20261203_67`; no new migration or dependency is needed.
2. In the authenticated administrator Template Settings, explicitly retry **Retrieve Approved Template & Flow**. This is bounded read-only provider metadata retrieval. The unknown asset itself is not requested. Share **only the displayed hostname**, not the signed URL, Console payload or credential-bearing logs.
3. Independently establish that this exact host is legitimate for Meta Flow JSON assets using authoritative Meta documentation or a Meta support confirmation, together with the verified account/template/Flow metadata. A hostname merely returned in a URL, a matching-looking suffix, public DNS, CDN registration or TLS alone is not approval to trust it.
4. A maintainer prepares a narrowly scoped follow-up PR adding only that exact reviewed hostname to `FLOW_ASSET_HOSTS`, with provenance, legitimate-host tests, spoofing/private-destination tests and administrator review. No runtime “trust any host” switch, unrestricted wildcard, arbitrary-domain allowlist or security bypass is provided. If ownership/purpose cannot be confirmed, leave it blocked and resolve with Meta.
5. After separately approved deployment of that compatibility correction, retry retrieval. Review the proposal, explicitly save it, then run the independent fresh verification. Sending authorization remains a different action. Do not enable draft confirmation, register candidates or create orders to make this retrieval pass.

A safe retry can also succeed if Meta later supplies a URL on an already reviewed host. Browser regression tests exercise error display followed by such a retry without persisting or verifying a configuration automatically.

## Deployment and rollback

Application-only update; retain migration **`20261203_67`**. Keep unchanged:

```text
PAYMENT_REMINDER_FLOW_ENABLED=false
PAYMENT_REMINDER_BULK_SEND_ENABLED=false
PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED=false
```

No production migration, settings/grants/data mutation, Meta change, Shopify operation or WhatsApp send was performed. Deploy only after review/approval. Existing read-only readiness checks still do not contact Meta or repair data; the hostname becomes available only through the explicitly requested administrator retrieval.

Rollback restores the prior application build with all flags OFF; there is no schema or data rollback for this hotfix. Retain policy/audit/history and compatible ingestion for any previously accepted reminder. Never delete evidence or replay uncertain sends as a hostname workaround.

## Validation

Focused tests mock every DNS/provider/asset request and cover the three unchanged exact hosts, hostname-only diagnostics, malformed/obfuscated/unsafe URLs, private/mixed DNS, DNS timeout, redirect/size/HTTP timeout/stream deadline, TLS/credential isolation, log privacy, exact contract verification and configuration preservation. A real Chromium UI test verifies safe error text and retry without a save/send.

See `docs/validation/payment-reminder-asset-host/README.md` for retrieved focused/regression results. Live Meta interoperability and the actual production hostname remain unverified; no additional hostname is claimed verified by these tests.
