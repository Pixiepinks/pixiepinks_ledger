# Monara saved-voice quick send and search

## Staff workflow

1. Open the intended WhatsApp conversation → Monara AI Voice.
2. Saved voices are now shown first. Type a title, category or words from the message into **Search saved voices**. Results update automatically after a short typing pause; Search library also refreshes immediately. Clear restores the unfiltered library.
3. Choose **Use approved audio — no new generation**. The selected title, recipient name/number, player, approval checkbox and Send button appear together in a persistent bottom panel.
4. Listen to the audio, check the displayed recipient, tick approval and choose **Send approved audio**. No return scroll to the top is needed. Status appears beside the send controls.

Selecting or searching never generates or sends audio. Approval is explicit and resets whenever another saved voice is chosen, including reselecting the same voice. A fresh authorized job response with the audio checksum is required before enabling send. Existing server permissions, assignment checks, message-window restrictions, send gates, idempotency, uncertain-outcome protection and per-conversation send records remain unchanged. Failed/uncertain sends must be checked using the original request rather than blindly repeated.

**Create new voice** remains available through its navigation link. Generation and regeneration still require explicit actions. Sharing a newly generated voice is under **Save this preview to the shared library**, separate from sending approval.

## Implementation

- `templates/monara.html`: library-first organization, prominent live search, compact sharing details, one shared fixed review/send panel. Existing control IDs and send endpoint are preserved.
- `static/monara.js`: debounced search with stale-response protection, search counts/empty/error states, selected-title/recipient/status display, current-job response guard, approval reset, panel alignment with the CRM content column.
- `static/monara.css`: responsive panel, touch targets, search toolbar and enough bottom space to keep the last page content reachable.
- `monara_routes.py`: includes the already-authorized conversation phone number in the existing private/no-store context response, so the recipient is visible at approval time. Existing visibility authorization is unchanged.
- Browser regressions use only synthetic audio, mocked generation and mocked WhatsApp upload/send. No customer contents, tokens or production data are used.

No database migration, dependency, Railway variable or provider-setting change is required. No new generation, upload or send API is introduced.

## Deployment and rollback

After separate PR review and deployment approval, deploy the reviewed commit through the existing release process. The template versions the changed JavaScript/CSS assets to avoid stale caching. Refresh the Inbox, reopen Monara and perform the acceptance below. Do not change feature gates or run production migrations for this UI change.

Rollback is a code revert of this feature commit and normal redeployment. There is no schema or data rollback. Preserve existing generated audio, library entries and send audit/history. Never replay a prior send as part of rollback. No merge, deployment or production mutation was performed during implementation.

## Manual desktop and Android acceptance

- Check library-first layout inside the Inbox modal and on the standalone Monara page. Search by title, category and Sinhala/English message words; clear filters and load more results.
- Choose an existing voice near the bottom of a long library. Without returning to the page top, verify selected title, recipient number, preview player, approval and Send are accessible. Verify on an actual Android device, including its on-screen keyboard.
- Listen, approve and send only to a separately approved recipient. Confirm one message and correct audio; provider acceptance and recipient delivery are separate observations.
- Choose a different voice and verify approval resets. Searching must not change the chosen voice or silently approve it. Rapid searches must retain the latest result.
- Verify sent, failed and uncertain statuses remain visible in the panel and successful/uncertain sends cannot be replayed by double-click or reselecting audio. Check original intent status when uncertain.
- Generate a synthetic preview in staging, edit it, save/share it explicitly, and verify the normal generation workflow and admin settings remain available.

Screenshots under `images/monara-quick-send` are synthetic Chromium desktop/tablet/Android-size captures. Physical Android/keyboard testing and live recipient delivery remain manual acceptance, not claimed by these tests.

## Automated verification

The complete Monara service, SDK/build, encoding/format, diagnostics, PostgreSQL migration/concurrency, existing generation/Inbox browser and WhatsApp quick-message suites passed 143 cases with no failures or skips. The final compact-layout browser rerun is recorded separately in `monara-quick-send-results.json`; duplicate cases are not counted twice. All generation/upload/send adapters were synthetic or mocked. Existing deprecation warnings remain unrelated to this change.

Reproduce with a disposable local database and the installed isolated SDK interpreter:

```sh
MONARA_TTS_PYTHON=/workspace/.venvs/monara-sdk/bin/python \
TEST_POSTGRESQL_URL=postgresql://agent@127.0.0.1:55429/pixiepinks_test \
python -m pytest tests/test_monara.py tests/test_monara_browser.py tests/test_monara_quick_send.py tests/test_monara_diagnostics.py tests/test_monara_formats.py tests/test_monara_build_config.py tests/test_whatsapp_quick_messages.py -q
node --check static/monara.js
```

The existing browser test was adjusted to explicitly open the newly collapsed library-sharing controls. New browser tests cover live title/category/transcript search, no matches, Clear, latest-response protection, recipient display, visible preview/approval/send without a return scroll, independent approval after selection changes, no generation during library reuse and one mocked send despite double-clicking. Responsive captures cover 1366, 768, 412 and 360 pixel widths.
