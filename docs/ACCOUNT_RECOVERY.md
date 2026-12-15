# Changing or recovering a password

A signed-in member uses **Account → Change password** with their current
password and two copies of the new one. After a successful change, log in
again. The old password and previous signed-in sessions no longer work.

**Forgot password?** opens a code-entry form. This version has no automatic
email sender and does not accept a public reset request. The group must
designate a trusted operator and an identity verification process before
offering assisted recovery on a host. Set `RECOVERY_CONTACT_EMAIL` to a public
support mailbox monitored by that operator. The reset page shows this address
and asks members to contact it from their registered email. Leave the setting
empty for local runs without a public contact.

## Operator procedure

1. Verify control of the address already on the account through the team's
   approved private channel. A display name, profile or résumé alone is
   insufficient. Stop if control cannot be verified. Never ask for a password.
2. Only in a private, authorized app terminal with the correct database and
   secret, run `python -m flask --app app issue-reset`. Confirm verification
   and enter the address at the hidden prompt. Do not put addresses or
   codes in command arguments, URLs, screenshots, recordings or shared logs.
3. Deliver the code privately to the verified mailbox only. A code expires
   after 15 minutes. The member enters the address, code and new password
   at **Forgot password?** over HTTPS. They then log in with the new password.
4. If the code expires, verify again before issuing another. Changing the
   password invalidates all codes issued against the old password. A new
   code alone does not revoke an earlier one.

## Deployment and test notes

This change uses a new session signing salt. Existing sessions will need a
fresh login when it is introduced. Coordinate a single version across
instances and tell members to finish pending edits before rollout. No schema
change is required. Password replacements use a conditional database update
so a second request cannot reuse the old password state.

For a local rehearsal use only fictional accounts in a new disposable database.
Run `python -m unittest discover -s tests -p test_passwords.py -v` to check
operator confirmation, CSRF, invalid input, expiry, account binding, reuse,
stale-session rejection and an unchanged peer account. No host access is needed.
