# Universal CRM Invoice Management

Phase 2 changes, current validation, screenshots and operator instructions are documented in [Phase 2](phase2/README.md). Earlier evidence in `VALIDATION.md` describes the original PR #269 run.

This implementation adds immutable proforma and final invoice PDFs, an authenticated invoice workspace, administrator company/bank settings, private storage staging and explicit WhatsApp PDF delivery. It also includes a feature-gated checkout invoice queue. It does not activate production sending.

## Approved design and company identity

The administrator-supplied [approved design](reference/approved-design.pdf) is retained unchanged. The fairy artwork is extracted from that PDF without redrawing. The pink-and-cream A4 renderer uses the separate purchaser and recipient sections, product-image table, Sampath bank block and footer.

The administrator explicitly corrected the legal company name to **Energy Equipment Suppliers (Pvt) Ltd**. Generated headers and footers use that exact spelling. Bank beneficiary is a separate setting, even though its supplied spelling currently matches. See [reference provenance](reference/README.md).

Review the generated [proforma sample](samples/proforma-sample.pdf) and [paid final invoice sample](samples/final-paid-sample.pdf). These contain synthetic customer details and explicitly unavailable product images. They are not live invoices, payment requests, owner approvals or bank verification evidence. Actual order generation resolves selected variant/product photographs through the existing catalogue service, with bounded image retrieval and an unavailable placeholder on failure.

## Behavior and access

- Separate annual `PI-YYYY-000001` and `INV-YYYY-000001` sequences; existing CRM order and POS numbering remain intact.
- PDFs snapshot order amounts and independently verified payments. Pending payment claims do not count as paid; partial payment remains partial. Final invoices require the final-invoice flag, an authorized confirmed order and independently verified full payment.
- Issued documents, their canonical checkout/order associations and invoice audit history are immutable. Changed content requires an explicitly authorized revision with a reason. Old PDFs remain available.
- Confirmed checkout proformas can precede creation of the commercial order. Later staff preparation links the existing canonical order without modifying the issued snapshot.
- `/crm/invoices` is accessible from the sidebar, an existing order and the WhatsApp Inbox when enabled. Backend `invoice.view`, `generate`, `download`, `send`, `revise`, `settings` and `bank` checks apply alongside order/conversation access. Settings and bank verification require an active administrator.
- Sending requires review of the exact PDF, a purchaser-matching owned conversation, verified bank details and current owner sample approval. One durable send claim per document prevents replay; uncertain outcomes require reconciliation. Settings and source checks run again around media upload and before transmission.
- PDF previews are authenticated and private. Documents remain in private database staging until a separate archive worker uploads and verifies an encrypted object. Automatic sending requires a successfully archived artifact.

## Migration and deployment review

Additive migration `20261221_74` follows `20261215_73`. It creates eight invoice-only tables and immutable-history triggers. It does not seed settings, change existing orders/payments/inventory or activate any feature. Existing dependencies provide PDF generation; the bundled Tamil font extends the existing Unicode font set.

After normal review and an approved database backup, the operator can deploy the reviewed commit and run the repository's normal migration command:

```sh
alembic upgrade head
python -m scripts.validate_crm_invoice_readonly
```

The diagnostic requires PostgreSQL, enforces a repeatable-read **READ ONLY** transaction and emits schema/readiness/counts only. It makes no external API requests and does not print purchaser details, bank account values, credentials or storage object keys. A diagnostic failure is reported as unavailable, without connection details.

All new flags default to false:

```text
CRM_INVOICE_ENABLED=false
CRM_INVOICE_AUTO_GENERATE_ENABLED=false
CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED=false
CRM_INVOICE_FINAL_ENABLED=false
CRM_INVOICE_ARCHIVE_ENABLED=false
```

Preserve those defaults for initial deployment. Enabling manual access, final invoices, private archival and checkout automation are separate operator decisions after acceptance; this PR does not authorize those actions. Save and verify company/bank settings, review actual generated PI/INV PDFs and record owner approvals before enabling any sending. Merely including the supplied reference PDF does not satisfy those approvals.

## Private storage worker

Keep the web application's existing read-only archive credentials and encryption keyring unchanged. Invoice downloads reuse that read path. The existing `python -m media_archive` worker can process both queues without another Railway service. Its invoice pass uses the existing reviewed Railway archive configuration plus separate secret-storage credentials:

```text
CRM_INVOICE_STORAGE_WRITE_ACCESS_KEY_ID
CRM_INVOICE_STORAGE_WRITE_SECRET_ACCESS_KEY
```

The operator must verify their storage policy permits only the necessary read/write operations on `invoice/v1/*`, with no public access or unrelated object mutation. Presence of credentials does not establish their policy scope. Do not copy these writer secrets into the web service or logs. The invoice-only worker remains available as an alternative, but is not required when using the shared media worker:

```sh
python -m crm_invoice_storage
```

The existing question dispatcher processes the checkout invoice queue. A configured active administrator automation owner, current settings/approvals, enabled question automation and the existing flow guards are also required. Storage failures retain staged bytes and require explicit administrator requeue; uncertain WhatsApp sends are never automatically retried.

## Rollback and remaining acceptance work

Disarm automatic invoice sending and generation first, then stop the separate invoice archive worker. Roll back application code through the normal process while retaining invoice history and sequence reservations. The migration downgrade intentionally leaves the isolated invoice tables and history intact. Do not drop them or rewrite financial records to roll back. Check paused checkout invoice jobs before resuming existing payment workflows; authorized invoice staff who own the conversation can use reviewed retry or release-to-staff actions; uncertain send claims are never cleared.

This draft is not an activation approval. Phase 2 adds PostgreSQL concurrency/read-only tests, responsive screenshots and end-to-end controlled checkout ordering/recovery tests. Live private-storage policy/readback acceptance remains an operator task; see the current Phase 2 evidence. No live WhatsApp, Shopify or production database operation was performed during development. The automated suites listed in [validation](VALIDATION.md) use local fixtures and mocked external services.

Outside the WhatsApp customer-service reply window, sending is blocked because an approved document-header template has not been configured. Alternate recipients and POS invoice replacement are not implemented; the existing POS receipt workflow remains authoritative. The first samples deliberately show unavailable product images rather than inventing catalogue photographs.
