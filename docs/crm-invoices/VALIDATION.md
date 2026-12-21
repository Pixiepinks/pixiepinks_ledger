# Validation evidence

Executed against this feature worktree before publishing the draft PR. All external catalogue/media operations in the invoice tests use synthetic fixtures or mocks. Production configuration and data were not changed.

## Automated results

```sh
python -m pytest -q \
  tests/test_crm_invoices.py \
  tests/test_bicycle_flow_reliability.py \
  tests/test_question_payment_followup.py \
  tests/test_whatsapp_outbound_media.py \
  --disable-warnings -rs
```

**134 passed, 2 skipped, 9517 warnings; 98.29 seconds.** Both skips are existing outbound-media PostgreSQL cases because a dedicated `TEST_POSTGRESQL_URL` was not configured. Warnings remain in the test stack; this does not claim a warning-free run.

```sh
python -m pytest -q \
  tests/test_question_payment_review.py \
  tests/test_question_delivery_details.py \
  tests/test_sales_orders_phase1.py \
  tests/test_sales_orders_phase2.py \
  tests/test_order_recipient.py \
  tests/test_media_archive_outbound.py \
  --disable-warnings -rs
```

**82 passed, 8957 warnings; 59.06 seconds.** This run used a separate disposable local SQLite database. AWS profile variables were cleared only for these test processes and EC2 metadata lookup was disabled; no account configuration was modified.

Combined: **216 passed, 2 skipped**. The new invoice module contributes 13 passing tests, including exact corrected legal-name text in both PI/INV PDFs, immutable revisions, authoritative payment calculations, permissions/CSRF, bank approval, duplicate/uncertain sending, post-upload verification revocation, render failure isolation, image selection and Unicode/multipage rendering.

`git diff --check`, JavaScript syntax checks for both new scripts and Python compilation of the invoice modules, diagnostic and migration also passed.

## PDF inspection

The proforma sample was regenerated and rasterized for visual inspection. It is one A4 page, uses the supplied fairy artwork and pink/cream layout, and shows **Energy Equipment Suppliers (Pvt) Ltd** in its header and footer. A final paid sample was also generated. Both files are visibly marked samples and contain synthetic identities. The product-image placeholder is explicitly labeled unavailable.

The reference PDF remains unchanged. Rendering the corrected company name does not rewrite existing issued documents or constitute owner approval of the new samples.

## Not yet verified

- Invoice-specific PostgreSQL concurrency, migration behavior and server-enforced READ ONLY execution of the diagnostic.
- Responsive desktop/Android browser acceptance and screenshots for the new invoice workspace/access points.
- Real Railway object-store IAM scope, encrypted upload/readback and worker operational acceptance.
- End-to-end automatic checkout PDF/voice/image ordering, takeover/recovery and failure handling with the invoice flags enabled.
- Outside-window approved WhatsApp document-template integration, which is deliberately unavailable and blocked.

These are draft-review/acceptance gaps. No production sending or automation activation should be inferred from the passing local tests. All five invoice flags remain false by default.
