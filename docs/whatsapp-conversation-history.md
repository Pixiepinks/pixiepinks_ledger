# WhatsApp conversation history

## Retrieval audit at 57b5743

The inbox list paginates conversations separately. Opening a conversation fetched the newest 100 messages by default, clamped to 1–200. The detail handler sorted by descending creation time and ID, then serialized oldest first. Only a quoted reply could request an older location, with up to 40 messages on either side. The browser combined that separate context with the live tail, leaving gaps. There was no way to walk earlier pages in sequence.

The visible chat polls every four seconds and the list every seven seconds. Visibility changes trigger refreshes. This flow has no WebSocket subscription. The existing **History** action reads work status transitions from the work-history endpoint, including actor and reason. It stays separate from message navigation.

Messages match the conversation's stored phone number exactly. Existing phone normalization strips formatting and converts a local ten-digit number starting in zero to a 94 prefix. History does no additional alias matching, identity merging or customer reassignment. Differently stored legacy numbers remain separate.

The original single-column indexes and the work-turn index on phone, direction, creation time and ID do not directly provide ordered seeks across both directions for a phone.

## Reading and finding messages

* Scroll up or use **Load older messages**. The browser adds 75 at a time and keeps up to 300 contiguous messages. It preserves the first visible bubble's offset on prepend. At the cap, the opposite end is discarded and can be fetched again. A failed page has a retry control.
* While reading older messages the latest poll stays separate (up to 100 messages). **New messages** or **Jump to latest** returns to that snapshot. Switching chats resets requests, results and cursors.
* **Search & media** searches this conversation, including text in either direction, recorded Monara text in the message body, captions, filenames, product and variant titles and SKU. Voice, image, video and document filters also work without text. Results represent messages, so several matching files on one message yield one result. Opening a result or quoted reply focuses the message in context.
* Choose a Colombo date to focus its first message. The server converts consecutive local midnights to naive UTC and excludes the upper bound. An empty day leaves the chat in place.
* The Android PWA uses the same controls below the header. The existing mobile menu and push service worker remain unchanged. The worker does not cache chat responses.

## API and access

Both GET handlers use the existing active session, staff and path guards plus conversation visibility checks on every request. Administrator, assignment and explicit sharing rules still apply. Responses are private and no-store. A signed cursor is scoped to one conversation and conveys no access rights.

Under `/crm/whatsapp/api/conversations/{id}`, use at most one of `before`, `after`, `around_message_id` and `on_date` (YYYY-MM-DD). Default and sequential requests retain the existing 100 default and 200 maximum. Context requests return at most 81 messages. The response includes per-message cursors and a `history` object with direction flags and boundary cursors where available. Strict comparisons on (created_at, id) tolerate timestamp ties, deleted boundary rows and new arrivals at the tail. A missing target returns 404. An empty day returns `date_empty`.

The `/history-search` suffix accepts a percent-encoded `X-History-Query` header to keep text out of URLs, optional `media` (audio, image, video, document), `before` and `limit` (25 default, 50 maximum). The UI debounces typing for 300 ms. Search accepts up to 120 characters and escapes SQL wildcards. Literal substring matching can scan the selected conversation, especially for rare terms. Case handling follows the database. No transcription or external search service runs.

## Storage and rollout

Keep `WHATSAPP_MEDIA_ARCHIVE_BACKFILL_ENABLED=false`. Navigation uses existing rows and metadata. The authenticated media handlers retain verified private archive reads first, local references and existing permitted fallbacks. An unavailable file leaves the message visible. No recovery job, media copy, change to capture flags or historical rewrite is part of this change.

Apply Alembic revision `20261215_73` from `20261214_72` in a planned release window. The regular index build may briefly block writes. It adds only `ix_wam_history` on (phone_number, created_at, id). Deploy matching templates and scripts together. Verify a long authorized thread, a restricted account, a Colombo midnight boundary and playback of an already available attachment. Roll back the app and downgrade to `20261214_72` to remove only this index.

The focused API and Chromium tests are in `tests/test_conversation_history.py` and `tests/test_conversation_history_browser.py`. Use an isolated test database. A mobile Chromium viewport simulates layout and does not verify an installed Android PWA.
