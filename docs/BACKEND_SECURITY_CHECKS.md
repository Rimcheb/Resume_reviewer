# Authentication and request privacy checks

Run the [README setup](../README.md#quick-start) with deployment settings
unset, then run the following from the project root. These checks use synthetic
inputs and temporary databases.

```sh
python -m unittest discover -s tests -p test_request_privacy.py -v
python -m unittest discover -s tests -p test_auth.py -v
python -m unittest discover -s tests -p test_navigation.py -v
python -m unittest discover -s tests -p test_identity.py -v
python -m unittest discover -s tests -p test_feedback_api.py -v
python -m unittest discover -s tests -p test_private_share.py -v
```

| Check | Implementation and evidence |
|---|---|
| Password storage | [Registration](../backend/auth.py) hashes the password with Werkzeug. Two accounts given the same fictional password produced different hashes and both verified. Login gives a generic failure. |
| Session and CSRF | [App setup](../backend/app.py) requires a secret and configures HttpOnly, SameSite Lax and secure cookies by default. The login handler clears previous session state. Navigation tests check local destinations and CSRF-protected logout. Use insecure cookies only on local HTTP. |
| Authorization | [Permissions](../backend/permissions.py) distinguish the member, owner and comment author. The internal service authenticates the calling web process and checks the actor. Identity and private-share tests cover denied edits and rotated links. |
| Database and HTML | [Storage](../backend/sqlite_storage.py) uses ORM expressions with bound values and hides parameters in engine errors. A quoted project description survived a round trip and its literal markup was escaped on display. Rich content has a separate [allowlist](../backend/rich_text.py). |
| Request logs | The feedback logger previously printed raw path values, including unmatched paths. The change uses the route template, or a fixed label if routing failed. Tests check that the method and status remain visible without the supplied path value, service key, query or résumé text. Registration emitted no application log at INFO or above during the test. |

These are application-level checks. A web server, proxy or host can keep
separate access and error logs. The deployment owner should check those
settings independently, especially paths containing private share links.
Keep secrets outside Git. Use fictional examples when sharing diagnostics and
omit cookies, authorization headers, full private URLs, database URLs and
request bodies. No production records or host logs are needed for the tests.
