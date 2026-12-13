# Smart Voice Notifications

## Scope and defaults

Browser Web Speech API announcements reuse the staff notification outbox and its stable live inbound message marker. No paid TTS, audio file generation, service-worker speech, new external speech endpoint, or WhatsApp sends are introduced. CAPI, attribution, Shopify, payments, inventory, accounting and unread/manual-unread behavior are unchanged.

Both `SMART_VOICE_NOTIFICATIONS_ENABLED=true` and the individual staff voice preference are required. The environment flag and personal preference default to **false**. Each page/tab also needs an explicit speaker/test gesture; saving a preference alone never authorizes playback. This is not a guarantee that an OS will allow sound.

The speaker and Voice settings link appear in the existing app header, including Inbox and other authenticated CRM pages. Tap the speaker to mute immediately across the same staff session's tabs, or activate this tab. Notification settings contain durable per-staff name, language, voice, volume, rate, pitch, identity/ad/subsequent toggles, grouping interval and quiet hours. Profile username supplies the initial name; no separate profile-name field exists. Quiet hours use the selected IANA timezone; equal start/end means all day. The test button is an explicit manual preview and can play during quiet hours.

## Privacy and identity

The dedicated authenticated, no-store voice feed projects only event IDs, conversation IDs, timestamps, a sanitized customer name/source, and a current ad label. It does not serialize message contents, telephone numbers, financial/delivery fields, credentials or click identifiers. Initial baseline requests contain no events. All feed/individual-event reads are side-effect free and preserve normal notification read state. CSRF and existing WhatsApp staff access protect preference writes; current ownership, assignment version, shares, shared-Inbox configuration and message notification preferences govern events. Queued announcements revalidate access immediately before speech; access revoked after speech has already started cannot retroactively retract information already heard.

Names come from existing canonical opportunity/order identity, including reviewed historical order mappings. Contradictory or multiple registered purchasers, missing customers and truncated association sets fall back to the existing WhatsApp profile; no phone/name-based customer search occurs. Missing names become “an unidentified customer.” Only purchaser/profile names are projected; child details, message bodies, notes and delivery recipients are not queried for speech. Names are untrusted plain text: letters/marks, spaces, apostrophes and hyphens only, whitespace normalized, URLs/email/phone-like sequences and controls removed, maximum 60 characters. They never become HTML or executable templates.

The current inbound message must have an exact signed referral capture matching its message/provider/conversation. It uses the existing Ad Assignments rule label first, then locally synchronized ad display name scoped to the configured account, then Facebook/Instagram only if an official platform hostname exists in that signed snapshot. Unknown metadata adds no ad description. A later direct inquiry does not inherit a conversation's historic ad/flow. No Meta lookup is made by this feature. With signed referral capture disabled or missing, voice still announces direct-message alerts without an ad. Existing flags are not changed.

Administrators can edit **Rule name / voice announcement label** in Ad Assignments (for example “Bicycle advertisement”). This reuses the existing label, authorization, version checks and audit; it adds no routing rule or new label table. A label on an existing disabled assignment rule may still describe an independently verified incoming ad; it does not enable routing. Avoid personal details in labels.

Browser voices marked `localService === true` may announce the selected names. Remote/unknown voices display a disclosure and speak **generic alerts only**, including no staff, customer or ad names. The browser's voice locality metadata is the available signal; this implementation cannot independently certify the OS voice provider. Prefer a local English voice; known system female voice names receive preference, but the API supplies no standard gender/naturalness guarantee. Sinhala is offered only when a compatible `si` system voice exists; no voice is fabricated and no silent English substitution occurs.

## Queue and multiple tabs

An authenticated feed polls every five seconds while execution is available and refreshes on visibility/online/existing push events. First new inbound events enter speech promptly after polling/revalidation. The default 30-second per-conversation window groups subsequent messages into one announcement (5–120 seconds configurable). The first message is separate from the subsequent count. Speech is sequential with at most ten pending announcements and 100 concurrent conversation windows. Overflow/older-than-60-second events are discarded, not replayed.

Web Locks elect exactly one activated speaker per staff/session scope in a browser storage partition. Only numeric high-water cursors, mute state and short-lived current-view IDs are stored locally, never names, ad text, message content or speech queues. Stable message IDs deduplicate within the engine, and outbox event keys handle webhook retries. Reload/startup/leadership acquisition establish a fresh baseline. Gaps longer than 45 seconds discard catch-up and pending speech, preventing resume/backlog announcements. A fresh gesture is needed after a failed connection. Speech failure cancels the queue and requires reactivation; failed announcements are never automatically retried.

Focused visible Inbox conversations publish a short-lived view marker so the speaking tab suppresses the conversation being viewed in another tab by default. These markers expire within seven seconds if a tab disappears; live tabs update every 2.5 seconds. Mute propagates through browser storage events. Separate staff scopes remain independent. There is no server-wide cross-device speaker election; different devices or isolated browser profiles/storage partitions may each announce. Private/blocked storage or browsers without Web Locks fail closed to ordinary alerts instead of risking duplicate automatic voice.

## Migration and deployment

1. Review and merge the draft PR through the normal process. No production setting or record has been changed during development.
2. Deploy with `SMART_VOICE_NOTIFICATIONS_ENABLED=false` (or unset). The existing startup Alembic upgrade adds nullable JSON `staff_notification_preferences.voice_settings`, revision **20261213_71**, parent **20261206_70**. It is needed only for durable staff-specific preferences. The migration does not seed users, enable flags, or touch commercial records and tolerates fresh schemas already created from current metadata.
3. Verify the migration and existing notification/access behavior. Keep all existing CAPI/Shopify/automation settings unchanged.
4. After review and acceptance, an administrator may set `SMART_VOICE_NOTIFICATIONS_ENABLED=true`. Staff separately enable/save preferences, select an available local voice, and tap the speaker or test button in each tab to activate. Existing Inbox assignment/shared notification configuration still determines recipients.
5. Validate with genuine incoming messages in authorized conversations. Never use this feature to send customer messages. Keep normal visual, push and ordinary sounds as fallback; enabling voice does not disable them.

Rollback: set `SMART_VOICE_NOTIFICATIONS_ENABLED=false`, reload CRM tabs (or mute immediately), then roll back application code if necessary. Retain the nullable preference column and staff choices; the migration's downgrade intentionally leaves it in place, so old releases can ignore it. Do not delete preferences or modify commercial data. Pages already loaded with old code must refresh to pick up the new code; server-side flag checks stop new voice descriptors.

## Compatibility and real-device acceptance

Automated Chromium checks use mocked synthesis; they verify the application, not audible OS playback. Captures use synthetic fixture accounts/customers and Android-sized viewports, not a physical Android device.

| Environment | Finding / acceptance needed |
| --- | --- |
| Desktop Chromium (headless) | Automated queue, access refresh, two tabs, startup/reload/mute, settings persistence and responsive tests; speech mocked. |
| Desktop Chrome/Edge and installed PWA | Requires manual audible test of installed local English voice, activation, minimized and background behavior. |
| Android Chrome / installed PWA | Responsive layout automated at 390px; verify physical-device audio, available local voices, background throttling and battery/DND settings. |
| Sinhala | Verify an installed `si` voice on the actual device. No compatible voice means no speech; ordinary alerts continue. |
| Safari/Firefox/other browsers | Not physically tested; require speech, HTTPS Web Locks and usable storage. Unsupported configurations retain ordinary alerts. |
| Closed app / sleeping or suspended device | Voice unavailable. No guarantee of playback in minimized/background contexts. Existing Web Push remains the separate fallback. |

Acceptance checklist:

- [ ] Desktop and Android: enabled preference alone remains silent until a gesture. Test local English, voice switch, volume/rate/pitch and Sinhala if available.
- [ ] Genuine authorized incoming direct message announces only name; current signed ad message uses the reviewed label; later direct inquiry omits the old ad.
- [ ] Unknown/ambiguous profile uses safe fallback; full phone, child details, payment and message text are never spoken.
- [ ] Open/focused Inbox conversation suppresses voice; another authorized conversation speaks while viewing other CRM pages.
- [ ] Burst of messages groups subsequent count; multiple tabs produce one speaker; closing/reloading that tab does not replay history; a new event still works after another activated tab takes over.
- [ ] Mute cancels current speech across tabs; quiet hours work across midnight in selected timezone; normal notifications remain unchanged.
- [ ] Remote voice is disclosed and only generic text is spoken. Unsupported/missing voices and speech failures show useful status without retry loops.
- [ ] Background/minimized/PWA tests recorded on real devices; sleep/resume/reconnect do not announce a backlog. No closed-app voice claim.
- [ ] Reassignment/permission revocation prevents queued announcements at revalidation; independent staff preferences remain independent.

Screenshots: [desktop Inbox](screenshots/smart-voice/inbox-1440.png), [Android-sized Inbox](screenshots/smart-voice/inbox-390.png), [desktop preferences](screenshots/smart-voice/preferences-1440.png), [Android-sized preferences](screenshots/smart-voice/preferences-390.png).

## Automated verification

Commands and actual results are recorded below after the final run. PostgreSQL uses an isolated localhost test database and unique disposable schemas; no production data or services are involved.

Final verification on 2026-12-13, against main `c27608ab4e5a0f0a9167d9f940155a0d865d7e2a`:

```sh
AD_FLOW_TEST_DATABASE_URL=postgresql+psycopg2://agent@127.0.0.1:55429/pixiepinks_test \
  python -m pytest -q tests/test_smart_voice_notifications.py \
  tests/test_smart_voice_notifications_ui.py \
  tests/test_smart_voice_notifications_postgres.py \
  tests/test_staff_notifications_postgres.py --disable-warnings
# 33 passed, 1201 warnings, 43.90s

python -m pytest -q tests/test_staff_notifications.py tests/test_staff_notifications_ui.py \
  tests/test_ad_assignment.py tests/test_ad_assignment_ui.py \
  tests/test_crm_whatsapp_inbox.py tests/test_whatsapp_inbox_lead_status.py \
  tests/test_whatsapp_quick_messages.py tests/test_inbox_reply_queue.py \
  tests/test_ad_flows.py tests/test_customer_questions.py --disable-warnings
# 196 passed, 1 failed, 10096 warnings, 142.23s

node --check static/smart_voice_notifications.js
git diff --check
# Passed
```

The existing regression failure is `tests/test_ad_assignment.py::test_migration_preserves_legacy_owner_and_audit`: its fixture rewinds an already migrated database, then the unrelated revision `20261129_63` recreates `lifecycle_no_update`, which already exists. The **same test failed on untouched main c27608a** in a separate checkout (1 failed, 52 warnings, 3.54s). No unrelated migration was changed to hide this baseline issue. Warnings include existing framework/SQLAlchemy deprecations.

New coverage includes actual HTTP preference persistence after refresh; baseline/history exclusion; webhook retry; outbound exclusion; live age; customer ambiguity, sanitization, reviewed historical identities and direct-ad separation; label/synchronized/platform fallback; access revalidation and notification preference isolation; zero-write projection; PostgreSQL legacy/repeat upgrade, persisted JSON and enforced `SET TRANSACTION READ ONLY`; Chromium speech mocks, queue bounds/grouping, quiet hours, cancellation, unavailable Sinhala voice, speech failure, two-tab election, mute propagation, reload, actual open-Inbox suppression and 1440px/390px screenshots. No real-device audio, background, minimized or physical Android/PWA acceptance is claimed completed.
