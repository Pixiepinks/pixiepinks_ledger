# Validation — 5 December 2026

Final distinct results across the attached JUnit runs: **771 passed, 0 failed, 0 skipped**. `summary.json` identifies each test's latest result and source run. Earlier failed results are retained transparently; all three failures in `core.xml` were historical-schema fixture assumptions corrected and re-executed successfully in `final.xml`.

- Core regressions: 520 passed, 3 initial migration-fixture failures.
- Additional POS, loyalty, external-sales, recipient, frontend, courier and responsive browser regressions: 245 passed.
- Final affected tests: 43 passed, including Phase 2, PostgreSQL migration/immutability/concurrency/read-only enforcement, Phase 1 migration, referral migration and pipeline migration.
- Earlier focused checks: 73 passed. Browser checks: 3 viewports passed.

Counts above overlap; do not add them to obtain a distinct total. The summary selects the latest test result by suite timestamp.

PostgreSQL 17 ran on disposable local port 55429 using randomly isolated test schemas. No production database or Meta endpoint was accessed. HTTP transports were mocked. Contract tests use synthetic documentation hashes and a synthetic 24-hour window; runtime official-contract readiness remains false. Existing datetime deprecation warnings remain.

Browser evidence: fifteen full-page watermarked synthetic screenshots under `../../screenshots/meta-phase2/`, covering Executive Overview, Campaign, Advertisement, Events and Settings at desktop 1440×900, tablet 768×1024 and Android-sized 390×844. Assertions checked original USD spend, reviewed dated LKR conversion, channel coverage, absence of leaked credentials, no page errors and no document horizontal overflow.

`default-no-external-request.json` captures the diagnostic's default zero-request behavior. Explicit verification and production read-only validation remain operator rollout tasks. See `../../meta-phase2/README.md` for limitations and deployment instructions.
