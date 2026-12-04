# PR #240 continuation — retrieved validation

**803 distinct cases passed; 0 remaining failures, 0 errors, 0 skips.** Counts use the latest retrieved result per class/parameterized name, not summed reruns. The manifest records every case/report and initial corrected failures. The entire repository suite was not run.

- Final new focused run: 23 passed (16 context/navigation/permission/PostgreSQL cases and 7 real Chromium cases).
- Broad regression initially returned 535 passes plus a stylesheet-cache assertion failure; the assertion was corrected and affected Inbox/editor/browser checks retrieved 36 passes.
- Additional Pipeline browser/reconciliation, Inbox quick-message/detail/media/attachment/reply-queue regressions retrieved 234 passes. The broad run also includes existing reminder eligibility/verification/cooldown/duplicate/approval, PostgreSQL migration/concurrency/read-only, staff access, Pipeline/lifecycle, mobile layout and courier checks.
- Chromium cases cover all four access points at desktop 1366 px and Android-sized 412 px, missing customer permission/commitment with sending flags OFF, exact review destination, stale selection/response rejection, context invalidation, actual canonical create/edit events, two-tab no-reload refresh and stale preview/approval reset.
- Actual order creates/edits use disposable fixtures and the existing canonical APIs. Browser transport forwards actual pipeline headers, never fabricates successful order results or sends a WhatsApp message. All provider/product reads are mocked. PostgreSQL is a dedicated local disposable database, not production.
- Python compilation, changed JavaScript syntax and `git diff --check` passed. Eight screenshots are indexed separately. Existing tests regenerate older screenshots; those unrelated generated changes were excluded from the PR.

No migration, dependency, production variables/grants/data, live WhatsApp send, Meta request or Shopify mutation. Physical Android hardware/PWA acceptance and production deployment are not claimed. Existing canonical save/navigation is retained; receiving tabs refresh in place as proven by a persistent in-memory marker and unchanged URL.

Reproduce focused checks with `TEST_POSTGRESQL_URL` set only to a dedicated disposable localhost pixiepinks_test database and run `python -m pytest tests/test_payment_reminder_frontend_access.py tests/test_payment_reminder_frontend_browser.py`. Existing regression filenames/cases are listed in the manifest. Never use production databases or credentials.
