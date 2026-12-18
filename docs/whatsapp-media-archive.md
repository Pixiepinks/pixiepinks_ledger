# Permanent WhatsApp media archive

Phase 2 builds on main `8f007b0` and the [Phase 1 audit](whatsapp-conversation-media-retention-audit.md). This is an operator runbook. No bucket, credentials, production flags, records or schedules were changed during development.

## Design and boundaries

The existing application uses SQLAlchemy transactions, Alembic, a Railway web process, specialized workers, a private saved-voice volume, Monara database blobs and Meta downloads. No general-purpose durable media queue or object adapter was found. The archive uses the same database as a transactional queue and a separate worker process. It has no Redis dependency. `media_archive_storage.PrivateS3` isolates boto3 behind put/read operations. The selected provider determines privacy checks, encryption and overwrite protection.

1. `models.py` registers SQLAlchemy insert listeners for WhatsApp messages and attachments. Enabled sources enqueue a row on the same connection before commit. Webhook retries use the existing unique processed receipt. The unique message/media pair collapses the duplicate representation of inbound audio. A rollback removes the work item too. A database outage can still prevent ingestion. A provider or S3 outage cannot block webhook registration.
2. Inbound audio, images, stickers, videos and documents including payment slips use the existing bounded WhatsApp downloader. It resolves fresh metadata from an ID on each download attempt, permits trusted HTTPS hosts, disallows redirects and checks size, MIME and signatures. CDN expiry triggers retries. Only three consecutive metadata 404/410 responses produce PROVIDER_UNAVAILABLE. That state is eligible for later human review and does not establish permanent loss.
3. For confirmed outbound recordings, saved and automated voice, sent Monara, uploaded attachments, bank/automation images and courier slips, the exact payload used for sending is staged in the transaction. The original here means the media as delivered to WhatsApp, including existing normalization or optimization. Pre-send browser captures, unsent previews, external catalogue links and advertisement creatives are outside this archive. The normal playback metadata, provider IDs, local references and customer associations stay intact.
4. `media_archive.py` claims a due job using PostgreSQL row locking with SKIP LOCKED and a conditional update. Each claim has a random fencing token and five-minute lease. External calls run outside the database transaction. A restart recovers expired leases. A stale worker cannot finalize a newer claim. Seven attempts use delays of 30, 60, 120, 240, 480 and 960 seconds. Terminal failures retain the provider ID and any staged bytes. A persistent error needs review, never a blind WhatsApp resend.
5. The worker validates at most 16 MiB, calculates SHA-256 and commits digest, MIME, length and staged bytes before writing. AWS uses conditional creation at a stable key. Railway uses one-use encrypted candidate objects. Both require full verified readback before ARCHIVED and clearing temporary staging.
6. Authenticated CRM endpoints enforce current conversation scope, message and attachment ownership and additional courier, saved voice and Monara permissions before returning media. With playback enabled, verified bytes are preferred, followed by existing local data and fresh provider download. Inaccessible media produces a controlled error. The app proxies SDK-signed reads and preserves ranges, private response headers and forced document download. No signed URL is delivered to the inbox or stored in the database. The AWS adapter's optional internal signed GET expires in 60 seconds. No new public routes, UI or PWA assets are required.

The archive's coverage unit is a distinct (message ID, provider media ID) pair. It does not collapse legitimate sends to different conversations. Multiple jobs may therefore intentionally contain identical bytes. A label, hash, reference or ARCHIVED timestamp alone is insufficient evidence that an object remains readable today.

## Monara

The supplied policy of 25 days and cap of seven yield **seven days** for new working jobs. The existing lower-of-policy-and-cap rule still controls temporary generation, preview and reuse. No setting is silently raised. A sent OGG has its own permanent archive lifecycle. The administrator's maintenance action holds sent jobs (including pre-migration sends) until every sent association has a verified matching checksum. In-flight and uncertain sends are held. Unsent working files can expire as before. Library reuse across recipients requires verification for every send. Archived objects are never a cleanup target.

The hold protects sent data even with capture disabled. This may increase database usage and eventually reach the existing Monara storage ceiling. Monitor that ceiling before rollout. When archive playback is enabled a retained sent OGG can provide inbox playback after its preview expires. Temporary generation remains subject to its original expiry. Working-file removal after verification will affect older app versions relying only on database blobs. Suspend manual maintenance through acceptance and rollback testing.

## Railway deployment gates

**Current state** — The owner reports an existing production bucket and five web variables. Authentication, anonymous denial, encryption-key provisioning, conditional PUT and real file operations remain unverified. No changes to production are part of this PR. Obtain approval for each operational change, including the smoke write. Retain all six flags off during validation.

[Railway's bucket guide](https://docs.railway.com/storage-buckets) describes private buckets, virtual hosting and S3 credentials. The live documentation URL returned HTTP 403 in the development environment. The [March 2026 documentation snapshot](https://github.com/DC-AAIA/railwayapp-docs/blob/b61263452f32433ffdf7653d8dc4cf8069cd9e9a/content/docs/storage-buckets.md) and the owner's configuration informed this implementation. Recheck the current Credentials panel before rollout. The older example host in the snapshot is not used here. Railway lacks AWS SSE controls, object versioning and object locks. Do not assume lifecycle rules, AWS bucket-policy APIs or conditional PUT support. Simulated requests verify SDK construction and application behavior only.

### Configuration and credentials

In **Pixiepink Accounting System → production**, use the existing **pixiepinks-media** bucket in Singapore. Do not create another bucket or change volumes. The CRM service remains **pixiepinks_ledger**. On the new worker use the Railway reference picker for the following values. Keep the existing web settings until an authorized role change.

| Name | Worker reference or value | CRM web |
|---|---|---|
| WHATSAPP_MEDIA_S3_ENDPOINT_URL | ${{pixiepinks-media.ENDPOINT}} | Same, exactly https://t3.storageapi.dev |
| WHATSAPP_MEDIA_S3_BUCKET_NAME | ${{pixiepinks-media.BUCKET}} | Same globally unique API bucket name, never the display name or RAILWAY_BUCKET_NAME |
| WHATSAPP_MEDIA_S3_REGION | ${{pixiepinks-media.REGION}} | Same, signing region auto |
| WHATSAPP_MEDIA_S3_ACCESS_KEY_ID | ${{pixiepinks-media.ACCESS_KEY_ID}} | Select the bucket's read-only access key ID |
| WHATSAPP_MEDIA_S3_SECRET_ACCESS_KEY | ${{pixiepinks-media.SECRET_ACCESS_KEY}} | Select its matching read-only secret |
| WHATSAPP_MEDIA_S3_PROVIDER | railway | railway |
| WHATSAPP_MEDIA_S3_KEY_ID | v1 | Same active identifier |
| WHATSAPP_MEDIA_S3_KEYS | Secret-managed JSON keyring | Same keyring via protected secret reference |

Confirm the worker pair is read/write. Use the bucket's **Read Only** pair for web by reference or sealed secrets if the UI cannot reference it directly. Never substitute the read/write pair as a fallback. The first five names already exist on web. The final three are **required additions** to both services. Bucket references above use the documented field names. Verify the actual generated references in Railway. There is no automatic way to prove that an authenticated key lacks write permission using a read-only request. Review credential type in the console. A read/write credential may also permit deletion, so isolate worker access and do not grant staff console or shell access. There is no customer delete API in the CRM.

The provider defaults to strict AWS. Only explicit railway selects the pinned TLS endpoint, auto signing and virtual-hosted addressing. Unknown providers fail. If any current storage field is populated the current five must be complete. Otherwise the complete legacy group MEDIA_ARCHIVE_ENDPOINT, MEDIA_ARCHIVE_BUCKET, MEDIA_ARCHIVE_REGION, MEDIA_ARCHIVE_ACCESS_KEY, MEDIA_ARCHIVE_SECRET_KEY is used. Only legacy AWS may omit its endpoint. Two populated groups must match exactly. Partial or conflicting groups block storage initialization. AWS still requires all four public access blocks, If-None-Match and encrypted response metadata. Do not point a running archive at a different bucket without a verified migration plan.

### Encryption and recovery

Use a secure offline workstation and an approved secret manager. Generate one fresh 32-byte random key using a CSPRNG. For example, the following writes JSON directly to a new locked local file on an encrypted filesystem. Never run this in build logs or commit the file.

```sh
umask 077
python - <<'PY'
import base64, json, secrets
with open("archive-keyring.private", "x") as f:
    json.dump({"v1": base64.b64encode(secrets.token_bytes(32)).decode("ascii")}, f)
PY
```

Import the file into a protected shared secret as WHATSAPP_MEDIA_S3_KEYS. Escrow an independently encrypted backup under dual control outside Railway and outside the bucket. Verify restore before accepting data, then securely dispose of the temporary copy. Never reuse a key ID for different bytes. Use a short opaque ID (1–32 ASCII letters, digits, underscores or hyphens). To rotate, add a fresh v2 entry alongside v1 on **all readers and workers**, verify both deployments, switch the active ID on writers, then readers. Retain old keys while any object or backup still references them. Roll back by retaining both IDs. Loss of the keyring can make data permanently unreadable.

Railway objects are application-encrypted by cryptography AESGCM with 256-bit keys. Each encryption uses a fresh 96-bit random nonce. The envelope contains WAM1, one byte of ID length, the ID, nonce, ciphertext and 16-byte authentication tag. The header and full opaque object key are authenticated as associated data. Missing keys, incorrect tags or a different object key fail closed. Restore objects under the same names. The worker decrypts the complete readback and compares the original length and SHA-256 before publishing. The CRM does the same before slicing ranges. No direct presigned Railway playback is allowed. PostgreSQL staging and Monara working data remain sensitive plaintext at the application layer. Require encrypted database storage, private TLS, encrypted WAL and backup protection. No encryption metadata migration is needed.

### Verification commands

From the repository root, with the project dependencies installed, run these **read-only** checks in each approved service environment. Before deployment use an isolated staging environment.

```sh
python -m scripts.validate_media_storage
python -m scripts.validate_whatsapp_archive_readonly
```

The first command validates configuration locally, with a read-only revision lookup when DATABASE_URL is supplied. It never contacts storage or Meta. The second reads aggregate database coverage only. An unknown revision, incomplete configuration or false worker readiness must be resolved before starting the worker. The readiness flag describes configured prerequisites, not live credentials, access grants or queue health. Authentication is null until checked. API counts exclude database reads.

After approval, run the opt-in read-only connectivity test on **both** identities.

```sh
python -m scripts.validate_media_storage --connect
```

The Railway check makes a signed one-entry listing under a random diagnostic prefix and an unsigned listing that must return 401 or 403. No names are output. AWS uses its existing public-access-block check. A denied listing may indicate insufficient permissions. Do not widen grants to suppress a failure. Check the credential type and provider compatibility first.

Only after separate owner authorization, run the following with the **worker** identity, first in staging. A write without cleanup leaves the encrypted synthetic object for audited reconciliation.

```sh
python -m scripts.validate_media_storage --smoke --authorize-write
```

To authorize deletion of only the new diagnostic object in the same invocation, use this alternative.

```sh
python -m scripts.validate_media_storage --smoke --authorize-write --authorize-cleanup
```

The test writes encrypted random bytes under a fresh wa-diagnostics/ UUID, checks HEAD metadata, full read and plaintext integrity, verifies unsigned GET denial, and probes If-None-Match on that exact synthetic key. A 412 and unchanged data report rejected_existing. Unsupported, ignored or ambiguous conditions return a nonzero result for review. Cleanup never lists or deletes a previous run's objects. Never run a write test with CRM credentials. Keep production disabled until authentication, actual object privacy and overwrite safety have been reviewed. If conditional PUT is unsupported, require separate approval after a two-worker staging test of the candidate strategy, including forced restart, lost acknowledgment and verification that the first object remains unchanged. Do not weaken a failure into an unconditional retry on the same key.

### One-use objects and reconciliation

Railway writes always use a new cryptographically random UUID per attempt. The worker saves the candidate under its current transaction lease, then issues a single PUT with automatic SDK retries disabled. It never PUTs to an old candidate after a HEAD or GET. The previous object can be adopted after full authenticated recovery. Only the current lease can commit ARCHIVED and only ARCHIVED rows are served from the bucket. Losing a race may strand ciphertext, never overwrite the winner. This is an application guarantee, not provider-enforced WORM protection against a compromised writer.

An authorized operator should reconcile a private bucket inventory against all object_key values including processing and failed jobs, incident holds, backups and active leases. Quarantine unmatched candidates for review after workers drain. Do not delete automatically. Recheck ownership and references before a separately approved compliance action. Keep a separate immutable encrypted backup outside the bucket, plus coordinated PostgreSQL and saved-voice volume backups. Test restoring ciphertext under identical keys with an escrowed keyring and validate aggregate hashes privately.

### Continuous service creation and migration

1. After approval take recovery snapshots. In staging first, install requirements and apply `alembic upgrade 20261214_72` **once** from 20261213_71 through the designated migration owner. Coordinate the existing CRM startup upgrader so only one process runs the transition. Confirm the revision with the diagnostic. The additive archive table and no-op downgrade are unchanged. Do not stamp production. Never add Alembic to the worker start, build or pre-deploy commands.
2. Deploy the reviewed CRM build with all archive flags disabled. In Railway select the existing project and production environment, then **New → GitHub Repo → Pixiepinks/pixiepinks_ledger**. Keep deployment paused during setup. Name the separate service **pixiepinks-media-archive-worker**. Use the same approved commit as web. For staging use feature/wa-media-archive. For production select main only after approved merge and confirm both revision IDs. Use repository root and set the worker's config path to **/railway-media-archive.toml**. Do not change the web or AI learning service config.
3. Start command is `python -m media_archive`. Use a continuous process with no cron, public domain, volume, HTTP health check or pre-deploy migration. The TOML selects ON_FAILURE with 10 retries. Start with one replica, 1 vCPU and 1 GiB memory as a planning estimate. Load-test before scaling. Monitor CPU, RSS, network bandwidth, DB connections, staging growth and WAL. Each worker processes one object at a time with bounded in-memory buffers.
4. Map DATABASE_URL to the same private PostgreSQL reference used by pixiepinks_ledger. Use Railway's reference picker or `${{pixiepinks_ledger.DATABASE_URL}}` if available. Never use the SQLite fallback. Map META_WHATSAPP_ACCESS_TOKEN and META_GRAPH_API_VERSION to their existing CRM secret/config references. The worker only downloads media. It needs no sending or Shopify credentials. Add the eight storage variables above, with read/write credentials only here. Run the preflight commands via an authorized one-off shell, without starting the continuous process while all flags are off.
5. Observe Railway process state, restarts, worker iteration errors and aggregate queue counts. Alert on a stopped service, restart exhaustion, pending work without completions for ten minutes, repeated five-minute lease expiry, FAILED or PROVIDER_UNAVAILABLE increases and storage limits. Confirm progress with approved canaries. No HTTP health endpoint is installed. Restarting resumes due work via leases and exponential backoff. Workers never perform live sends.

### Flags

All six booleans default to false. Set them in the target service environment and restart that service to apply.

| Variable | Effect |
|---|---|
| WHATSAPP_MEDIA_ARCHIVE_ENABLED | Master gate for capture, processing and archive playback |
| WHATSAPP_MEDIA_ARCHIVE_INCOMING_ENABLED | Capture and process new inbound attachments and voice |
| WHATSAPP_MEDIA_ARCHIVE_OUTGOING_ENABLED | Capture and process confirmed non-Monara sends |
| WHATSAPP_MEDIA_ARCHIVE_MONARA_ENABLED | Independent source gate for sent Monara OGG |
| WHATSAPP_MEDIA_ARCHIVE_PLAYBACK_ENABLED | Prefer verified archive reads and enable expanded fallback |
| WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED | Reserved and inert. Keep false throughout Phase 2 |

Start with every gate off. Verify schema and baseline. First enable master and incoming on the worker, deploy it and confirm liveness, then enable the same web flags. Add outgoing and then Monara, worker first at each step. Wait for verified test objects at each stage. Enable web playback last. The master gate must be on for each active service. Monara protection and approved privacy restrictions survive flag rollback. Existing pre-activation history remains untouched.

### Controlled acceptance

After approval, use a consenting test customer and assigned staff in a controlled conversation. Receive one short voice message, one payment-like synthetic document and an image. Confirm prompt receipt, single archive job per asset, stored size/checksum and unchanged conversation ownership. Test a staff recording and a generated voice. Confirm playback and seeking from a second authorized session on desktop and Android PWA after a worker restart. Verify an unrelated account is denied, including direct route access. Simulate provider failure and temporary expiry only in staging. Never alter production credentials or delete a real recording to prove recovery. Record only aggregate evidence and change-ticket references.

## Read-only assessment and historical planning

Run `python -m scripts.validate_whatsapp_archive_readonly` on an authorized replica. It does not contact S3 or Meta. On revision 71 eligible pairs are classified as LEGACY_UNVERIFIED. On revision 72 the report separates PENDING, PROCESSING, RETRY_SCHEDULED, FAILED, PROVIDER_UNAVAILABLE, ARCHIVED and unmatched legacy pairs. Percentages use archive metadata. Restricted rows are reported separately. The independent check count remains zero. Flags and storage configuration describe the invoking process environment. Optional local checks and limitations are documented in the Phase 1 audit.

The supplied baseline contains 2,136 conversations and 39,604 messages (9,775 incoming and 29,829 outgoing). There were 2,898 voices with IDs, 943 inbound, 1,574 with references and 1,324 without. There were 406 expired generated recordings. The 1,654 attachments include 688 images, 13 videos and 12 documents. There were 1,565 unverified remote attachment references, 2,321 possible temporary creative URLs and zero detected orphans. These categories overlap. Recompute eligible pairs before estimating coverage or cost.

For Phase 4, prioritize the newest remote-only voices among the 1,324 because access may change. Assess the 406 expired Monara entries separately for retained OGG blobs, matching send records, backup evidence and provider eligibility. Reconcile overlaps before authorizing downloads. Check referenced files and hashes privately. Quarantine conflicts. A future reviewed importer can reuse enqueue, validation, stable keys, conditional PUT and independent readback after checking existing identities, restrictions, authorization and rate limits. No historical enqueue, restoration, provider probing or bulk recovery runs here.

## Incident response, privacy and rollback

- Disable playback first if reads fail. Leave healthy capture and workers running if appropriate. To pause writes, disable web capture and stop workers after active leases drain. Preserve staged data, object keys, credentials for recovery and all backups. Disable affected sources if temporary storage approaches capacity. Review failure classes, provider permissions and bucket policy before resuming. No automatic requeue of terminal failures.
- Prefer flag rollback. Retain the migration and bucket when reverting code. Downgrade intentionally preserves the table. Old builds cannot serve archive-only copies, enforce archive restrictions or protect unverified Monara sends. Before any code rollback, suspend maintenance and block affected routes at the gateway until controls are restored. Do not remove files, clear IDs or roll back data to match an older binary.
- Restore database, objects and the saved-voice volume into an isolated environment using coordinated recovery points. Verify mappings and SHA-256, reconcile outstanding staging and object versions before resuming workers. Railway has no native object version history. Require independent encrypted backups and restore drills.
- **Authorized erasure only.** A privacy officer must verify identity, scope, retention law and legal holds, then obtain a second approval with an opaque UUID ticket. Freeze workers and drain requests. An audited DBA restricts the exact approved archive row by setting restricted_at and compliance_ticket, clearing staged bytes and lease and setting status FAILED, failure PRIVACY_RESTRICTED and due_at null in a reviewed transaction. Verify the expected row count before commit. The worker excludes restricted rows and CRM retrieval denies both the archive and fallback for that pair even when flags are off. A separate narrowly scoped compliance principal removes only approved objects and replicas, with provider audit evidence. Reconcile source files, other lawful copies and backup suppression with their owners before closing the ticket. Keep the restriction through restore. Never grant deletion to ordinary staff or the application. No unrestricted delete endpoint or automatic expiry is installed.

## Limits

This implementation covers existing WhatsApp media IDs and local sent payloads. Malformed messages without identifiers, external product image URLs and referral previews have no new recovery path. Unsupported formats and oversized inputs fail safely and need review. Signature checks do not detect malware. Production storage, credentials, permissions, backup quality, device playback and real recovery remain independently unverified. Pagination and identity reconciliation are deferred.
