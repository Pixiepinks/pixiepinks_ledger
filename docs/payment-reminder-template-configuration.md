# Payment Reminder Phase 1.1 — guided template configuration

## Scope and status

Branch `feature/payment-reminder-template-configuration` starts from main `989d179` (merged PR #236). This refinement replaces the default raw JSON editor with an administrator-only discovery/review form. The complete raw editor remains in collapsed **Advanced JSON Configuration**. No database migration or new dependency is needed; migration head remains `20261203_67`.

Keep these production environment flags unchanged and OFF:

```text
PAYMENT_REMINDER_FLOW_ENABLED=false
PAYMENT_REMINDER_BULK_SEND_ENABLED=false
PAYMENT_REMINDER_AUTO_STATUS_UPDATE_ENABLED=false
```

Implementation/testing used synthetic records and mocked provider metadata/transports only. No production credentials were accessed, no live Meta metadata request or WhatsApp send was performed, and no production settings, grants, customers, orders or associations were changed. The reported 64 Payment Pending candidates were not registered, drafted or otherwise modified. Existing eligibility, financial, staff, courier and dispatch controls are retained.

## Confirmed compatibility correction

The supplied published Flow has a nested Form named `flow_path`, a required RadioButtonsGroup named `_____ba4b01`, and terminal completion payload `screen_0______0: ${form._____ba4b01}` on `QUESTION_ONE`. The PR #236 parser required the first character of a form-control reference to be a letter, rejecting that valid leading-underscore name. The parser now accepts leading underscores in exact form references; it still requires exact matched controls, choice IDs, titles and reviewed actions. Explicit starting-screen names must now actually exist rather than silently falling back to the first screen.

The operator-supplied JSON is retained verbatim in JSON semantics as `tests/fixtures/payment_reminder_operator_flow.json`. It is an additional synthetic acceptance fixture, not a substitute for downloaded production evidence. Its Unicode machine IDs are not normalized, translated or approximated:

| Completion value | Reviewed canonical action |
| --- | --- |
| `0_ගෙවීම_කරන්නම්` | WILL_PAY |
| `1_පසුව_මිලදී_ගන්නම්` | LATER |
| `2_දැනට_අවශ්‍ය_නැහැ` | NOT_REQUIRED |

No promise-date field exists in this Flow. Both date mappings remain empty; no commitment date or payment evidence is invented. The synthetic template text used in automated tests/screenshots is explicitly synthetic English text. The real approved Sinhala header/body/footer, whitespace, emojis and examples are always downloaded from Meta and never reconstructed from screenshots.

## Administrator workflow

1. Open **Payment Reminders → Template Settings**. The form displays configured API phone ID, exact fixed template name/ID/locale/category, saved Flow ID, configuration completeness, cached approval/publication status, last successful verification and its expiry. Unknown status is labelled unverified; cached evidence is not represented as a fresh lookup.
2. Review the candidate WABA `3310621409140914` and expected Flow `1128170063546298`. They are editable operator-supplied candidates, not trusted associations. Business ID `1056338885554641` is context, not ownership proof; the configured API phone's actual WABA membership and template/Flow association are independently checked. There is no credential or webhook URL editor.
3. Choose **Retrieve Approved Template & Flow**. The server checks administrator role, explicit settings capability and CSRF, then uses existing credentials server-side for bounded GET requests. It retrieves WABA/phone membership, exact `payment_status_confirmation_si` / `1156605697129696` / `si_LK` / APPROVED UTILITY components, associated PUBLISHED Flow and its exact published JSON asset. Discovery does not call send, modify/republish a Meta resource, save a policy, invalidate existing cached evidence, mark anything verified or change an environment gate. It appends safe STARTED/COMPLETED/FAILED audit events only. The database transaction is released during provider I/O; bounded provider work runs in the thread pool, not on the request event loop.
4. Review the **unsaved proposal**. Exact static header/body/footer and every button are displayed as text. Inspect the actual Flow button index, starting screen, completion field, each Unicode machine value and its exact Sinhala title. Numbered body variable `{{1}}` maps to order reference. CRM canonical reference is recommended initially; existing verified Shopify draft/order reference types remain available subject to all original contract/eligibility rules. No alternate reference is silently substituted.
5. When all three exact supplied IDs and their titles match, their intended actions are preselected **for review**, never auto-approved. If machine IDs differ but the exact supported meanings remain, every mapping is blank until the administrator explicitly selects it. Wrong action/title mappings fail server validation. Any mapping/reference/candidate edit resets the approval checkbox; candidate changes discard the old proposal. An older async response cannot replace a newer candidate selection. Advanced JSON edits require the separate Advanced save action.
6. Tick the explicit review checkbox and **Save Reviewed Configuration**. This is a separate version-checked write. It clears previous verification. The guided proposal keeps `enabled=false` and `allow_draft_confirmation=false`; confirmed-debt recipients are never inflated by treating unconfirmed drafts as receivables. Existing supported policy limits/custom values are preserved; defaults remain max batch 50, large threshold 20, cooldown 72 hours, verification 24 hours, response 168 hours, global interval 2 seconds, recipient interval 10 seconds. Discovery itself never writes them.
7. Choose **Verify Account, Phone and Approved Template**. A separate fresh GET round-trip compares the saved exact components and published Flow JSON, validates the contract, binds the current configuration/account/phone fingerprint and stores expiring evidence. Failure remains blocked. Saving further edits invalidates evidence and requires verification again.
8. Message activation, staff grants and sending still require separate authorization and the existing review/preview workflow. Verification does not enable policy, change flags, grant staff access or send a message. Any later explicit policy/configuration change requires fresh verification under existing rules. Do not turn on draft confirmation merely to increase eligibility.

A first installation with no policy row can retrieve a proposal without creating a row; only explicit Save creates the policy. Concurrent saved-configuration changes during retrieval cause a conflict/reload, not a silent overwrite.

## Supported discovery contract and safe failures

Guided discovery supports one static terminal screen with one nested Form and one completion choice field, three distinct static RadioButtonsGroup/Dropdown choices and exactly one numbered body reference variable. Static text header/footer, the actual navigate Flow button index and other existing supported static buttons pass the shared contract validator. Unsupported/missing/repeated components, media/dynamic headers, inconsistent starting screens, data exchange, multiple completion fields or screens, ambiguous controls, unknown Sinhala meanings and missing/duplicate choice IDs fail closed with an actionable review message. Advanced Configuration retains the wider previously supported fields; final verification is mandatory for all paths.

Sending reuses the original contract fingerprint, financial/identity revalidation, separate auto-status gate, opaque response correlation, immutable audit, cooldown, duplicate/unknown-send protection and signed webhooks. This PR does not touch courier configuration or its locale. Read-only discovery failure leaves both existing courier settings and previous reminder evidence intact; Save remains the operation that invalidates prior reminder evidence.

## Metadata source review and transport boundaries

The request paths/fields are shared with PR #236 final verification; no new Graph API field or resource write is introduced. Existing bounded/paginated GET transport was inspected in `courier_meta.graph_get`; template verification and asset handling were inspected in `payment_reminder_meta`. Discovery and verification use the same `retrieve` implementation, avoiding divergent account/template checks. All directory requests retain a 20-page bound, safe cursor-only pagination and bounded payloads; upstream pagination URLs are never followed. There are no automatic retries or per-customer metadata lookups.

Current official repository sources reviewed during implementation:

- [Meta WhatsApp Flows Postman collection](https://github.com/WhatsApp/WhatsApp-Flows-Tools/blob/4d0a4c30e511913e2126e4f3bc692c79bb05f6bf/postman/v1/whatsapp-flows-api.postman_collection.json): GET Flow, WABA Flows and Flow assets; asset records contain name, asset type and download URL.
- [Meta Cloud API collection](https://github.com/WhatsApp/WhatsApp-Flows-Tools/blob/4d0a4c30e511913e2126e4f3bc692c79bb05f6bf/postman/v1/whatsapp-cloud-api.postman_collection.json): WABA phone membership and template-by-name reads.
- [Meta Business SDK WABA implementation](https://github.com/facebook/facebook-python-business-sdk/blob/1145e73272236f03f495099ee2cb1bdcc08a4828/facebook_business/adobjects/whatsappbusinessaccount.py): GET `/flows` and `/message_templates`.

The direct developer documentation URL was blocked by this environment's proxy (403), so full current documentation/production Graph-version interoperability is not claimed. The official collection contains older example fields; the existing requested field set is retained rather than inventing a fallback or switching live API versions.

Asset downloads remain HTTPS-only, GET-only, without authorization headers, redirects or forwarded Graph credentials. The allowlist contains the two existing exact lookaside hosts and the exact `scontent.xx.fbcdn.net` host shown in the official asset example. **No wildcard `fbcdn.net` allowance** was added. Signed download/preview URLs are never returned to the browser or logged. Assets are limited to 200 KB, with a 15-second read timeout and a streaming wall-clock deadline. An unexpected Meta CDN host is an explicit review blocker, never an excuse to follow arbitrary URLs or disable TLS/allowlist checks.

## Deployment, diagnostics and rollback

This is an application-only update; do not run a new migration. Confirm existing migration `20261203_67`, deploy only after separate approval and retain all three flags OFF. The existing script `python -m scripts.validate_payment_reminder_flow_readonly` still enforces PostgreSQL READ ONLY, performs zero provider calls/writes/sends and now reports configuration completeness, configured API phone ID and verification expiry. It does not retrieve or save metadata.

After deployment, the administrator can retrieve/review/save/verify metadata while sending flags remain OFF. Actual WABA/API permissions, production Flow/template components and live compatibility still require this separate production read-only check; they were not tested with live credentials in development. No operational sending approval is implied by this PR.

For application rollback, restore the prior application build while retaining flags OFF and migration 67/history. There is no schema downgrade for this change. Any separately accepted reminder still requires compatible webhook ingestion as documented in the [original runbook](payment-reminder-flow.md); do not remove that ingestion or replay uncertain operations. Never delete saved policy/audit/history merely to return to the older JSON UI.

## Manual acceptance

Use desktop, tablet and a physical Android device after approved deployment. Check empty/incomplete configuration, candidate edit validation, retrieval loading/error/success, exact downloaded whitespace/emojis/Unicode IDs, reference/action review, checkbox reset, collapsed Advanced editor, explicit Save invalidation, separate fresh Verify, expiry and OFF states. Confirm no horizontal overflow, no provider URL/token exposure and no customer message/order creation. Inspect cached vs freshly verified status separately. No physical Android or live Meta/send acceptance was performed here.

Automated results and responsive synthetic screenshots are indexed in `docs/validation/payment-reminder-configuration/README.md` and `docs/screenshots/payment-reminder-configuration/README.md`.
