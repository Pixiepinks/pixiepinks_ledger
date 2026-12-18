# WhatsApp conversation and media retention audit

Phase 1 • Pixiepinks/pixiepinks_ledger • main at `11b75363167f7a81de8bb3fdfc4ad2f93e662f4e`

## 1. Executive summary

Two independent mechanisms explain a missing thread segment and an unplayable voice bubble. The ordinary inbox shows the latest 100 rows. For incoming voice, the CRM keeps a provider identifier and requests the recording at playback. A complete database backup can therefore contain every message without containing the recordings. No routine purge of core messages was found. This is code and synthetic database evidence. No production incident, deletion count, provider availability or deployment configuration was verified.

## 2. Message storage

In `main.py`, `receive_meta_webhook` checks envelope fields and uses provider time (UTC, falling back to receipt time on parsing errors). `_store_conversation_message` claims a unique delivery in `processed_whatsapp_messages`, inserts a history row, optional children and updates conversation state in one transaction. Failures roll back. Media registration failure returns 503. On an integrity conflict an existing receipt suppresses replay. This prevents duplicate inserts but cannot repair an earlier incomplete receipt. Delivery callbacks update send status by provider ID, with separate courier handling. They do not replace historical bodies. The conversation name, unread count and activity timestamps are mutable summaries.

`models.py` defines these boundaries.

- `whatsapp_conversations` has one unique normalized phone per inbox identity. `whatsapp_conversation_messages` has a phone string, direction, body, timestamps, optional provider and reply IDs, audio metadata and product snapshots. No customer or conversation foreign key protects this link.
- `whatsapp_message_attachments` stores metadata unique per message and media ID. `whatsapp_message_referrals` stores one allowlisted attribution record per message including external creative links. Both restrict parent deletion. `whatsapp_referral_service.py` and `main.whatsapp_referral_preview` handle creative references separately from customer uploads.
- `customers` stores profile and normalized mobile. Leads link by whatsapp_conversation_id. `sales_pipeline_models.SalesOpportunity` relates conversation, active conversation, lead, customer and order IDs. Sales orders use crm_conversation_id, while WhatsApp order intents use customer_whatsapp_phone. Reassignment changes who sees the record. No history rewrite or automatic phone merge was found.
- Review points in `alembic/versions/` include 20261021_01 (sales), 20261024_09/10 (attachments and referrals), 20261025_11/13 (send receipts and reply context), 20261026_16 (lead link), 20261103_23 (assignment) and 20261107_28 (work state and turn index). Work state/events restrict conversation deletion. Sales line cascades do not target messages. Verify physical constraints on the deployed schema independently.

## 3. Media storage and playback

| Path | What survives receipt or send | How playback works |
|---|---|---|
| Customer audio | `main._incoming_media_metadata` validates the ID. A customer_audio row duplicates it on the parent and attachment. Optional MIME, hash, size and duration are metadata. No immediate audio download. | `static/whatsapp_inbox.js` prefers the audio element over attachments. `main.whatsapp_message_media` scopes by conversation phone and message ID, then `whatsapp_service.download_whatsapp_media` resolves Meta metadata and fetches a fresh trusted HTTPS URL into memory. Missing ID gives 404, failed download 502. Range responses and a private 300-second cache do not provide archival storage. |
| Customer image, video, document or sticker | customer_media plus attachment metadata. Eligible AI image analysis can fetch bytes early in `main._reply_to_image_message` without archiving originals. | `main.whatsapp_attachment_media` checks parent and child ownership. `whatsapp_service.download_whatsapp_attachment` resolves a fresh URL, checks MIME, host, time and size, then streams to memory. Documents download as attachments. No-store responses. Both downloaders enforce a 16 MiB limit. |
| Staff recording and ordinary uploaded attachments | `main.whatsapp_manual_audio_send` uploads normalized audio and records staff_audio. `outbound_media_service.py` records send attempts and staff_media attachment metadata after success. | Ordinary playback depends on Meta again. Attempt records or hashes cannot recreate bytes. |
| Saved and automated voice | `saved_voice_service.py` writes private source/OGG files. Saved sends use a traced output snapshot first, then a library reference when no snapshot exists. `question_greasing_service.playback` resolves question/payment send snapshots by provider ID and run. | Files under SAVED_VOICES_DIR require the correct mount and integrity checks. A missing selected snapshot can fail before any provider fallback. The parent media ID is still required by the route. |
| Special images and generated audio | Automation and payment images use private automation-images and payment-images directories. Courier images use database bytes. Monara jobs hold MP3/OGG in PostgreSQL. | `question_uploaded_images.py`, `question_payment_followup.py`, `courier_service.py` and `monara_service.playback` implement distinct access and retention checks. |

The ordinary download URL is transient. Each new request resolves it again using the retained ID. No durable ingest queue, scheduled download retries, permanent object copy or automatic historical backfill was found. A failed fetch leaves the ID intact. A fresh URL cannot revive an unavailable provider object. The repository establishes no guaranteed Meta retention period.

## 4. Confirmed causes and limits

| Severity | Evidence and consequence |
|---|---|
| Critical | Ordinary inbound media has no independent CRM copy. Loss of provider access can leave unrecoverable originals even with intact rows. |
| High | The default detail window excludes older rows without an older-page control. See section 8. |
| High | Monara sent voice becomes inaccessible at job expiry even before physical cleanup. This applies only to generated audio. |
| High | `_store_conversation_message` stores the supplied phone on the message and normalizes the conversation separately. `_normalize_whatsapp_phone` strips non-digits and converts ten-digit local numbers starting in zero to country code 94. A noncanonical sender can fail the exact history join. A changed number can split history. |
| Medium | Invalid media metadata can leave a placeholder without a usable ID. Empty or unsupported events without referrals can produce only processed receipts. Ordinary text is stripped and capped at 2,000 characters. These are ingestion limits. |
| Low | List previews and browser polling can lag behind committed detail. |

## 5. Suspected causes requiring production evidence

High risks include unavailable provider objects, revoked credentials, a missing or mismatched volume, and a deployment targeting a different database. Medium risks include MIME or size rejection, polling failures, assignment changes, noncanonical sender formats and late delivery outside the visible window. Correlate aggregate error classes, deployment times, access scope and age distributions. A failed request alone proves neither deletion nor expiry. No production logs, customer data or remote media were accessed.

## 6. Deletion and visibility inventory

No scheduled, age-based, soft or hard deletion of core messages or conversations was identified in the application, scripts or migration paths reviewed. No core archive or deleted flag exists. External SQL, database triggers installed separately and platform jobs remain unverified.

| File and function | Trigger and affected data |
|---|---|
| `main.py` → delete_customer | Unauthorized or invalid requests fail. Even a validated admin request returns 409. There is no customer-to-message delete cascade. An out-of-band conversation deletion, if dependent constraints permit it, could leave phone-linked messages unreachable. |
| `conversation_access.py` → assign, `conversation_collaboration_routes.py` → sharing, `manual_unread.py` → change | Assignment changes visibility. Revoking access deletes a share and clearing a marker deletes that staff marker. Neither deletes history. Resolution changes the work queue. |
| `learning_worker.py` → tick, `learning_service.py` → prune | Worker retention clears derived excerpts and source references after evidence_days (default 30, subject to holds), disables cases and trims evaluations, drafts, logs and audit metadata under separate thresholds. Source messages survive. |
| `alembic/versions/20261027_17_saved_voices.py`, `20261030_19_voice_audio_validation.py`, `20261030_20_voice_delivery_trace.py` → downgrade | Explicit schema rollback can drop library/send tables, original file pointers, validation fields or audio traces. Files can remain unlinked. No such rollback was executed. |
| `alembic/versions/20261030_21_voice_playback_test.py`, `20261127_62_monara.py` → downgrade | Drops diagnostic variants/tests or empty Monara schema respectively. Monara refuses rollback with jobs, sends or events. Revisions 09, 10, 11 and 13 explicitly refuse destructive downgrade of attachment, referral, send and reply data. |

## 7. Media expiry and removal

- **High.** `monara_service.py` → create sets expiry using the lower of policy retention and the environment cap (both default seven days, cap floored at one). playback returns 410 on expiry or missing bytes. `monara_routes.py` → maintain invokes administrator-only `monara_service.maintain`. It clears expired job MP3, OGG and transcript, marks jobs inactive/expired and skips in-flight uploads/sends. Existing message rows remain. No automatic scheduler was found. Library archive changes active state.
- **Medium.** `saved_voice_service.py` → write_audio unlinks a partial write on failure. `question_uploaded_images.py` → store and `question_payment_followup.py` → store_image remove temporary files during cleanup. Saved voice archival preserves files.
- **Low.** `voice_encoding_experiment.py` → prepare/close and `voice_ffmpeg_owner_test.py` → prepare_exact/prepare/close remove test artifacts on failed preparation or explicit cleanup. These paths do not purge customer audio.
- Meta creative URLs stored on referrals can age independently. Preview retries alternate candidates. Provider URL lifetime and media-object lifetime are separate. Neither can be measured offline from an ID.

## 8. Historical retrieval

`main.whatsapp_conversations` pages the list by offset (default 50, maximum 100), with a shared 1,000-row recent-message preview query. A busy contact can crowd out other previews. Staff default to Mine and require assignment or explicit sharing under `conversation_access.scope`. Check accessible/shared mailboxes, owner, search, lead, payment, unread, AI/human and work filters including resolved, follow-up and the 24-hour reply window.

`main.whatsapp_conversation_detail` applies exact phone equality, no date cutoff and no archive filter. It selects newest first by created_at then ID, default 100 and maximum 200. A known around_message_id can fetch the target with up to 40 on either side. There is no sequential history cursor. Equal times have a tie-breaker. Late timestamps can still sort outside the window.

`static/whatsapp_inbox.js` → openConversation requests the default window, reconciles rows and keeps reply context in memory. Generation checks discard stale responses. List refresh is every seven seconds and selected detail every four seconds while visible. No WebSocket history synchronization was found. Detail uses private no-store. Switching threads, hidden tabs, failed polls or revoked access can change what is visible without database loss.

## 9. Deployment and backups

**High, unverified.** `database.py` and `settings.py` use DATABASE_URL with a relative SQLite fallback. `Procfile` and `nixpacks.toml` describe application startup/build. They do not establish PostgreSQL volume durability, backup schedules, point-in-time recovery, storage lifecycle rules or actual mounts. `docs/saved-voices.md` requires a separate app volume at /data (default /data/saved-voices) and coordinated database and volume backups. `docs/monara-ai-voice.md` describes database audio. No ordinary WhatsApp archive bucket or deployment purge was found.

A process restart loses memory. Replacing a container can lose unmounted files or fallback SQLite. Separate replicas may see different files. Verify deployed revision, database identity, persistent mounts per replica, paths, disk limits, lifecycle policies, backup age, encryption, retention, restore tests and external schedulers with platform owners. A mount instruction is insufficient evidence of a mount.

## 10. Recovery feasibility

First distinguish a hidden row from an absent row using authorized scope and aggregate checks. Intact history may be recoverable through paging or reviewed identity reconciliation. For remote-only media, a retained ID offers a chance only while provider access remains available. If both provider and independent copies are gone, hashes and metadata are insufficient. For local snapshots, reconcile the matching database and volume backup. For deleted rows or purged generated audio, assess authorized pre-loss backups and retention obligations in an isolated restore environment. No restore, resend or retrieval was attempted.

## 11. Recommended Phase 2

1. Prioritize capturing new originals. Atomically queue an idempotent job with message receipt, then download promptly to encrypted private object storage with immutable keys, integrity verification, bounded retries and monitored terminal failures. Preserve IDs and distinguish pending, archived, inaccessible and expired states. Serve authorized range requests with a controlled fallback.
2. Add keyset pagination on (created_at, id), stable scroll position and tests for late arrivals, replies, reassignment and equal timestamps. Introduce stable conversation links through reviewed, collision-aware identity mapping.
3. Approve retention and legal holds before backfill. Inventory recoverable IDs, coordinate database and object backups, test isolated recovery and monitor coverage by age and type. Preserve intentional Monara expiry. No Phase 2 change is included.

## 12. Capacity estimate

Illustrative decimal units only. Daily volume of 1,000 voices at 0.25 MB, 500 images at 0.5 MB, 50 videos at 8 MB and 100 documents at 1 MB yields 1 GB/day or 365 GB/year. Two full copies plus 20% headroom require about 876 GB/year, excluding database rows, indexes, versions, historical import and egress. Replace assumptions with observed counts and byte distributions before budgeting.

## 13. Security and privacy

Limit database access and report distribution. Suppress small cohorts in shared reporting. Never export bodies, names, phone numbers, URLs, tokens, filenames or provider IDs. Existing webhook logging in `main.receive_meta_webhook` includes identifying fields. Restrict logs and redact at source in a separate review. Require scoped playback, audit access, encrypt backups and enforce approved expiration across copies.

## 14. Production verification runbook

Use a private shell with an existing read-only DATABASE_URL on a current-schema replica, preferably off peak. Run from the repository root with project dependencies. Do not print credentials, source application startup or run migrations.

```sh
python -m scripts.validate_whatsapp_archive_readonly
```

The command emits one aggregate JSON object. PostgreSQL uses a repeatable-read read-only transaction, two-second lock timeout, 30-second statement timeout and rollback. SQLite opens an existing file read-only with query_only. Exact aggregates scan tables. No bodies or audio blobs are returned. An incompatible schema, timeout or connection failure produces a generic error and nonzero exit. Verify schema and load before retrying. The zero counters describe this command's application writes and API calls, not global traffic.

Only after independently verifying the correct mounted directory, optionally run on the host with access to that volume.

```sh
ARCHIVE_VERIFIED_VOICE_DIR=/data/saved-voices python -m scripts.validate_whatsapp_archive_readonly
```

- Local checks inspect at most 500 distinct referenced OGG names via lstat without reading bytes. An incorrect existing directory can produce false absences. Missing applies only to the checked path. A regular file does not guarantee valid audio. Original sources, unused library files and special image folders are outside this sample.
- Voice counts use message grain including legacy audio, saved, automated and generated voices. Storage means a linked filename or populated Monara OGG column, including expired bytes awaiting cleanup. It does not prove playback. Attachment counts use child rows and overlap voice counts. Do not sum remote counters. Invalid incoming media without typed attachment metadata can undercount non-audio totals.
- Orphaned messages lack an exact conversation phone match. Orphaned media are attachments without a parent. Investigate normalization and constraints before drawing deletion conclusions. Null means unsupported or unchecked. Possible temporary URLs flag referral CDN host patterns only. No external verification occurs.
- Compare migration revisions with deployed code (reviewed head 20261213_71), Monara policy with the runtime environment cap, oldest dates with onboarding and known backup boundaries, and repeat snapshots for unexpected drops. The cap reflects the shell environment or default. Confirm actual effective settings independently. Escalate discrepancies without changing records.

## Validation notes

The SQLite fixture covers 20,005 messages, a removed conversation, an orphan attachment, temporary URL indicators, local file presence and absence, expired generated audio, privacy and network denial. A separate disposable PostgreSQL 17 run checked aggregate queries and read-only enforcement. Both engines rejected attempted writes to synthetic data.

Two existing tests in `tests/test_whatsapp_reply_context.py` reproduced on unchanged main at UTC+05:30 and passed individually under `TZ=UTC` (scoped product history and Chromium jump across polling). The deliver helper calls timestamp() on naive utcnow(), which interprets it as local time. That places the simulated reply 5½ hours early, behind 230 newer fixture rows. This demonstrates the effect of the history window. It does not establish that production provider timestamps have the same defect. No existing tests or application behavior were changed.
