# Customer Question Automation — Uploaded Images

Base: main `975a69a` (merged PR #256). Adds **Send Uploaded Images — up to 10 images** to the existing saved-flow editor. Existing active configurations, switches, ad mappings and production data are not changed by this implementation.

## Administrator workflow

1. Open **Quick Messages → Customer Question Automation** and create/duplicate a draft flow or explicitly edit the intended saved flow.
2. Add a step, select **Send Uploaded Images — up to 10 images**, and choose multiple JPG/JPEG/PNG files. Desktop drag-and-drop is supported. No Shopify product or image change is required.
3. Wait for upload progress to complete. Add optional introductory text and individual captions. Click a thumbnail to enlarge it. Use **Move image up/down**, **Replace image**, and **Remove image** as needed. Images use `object-fit: contain`; original bytes are never cropped, resized or re-encoded.
4. Arrange the step using the existing **Move up/down** controls and existing answer routes. Save settings explicitly. The editor prevents saving while uploads are in progress. Removing/replacing an image changes this draft's references, not other flows or pinned runs.
5. Existing activation controls still apply. Advertisement mappings remain version-bound: editing a mapped flow requires the existing mapping review/reapproval. The feature never inserts itself into a flow or turns automation on.
6. Start/review flows using the existing Inbox controls. At an image step the worker sends optional intro text, then individual images/captions in order. The next configured step is queued after the final provider-accepted image, without asking for a redundant customer reply. Provider acceptance is not proof of delivery/read; existing signed delivery updates remain authoritative.

## Storage architecture and environment requirements

Reuses existing private-media validation, media upload/send transport, conversation messages/attachments and saved-media storage configuration. New files live at:

```text
<SAVED_VOICES_DIR>/automation-images/<sha256>.png
<SAVED_VOICES_DIR>/automation-images/<sha256>.jpg
```

`SAVED_VOICES_DIR` already defaults to `/data/saved-voices`. **Railway must mount a persistent volume at this path or a real parent mount such as `/data`.** No new environment variable is introduced. When Railway's environment/project markers are present, the action fails closed if its configured directory has no real filesystem mount ancestor; it does not fall back to ephemeral container storage. The app user must be able to create the directory and private files (0700 directories, 0600 files). Do not configure symbolic-link storage roots.

Original validated bytes are content-addressed, written through an exclusive temporary file, fsynced and atomically replaced; reads enforce filename shape, bounded size and SHA-256 integrity. Repeated uploads of the same content reuse its reference. Server-side image constraints use the existing configured WhatsApp image limit capped at **5,000,000 bytes**, with actual PNG/JPEG content validation through the existing isolated decoder. Unsupported MIME, corrupt/mismatched content, excessive sizes and invalid references are rejected. Captions allow 1024 characters; optional intro allows 4096. Flow validation enforces 1–10 images per image step.

Files survive restarts/deployments because the mounted volume is the authority. Meta media IDs are transport receipts, not permanent image storage. Authorized conversation history can read the retained original after a Meta media ID expires or delivery needs review. Configuration previews/uploads are administrator-only with session authorization and CSRF on writes; previews use private/no-store, no-sniff, sandbox and no-referrer headers. Existing conversation visibility protects history attachments. Credentials and raw provider diagnostics are never returned.

All workers serving these flows must see the same persistent files. This implementation targets the existing volume-backed Railway service; do not scale workers across independent ephemeral/disjoint filesystems. A future shared object-storage adapter would need its own review. No files are deleted on draft removal, replacement, duplication, archive or run completion: another flow/run may still reference them. Automated garbage collection is deliberately not introduced. Monitor volume capacity and retain backups; any future cleanup must check all saved definitions, run snapshots and history references, including archived flows. A failed/cancelled draft upload can leave an unreferenced private blob.

## Dispatch, reliability and recovery

Uses the existing `CustomerQuestionRun`, config lock, `CustomerQuestionProductSend` unique `(run_id, step, position)` ledger, events and outbound history. Per-image positions are 0–9; optional intro uses -400. Existing reserved product/voice/checkout positions remain unchanged. The existing JSON snapshot column stores the pinned image reference/media ID, safe numeric upload diagnostics and sanitized outcome metadata, never raw provider responses or credentials. No parallel automation state machine or database migration is added.

Every item is durably claimed before any external request. The worker sends **one item per claim/commit**. PostgreSQL config/run locks and the existing unique constraint serialize competing workers. Successful rows retain their provider IDs and are not resent. Partial failure leaves earlier successes intact and blocks subsequent images/questions. Existing master switches, advertisement opt-out/takeover/mapping guards and the customer service window apply before dispatch; the window is checked again after media upload and before submitting an image message. Closed-window claims known to be unsent become safely failed, not ambiguous in-flight messages.

Failure classes:

| Result | State and action |
|---|---|
| Validation/storage/media-upload failure before message submission | FAILED / paused; fix the cause, then explicitly retry the failed item. Uploading a media asset does not send a customer message. |
| Window closed before image submission | FAILED / WINDOW_CLOSED; wait for an authorized customer-service window, then explicitly retry. No ordinary image message is sent outside the window. |
| Explicit message rejection reported by existing transport | FAILED / paused; administrator may explicitly retry that item after reviewing/fixing the cause. |
| Timeout, malformed/unknown response, exception during message submission, or crash after a durable claim | UNCERTAIN or retained SENDING; no automatic or manual replay is offered. Inspect chat/provider records and handle through staff review. |
| Later failed delivery for a previously accepted item encountered before continuing | Review required; no blind replay. The original remains available in authorized history. |

Administrators see per-item statuses/reasons in **Inbox → Customer Questions**. **Retry failed image only** requires CSRF, the exact current run ID/version, the existing enabled master control and ad/window safeguards. It requeues only a definitively failed item. Stale run IDs, stale versions and ambiguous/in-flight submissions are rejected. Do not restart an entire sequence to work around a partial failure. Intro text uses the existing text service; an unconfirmed text outcome also blocks the step for review.

Runs retain their original saved definition, order, captions and asset references. Editing/replacing a draft does not rewrite an existing run. To repair a missing file for a running step, restore the volume/backup or reupload the **same original bytes** to restore its hash reference, then retry a safely failed item. A replacement with different bytes applies to future saved definitions, not an already-started run. There is no automatic retry scheduler or uncertainty reconciliation shortcut.

## Deployment and rollback

- Review/merge the draft PR through the normal process, then deploy the approved commit. No merge, deployment, production mutation or live send is performed by this work.
- **No migration required.** Current production/main schema already has the run/step/position ledger and nullable JSON snapshot (revision `20261108_33` and later). No tables, columns, constraints or migrations are changed.
- Confirm the existing `SAVED_VOICES_DIR` resides on the real persistent Railway volume with correct app-user access; take existing backup precautions. Without it, new uploads/read verification fail closed. Do not point the action at temporary container storage.
- Keep existing production flags, activation controls, Meta CAPI safeguards, privacy, reporting, FX and Shopify configuration unchanged. Deploying only adds an available answer format.
- Administrator configures a new reviewed flow explicitly and follows normal activation/ad mapping review. Do not edit active production flows merely to test deployment. Real customer sends require the usual authorized operational process; development tests are mocked.
- Rollback: before deploying an older worker unaware of `images`, use existing operational controls to pause automation and review/drain or stop image runs without replaying uncertain items. Keep image-bearing flows unavailable to that older worker; restore/review a compatible definition and mapping only through normal administrator actions. Redeploy the prior approved application revision, preserve the persistent volume and all ledger/audit/history rows, and do not run a database downgrade. Re-enable compatible flows only after review. Older history renderers may rely on Meta media while the new private-original fallback is absent.

## Acceptance checklist

- Upload one image and a 10-image selection; confirm a larger selection, corrupt content, wrong MIME and excessive byte size are rejected.
- On desktop and Android, preview, reorder, replace, remove and caption images; save/reload and confirm the exact retained order. Confirm photos preserve original proportions/designs.
- Confirm controls and ordinary flows are unchanged. Verify conditional branching reaches the image step and normal question sequencing continues automatically after successful dispatch.
- Review both global and advertisement-specific mappings, draft duplication and version reapproval. Confirm no Shopify products/images are needed or modified.
- Confirm files remain after a service restart/deployment using the mounted volume. Confirm removing a reference in one flow leaves another flow and existing run/history valid.
- In an authorized controlled acceptance environment, verify optional intro, captions, provider IDs and conversation attachments. No live production send is part of this PR's validation.
- Check partial failure: successful images remain recorded; only a definitive failure is retryable. Verify uncertain/SENDING rows cannot replay, subsequent questions stay blocked, stale retry controls reject, and closed windows send nothing.
- Confirm administrator-only uploads/configuration, conversation-scoped history and private storage headers. Preserve all existing production flags/configuration.

## Evidence and limitations

[Actual test commands/results and changed-file list](VALIDATION.md).

| Interface | Desktop | Android-sized |
|---|---|---|
| Saved image editor | [1440px](screenshots/editor-1440.png) | [390px](screenshots/editor-390.png) |
| Enlarged original preview | [1440px](screenshots/preview-1440.png) | [390px](screenshots/preview-390.png) |

Screenshots contain synthetic images only. Android-sized Chromium emulation is not physical-device acceptance. Cross-device persistence and Railway mount verification must be accepted on the actual deployment; local tests use private temporary storage and isolated PostgreSQL. There is no automatic blob deletion, uncertain-send replay, physical Android test or production storage/API probe. Existing transport/window semantics remain intact.
