# WhatsApp conversation history

## Retrieval audit at 57b5743

The inbox list paginates conversations separately. Opening a conversation fetched the newest 100 messages by default, clamped to 1–200. The detail handler sorted by descending creation time and ID, then serialized oldest first. Only a quoted reply could request an older location, with up to 40 messages on either side. The browser combined that separate context with the live tail, leaving gaps. There was no way to walk earlier pages in sequence.

The visible chat polls every four seconds and the list every seven seconds. Visibility changes trigger refreshes. This flow has no WebSocket subscription. The existing **History** action reads work status transitions from the work-history endpoint, including actor and reason. It stays separate from message navigation.

Before Phase 3, messages matched the conversation's stored phone number exactly. Existing phone normalization strips formatting and converts a local ten-digit number starting in zero to a 94 prefix. With mapping off, history does no additional alias matching, identity merging or customer reassignment. Differently stored legacy numbers remain separate.

The original single-column indexes and the work-turn index on phone, direction, creation time and ID do not directly provide ordered seeks across both directions for a phone.

## Reading and finding messages

* Scroll up or use **Load older messages**. The browser adds 75 at a time and keeps up to 300 contiguous messages. It preserves the first visible bubble's offset on prepend. At the cap, the opposite end is discarded and can be fetched again. A failed page has a retry control.
* While reading older messages the latest poll stays separate (up to 100 messages). **New messages** or **Jump to latest** returns to that snapshot. Switching chats resets requests, results and cursors.
* **Search · Media · Date** searches this conversation, including text in either direction, recorded Monara text in the message body, captions, filenames, product and variant titles and SKU. Voice, image, video and document filters also work without text. Results represent messages, so several matching files on one message yield one result. Opening a result or quoted reply focuses the message in context.
* Choose a Colombo date to focus its first message. The server converts consecutive local midnights to naive UTC and excludes the upper bound. An empty day leaves the chat in place.
* The Android PWA uses the same controls below the header. The existing mobile menu and push service worker remain unchanged. The worker does not cache chat responses.

## API and access

Both GET handlers use the existing active session, staff and path guards plus conversation visibility checks on every request. Administrator, assignment and explicit sharing rules still apply. Responses are private and no-store. A signed cursor is scoped to one conversation and conveys no access rights.

Under `/crm/whatsapp/api/conversations/{id}`, use at most one of `before`, `after`, `around_message_id` and `on_date` (YYYY-MM-DD). Default and sequential requests retain the existing 100 default and 200 maximum. Context requests return at most 81 messages. When pagination is enabled the response includes per-message cursors and a `history` object with direction flags and boundary cursors where available. Strict comparisons on (created_at, id) tolerate timestamp ties, deleted boundary rows and new arrivals at the tail. A missing target returns 404. An empty day returns `date_empty`.

The `/history-search` suffix accepts a percent-encoded `X-History-Query` header to keep text out of URLs, optional `media` (audio, image, video, document), `before` and `limit` (25 default, 50 maximum). The UI debounces typing for 300 ms. Search accepts up to 120 characters and escapes SQL wildcards. Literal substring matching can scan the selected conversation, especially for rare terms. Case handling follows the database. No transcription or external search service runs.

## Storage and rollout

Keep `WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED=false`. Navigation uses existing rows and metadata. The authenticated media handlers retain verified private archive reads first, local references and existing permitted fallbacks. An unavailable file leaves the message visible. No recovery job, media copy, change to capture flags or historical rewrite is part of this change.

### Initial configuration

Deploy the CRM with all five history flags disabled. No new Railway service, bucket or worker is required. Keep the existing archive variables, encryption keys, permissions and dedicated worker unchanged.

```dotenv
WHATSAPP_HISTORY_PAGINATION_ENABLED=false
WHATSAPP_HISTORY_SEARCH_ENABLED=false
WHATSAPP_HISTORY_DATE_NAVIGATION_ENABLED=false
WHATSAPP_HISTORY_MEDIA_FILTER_ENABLED=false
WHATSAPP_HISTORY_IDENTITY_MAPPING_ENABLED=false
```

Run the diagnostic in the intended service environment before and after the release.

```sh
python scripts/validate_whatsapp_history_readonly.py
```

It requires an existing SQLite file or PostgreSQL database. It enforces query-only SQLite or a read-only repeatable-read PostgreSQL transaction, then rolls back. It imports no application startup code and makes no provider requests. The two zero counters describe this fixed set of read operations, not system-wide activity. Output contains aggregate counts and boolean flags. Exact stored phone matches define the thread sizes even when mapping is on. Unmatched messages and conflicting normalized keys are review signals. A media ID or attachment record does not establish file availability. Never publish raw database output or credentials.

### Index and release

1. Confirm the current revision is `20261214_72`. Schedule a quiet release window. The standard PostgreSQL index build takes a SHARE lock that permits reads and blocks writes until commit. The single transactional migration keeps failure and rollback simple for the reported volume. Check traffic and long transactions before starting.
2. If a write pause is unacceptable, a database administrator can prebuild the identical index outside a transaction using `CREATE INDEX CONCURRENTLY ix_wam_history ON whatsapp_conversation_messages (phone_number, created_at, id)`. This takes extra scans and may leave an invalid index after failure. Inspect the definition, validity and readiness before proceeding. Stop on a mismatch or invalid index. The migration skips an existing index by name.
3. Run `alembic upgrade 20261215_73` once through the normal migration process. Verify revision 73 and `pagination_index_ready=true` with the diagnostic. Deploy the matching backend, templates and assets together. Verify default latest-100 behavior, quote jumps, composer and chat permissions. The archive worker uses the same tables as before. Its storage readiness check accepts revisions 72 and 73. Verify existing worker health and archive-first playback using already available media.
4. Change only the desired CRM setting to `true`, restart the CRM and reload clients between stages. Check each step with an assigned user and a restricted account. Stop if access checks fail.

| Suggested order | Independent control | Acceptance check |
| --- | --- | --- |
| 1 | `WHATSAPP_HISTORY_PAGINATION_ENABLED` | Scroll both ways, check loaded / total and jump back to the live tail. |
| 2 | `WHATSAPP_HISTORY_SEARCH_ENABLED` | Find English, Sinhala and Tamil text and open a result. |
| 3 | `WHATSAPP_HISTORY_DATE_NAVIGATION_ENABLED` | Test both sides of Colombo midnight and an empty date. |
| 4 | `WHATSAPP_HISTORY_MEDIA_FILTER_ENABLED` | Check voice, images, videos and documents. A generic ID alone cannot qualify as voice. |
| 5 | `WHATSAPP_HISTORY_IDENTITY_MAPPING_ENABLED` | Leave off until administrators have reviewed ambiguity counts, verified authorization and measured overhead. |

Search, date and media can each open bounded context with pagination off. The toolbar exposes only enabled controls. Text plus media requires both flags. Sequential chat pages require pagination. The client asks for `include_total=true` on opening a paginated chat. Subsequent polls infer additions from an overlapping tail and hide the total if continuity is lost. Reopen for a fresh count after deletions or late inserts.

### Identity safeguards

Mapping is read-only. The same visibility guard runs before history lookup. A matching message variant must have no conversation of its own. Multiple conversations on one normalized key, conflicting customer phone fields or multiple customers on the key force exact lookup. Operators can investigate aggregate conflicts in the existing restricted customer and conversation tools. No administrator override merges records. The lookup accepts local Sri Lankan numbers and possible international numbers with punctuation, plus or 00 prefixes. Short unprefixed international numbers and malformed values remain separate. Phone equivalence cannot establish ownership after number recycling.

Only history and its authorized media reads use aliases. An alias-only message cannot be used as an outbound quote. Customer, opportunity, ownership, consent, order and send identities stay unchanged. The optional resolver scans stored conversation and customer identifiers and distinct message phones to avoid stale permission decisions. Benchmark it on representative staging data before enabling it. The default path skips these scans.

### Rollback

Set the affected flags to false, restart CRM instances and reload clients. Turning all five off restores the original latest view and quoted-reply behavior. Leave the additive index at revision 73 in place for a feature rollback. If reverting application binaries, check any older deployment scripts that pin revision 72 before restarting. A database downgrade is unnecessary for application compatibility. Only if explicitly removing the index during a separate maintenance window, use `alembic downgrade 20261214_72`. This drops only the index. Leave archive capture, worker and playback settings intact and backfill disabled.

### Verification

The synthetic PostgreSQL 17 exercise upgraded 72 to 73 across 501 conversations and 100,000 messages, then downgraded with the same row count. The older-page plan used a backward scan on `ix_wam_history`. A write attempt inside the diagnostic transaction failed with SQLSTATE 25006. The table shows 11 warm calls per operation on the 50,000-message thread with mapping off, measured at the Python query layer under concurrent test load. These timings exclude HTTP, media and browser work.

| Operation | Median ms | Maximum ms |
| --- | ---: | ---: |
| Latest 100 | 3.92 | 40.33 |
| Previous 100 | 9.81 | 38.42 |
| Date context | 13.90 | 60.84 |
| Total count | 27.39 | 60.77 |
| Tamil substring search | 93.33 | 129.78 |

Use an isolated test database and run `TZ=UTC python -m pytest tests/test_conversation_history.py tests/test_conversation_history_browser.py tests/test_history_readiness.py tests/test_whatsapp_reply_context.py`. Chromium screenshots use synthetic messages. Physical Android PWA acceptance remains unverified.

[Desktop search](history-screenshots/desktop.png) · [Mobile media and date navigation](history-screenshots/mobile.png)
