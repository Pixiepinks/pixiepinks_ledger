# Payment reminder Inbox display

Accepted reminders previously stored only the rendered body in the Inbox message row. The Inbox now adds header, footer and Flow button text from the operation's immutable send snapshot, matched by exact provider message ID, conversation ID and recipient. Current policy is never used to reconstruct history. Existing message text and records remain untouched; historical accepted messages with retained operation snapshots gain the preview immediately.

Flow buttons are inert labels for staff, not links or customer Flow execution. Tokens, nonce, Flow action data and private configuration are excluded. Staff-operated reminders now carry the Staff label. Body text and all displayed labels retain safe DOM text rendering.

Deploy the reviewed commit normally, then reopen the Inbox to load the versioned JavaScript. No migration, environment changes, backfill or resend is needed. Roll back by reverting this commit and redeploying. Messages without matching retained snapshots continue showing their stored body. Screenshots in screenshots/payment-reminder-inbox use synthetic records at desktop and Android-sized viewports.
