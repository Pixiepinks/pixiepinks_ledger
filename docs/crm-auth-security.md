# CRM authentication hardening

## Existing Railway deployment

- Preserve the current strong, private Railway `SECRET_KEY`. Do not rotate it as part of this release: other encrypted CRM data and existing sessions depend on it.
- `ADMIN_PASSWORD` is optional **when an administrator already exists**. Deployments never reset or reactivate an existing administrator. The database retains its existing bcrypt password hash and session version. Never paste passwords or secret keys into tickets, logs, source control, or chat.
- The old public bootstrap password must not be used. Rotate the existing administrator's password separately and revoke old sessions before deploying, as in the owner's already completed emergency reset.
- Railway production is detected by its project/environment markers; for other production hosts explicitly set `APP_ENV=production`. Production startup requires a private `SECRET_KEY` of at least 32 characters. Generate it randomly for a new installation, not from a sample. Local development without a configured key uses a random process-local key.
- First-time provisioning on an empty installation requires a private `ADMIN_PASSWORD` (at least 16 characters, at most 72 UTF-8 bytes). Use a password manager to generate one, set it as a sealed Railway variable, deploy once, then remove that bootstrap variable after verifying successful login. It is never necessary to leave the real password in Railway after provisioning. Existing usernames and administrator hashes are never overwritten.
- Migration `20261224_76` creates only an isolated login-window table. Startup runs the normal migration. It does not modify users, customers, orders, or conversations.
- Production API documentation endpoints are disabled. Staff/administrator authorization remains unchanged.

## Login throttling

Eight attempts per known account per five-minute window; successful login clears the account window. Excess attempts display a sign-in page with HTTP 429 and Retry-After. Unknown names share a single bounded bucket; no raw passwords, IPs or requested usernames are kept in this table. Atomic database reservations persist across processes and restarts. Forwarded IP headers are not trusted because this deployment does not guarantee an exclusive authenticated ingress.

A hostile party can temporarily consume a specific account's attempt window; the window is bounded to five minutes from its first attempt and blocked requests do not extend it. This is an interim defense, not a substitute for MFA and provider-level abuse protection. Plan MFA with separate enrollment, recovery and rollback, and verify Meta webhook signature configuration before enforcing fail-closed behavior for live WhatsApp messages.

## Post-deploy checks

1. Sign in as administrator using the already-reset password. Confirm staff sign-in and the CRM inbox remain operational.
2. Confirm `/docs`, `/redoc`, and `/openapi.json` return 404 when unauthenticated. Do not test failed password limits against production staff accounts.
3. Run `alembic current` in Railway; expected `20261224_76 (head)`.
4. Verify Railway variables by presence/length only, never by displaying values.

No secret rotation, account change, WhatsApp message, or infrastructure configuration change is made by this PR.
