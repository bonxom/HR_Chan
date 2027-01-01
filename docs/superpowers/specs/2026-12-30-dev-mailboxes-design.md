# Deliverable development persona mailboxes

The user approved moving the five fixed development personas to tagged addresses
of their configured Gmail inbox, preserving account IDs, roles and the manual
Admin provisioning flow.

Add optional `DEV_EMAIL_BASE`, validated as an untagged Gmail mailbox. Both dev
login and domain-mode dev seeding resolve the same persona address. Unconfigured
installations keep their existing addresses; Gmail-alias provisioning continues
to disable dev login. When dev login is enabled, account validation accepts only
these five exact aliases as well as the usual domain allowlist, so Admin can edit
their profiles. This setting does not expand production email allowlists.

Update only the five approved local account addresses in one checked transaction,
with a local backup and ID assertions. Do not reseed existing accounts, reset
credentials, redirect arbitrary mail, or resend historical messages. Unknown
remaining fixture accounts are outside this approved mapping.

Verify address validation, default behavior, seeding and dev login against a
dedicated test database, then inspect the local API identities and outbox.
