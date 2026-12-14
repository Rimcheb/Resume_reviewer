# Route and permission reference

The tables list the methods declared in the [web app](../backend/app.py) and
[feedback service](../backend/feedback_api.py). Flask also registers OPTIONS
and generally HEAD for GET routes. The [map test](../tests/test_routes.py)
checks the explicit methods and paths. It also reads feature tables named
`docs/ROUTES_*.md` when present. Exercise permissions separately.

## Web app

A **member** is signed in. On protected pages a signed-out visitor gets a 302
to login. POST forms need a valid CSRF token first (400 otherwise). The last
column covers additional checks for authenticated members. Missing records
normally return 404. Invalid fields can return 400 and an oversized request 413.

A **viewer** is a member who can open the résumé. Public here means visible to
members. A private résumé stays off Browse. Its owner or a member who opened
the current link can view it. Replacing a link invalidates the old grant.
An **owner** owns the résumé. A **rater** is that owner acting on another
person's comment. An **author** wrote the comment. See [permission
helpers](../backend/permissions.py) and [revision rules](RESUME_REVISIONS.md).
A revision must belong to the requested résumé and follows its current access
rules, even when the text shown is older.

On builds that include [#218](https://github.com/Rimcheb/Resume_reviewer/pull/218),
two existing paths also handle passwords. Anyone can open `/login?reset=1`.
Saving requires the registered address, a single-use operator code valid for 15
minutes and a confirmed new password. Invalid addresses and codes get the same
400 response. On `/account`, a signed-in member can submit
`action=change_password` with their current password and a confirmed new one.
Invalid input returns 400. Both forms require CSRF. Success ends existing
sessions and redirects to login (303).

| Service | Methods | Path | Purpose | Allowed | Denied or missing |
|---|---|---|---|---|---|
| Web | GET | `/` | Choose starting page | Anyone | 302 to login or Browse |
| Web | GET | `/static/<path:filename>` | Serve assets | Anyone | 404 |
| Web | GET | `/health` | Process status | Anyone | Public |
| Web | GET | `/ready` | Storage readiness | Anyone | 503 if unavailable |
| Web | GET | `/version` | Show configured revision | Anyone | Unknown if unset |
| Web | GET POST | `/register` | Create an account | Anyone | 400 or duplicate 409 |
| Web | GET POST | `/login` | Start a session | Anyone | Bad credentials 400 |
| Web | POST | `/logout` | End session | Member | 302 |
| Web | GET POST | `/account` | View settings or save display name | Member, own account | 302 |
| Web | POST | `/account/fields` | Set reviewer fields | Member, own account | 302 |
| Web | POST | `/account/bio` | Set optional expertise | Member, own account | 302 |
| Web | GET | `/reviewers/<int:user_id>` | Read profile and scores | Member | 302 or 404 |
| Web | GET | `/my-resumes` | List own submissions | Member | 302 |
| Web | GET | `/resumes` | Browse and filter | Member | 302 |
| Web | GET | `/resumes/new` | Open form | Member with allowance | 403 |
| Web | POST | `/resumes` | Publish | Member with allowance | 403 |
| Web | POST | `/resumes/import` | Extract text without saving | Member with allowance | 403 |
| Web | POST | `/resumes/preview` | Preview without saving | Member with allowance | 403 |
| Web | GET | `/r/<token>` | Open a shared résumé | Member with valid link | 404 |
| Web | GET | `/resumes/<int:resume_id>` | Read discussion | Viewer | 404 |
| Web | GET | `/resumes/<int:resume_id>/revisions/<int:revision_id>` | Read reviewed text | Viewer | 404 |
| Web | GET POST | `/resumes/<int:resume_id>/edit` | Edit content and visibility | Owner | 403 or 404 |
| Web | POST | `/resumes/<int:resume_id>/import` | Extract replacement text | Owner | 403 or 404 |
| Web | POST | `/resumes/<int:resume_id>/preview` | Preview proposed changes | Owner | 403 or 404 |
| Web | POST | `/resumes/<int:resume_id>/share-link` | Replace private link | Owner | 403 or 404 |
| Web | GET | `/resumes/<int:resume_id>/delete` | Confirm removal | Owner | 403 or 404 |
| Web | POST | `/resumes/<int:resume_id>/delete` | Remove discussion | Owner | 403 or 404 |
| Web | POST | `/resumes/<int:resume_id>/comments` | Review, follow up or reply | Viewer | 404, invalid review 400 |
| Web | GET | `/comments/<int:comment_id>/reply` | Open reply form | Viewer, top-level parent | 404 |
| Web | GET POST | `/comments/<int:comment_id>/edit` | Edit feedback | Author with access | 403 or 404 |
| Web | GET | `/comments/<int:comment_id>/delete` | Confirm removal | Author | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/delete` | Withdraw own feedback even after link rotation | Author | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/rating` | Choose helpfulness | Rater | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/rating/delete` | Remove rating | Rater | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/specificity` | Score specificity | Rater | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/applied` | Mark advice used | Rater | 403 or 404 |
| Web | POST | `/comments/<int:comment_id>/exaggeration` | Flag advice | Rater | 403 or 404 |

## Internal feedback service

All API paths except the two probes require the service credential and an
existing member identity from the web process (401 otherwise). Viewer checks
use the supplied share grants. The API can return 404 for a hidden résumé
before it checks ownership. Invalid payloads can return 400.

| Service | Methods | Path | Purpose | Allowed | Denied or missing |
|---|---|---|---|---|---|
| API | GET | `/health` | Process status | Anyone | Public |
| API | GET | `/ready` | Storage readiness | Anyone | 503 if unavailable |
| API | GET POST | `/api/resumes` | List public or own records, or publish | Member, allowance to post | 403 without allowance |
| API | GET PATCH DELETE | `/api/resumes/<int:resume_id>` | Read, edit or remove | Viewer reads, owner changes | 403 or 404 |
| API | POST | `/api/resumes/<int:resume_id>/share-link` | Rotate link | Owner | 403 or 404 |
| API | POST | `/api/shared-resume` | Resolve token | Member with current token | 404 |
| API | GET POST | `/api/resumes/<int:resume_id>/comments` | List or add feedback | Viewer | 404 |
| API | GET PATCH DELETE | `/api/comments/<int:comment_id>` | Read, edit or remove | Viewer reads, author edits with access or reads and deletes own after revocation | 403 or 404 |
| API | PUT DELETE | `/api/comments/<int:comment_id>/rating` | Set or remove helpfulness | Rater | 403 or 404 |
| API | PUT | `/api/comments/<int:comment_id>/specificity` | Score specificity | Rater | 403 or 404 |
| API | PUT | `/api/comments/<int:comment_id>/applied` | Record use | Rater | 403 or 404 |
| API | PUT | `/api/comments/<int:comment_id>/exaggeration` | Flag advice | Rater | 403 or 404 |
| API | GET | `/api/resumes/<int:resume_id>/ratings` | List ratings | Viewer | 404 |
| API | GET | `/api/reviewers/<int:user_id>` | Read reputation | Member | 404 |
