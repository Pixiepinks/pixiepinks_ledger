# Phase 2 — implementation and rollout

This draft builds on main `40d980f` (PR244). It does not activate production sending. Operator-provided production configuration is reference evidence; no production API checks or writes were performed during implementation.

## Delivered

Dedicated CAPI credentials (`META_CONVERSIONS_ACCESS_TOKEN`, redacted from settings representations) and `META_CONVERSIONS_GRAPH_API_VERSION=v27.0` are isolated from the existing v26.0 Marketing client and WhatsApp sending credentials. A bounded HTTP transport preserves the exact captured click identifier and serializes Decimal values as JSON numbers. Unknown outcomes remain uncertain and cannot be replayed automatically. An incorrect Phase 1 one-second expiry expression is corrected.

Migration `20261205_69` adds seven evidence tables. It changes no commercial records: versioned FX, reviewed destinations, exact purchase reporting ownership, signed verification evidence, Events Manager evidence, sanitized submission receipts and metric publication evidence. Update/delete triggers preserve history. Empty rollback is supported; populated evidence deliberately blocks downgrade.

The dashboard retains five workspaces, original USD spend, exact dated LKR conversion, visible FX gaps, API/non-API coverage, a funnel and daily/ranked charts. Campaign/ad-set cache aggregation remains distinct from CRM attribution. Unobservable non-API CRM measures and incomplete conversion totals are null, not zero. Admin operations preserve permissions, CSRF, confirmation, stable identity, frozen snapshots and duplicate protections.

## Required before live activation

1. Review the actual official Business Messaging onboarding contract and record its source SHA256. It was unavailable in this workspace and official fetches were blocked by the environment proxy. Runtime `reviewed_contract()` therefore returns no contract. Submission window, optional event/order identifier placement and Test Events mechanism remain unverified. Synthetic tests use an explicitly injected contract and do not establish official support. Do not enable live sending with this blocker.
2. Review privacy/data-sharing requirements and ad-account/dataset association against real evidence. These are explicit administrator reviews, never presented as API verification. Retention cleanup is deferred at the operator's request.
3. With an authorized production operator, run `python -m scripts.verify_meta_capi_readonly --verify-capi-read`. It enforces a PostgreSQL read-only transaction, reads saved configuration, then makes only four GET requests: permissions, WABA dataset, WABA phone numbers and exact dataset access. It cannot provision assets or submit conversions. Running without the option makes zero external requests. Import its signed artifact in settings as a separate explicit admin write. It is bound to exact assets, dedicated credential and version, expires after 24 hours, and is invalidated by credential rejection or configuration change. Token expiry remains unknown; the diagnostic does not claim to verify app/business/ad-account ownership.
4. Review each purchase's reporting ownership, including Shopify's Facebook/Instagram channel behavior. Separate datasets do not prevent double counting. Assign CRM ownership only with factual evidence that Shopify will not independently report that purchase; otherwise assign Shopify or block. Mirroring/identity/configuration changes invalidate the review. Existing purchase records, orders and payments are never rewritten by these reviews.
5. Add genuine historical USD/LKR rates for each Meta reporting date, with source and reason. No rate is seeded, invented, carried forward or fetched automatically. Conversion uses Decimal and half-up cents per daily ad fact. Corrections append a new version; original USD values remain available.
6. Review exact ad destinations. Names are not evidence. Signed API referrals can establish observed API provenance. Explicit destination mappings are versioned but the latest reviewed mapping is applied to the selected report range; historical destination intervals are not reconstructed.

Operator-supplied final references: WABA `3310621409140914`, phone `1106290692571648`, dataset `1739043604543960` (Spiral Learning Event Data), account `act_109645107`. These are not runtime defaults. Preserve website dataset `928559332209600` and old Page dataset `1171740472070350`; no asset creation or reassignment is implemented.

## Deployment instructions for a later approved release

Keep all existing production flags unchanged, especially `META_CONVERSIONS_LIVE_SEND_ENABLED=false` and historical reporting disabled. Back up the database and deploy the reviewed commit through the existing application process; run the normal Alembic upgrade to `20261205_69`. Run `python -m scripts.validate_meta_conversions_readonly` using the existing Railway read-only procedure. Expect unresolved contract/evidence blockers, not a green live-ready state. Verify settings and the five dashboard tabs on desktop and mobile. Supply genuine FX and reviews through administrator interfaces only.

A controlled real submission must be separately authorized after the official contract and accepted test mechanism are verified. This draft performs neither Test Events submissions nor live purchases. Preserve the emergency live-send flag as false until that separate approval. Do not replay accepted or uncertain attempts; use actual Events Manager evidence and reconciliation. API acceptance, Events Manager presence and advertisement attribution are separate states.

For rollback, disable the new interfaces/workers through the existing deployment procedure without deleting evidence. Do not downgrade a populated migration69 or destroy audit history. No production variable, WhatsApp message, Shopify order, inventory, payment, loyalty or historical association was changed by this work.

## Validation artifacts

See `../validation/meta-phase2/` for JUnit results and the final distinct-test summary, and `../screenshots/meta-phase2/` for fifteen watermarked synthetic screenshots at 1440×900, 768×1024 and 390×844. Browser HTTP and CAPI transports are synthetic; none of these images is production evidence. Broader checks cover pipeline, customer lifecycle, payment reminders, courier, Shopify/payment synchronization, POS, loyalty and external sales.
