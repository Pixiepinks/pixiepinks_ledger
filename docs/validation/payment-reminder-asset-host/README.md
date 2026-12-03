# Asset hostname hotfix validation

**468 distinct retrieved cases passed, 0 remaining failures, 0 errors, 0 skips.** The manifest deduplicates class/parameterized names and records initial failure plus corrected reruns; this is not the entire repository suite.

- Focused final: 76 passed, including real Chromium safe-error/retry workflow with mocked metadata/assets and all URL/DNS/transport/logging cases.
- Regression run: 466 passed, including existing Payment Reminder discovery/contract/Flow/browser checks, PostgreSQL migration/concurrency/read-only checks, courier/locale, Inbox/core WhatsApp/replies/incoming and outgoing media/lead-status tests.
- Python compilation and `git diff --check` passed. No new migration, dependency, feature flag or trusted hostname. Existing migration remains 20261203_67.

Every provider/asset/DNS request in development tests is mocked; no live credentials, production provider calls, WhatsApp sends or production changes occurred. Synthetic tests prove safe failure and existing-host behavior, not legitimacy of an unknown production CDN hostname. Production host identification and authoritative compatibility review remain outstanding.

Reproduce with `python -m pytest tests/test_payment_reminder_asset_hosts.py`; for PostgreSQL regression cases set `TEST_POSTGRESQL_URL` only to the dedicated disposable localhost pixiepinks_test database. Never use production databases/credentials. Existing accepted-host transport fixtures now mock public DNS and assert TLS verification explicitly; no tests rely on real Meta DNS or asset requests.
