"""Create fictional local fixtures in a single SQLite transaction."""

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash, generate_password_hash

from backend.comments import review_content
from backend.models import Comment, CommentRating, Resume, ReviewCredit, User
from backend.sqlite_storage import snapshot


# Public examples for disposable local databases only.
DEMO_PASSWORD = "fictional-demo-only"
EXAMPLES = (
    ("jordan@example.com", "Jordan", "Software engineering", "Built a library search page."),
    ("casey@example.com", "Casey", "Data science", "Compared two library traffic forecasts."),
    ("sam@example.com", "Sam", "Finance", "Planned the library book budget."),
)


def add_discussion(db, owner, reviewer, field, text):
    """Keep the review, reply, credit and rating attached to one saved version."""
    resume = Resume(user_id=owner.id, content=text, target_field=field,
                    feedback_request="How can I make the result clearer?")
    db.add(resume)
    db.flush()
    revision = snapshot(resume)
    db.add(revision)
    db.flush()
    content, error = review_content({
        "clarity": "Say who used the result.",
        "formatting": "Keep this as a single bullet.",
        "role_fit": "Name the tool you used.",
        "top_changes": "Add a specific example and only report results you measured.",
    })
    if error:
        raise click.ClickException(error)
    review = Comment(resume_id=resume.id, author_id=reviewer.id, content=content,
                     revision_id=revision.id, line_number=1, line_text=text, review_seconds=900)
    db.add(review)
    db.flush()
    db.add(Comment(resume_id=resume.id, author_id=owner.id, revision_id=revision.id,
                   parent_id=review.id, content="Would a short example from the library help?"))
    db.add(ReviewCredit(reviewer_id=reviewer.id, resume_id=resume.id))
    db.add(CommentRating(comment_id=review.id, rater_id=owner.id, helpful=1, specific=1))


@click.command("seed-demo")
@with_appcontext
def seed_demo():
    """Populate an initialized, local demo database without changing existing accounts."""
    app = current_app
    engine = app.extensions.get("database_engine")
    if (app.config["DATABASE_URL"] or app.config["FEEDBACK_API_URL"]
            or engine is None or engine.dialect.name != "sqlite"):
        raise click.ClickException("Demo data requires local SQLite without a feedback service.")

    addresses = {row[0] for row in EXAMPLES}
    with Session(engine) as db, db.begin():
        if not inspect(db.connection()).has_table("users"):
            raise click.ClickException("Run init-db on a fresh local database before seed-demo.")
        users = {}
        for user in db.scalars(select(User)):
            if user.email not in addresses or not check_password_hash(user.password_hash, DEMO_PASSWORD):
                raise click.ClickException("A non-demo account exists. Use a fresh local database.")
            users[user.email] = user

        new_addresses = set()
        for email, name, field, _ in EXAMPLES:
            if email in users:
                continue
            users[email] = User(email=email, display_name=name, review_fields=field,
                                password_hash=generate_password_hash(DEMO_PASSWORD), resumes_posted=1)
            db.add(users[email])
            new_addresses.add(email)
        db.flush()
        for index, (email, _, field, text) in enumerate(EXAMPLES):
            if email in new_addresses:
                reviewer_email = EXAMPLES[index - 1][0]
                add_discussion(db, users[email], users[reviewer_email], field, text)
    click.echo(f"Added {len(new_addresses)} fictional accounts and discussions.")
