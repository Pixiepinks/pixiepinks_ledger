# Actual local validation

**343 distinct test cases passed**, with no failed or skipped cases in the consolidated latest-outcome manifest. Runs overlap; counts below must not be added. JUnit evidence is in [test-results](test-results).

| Run | Actual outcome |
| --- | --- |
| Broad existing Meta Phases 1/2/2A/2B/2C/2F, unified reporting/API, Payments & FX, period consistency, sales orders, Sales Pipeline and customer lifecycle | 258 passed, initially 7 PostgreSQL fixtures skipped |
| The seven previously skipped Sales Pipeline/customer-lifecycle PostgreSQL fixtures | 7 passed (all rerun against disposable PostgreSQL) |
| Existing/new CAPI and payment PostgreSQL integrity suites | 18 passed |
| New readiness and existing Phase 2C responsive operational browser workflows | 11 passed |
| Existing Phase 2F, Payments & FX and period-consistency browser suites | 15 passed |
| Final responsive readiness card layout plus full privacy-form save/reload/revoke workflow | 4 passed |
| Final CAPI safety run: new backend/PostgreSQL plus existing Phase 1/2 client, worker and concurrency suites | 118 passed |

Earlier exploratory failures were corrected and rerun: missing disposable PostgreSQL binaries after workspace reconnection, a synthetic mock-token fixture mismatch, Settings grouping that hid the new controls, and legacy browser locators that assumed only one reference form existed. The browser test now scopes the original legacy form and preserves its save/validation/history assertions. Failed exploratory runs are not presented as acceptance passes.

## Coverage

- Current official contract sources and their unresolved requirements remain distinct from actual live authorization. Current seven-day event-age evidence is independent of click-attribution windows. The real runtime complete-contract gate and safe-test method stay disabled.
- Policy approval, expiry, actor authorization, revocation, exact customer/order sharing, marketing opt-out restrictions and separate customer-wide CAPI withdrawal/renewed review. Withdrawal survives configuration changes; policy revocation cannot resurrect through configuration rollback. Legacy marketing/document references do not grant sharing.
- Canonical identity, signed original WhatsApp evidence, original referral/message/provider/click relationship, WABA/API identity, non-API destination rejection, explicit opportunity/order association, verified financial snapshot, timestamp/currency, zero/refund/uncertain restrictions, Shopify mirroring and already accepted/uncertain events.
- Minimal masked payload; no message body, address, bank evidence, customer matching identifiers or token in preflight/diagnostic output. Genuine purchase value stays LKR 3,500.00 in the synthetic case, independent of advertising FX.
- Private click replacement changes the HMAC preflight digest even when the masked frontend payload is identical. Stale preparation is rejected. The disabled worker preserves an original amount rather than silently replacing it with current finance.
- One selected purchase per preparation, fresh digest/confirmation, no bulk fields, no outbox enqueue/transport authorization. Concurrent PostgreSQL preparation produces one immutable record. No attempt is created. These positive contract/method branches use explicitly mocked source contracts; they do not prove a real Meta test protocol exists.
- Existing local order identity, queue concurrency, immutable attempts, retry limits, known rate-limit handling and uncertain response protections. Worker customer-withdrawal guards remain effective even when live flags/contract are synthetically enabled for the test.
- Administrator and CSRF enforcement; unknown fields and credential-in-reference injection rejected; read-only preflight and private audit history.
- Real default diagnostic subprocess in PostgreSQL READ ONLY, HTTP blocked, zero writes/requests, aggregate-only output, no raw customer/order/click/token data. Immutable JSON evidence and transaction rollback/concurrent versions are exercised against PostgreSQL 17.
- Desktop 1440×900, tablet 768×1024 and Android-sized 390×844 Chromium checks: checklist, blocked genuine preflight, privacy controls, zero page overflow/browser errors and disabled preparation. Full policy form → HTTP save → refresh → persisted policy → explicit revocation is exercised against the real backend.

Nine watermarked synthetic [screenshots](screenshots) cover Conversion Events, preflight and Settings. A physical Android device, production assets/permissions and actual Meta Purchase acceptance were not tested. Public official-document GETs were performed; production Graph calls, Shopify mutations, WhatsApp sends and Purchase submissions were not performed. Existing UTC/deprecation warnings remain and were not suppressed.

## Reproduce (disposable databases only)

```bash
python -m pytest tests/test_meta_capi_readiness.py tests/test_meta_capi_readiness_browser.py -q
TEST_POSTGRESQL_URL=postgresql+psycopg2://USER@HOST/DISPOSABLE_DB python -m pytest tests/test_meta_capi_readiness_postgres.py tests/test_meta_intelligence_postgres.py tests/test_meta_phase2_postgres.py -q
```

Use the existing dependency environment and `/usr/bin/chromium`. PostgreSQL 17 was installed into a task-owned temporary directory after reconnection; only localhost was bound and no production connection was used. Do not run fixtures against Railway production. The production acceptance command is exclusively the read-only diagnostic documented in [README](README.md).
