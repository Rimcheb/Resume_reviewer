# Where a request goes

This maintenance reference traces the implementation. Each member should draw
and explain their own architecture diagram for the individual report.

```mermaid
flowchart TD
    Browser -->|session cookie and form| Web["Flask web app"]
    Web --> Identity["auth.py loads the member"]
    Identity --> Routes["resumes.py, comments.py, ratings.py"]
    Routes --> Access["permissions.py"]
    Routes --> Interface["database.py"]
    Interface -->|direct storage calls| Store["sqlite_storage.py"]
    Interface -->|feedback calls when configured| Client["feedback_client.py"]
    Client -->|authenticated HTTP| API["feedback_api.py"]
    API --> Access
    API -->|service's local database interface| Store
    Store -->|SQLAlchemy session| Data["SQLite or PostgreSQL"]
```

## A rating from click to result

1. The owner submits a helpfulness choice. [App setup](../backend/app.py)
   installs CSRF checks and connects the routes. [Auth](../backend/auth.py)
   loads the session user for the request. A form field cannot select a rater.
2. [Ratings](../backend/ratings.py) finds the comment and résumé, checks the
   choice and calls [the permission helper](../backend/permissions.py).
   The actor must own this résumé and be different from the comment author.
   Ownership depends on the record. The same person can review another résumé.
3. [The interface](../backend/database.py) sends the operation to local storage
   by default. With a configured feedback URL, [the client](../backend/feedback_client.py)
   supplies service credentials and the member identity. [The API](../backend/feedback_api.py)
   checks both and repeats authorization at its own boundary.
4. [Storage](../backend/sqlite_storage.py) updates or inserts the vote in a
   transaction. The [model](../backend/models.py) enforces one entry for each
   comment and rater pair. A failed write rolls back. The app closes the
   session at teardown. The redirect loads the discussion again. The reviewer
   page calculates totals from eligible ratings and controls when to show percentages.

## What each interface hides

| Responsibility | Where to change it | What the caller gets |
|---|---|---|
| Member identity and account input | auth.py | A member record for this request or a login redirect |
| Private access and ownership | permissions.py | A decision, 403 for forbidden actions or 404 for a hidden discussion |
| Form parsing, editing and preview | resumes.py | A validated submission, a preview or a form with errors |
| Reviews, replies and timing | comments.py and the service entry point | A review or follow-up tied to a résumé version, or a validation error |
| Posting allowance | review_credits.py | Remaining submissions from the stored counts |
| Database selection | app.py and database.py | Plain records and operation results without an ORM session |
| Transactions and queries | sqlite_storage.py and models.py | Durable related writes or a rollback |
| Browser presentation | templates and static files | Forms, feedback messages and navigation |

The optional feedback service shares the database with the web process.
Account data, stored timers, revision reads and credit balances still use
direct storage calls. The HTTP boundary covers selected operations only.
Check both entry points when reviewing changes to review validation and upload
limits. The [direct tests](../tests/test_permissions.py) exercise decisions
without a database. The private-share, rating and feedback API tests cover
the routes that depend on them.
