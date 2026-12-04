# Retrieved validation evidence

**840 distinct latest cases passed; no unresolved failure, error or skip.** Counts are deduplicated by pytest classname/testcase across actual retrieved JUnit results, not summed across reruns. `retrieved-tests.json` lists every case, latest outcome and run provenance. This is the relevant regression selection, not a claim that every repository test ran.

Actual broad runs:

* Core: 603 cases, 599 passed / four migration-fixture failures initially. Updated historical fixture dependencies/actual head expectation and scoped the Ads migration test to its own revisions; all affected migration tests passed in the 47-case rerun.
* POS/loyalty/external/access/browser selection: 226 cases, 224 passed / one old SO-prefix assertion failed / one PostgreSQL fixture skipped without its separately named database. Corrected the stale assertion to the already merged PP reference behavior, created only the disposable local staff_access_test database and reran successfully.
* Focused: 101 cases, 100 passed / one PostgreSQL URL-name assertion failed in initial environment setup; corrected only the test environment database URL and reran the existing permission test successfully.
* Final module/referral selection: 179 passed. Final new module/PG/browser run: 53 passed. Final PostgreSQL run: six passed (including populated downgrade guard). Browser publication rerun: five passed including three exact viewports and export/settings checks. Report controls: three passed. Worker startup isolation: three passed. These runs overlap and are not additive totals.

Additional early development failures included an unauthorized-source test expecting 403 instead of the established anti-enumeration 404, and a loading screenshot interceptor handling the same Playwright route twice. Both were corrected and retrieved reruns passed. Final visual inspection found and fixed a four-decimal currency display grouping issue; final browser assertions verify LKR 100.00 rather than corrupt decimal grouping. No financial stored values changed.

PostgreSQL 17.12 was downloaded/extracted to a user-owned temporary directory after the resumed environment lacked a running server. Dedicated localhost databases and per-test random schemas enforced test isolation; no production database was used. Tests cover transaction rollback, unique/concurrent intent creation, single mocked concurrent submission, immutable evidence/attempts, migration upgrade/downgrade guards and enforced PostgreSQL read-only diagnostics.

`readonly.json` is the actual default validator output from a separately prepared empty synthetic PostgreSQL schema: migration 20261204_68, all new flags off, zero writes/requests and no live readiness. `no-external-diagnostic.json` is the actual uninvoked-connection diagnostic result. Setup migrations are separate from the read-only diagnostic execution.

The provider adapter and official API contract remain unverified/code-blocked. Mocked acceptance/rate-limit/error tests are not evidence of live Meta compatibility or attribution. Physical Android/PWA testing was not performed.
