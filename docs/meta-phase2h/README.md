# Phase 2H — Final CAPI readiness and one-purchase preflight

Based on main `6b96639` (merged #253 and #254). Branch `feature/meta-capi-final-readiness-phase2h`. This extends the existing evidence, consent/identity, ownership, conversion outbox and transport infrastructure. It does not replace the Meta integration. No production configuration, customer records, Shopify assets or conversion events were changed or transmitted during development.

## Result and remaining gates

The administrator now has a final evidence checklist and read-only purchase candidate/preflight workspace in Conversion Events and Meta Integration Settings. Privacy policy approvals, exact purchase data-sharing decisions, customer-wide CAPI withdrawal/renewed-review decisions and exact reporting-ownership assessments append to the existing immutable readiness table. Previous document-reference reviews remain available as history, but do not satisfy structured CAPI permission. Review controls cannot approve every customer automatically.

Current official documents were retrieved after the operator updated the Cloud domain allowlist. See [official-contract.md](official-contract.md) and source hash manifests. WhatsApp fields, v27.0, dedicated permissions, seven-day submission age and ISO currency/numeric-value requirements are supported by the guide and its linked parameter contract. First-party partner_agent requirements, a safe WhatsApp-specific testing procedure and parts of the messaging retry/optional-field contract remain unresolved. `DOCUMENTATION_VERIFIED=false`; no partner name or submission field was invented.

The official generic Test Events reference expressly says test_event_code events are used for targeting and ads measurement. It is not treated as a harmless sandbox. No event was submitted to investigate that behavior. `controlled_method()` is deliberately None, and the existing test endpoint remains blocked. There is **no new transmission endpoint or outbox consumer**. Under mocked verified contracts only, the preparation service records at most one unexpired, ten-minute, one-purchase preparation record; it cannot queue, send or authorize transport. Ten minutes is a local preparation expiry, not Meta's submission window. A future verified and reviewed transport change would still be needed before actual controlled testing.

## Implementation boundaries

- `meta_capi_readiness.py`: contract evidence summary, structured privacy/withdrawal/ownership review, exact original signed-referral and financial preflight, bounded candidate counts and one-purchase preparation.
- `meta_capi_readiness_routes.py`: administrator-only, no-store read APIs and CSRF-protected explicit review/preparation actions. Private immutable review history is inspectable without exposing it in diagnostics.
- Existing `meta_phase2_service.readiness` now requires a structured valid privacy policy. Existing reference-only reviews are retained and clearly labeled non-authorizing.
- Existing conversion worker additionally requires fresh order-level preflight before any live transport claim. Turning flags on cannot bypass privacy, withdrawal, identity, ownership, frozen financial evidence or contract requirements. Existing uncertain/accepted protection, retry classifications, order uniqueness and immutable attempt history are preserved. The worker also refuses to replace an original financial snapshot even while sending is disabled; changed or absent originals remain blocked. Preflight digests bind the private original click and current integration/canonical context without returning those private values.
- `meta_conversions_client.py`: records the current guide's hash and verified seven-day submission limit. Complete documentation verification stays false. No change to credentials, assets, numeric LKR encoding, first-party partner fields, optional event IDs or actual send gates.
- `static/meta_capi_readiness.js`: responsive checklist, private policy/review history, structured policy form, read-only candidate selection and masked single-purchase preflight. It contains no sending code. Existing Settings grouping is adjusted so this workspace stays visible; the legacy browser test now scopes its legacy reference form instead of assuming it is the only reference form.
- Default `validate_meta_conversions_readonly` remains PostgreSQL READ ONLY, now also blocks HTTP clients and includes assets, evidence, candidate/blocker counts, accepted/uncertain attempts, duplicate checks and controlled/live readiness.

No new database migration is needed: `meta_readiness_evidence` already accepts typed, immutable JSON records with actor/time/binding, and `meta_intelligence_audit`, `meta_purchase_ownership` and the outbox already provide the required audit/uniqueness/locking infrastructure. Migration 70 and its ledger are untouched. No seeds, backfill, new rates, order creation, payment receipts or retention cleanup are introduced.

## Genuine purchase requirements

Inspection never retrofits attribution or creates an intent. It requires an existing canonical registered customer/order/opportunity association, immutable verified inbound evidence, the original message/provider/referral/click relationship, correct configured WABA/phone, API-compatible destination and explicit opportunity attribution. Historical analytics or a formatted click string alone cannot qualify.

The actual original purchase intent must exist, carry the stable order identity, match a verified customer financial snapshot and use the original verified payment occurrence time. A new current timestamp is never substituted. Customer purchase LKR is preserved without management FX or advertising payment costs. Future/expired timestamps, incomplete payment/refund state, mismatched frozen snapshots, POS/external/non-API channels, missing identity and prior accepted/uncertain/terminal events remain blocked. Optional customer-identifying matching fields are not introduced.

Privacy policy evidence is integration-bound, explicitly versioned, expiring and attributable to an active administrator. Notice, purpose, legal basis, permission process, opt-outs, minimization, private evidence reference and expiry must be reviewed. Policy revocation is global and cannot be resurrected by restoring an older configuration. Exact purchase grants require a current policy and verified canonical customer. Customer-wide CAPI withdrawal is independent of token/assets; re-opening review does not restore old purchase grants. Existing marketing opt-outs/identity conflicts and conversation opt-outs are conservative restrictions; marketing opt-in alone never grants CAPI permission. Evidence references should identify private tickets/documents, never raw clicks, access tokens, conversations or bank details.

Ownership reuses existing per-order decisions plus an explicit no-prior-reporting assessment. Shopify order or draft mirroring remains blocked even if a legacy label says CRM_WHATSAPP: supported selective native exclusion has not been verified. Separate website/messaging datasets are not deduplication. Website checkout remains Shopify-owned; POS, external, non-API, uncertain and unattributed purchases cannot use this sender. See the ownership evidence findings in [official-contract.md](official-contract.md).

## Readiness and limits

The checklist shows configuration, token/WABA/API phone, connection, ad-account association, official contract, privacy, ownership, candidates, controlled testing and live sending, with evidence source, verification date, missing requirements and review/expiry actions. Current signed verification remains valid for its existing 24-hour interval; existing automatic verification continues every 12 hours when configured. Flags alone never satisfy evidence.

Candidate lists paginate 25 orders; aggregate diagnostics inspect the latest 100 CRM-linked orders. If more exist, global eligible count is null, examined-scope count and `truncated=true` are explicit. Diagnostics never emit customer names, phones, messages, order references or clicks; configured business API number is masked. Private administrator preflight necessarily displays the selected order/opportunity/ad references and amount. History paginates 50 records. Existing query bounds, immutable audit history and access controls remain.

Automated retention/redaction is still operator-deferred. Immutable click/evidence records remain private; this is a documented compliance limitation requiring the administrator's actual retention/governance review. It is not a declaration of legal compliance. Physical Android and live Meta acceptance have not been tested; screenshots use synthetic local records in headless Chromium.

## Deployment and exact approval sequence

1. Review/merge through GitHub and deploy code through the normal process. **No migration or production mutation command is required.** Preserve all existing IDs, dedicated token, Shopify tracking and primary non-API number. Keep:

   ```text
   META_AD_PAYMENTS_ENABLED=true
   META_DEFAULT_FX_FALLBACK_ENABLED=true
   META_UNIFIED_REPORTING_ENABLED=true
   META_FX_AUTO_SYNC_ENABLED=false
   META_CONVERSIONS_LIVE_SEND_ENABLED=false
   META_CONVERSIONS_HISTORICAL_BACKFILL_ENABLED=false
   META_CAPI_AUTO_VERIFY_ENABLED=true
   META_CAPI_AUTO_VERIFY_INTERVAL_HOURS=12
   ```

   Preserve all other existing capture/marketing/order flags and approved FX/payment records. This branch changes no setting defaults.

2. Run the default non-networked diagnostic in Railway `/app`:

   ```bash
   python -m scripts.validate_meta_conversions_readonly
   ```

   Verify migration/schema, flags, current asset configuration, fresh signed connection status, unresolved contract/privacy/ownership reasons, candidate scope/counts, intent/attempt states, zero duplicate order groups, `transaction_read_only=true`, zero database writes and zero external API requests. Controlled/live readiness must remain false with current blockers.

3. Compare existing secured Settings to the operator's configuration: business `1056338885554641`, app `28767839482813677`, Page `125536933975209`, ad account `109645107`, WABA `3310621409140914`, phone ID `1106290692571648`, dataset `1739043604543960` (Spiral Learning Event Data), business API `+94705735777`. Website dataset `928559332209600` remains Shopify-owned. These are operator-provided review references, not hardcoded runtime rules or independently inspected live assets. Do not recreate any asset or expose the token.

4. If a separate connection verification is explicitly intended, run:

   ```bash
   python -m scripts.verify_meta_capi_readonly --verify-capi-read
   ```

   This existing command performs only documented read requests under PostgreSQL READ ONLY. It does not submit Purchase events. Import a fresh signed artifact through the existing secured form as a separate explicit audit write, or use the existing Verify API Connection action, which performs GET verification and records local evidence. Keep automatic 12-hour verification unchanged. No verification command was executed against production here.

5. Obtain the remaining official first-party/partner and safe WhatsApp test protocol evidence. These require source/code review; no checkbox, environment override or legacy document reference can remove the complete-contract blocker. A generic test code is not proof that measurement is excluded.

6. An authorized administrator reviews the actual applicable privacy notice, Meta/WhatsApp requirements, purpose, legal basis, permissions, minimization, opt-outs, version and review expiry. In Structured privacy approval and revocation, enter factual private references and explicitly approve. The one-year maximum review expiry is a local review bound, not an invented legal retention period. Revoke if obligations cannot be met. Inspect immutable policy history to confirm actor/time/version.

7. Select one genuine existing purchase from Conversion Events → Read-only preflight. Resolve each individual blocker through legitimate existing business processes. Do not fabricate referrals, payments, purchase times or customer associations. Record exact customer CAPI sharing only with genuine permission/legal-basis evidence. A customer-wide withdrawal blocks sharing across integration changes. Renewed permission opens review only; a fresh exact purchase grant remains required.

8. Review order-level reporting responsibility and prior reporting evidence. CRM ownership may be recorded for eligible unmirrored API orders. Mirrored Shopify orders/drafts, uncertain cases and previously accepted/possibly submitted events stay blocked. Do not disable Shopify to make a candidate pass.

9. Refresh the read-only preflight. Check order/opportunity/ad, original verified purchase value/currency/time, destination dataset, signature provenance, privacy, ownership, minimized masked payload, duplicate state and current submission eligibility. No event is sent or queued by this step.

10. **Current stopping point:** Prepare one purchase remains disabled because a safe verified WhatsApp test protocol is unresolved. If a future separately reviewed implementation establishes all requirements, one explicitly selected genuine purchase can receive a fresh, one-event preparation record after final confirmation. This PR's preparation record is never a transport authorization. Actual transmission requires a subsequent separately authorized and reviewed transport step using the existing outbox/attempt infrastructure. No bulk action or historical backfill is provided.

Never use a synthetic payment/order or a fictitious conversion in production. API acceptance, Events Manager visibility, ad attribution and optimization remain distinct observations. Uncertain outcomes cannot be automatically replayed.

## Rollback

Keep live sending and historical backfill disabled. Roll back compatible application code through the normal deployment process; do not delete immutable reviews, ownership, attempts, clicks, FX policies or advertising payments. No database downgrade is needed. Reverting this code removes the new stricter privacy/withdrawal/preflight layer, so do not enable live sending as part of rollback. Source and audit evidence remain for forward recovery.

See [actual test results](test-results.md), [changed files](changed-files.txt), [official source findings](official-contract.md) and [screenshots](screenshots).
