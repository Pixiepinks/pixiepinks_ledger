# Group Communication Hub — SLIS controlled pilot

The gateway centralises transport at PixiePinks CRM while education and retail
retain separate databases, staff sessions and inboxes. This is a pilot-only
release, not a live number migration. The CRM gateway defaults OFF and requires a
nonempty explicit list of owner-controlled test recipients. All other incoming
messages continue through the existing retail workflow. Nothing is sent, assigned
or advertised simply by deploying this code.

## Before activation

1. Merge both coordinated PRs; confirm SLIS /students is protected (PR #501)
   and the shared number's public display name, business ownership and approved
   SLIS utility template are appropriate under Meta's current policies. Do not
   alter existing Meta phone registrations, ad destinations, or templates.
2. Verify both services' health, deploy the additive CRM schema revision
   20261225_77, and check private SLIS admin login. Do not enter pupil addresses,
   grades, identifiers or real guardian numbers in this test.
3. Generate a distinct random secret of at least 32 characters privately.
   Set **both** services' GROUP_SLIS_GATEWAY_SECRET and
   GROUP_SLIS_PILOT_RECIPIENTS to the same secret and comma-separated list
   of owner-controlled test numbers in international digits (not production
   customers). Never paste secrets into GitHub or chat.
4. CRM variables: GROUP_SLIS_GATEWAY_ENABLED=true,
   GROUP_SLIS_TEMPLATE_NAMES=slis_account_created_v2 (only if approved on the
   CRM's WABA in the requested language), GROUP_SLIS_HEADER_IMAGE_URL (only if
   the exact approved header is needed), existing META_APP_SECRET,
   META_WHATSAPP_ACCESS_TOKEN and META_WHATSAPP_PHONE_NUMBER_ID. Keep flags
   off until both endpoints and a nonempty pilot list are ready.
5. SLIS variables: GROUP_WHATSAPP_GATEWAY_ENABLED=true
   and the matching shared secret and pilot recipient list. Leave existing
   SLIS direct Meta configuration, WHATSAPP_ENABLED flag and phone number intact. Outside the pilot
   SLIS continues its old integration; within the pilot it never falls back to
   direct Meta after failed or uncertain group transmission.

## Synthetic pilot

- Send SLIS to the PixiePinks number from the authorized pilot number. CRM
  forwards that message to the private SLIS admin inbox, not retail AI or
  conversation storage. Reply from SLIS. A text reply needs a verified SLIS
  inbound window (24 hours) and correct route. Outside it only an explicitly
  allowed, approved SLIS template can be used.
- Send PIXIEPINKS and verify retail navigation, including old carousel/list replies
  and ad referrals. Switch back via SLIS. A reply to an SLIS outbound message's
  WhatsApp context also routes to SLIS; retail replies/referrals stay retail.
  Ordinary text follows the selected brand until an explicit switch or retail
  signal. Non-text routed to SLIS is represented as a placeholder, not a copied
  attachment. Keep this pilot to one or two controlled numbers and verify
  simultaneous retail and SLIS cases before any broader rollout.
- Exercise registration in SLIS using a fictional account and the optional
  SLIS WhatsApp permission box. The username appears on registration success
  regardless of delivery. Try a repeated provider ID and a simulated failed send;
  verify stable deduplication and no automatic duplicate sending. STOP opts out
  of education sends; START SLIS explicitly re-enables them.
- Admin-only Group Communications displays aggregate sent/relayed/review counts
  and links to the separate inboxes. Retail staff cannot see education messages.
  In gateway mode SLIS inbox access requires a fresh private SLIS admin login;
  school-wide staff access is intentionally not enabled.

CRM stores keyed recipient fingerprints and provider IDs, routing state and
delivery outcomes; no SLIS message body, phone number, name, home address or
grade is written to retail tables. SLIS keeps its own minimal message record and
consent record. Do not include personal marks, addresses or credentials in WhatsApp
templates; use authenticated SLIS pages. Server signatures are direction-scoped,
timestamped, and requests carry a unique ID. Unknown send outcomes are not retried
automatically. A failed inbound relay returns 503, and Meta can retry the original
message without switching it into retail.

## Rollback / launch gate

Disable GROUP_WHATSAPP_GATEWAY_ENABLED in SLIS and GROUP_SLIS_GATEWAY_ENABLED
in CRM; retain the original numbers and Meta registrations. Coordinate toggles
with the pilot recipients and pause a pilot if a route is unresolved. Do not
delete metadata receipts. A production rollout requires a separate decision:
confirm Meta group display-name approval, lawful notice/consent and privacy
safeguards, teacher / education-staff least privilege, deletion/retention policy
and both numbers' billing and actual delivery performance. The pilot-only
allowlist must not be bypassed. Shared number does not remove per-message Meta
charges, and profile reputation/business messaging limits may affect both brands.
