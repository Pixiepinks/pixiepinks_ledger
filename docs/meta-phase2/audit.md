# Phase 2 audit — 5 December 2026

Base: main 40d980f, merged PR244, actual migration 20261204_68. Existing Phase 1 infrastructure is preserved. No production environment or records were read or changed by this task; operator-supplied production counts and asset verification are reference evidence, not newly executed API verification.

Confirmed source root causes:

* USD spend is captured by the existing cache but deliberately omitted from LKR reporting. This is a currency-readiness guard, not proof of failed Marketing API access. Add dated reviewed FX evidence and retain original currency.
* Phase 1 expiry expression erroneously combined the submission-window integer with a boolean configuration check inside timedelta, reducing the window to one second under a mocked true verifier. Correct the expression and regression-test actual window/future timestamps.
* Real CAPI transport is a placeholder; it uses the messaging token presence in configuration screens and shares the generic graph version. Add dedicated credential/version isolation.
* Shopify drafts carry Ledger identifiers, tags and a note; Shopify order mirroring does not establish whether its Facebook/Instagram channel reports Purchase. Separate datasets do not resolve duplication. Merchant reporting behavior remains unverified; exact audited ownership is required before live use.
* Existing daily Meta cache/worker already supports all three levels, pagination, bounded date ranges, retries and atomic cache replacement. Reuse it; preserve metric publication evidence and distinguish ad destinations.

No official Business Messaging Onboarding Guide was found in accessible workspace attachments/repository. Direct official onboarding and Business Messaging documentation fetches were attempted again and denied by the environment proxy. User-supplied payload is illustrative; event_id placement, submission window, Test Events and first-party optional fields remain unverified. The runtime contract gate must stay blocked until an actual reviewed official source is available. Dedicated-token GET diagnostics can verify association/scopes independently, without creating assets or writing database evidence automatically.
