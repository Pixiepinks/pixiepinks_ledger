# Exact MMG host compatibility validation

**496 distinct retrieved cases passed, 0 remaining failures, 0 errors, 0 skips.** Cases are deduplicated by class/parameterized name, taking latest retrieved result. See the manifest for each case and source report. The whole repository suite was not run.

- Focused final: 108 passed, covering the new exact MMG host, unchanged three hosts, all PR #238 hostname/DNS/transport/logging guards, new sibling/port/credential/private-DNS/TLS/redirect/size/JSON/timeout/privacy negatives, actual downloader through mocked authenticated Flow assets, exact Sinhala choices, separate reviewed save/fresh verification, altered second-download rejection, no arbitrary caller URL and preserved config after failure.
- Regression: 388 passed, covering existing discovery/contract/Flow behavior, PostgreSQL reminder migration/concurrency/read-only checks, courier/locale verification, Inbox/core WhatsApp/replies/inbound and outbound media/lead status.
- Python compilation and `git diff --check` passed. Production code changes only the exact allowlist entry and an evidence-documentation comment. No migration, dependency, runtime flag or new UI.

All DNS/provider/asset responses are synthetic or mocked. No production credential use, live Meta/asset retrieval, live TLS acceptance, WhatsApp send or production settings/data mutation occurred. The administrator-reported production hostname is the primary Flow-specific provenance; official API contract and namespace sources, their limitations, and the security decision are documented in the runbook. Live production retrieval/fresh verification remain acceptance steps, not completed test results.

Reproduce focused cases with `python -m pytest tests/test_payment_reminder_mmg_asset.py tests/test_payment_reminder_asset_hosts.py`. PostgreSQL regressions require `TEST_POSTGRESQL_URL` pointing only to a disposable localhost pixiepinks_test database. Never use production databases or credentials. Existing tests mock public DNS and transport and do not depend on live Meta responses.
