# Phase 1.1 validation

**521 distinct retrieved cases passed; 0 remaining failures, 0 errors, 0 skips.** Counts deduplicate parameterized class/test names and take the latest retrieved result. This is current task evidence, not reused PR #236 results or a claim that every repository test ran. The JSON manifest records every case/report, run-level initial failures and corrected reruns.

- Broad regression: 466 passed, including PostgreSQL reminder migration/rollback/concurrency/read-only checks, all original reminder tests and responsive browser/performance checks, staff access, courier/locale/autofill, Inbox, inbound/outbound/media/replies, customer panel, lead status, Sales Pipeline and existing payment follow-up.
- Final new discovery/browser/diagnostic run: 55 passed. Covers the exact operator-supplied Flow, Unicode response IDs, nested underscore-named control, wrong metadata/contract failures, no policy save/activation, explicit save/verification, all three signed replies, admin/CSRF/version/race controls, asset security and first-configuration behavior.
- New PostgreSQL diagnostic case enforces READ ONLY and proves UPDATE is rejected, with no provider call. All three sending flags are OFF in that case.
- Twelve responsive synthetic screenshots at 412/768/1366 widths. All guided browser cases assert no JavaScript page errors, no horizontal page overflow and no live sends. Physical Android acceptance remains separate.
- JavaScript syntax, Python compilation and `git diff --check` passed. Exact supplied JSON fixture semantics were compared against the uploaded request and match.

No new migration or dependency. Tests use disposable local SQLite/PostgreSQL and mock Graph/asset/send transports. No live Meta/Shopify calls, production data changes, WhatsApp sends, permission grants or flag activation occurred. Current official repository metadata documentation was reviewed; direct Meta developer documentation was proxy-blocked. Live account access/current API interoperability and physical-device acceptance remain unverified.

Reproduce focused checks with `TEST_POSTGRESQL_URL` pointing only to a disposable localhost `pixiepinks_test` database, then `python -m pytest tests/test_payment_reminder_discovery.py tests/test_payment_reminder_settings_browser.py`. Existing regression filenames are recorded per case in the manifest. Never point tests at production. Playwright/Chromium and PostgreSQL use existing project test patterns.
