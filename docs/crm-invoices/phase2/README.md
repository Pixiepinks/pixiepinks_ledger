# CRM Invoice Phase 2

Built from main containing merged PR #269 (`103f39d`) and migration **20261221_74**. No new migration, dependency, production flag change or production data operation is required by this patch.

## Corrected behavior

The A4 renderer retains the original fairy logo, pink/cream style, company name **Energy Equipment Suppliers (Pvt) Ltd**, purchaser/recipient separation and approved Sampath details. It formats `1.000` as `1`, preserves `1.250` as `1.25`, suppresses Shopify's `Default Title`, gives long references a separate wrapping row and moves the status badge into its own area. Total Amount, Verified Payment and Balance Due are distinct. Fully paid PDFs and captions explicitly say no further payment is due; payment-request bank instructions are not shown on paid documents.

New formatting applies only to new previews/issues. No issued PDF is regenerated or overwritten. The existing renderer binding invalidates old sample approvals for future sending: administrators must review fresh actual PI/INV previews. Original issued PDFs remain authenticated, integrity-checked downloads; an explicitly authorized revision is required to use a changed design for an existing document family.

Final invoices now require a positive confirmed order and **independently verified full payment**, using the existing receipt calculation. Unpaid and partially paid orders remain eligible for PI documents, not final INV documents. Preview and issue endpoints enforce the same gate. PI and INV retain separate year sequences and the same canonical order association. Repeated and concurrent final generation returns one document for unchanged content. Partial final documents issued by the old version are not edited; the read-only diagnostic counts them for administrator review.

## Permanent storage and shared worker

The existing media archive worker can safely process invoice jobs in the same Railway service:

```sh
python -m media_archive
```

Each pass processes at most one existing media job and one invoice job. Separate exception handling prevents one queue from starving the other. Existing media staging, playback, history and media object namespace remain unchanged. The invoice-only command `python -m crm_invoice_storage` remains optional; do not add a service merely for this patch.

Invoice PDFs are retained in their own `crm_invoice_artifacts` staging table and permanent encrypted `invoice/v1/<opaque-id>` objects. They are never written into temporary attachment/image directories. Existing temporary-file cleanup operates on those temporary directories; it has no invoice-table or invoice-prefix deletion path. The normal media storage class rejects invoice keys, and the invoice class rejects media keys. No invoice retention/TTL cleanup is introduced. Storage lifecycle rules outside the application must also exclude `invoice/v1/*`.

The existing Railway AES-256-GCM envelope and keyring are reused unchanged. The worker verifies staged SHA-256/size before upload and decrypts/readbacks the uploaded object to verify its exact SHA-256/size before clearing staged bytes. Authenticated downloads use the existing web read credentials and verify the plaintext checksum. No public URL is returned.

An expired PROCESSING lease is recoverable after 30 minutes. Recovery first verifies any persisted candidate object, completing without another PUT if it already contains the correct PDF. Otherwise it creates a fresh one-use candidate. Concurrent workers use locked claims; a lease token fences later state updates. Failed uploads retain their staged bytes and failure state until an administrator explicitly requeues them. Uncertain WhatsApp sends have an independent durable claim and cannot be replayed through storage recovery.

### Exact Railway configuration requirements

**Do not change production flags during this development/deployment review.** In particular do not enable automatic generation, sending, final invoices or archival. Keep the existing media archive/backfill settings and existing bucket/keyring configuration unchanged.

The web service retains its current read-only `WHATSAPP_MEDIA_S3_ACCESS_KEY_ID` and `WHATSAPP_MEDIA_S3_SECRET_ACCESS_KEY`. Never replace them with writer credentials. On the **existing archive worker only**, separately provision:

```text
CRM_INVOICE_STORAGE_WRITE_ACCESS_KEY_ID=<separate reviewed invoice writer key>
CRM_INVOICE_STORAGE_WRITE_SECRET_ACCESS_KEY=<separate reviewed invoice writer secret>
```

The worker also needs the same reviewed bucket and encryption configuration already used by the archive implementation:

```text
WHATSAPP_MEDIA_S3_PROVIDER=railway
WHATSAPP_MEDIA_S3_ENDPOINT_URL=https://t3.storageapi.dev
WHATSAPP_MEDIA_S3_BUCKET_NAME=<existing private bucket>
WHATSAPP_MEDIA_S3_REGION=auto
WHATSAPP_MEDIA_S3_KEY_ID=<existing active key ID; unchanged>
WHATSAPP_MEDIA_S3_KEYS=<existing keyring secret; unchanged>
```

Keep the worker's existing media archive credentials as configured for media jobs; invoice writes explicitly use the separate invoice credential pair. The web application's existing read identity must be authorized to read the invoice prefix for authenticated downloads. Do not expose either identity or the encryption keyring to the browser.

Request storage-side least privilege: required PutObject/GetObject operations for `invoice/v1/*`, no public access, and no delete/list or unrelated-prefix write permission. Verify what prefix-scoped credentials/policies the deployed Railway bucket actually supports; application prefix checks are not proof of a server-side credential restriction. If provider credentials are bucket-wide, document that residual worker authority and obtain operator acceptance rather than claiming prefix isolation from IAM or putting a writer key on the web service. Live credential scope and real bucket readback have **not** been probed during development. Acceptance is still required before enabling archival.

## Automatic bicycle checkout and recovery

With the approved automation flags enabled in a separately authorized rollout, customer-confirmed product/price/recipient details produce one PI, which must reach ARCHIVED before automatic PDF transmission. A verified accepted PDF is followed by the existing payment voice. The separate bank image is skipped only when the administrator's replacement setting is enabled **and** the saved PDF attempt is SENT with a non-failed WhatsApp history message. Otherwise the existing image is retained. Original international purchaser identity and Sri Lankan delivery contacts remain separate.

Failures do not discard collected fields. A failed render remains an immutable failed document; reviewed retry creates a reasoned revision. An unavailable configured automation owner produces a failed review job while retaining the customer's confirmation. Source/configuration/ownership/flow controls are checked again around slow uploads. Staff takeover blocks automatic progress.

The invoice workspace shows document, payment, archive, send and delivery states. Owned-conversation staff with `invoice.generate` may review a failed checkout:

- **Retry reviewed processing**: requires a reason and current flow guards. It can recover generation/storage preparation, or finish workflow bookkeeping after an already accepted PDF. It never clears or replays a prior blocked/uncertain send.
- **Release paused checkout to staff**: records a reason, retains the fields and the original send claim, prepares the existing payment follow-up where applicable, and leaves the flow PAUSED. Staff must explicitly resume through the existing conversation controls and guards. This does not resend the PDF or enable bank-image replacement.

Shared reply access alone does not grant flow management/recovery. Bank/company settings and archive failure requeue remain administrator-only. Stop/takeover, existing permissions, reply-window rules and uncertain-outcome protections remain in force. Outside-window PDF sending is still blocked without a separately approved document-header template.

## Samples and screenshots

All review PDFs are visibly marked samples, contain synthetic identities and explicitly unavailable product photographs. The controlled catalogue tests exercise the actual resolver with synthetic Shopify response fixtures for selected-variant and product-main image fallback, then embed fixture image bytes. No genuine customer/order or live Shopify data is needed to verify the renderer. Production resolution retains actual selected photographs; the samples do not invent a real product photograph.

- [Unpaid proforma](samples/unpaid-proforma.pdf)
- [Partial-payment proforma](samples/partial-proforma.pdf)
- [Fully paid final invoice](samples/fully-paid-final.pdf)
- [Five-page English/Sinhala/Tamil, fractional quantity and long-description sample](samples/multipage-unicode-proforma.pdf)

| Interface | Desktop 1440px | Android-sized 390px |
| --- | --- | --- |
| Invoice workspace | [Screenshot](screenshots/workspace-1440.png) | [Screenshot](screenshots/workspace-390.png) |
| Administrator settings | [Screenshot](screenshots/settings-1440.png) | [Screenshot](screenshots/settings-390.png) |
| Inbox invoice access | [Screenshot](screenshots/inbox-1440.png) | [Screenshot](screenshots/inbox-390.png) |
| Reviewed checkout recovery | [Screenshot](screenshots/recovery-1440.png) | [Screenshot](screenshots/recovery-390.png) |

On Android-sized layouts the preserved Inbox Invoices link is in **Chat options**. Browser checks verify no horizontal overflow, actual backend settings persistence, idempotent Generate PI and recovery leaving checkout paused. No live send is performed by those tests.

Regenerate samples with `python -m scripts.generate_crm_invoice_samples`. See [actual validation](VALIDATION.md) for test results and remaining operational limits.

## Deployment and rollback

1. Review this draft and its PDFs/screenshots. Deploy only after normal approval. No new migration is needed beyond the already deployed `20261221_74`; confirm the normal migration head with the deployment process.
2. Preserve all current production variables and behavior. Do not enable `CRM_INVOICE_AUTO_GENERATE_ENABLED`, `CRM_INVOICE_AUTO_WHATSAPP_SEND_ENABLED`, `CRM_INVOICE_FINAL_ENABLED` or `CRM_INVOICE_ARCHIVE_ENABLED` as part of deploying this patch. No current production values are assumed or altered here.
3. Run the existing command in the normal application shell:

   ```sh
   python -m scripts.validate_crm_invoice_readonly
   ```

   It enforces PostgreSQL repeatable-read READ ONLY, makes zero external requests and reports readiness/counts only. New output includes checkout states, retained failed/stale archive jobs, shared-worker support and legacy final documents with a balance. No customer, bank account, credential or object-key values are emitted.
4. Before any separately authorized activation, verify the actual bucket's private access/lifecycle policy, writer scope and an encrypted upload/readback in the approved acceptance environment; review fresh actual PI/INV PDFs, bank details and owner approvals. Keep encryption keys unchanged. Confirm the automation owner and existing question/flow guards.
5. Evaluate retained failed jobs through the workspace. Never clear send claims or turn uncertain submissions into retries. There is no historical automatic send/backfill activation in this patch.

Emergency disarm uses the existing invoice automation switches under administrator approval, without modifying payments or order history. Stop invoice processing or roll back to the previous application commit as appropriate. Retain migration 74 tables, objects, keyring and sequence reservations. Downloads of already issued documents must remain integrity-checked; do not regenerate them during rollback. A released checkout remains paused until the existing reviewed resume action. New design approvals are renderer-bound, so a code rollback may require another actual PDF review before future sends.

No merge, deployment, production data/configuration change, live WhatsApp transmission or Shopify mutation is performed by this work.
