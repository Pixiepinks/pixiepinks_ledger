# Order save: explicit short international purchaser numbers

Confirmed reproduction on main after merged PR #260: lookup accepts an explicitly entered short E.164 international number and explicit registered purchaser selection succeeds, but POST `/api/sales-orders` returns HTTP 422: “Include the international country code; ambiguous national numbers are not inferred”.

Root cause: `create_draft` normalizes the input to the established digits-only order storage format, then sends that stored value back through `customer_registration.association` / `mobile`, which correctly requires an explicit prefix for ambiguous short user input. The user's explicit `+` was lost before that check. Confirmation repeated the same mistake on persisted canonical digits. This boundary defect predates the Phase 2I.1 consent change (`git log -S 'ambiguous national' -- customer_registration.py` identifies the existing registration implementation); the consent checkbox is not the cause.

Correction is confined to `sales_order_service.py`: validate customer association against the original input on creation, and supply explicit international notation when revalidating the established canonical stored number at confirmation. Editing already validates original input. Stored phone format, country inference restrictions, explicit customer selection, mismatch rejection, CSRF, permissions, payment/financial/loyalty behavior, staged CAPI evidence and live-send gates are unchanged. No automatic customer matching, migration, production record update, live API request or send.

Tests use synthetic international numbers, not the customer's number:

- Before fix: `tests/test_order_canonical_phone.py` reproduces actual HTTP 422 after successful actual customer lookup, for an explicit Maldives-shaped number.
- After fix: **85 passed**, 30.31 seconds:

```bash
python -m pytest tests/test_order_canonical_phone.py tests/test_customer_registration.py tests/test_order_recipient.py tests/test_order_recipient_identity.py tests/test_sales_orders_phase1.py tests/test_sales_orders_phase2.py tests/test_meta_phase2i1.py -q --disable-warnings --maxfail=1
```

Includes actual lookup/create/edit/confirmation for Maldives/Mauritius/Kuwait/Sri Lanka input; ambiguous unprefixed input and different registered customer remain rejected; one saved order, no messages. Existing financial, identity and V2 lifecycle tests pass.

- **2 browser tests passed**, 8.00 seconds:

```bash
python -m pytest tests/test_order_canonical_phone_browser.py -q --disable-warnings --maxfail=1
```

Desktop 1280 and mobile 390 Chromium viewports, actual form submission and persisted customer/order assertions, mocked catalogue only. No Shopify order, journal entry, extra customer or live message is created. [Desktop saved order](saved-1280.png), [mobile saved order](saved-390.png). Synthetic screenshots only; not physical-device or production acceptance.

Deployment: review/merge/deploy the application hotfix through the normal process; no migration or environment changes. Then retry the existing form with the confirmed full international number and explicitly selected purchaser. Recheck the staged actual permission if the form changed identity. Avoid creating duplicate orders; if the browser outcome is uncertain, inspect existing orders before retrying. Do not change the number's country or omit customer identity to bypass validation.

Rollback: redeploy the prior application revision without data changes; it restores the short-international order save defect. No persisted data or consent records need rewriting. Keep existing live CAPI sending/backfill disabled.
