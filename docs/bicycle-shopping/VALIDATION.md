Current dispatch reliability acceptance: [Dispatch reliability](DISPATCH_RELIABILITY.md).

Current legacy-key hotfix evidence and deployment checks: [Legacy compatibility](LEGACY_COMPATIBILITY.md). The results below are the original PR #271 baseline.

# Smart bicycle shopping validation

All customer conversations, purchases and child details are synthetic. WhatsApp, Shopify and storage transports use controlled fixtures/mocks. PostgreSQL tests use unique disposable schemas in a localhost database explicitly restricted to `pixiepinks_test`. No production record, environment variable or external order/message was modified.

## Final focused acceptance

```sh
python -m pytest -q tests/test_bicycle_shopping.py \
  tests/test_bicycle_shopping_postgres.py \
  tests/test_bicycle_shopping_browser.py --disable-warnings -rs
```

**41 passed, no skips, 7929 warnings, 61.33 seconds.** `AD_FLOW_TEST_DATABASE_URL` pointed only at the disposable localhost PostgreSQL instance. Browser checks use actual headless Chromium at 1440px and 390px with TestClient-backed requests and mocked external assets.

| Requested scenario | Verification |
| --- | --- |
| Boy over 11 → older age-4 answer | Original delivered preference receipt verified; active group changes; cart remains empty |
| Boy → girl before product selection | Active branch and retained child metadata switch correctly; unconsumed older product list is rejected |
| Three recommendation groups | Three accepted batches; returning to history sends fresh controls without another batch |
| Repeated identical age/gender | Shopping version and product batch count remain unchanged |
| Different children | Boy/4 and Girl/8 remain separate retained line preferences |
| Multiple quantities | Versioned quantity change; aggregate stock and per-unit service totals checked |
| Remove/replace | Only selected line changes; replacement retains old line until explicit completion |
| Independent greasing | Yes/No choices and unit charges retained independently |
| Combined invoice | Two-line PI, correct total/service, selected fixture images, encrypted archive/readback, one accepted PDF, payment voice and configured image replacement |
| Duplicate/outdated/concurrent replies | Unique Meta delivery processing, consumed/versioned capability, wrong context/sender rejection and actual concurrent PostgreSQL webhooks add once |
| Price/availability changes | Current catalogue revalidation; quantity failure retains original line; changed final-review quote pauses; no automatic payment/order decision |
| Takeover/assistance | Both browsing and checkout pause; no automatic restart; existing reviewed staff controls remain |
| Single/unrelated compatibility | Ordinary single-bicycle checkout with multi-cart off; legacy and unrelated product regressions |
| PostgreSQL/Android | Migration, retained non-empty history through downgrade/re-upgrade, READ ONLY server enforcement/privacy, concurrent signed replies and real responsive Chromium staff views |

Additional checks cover existing invoice/payment/unrelated question priority over browsing, international purchaser/local recipient separation, language switching, size browsing without changing the child's stated age, bounded WhatsApp interactive bodies/rows, a split large-cart summary, retained in-flight corrections, safe flag rollback and final INV generation only after independently verified payment on the canonical cart order. The PI/final/order association is retained; repeated issue/prepare calls are idempotent.

## Broader affected regression

```sh
python -m pytest -q \
  tests/test_bicycle_shopping.py tests/test_bicycle_shopping_postgres.py \
  tests/test_bicycle_shopping_browser.py tests/test_customer_questions.py \
  tests/test_question_products.py tests/test_product_choice_list.py \
  tests/test_greasing_followup.py tests/test_question_delivery_details.py \
  tests/test_bicycle_flow_reliability.py tests/test_question_payment_followup.py \
  tests/test_question_payment_review.py tests/test_bicycle_recommendation.py \
  tests/test_crm_invoices.py tests/test_crm_invoice_phase2.py \
  tests/test_crm_invoice_postgres.py tests/test_ad_flows.py \
  tests/test_whatsapp_referrals.py tests/test_media_archive_outbound.py \
  tests/test_railway_media_archive.py tests/test_reusable_product_flows.py --disable-warnings -rs
```

**497 passed, no skips, 36428 warnings, 346.44 seconds.** Both PostgreSQL environment variables pointed at the disposable local database. The final focused run additionally covers the last catalogue-size extraction and concurrent-stop/unknown-outcome bookkeeping refinements. The suites overlap, so these totals are not additive unique test counts.

## Unrelated flows with shopping flags enabled

```sh
BICYCLE_FLOW_SMART_BROWSING_ENABLED=true \
BICYCLE_FLOW_ANSWER_CORRECTION_ENABLED=true \
BICYCLE_FLOW_MULTI_CART_ENABLED=true \
python -m pytest -q tests/test_reusable_product_flows.py --disable-warnings -rs
```

**10 passed, no skips, 962 warnings, 17.17 seconds.** These flags were set only in that isolated local test process. This verifies that unrelated reusable voice/product/checkout workflows are not automatically enrolled into shopping.

Python compilation, JavaScript syntax checks and `git diff --check` pass. Existing warnings remain in the test stack; no warning-free result or full repository-wide test run is claimed.

## Operational limits

- No live Meta or Shopify transmission was performed. Native WhatsApp rendering was not tested on a physical device; the staff UI screenshots use Android-sized Chromium.
- The original configured questions, catalogue names and recorded voices retain their configured language. New cart/navigation and delivery copy has the three language forms; translated audio is not fabricated.
- Real bucket credentials/policies and encrypted live-object acceptance remain the existing separately approved invoice/archive operator checks. The archive test uses the real SDK/envelope path with an in-memory transport and does not write production objects.
- Existing reply-window, bank/sample approval, verified payment, recipient separation and staff permission gates remain. Outside-window PDF sends still require a separately approved document template and remain blocked here.
- Recommendation selection uses the reviewed saved-flow routing and catalogue; this does not create an unrestricted AI product search or change inventory reservations. Stock may change after confirmation and is rechecked before staff order preparation.
- Unknown shopping send claims are retained, never blindly retried. Staff review history before stopping/starting another flow; this draft does not provide an unsafe claim-reset control.
