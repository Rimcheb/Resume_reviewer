"""Implement storage operations using SQLite or Postgres with SQLAlchemy."""
import secrets
from pathlib import Path
from datetime import datetime, timedelta, timezone
import click
from flask import current_app, g
from flask.cli import with_appcontext
from sqlalchemy import case, create_engine, event, inspect, select, func, delete, update, literal
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from backend import review_credits
from backend.database import ClaimUnavailable, ReviewerAlreadyHasClaim
from backend.fields import normalize_field, postgres_field
from backend.models import Base, Comment, CommentRating, Resume, ResumeRevision, ReviewClaim, ReviewCredit, ReviewStart, User
from backend.sqlite_upgrade import (
    SCHEMA_VERSION, backup_db_command, postgres_timestamp_upgrades, upgrade_db_command, upgrade_postgres_command,
)


def insert(model):
    """Use the upsert supported by the current database."""
    if get_db().get_bind().dialect.name == "postgresql":
        return postgres_insert(model)
    return sqlite_insert(model)


def configure_connection(connection, connection_record):
    """Let SQLAlchemy start transactions and enforce SQLite foreign keys."""
    connection.isolation_level = None
    connection.execute("PRAGMA foreign_keys = ON")
    # Use the same lowercase rules as other storage implementations.
    connection.create_function("lowercase", 1, str.lower)
    connection.create_function("canonical_field", 1, normalize_field, deterministic=True)


def enable_feedback_wal(connection, connection_record):
    """Let the feedback service commit while the web request still reads SQLite."""
    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if mode.lower() != "wal":
        raise RuntimeError("The separate feedback service needs SQLite WAL or PostgreSQL.")


def begin_transaction(connection):
    """Start a real transaction, including for table creation and reads."""
    connection.exec_driver_sql("BEGIN")


def get_db():
    """Reuse one ORM session during this request."""
    if "db" not in g:
        g.db = Session(current_app.extensions["database_engine"])
    return g.db


def close_db(error=None):
    """Close the session; close also rolls back any unfinished transaction."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the model tables atomically, only when no tables exist."""
    engine = current_app.extensions["database_engine"]
    if engine.dialect.name == "sqlite":
        Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with engine.begin() as connection:
        if inspect(connection).get_table_names():
            raise click.ClickException("Database already has tables. Nothing was changed.")
        Base.metadata.create_all(connection)
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")


@click.command("init-db")
@with_appcontext
def init_db_command():
    """Expose initial table creation as an explicit terminal command."""
    init_db()
    click.echo("Database initialized.")


def init_app(app):
    """Use Postgres when configured, otherwise keep the local SQLite setup."""
    if app.config["DATABASE_URL"]:
        url = make_url(app.config["DATABASE_URL"])
        if url.get_backend_name() not in {"postgres", "postgresql"}:
            raise RuntimeError("DATABASE_URL must point to Postgres.")
        app.cli.add_command(upgrade_postgres_command)
        url = url.set(drivername="postgresql+psycopg")
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                               connect_args={"prepare_threshold": None})
    else:
        url = URL.create("sqlite", database=str(Path(app.config["DATABASE"]).resolve()))
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
        if app.config.get("FEEDBACK_API_URL"):
            # Journal mode persists on the file. Set it before the first read transaction.
            event.listen(engine, "first_connect", enable_feedback_wal)
        event.listen(engine, "connect", configure_connection)
        event.listen(engine, "begin", begin_transaction)
        app.cli.add_command(upgrade_db_command)
        app.cli.add_command(backup_db_command)
    app.extensions["database_engine"] = engine
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)


def user_data(user):
    """Copy a database object into a plain record that works outside a session."""
    if user is None:
        return None
    return {"id": user.id, "email": user.email, "password_hash": user.password_hash,
            "display_name": user.display_name or "Reviewer",
            "review_fields": [field for field in user.review_fields.split("\n") if field],
            "expertise_bio": user.expertise_bio}


def get_user_by_email(email):
    """Find one user using a parameterized query."""
    user = get_db().scalar(select(User).where(User.email == email))
    return user_data(user)


def get_user_by_id(user_id):
    """Find one user by primary key."""
    return user_data(get_db().get(User, user_id))


def create_user(email, password_hash, display_name="", *, review_fields=()):
    """Save one user atomically; return None if the email already exists."""
    db = get_db()
    user = User(email=email, password_hash=password_hash, display_name=display_name,
                review_fields="\n".join(review_fields))
    try:
        db.add(user)
        db.flush()  # Get the new ID before committing and expiring the ORM object.
        result = user_data(user)
        db.commit()
    except IntegrityError:
        db.rollback()
        if get_user_by_email(email) is not None:
            return None
        raise
    except Exception:
        db.rollback()
        raise
    return result


def update_review_fields(user_id, review_fields):
    """Replace the fields this member says they can review."""
    db = get_db()
    user = db.get(User, user_id)
    if user is None:
        return False
    user.review_fields = "\n".join(review_fields)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def utc_timestamp(value):
    """Normalize offset-aware database timestamps before the UI labels them UTC."""
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return value  # SQLite CURRENT_TIMESTAMP already stores UTC.
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def resume_data(resume, has_peer_feedback=False):
    """Copy a resume without exposing account details or an ORM object."""
    if resume is None:
        return None
    return {
        "id": resume.id,
        "user_id": resume.user_id,
        "content": resume.content,
        "content_format": resume.content_format,
        "created_at": utc_timestamp(resume.created_at),
        "target_field": resume.target_field,
        "feedback_request": resume.feedback_request,
        "share_token": resume.share_token,
        "has_peer_feedback": has_peer_feedback,
    }


def create_resume(user_id, content, target_field, feedback_request, share_token=None, *, content_format="plain"):
    """Consume an available post and insert the resume in the same transaction."""
    db = get_db()
    # Deleting a resume never returns a post to the allowance.
    spend_post = update(User).where(User.id == user_id).values(resumes_posted=User.resumes_posted + 1)
    spend_post = spend_post.where(User.resumes_posted < review_credits.FREE_POSTS + review_credit_count(user_id))
    try:
        if db.get_bind().dialect.name == "sqlite":
            # End the route's read transaction before making the conditional update the first write.
            # Two SQLite read transactions cannot both upgrade their locks to write.
            db.rollback()
        result = db.execute(spend_post.execution_options(synchronize_session=False))
        if result.rowcount == 0:
            db.rollback()
            return None
        resume = Resume(user_id=user_id, content=content, target_field=target_field,
                        feedback_request=feedback_request, share_token=share_token, content_format=content_format)
        db.add(resume)
        db.flush()
        db.add(snapshot(resume))
        result = resume_data(resume)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result


def resume_query():
    """Select resumes and whether someone other than the owner has commented."""
    peer_feedback = select(Comment.id).where(
        Comment.resume_id == Resume.id,
        Comment.author_id != Resume.user_id,
        Comment.is_deleted == 0,
    ).exists()
    return select(Resume, peer_feedback)


def get_resume_by_id(resume_id):
    """Find one resume and its peer-feedback status by primary key."""
    row = get_db().execute(resume_query().where(Resume.id == resume_id)).first()
    if row is None:
        return None
    resume, has_peer_feedback = row
    return resume_data(resume, has_peer_feedback)


def get_resume_by_token(share_token):
    """Find a private resume by its share link token."""
    row = get_db().execute(resume_query().where(Resume.share_token == share_token)).first()
    if row is None:
        return None
    resume, has_peer_feedback = row
    return resume_data(resume, has_peer_feedback)


def list_resumes(user_id=None, target_field="", limit=10, offset=0, preferred_fields=(), viewer_id=None):
    """Filter, order, and limit rows in SQL; the feed hides private and claimed resumes."""
    query = resume_query()
    field = (postgres_field(Resume.target_field) if get_db().get_bind().dialect.name == "postgresql"
             else func.canonical_field(Resume.target_field))
    if user_id is not None:
        query = query.where(Resume.user_id == user_id)
    else:
        query = query.where(Resume.share_token.is_(None))  # private resumes stay off the feed
        if viewer_id is not None:
            claimed_by_other = select(ReviewClaim.id).where(
                ReviewClaim.resume_id == Resume.id, ReviewClaim.status == "open",
                ReviewClaim.reviewer_id != viewer_id, ReviewClaim.due_at >= claim_time(),
            ).exists()
            query = query.where((Resume.user_id == viewer_id) | ~claimed_by_other)
    if target_field:
        category = normalize_field(target_field)
        if category is None:
            return []
        query = query.where(field == category)
    order = [Resume.created_at.desc(), Resume.id.desc()]
    if preferred_fields:  # same alias-aware category as the filter, so "SWE" counts as Software engineering
        order.insert(0, case((field.in_(preferred_fields), 0), else_=1))
    query = query.order_by(*order)
    rows = get_db().execute(query.limit(limit).offset(offset)).all()
    records = []
    for resume, has_peer_feedback in rows:
        records.append(resume_data(resume, has_peer_feedback))
    return records


def comment_data(comment):
    """Copy a comment without exposing account details or an ORM object."""
    if comment is None:
        return None
    return {
        "id": comment.id, "resume_id": comment.resume_id, "author_id": comment.author_id,
        "content": comment.content, "created_at": utc_timestamp(comment.created_at),
        "pushes_exaggeration": comment.pushes_exaggeration,
        "revision_id": comment.revision_id,
        "parent_id": comment.parent_id,
        "is_deleted": bool(comment.is_deleted),
        "applied": comment.applied,
        "review_seconds": comment.review_seconds,
        "line_number": comment.line_number,
        "line_text": comment.line_text,
    }


def lock_postgres_review_resume(db, resume_id):
    """Lock the parent on Postgres and report whether it still exists."""
    if db.get_bind().dialect.name != "postgresql":
        return True
    query = select(Resume.id).where(Resume.id == resume_id).with_for_update(key_share=True)
    return db.scalar(query) is not None


def create_comment(resume_id, author_id, content, review_seconds=None, line_number=None, line_text=None, *,
                   revision_id=None, parent_id=None, review_started_at=None):
    """Consume the checked timer, save the comment, and award credit atomically."""
    db = get_db()
    try:
        sqlite = db.get_bind().dialect.name == "sqlite"
        if sqlite:
            db.rollback()  # End the read transaction before the first write.
        elif not lock_postgres_review_resume(db, resume_id):
            db.rollback()
            return None
        if parent_id is not None:
            review_seconds = None  # Direct replies never consume a review timer.
        if review_seconds is not None:
            timer = delete(ReviewStart).where(
                ReviewStart.resume_id == resume_id, ReviewStart.reviewer_id == author_id,
                ReviewStart.started_at == review_started_at,
            ).returning(ReviewStart.id)
            if db.scalar(timer) is None:
                db.rollback()
                return None
        invalid_context = None
        if parent_id is not None:
            parent = db.get(Comment, parent_id)
            if (parent is None or parent.resume_id != resume_id
                    or parent.is_deleted or parent.parent_id is not None):
                invalid_context = "Choose an available original comment on this résumé."
            else:
                revision_id = parent.revision_id
        if invalid_context is None and revision_id is not None:
            revision = db.get(ResumeRevision, revision_id)
            if revision is None or revision.resume_id != resume_id:
                invalid_context = "Revision does not belong to this résumé."
        if invalid_context is not None:
            if sqlite and db.get(Resume, resume_id) is None:
                db.rollback()
                return None
            raise ValueError(invalid_context)
        if sqlite and review_seconds is None:
            # Check the parent in the same statement that inserts the follow-up.
            followup = select(
                Resume.id, literal(author_id), literal(content), literal(line_number), literal(line_text),
                literal(revision_id), literal(parent_id),
            ).where(Resume.id == resume_id)
            statement = sqlite_insert(Comment).from_select(
                ["resume_id", "author_id", "content", "line_number", "line_text", "revision_id", "parent_id"], followup,
            ).returning(Comment)
            comment = db.scalar(statement)
            if comment is None:
                db.rollback()
                return None
        else:
            comment = Comment(resume_id=resume_id, author_id=author_id, content=content,
                              review_seconds=review_seconds, line_number=line_number, line_text=line_text,
                              revision_id=revision_id, parent_id=parent_id)
            db.add(comment)
            db.flush()
        if review_seconds is not None and parent_id is None:
            # A reply or a follow-up cannot finish a claim.
            db.execute(update(ReviewClaim).where(
                ReviewClaim.resume_id == resume_id, ReviewClaim.reviewer_id == author_id,
                ReviewClaim.status == "open",
            ).values(status=case((ReviewClaim.due_at >= claim_time(), "done"), else_="expired")))
        if parent_id is None and db.get(Resume, resume_id).user_id != author_id:  # reviewing someone else earns one credit per resume
            db.execute(insert(ReviewCredit).values(reviewer_id=author_id, resume_id=resume_id)
                       .on_conflict_do_nothing(index_elements=["reviewer_id", "resume_id"]))
        result = comment_data(comment)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result


def list_comments(resume_id):
    """List original comments in order, each followed by its replies in order."""
    query = select(Comment, User.display_name).join(User, User.id == Comment.author_id).where(Comment.resume_id == resume_id)
    query = query.order_by(Comment.created_at, Comment.id)
    records = []
    for comment, display_name in get_db().execute(query):
        record = comment_data(comment)
        record["author_display_name"] = display_name or "Reviewer"
        records.append(record)
    children = {}
    for record in records:
        if record["parent_id"] is not None:
            children.setdefault(record["parent_id"], []).append(record)
    grouped = []
    for record in records:
        if record["parent_id"] is None:
            grouped.append(record)
            grouped.extend(children.get(record["id"], []))
    return grouped


def get_comment_by_id(comment_id):
    """Find a comment by primary key and return a plain record."""
    return comment_data(get_db().get(Comment, comment_id))


def replace_share_link(resume_id, owner_id):
    """Rotate only the token, preserving edits made by other requests."""
    db = get_db()
    try:
        result = db.execute(update(Resume).where(
            Resume.id == resume_id, Resume.user_id == owner_id, Resume.share_token.is_not(None)
        ).values(share_token=secrets.token_urlsafe(16)))
        db.commit()
        return result.rowcount == 1
    except Exception:
        db.rollback()
        raise


def update_resume(resume_id, content, target_field, feedback_request, share_token=..., *, content_format="plain"):
    """Change only the editable fields, keeping ownership, creation time, and comments.

    Visibility changes only when share_token is passed explicitly (... means keep it).
    """
    db = get_db()
    try:
        resume = db.get(Resume, resume_id)
        if resume is None:
            return False
        resume.content = content
        resume.content_format = content_format
        resume.target_field = target_field
        resume.feedback_request = feedback_request
        if db.is_modified(resume):
            db.add(snapshot(resume))
        if share_token is not ...:
            resume.share_token = share_token
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def start_review(resume_id, reviewer_id, now):
    """Record the first time this reviewer opened the resume and return that time."""
    db = get_db()
    # A resume removed after the detail page read leaves nothing to insert.
    start = select(Resume.id, literal(reviewer_id), literal(now)).where(Resume.id == resume_id)
    statement = insert(ReviewStart).from_select(
        ["resume_id", "reviewer_id", "started_at"], start
    ).on_conflict_do_update(
        index_elements=["resume_id", "reviewer_id"], set_={"started_at": ReviewStart.started_at},
    ).returning(ReviewStart.started_at)
    try:
        if db.get_bind().dialect.name == "sqlite":
            db.rollback()  # Begin with the timer write instead of upgrading a read lock.
        lock_postgres_review_resume(db, resume_id)
        started_at = db.scalar(statement)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return started_at


def get_review_start(resume_id, reviewer_id):
    """Return when this reviewer opened the resume, or None if they have not."""
    return get_db().scalar(select(ReviewStart.started_at).where(
        ReviewStart.resume_id == resume_id, ReviewStart.reviewer_id == reviewer_id
    ))


def delete_resume(resume_id):
    """Delete children before their parent in one transaction, preserving foreign keys."""
    db = get_db()
    try:
        resume = db.get(Resume, resume_id, with_for_update={"key_share": True})
        if resume is None:
            return False
        # Reviewers keep their credit, detached so a new resume reusing this id earns its own.
        db.execute(update(ReviewCredit).where(ReviewCredit.resume_id == resume_id).values(resume_id=None))
        comment_ids = select(Comment.id).where(Comment.resume_id == resume_id)
        db.execute(delete(CommentRating).where(CommentRating.comment_id.in_(comment_ids)))
        db.execute(delete(ReviewClaim).where(ReviewClaim.resume_id == resume_id))
        db.execute(delete(ReviewStart).where(ReviewStart.resume_id == resume_id))
        db.execute(delete(Comment).where(Comment.resume_id == resume_id))
        db.execute(delete(ResumeRevision).where(ResumeRevision.resume_id == resume_id))
        db.delete(resume)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def update_comment(comment_id, content):
    """Change comment text, keeping author, resume and creation time.

    The owner's rating and "I used this" mark were for the old text, so changed text
    clears them; otherwise a reviewer could edit endorsed advice into something else.
    """
    db = get_db()
    try:
        comment = db.get(Comment, comment_id)
        if comment is None or comment.is_deleted:
            return False
        if comment.content != content:
            comment.applied = 0
            db.execute(delete(CommentRating).where(CommentRating.comment_id == comment_id))
        comment.content = content
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def flag_exaggeration(comment_id, flagged):
    """Set or clear the owner's 'pushes me to exaggerate' flag on one comment."""
    db = get_db()
    try:
        comment = db.get(Comment, comment_id)
        if comment is None or comment.is_deleted:
            return False
        comment.pushes_exaggeration = flagged
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def delete_comment(comment_id):
    """Delete a single comment and roll back a failed write."""
    db = get_db()
    try:
        comment = db.get(Comment, comment_id)
        if comment is None:
            return False
        resume_id, author_id = comment.resume_id, comment.author_id
        lock_postgres_review_resume(db, resume_id)
        db.execute(delete(CommentRating).where(CommentRating.comment_id == comment_id))
        active = (Comment.id == comment_id, Comment.is_deleted == 0)
        has_replies = db.scalar(select(Comment.id).where(Comment.parent_id == comment_id).limit(1))
        if has_replies is not None:
            # Preserve the parent for its replies, but withdraw the original review.
            removal = update(Comment).where(*active).values(
                content="Comment deleted.", pushes_exaggeration=0, applied=0, is_deleted=1,
            )
        else:
            removal = delete(Comment).where(*active)
        if db.execute(removal).rowcount == 0:
            db.rollback()
            return False
        # Withdrawing your last comment on a resume gives back its credit.
        still_reviewed = select(Comment.id).where(
            Comment.resume_id == resume_id, Comment.author_id == author_id,
            Comment.is_deleted == 0, Comment.parent_id.is_(None),
        ).exists()
        db.execute(delete(ReviewCredit).where(
            ReviewCredit.reviewer_id == author_id, ReviewCredit.resume_id == resume_id, ~still_reviewed,
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def save_rating(comment_id, rater_id, helpful):
    """Use the unique key to insert or update one rating in a single statement."""
    db = get_db()
    statement = insert(CommentRating).values(
        comment_id=comment_id, rater_id=rater_id, helpful=helpful
    )
    statement = statement.on_conflict_do_update(
        index_elements=["comment_id", "rater_id"], set_={"helpful": helpful}
    )
    try:
        db.execute(statement)
        db.commit()
    except Exception:
        db.rollback()
        raise


def save_specificity(comment_id, rater_id, specific):
    """Add a specific/vague decision to an existing rating; False if there is none yet."""
    db = get_db()
    rating = db.scalar(select(CommentRating).where(
        CommentRating.comment_id == comment_id, CommentRating.rater_id == rater_id
    ))
    if rating is None:
        return False
    rating.specific = specific
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return True


def delete_rating(comment_id, rater_id):
    """Delete only the authorized owner's rating, in one transaction."""
    db = get_db()
    try:
        db.execute(delete(CommentRating).where(
            CommentRating.comment_id == comment_id, CommentRating.rater_id == rater_id
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise


def mark_applied(comment_id, applied):
    """Record whether the resume owner applied this comment's advice."""
    db = get_db()
    comment = db.get(Comment, comment_id)
    if comment is None:
        return False
    comment.applied = applied
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return True


def eligible_ratings():
    """Exclude ratings by non-owners and ratings on self-comments."""
    return select(CommentRating).join(Comment).join(Resume).where(
        CommentRating.rater_id == Resume.user_id,
        Comment.author_id != Resume.user_id,
        Comment.is_deleted == 0,
    )


def list_ratings(resume_id):
    """Read valid ratings for this discussion without loading account details."""
    query = eligible_ratings().where(Resume.id == resume_id)
    ratings = {}
    for rating in get_db().scalars(query):
        ratings[rating.comment_id] = {"helpful": rating.helpful, "specific": rating.specific}
    return ratings


def get_reputation(user_id):
    """Derive counts in SQL so changes and deletions cannot leave stale totals."""
    query = eligible_ratings().where(Comment.author_id == user_id)
    query = query.with_only_columns(
        func.sum(CommentRating.helpful), func.count(CommentRating.id),
        func.sum(CommentRating.specific), func.count(CommentRating.specific),
    )
    helpful, total, specific, specific_total = get_db().execute(query).one()
    applied = get_db().scalar(
        select(func.count(Comment.id)).join(Resume).where(
            Comment.author_id == user_id, Comment.applied == 1, Resume.user_id != user_id,
        )
    )
    return {
        "helpful": helpful or 0, "total": total, "percentage": percent(helpful, total),
        "specific": specific or 0, "specific_total": specific_total,
        "specific_percentage": percent(specific, specific_total), "applied": applied,
    }


def percent(part, whole):
    """Whole-number percentage, or None when nothing was rated."""
    return round(100 * (part or 0) / whole) if whole else None


def claim_data(claim):
    """Copy a claim into a plain record."""
    if claim is None:
        return None
    return {"id": claim.id, "resume_id": claim.resume_id, "reviewer_id": claim.reviewer_id,
            "claimed_at": claim.claimed_at, "due_at": claim.due_at, "status": claim.status}


def claim_time(hours=0):
    """Use the same sortable UTC deadline format on SQLite and PostgreSQL."""
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def get_open_claim(resume_id):
    """Expiry takes effect as soon as the deadline passes, without a write on GET."""
    return claim_data(get_db().scalar(select(ReviewClaim).where(
        ReviewClaim.resume_id == resume_id, ReviewClaim.status == "open",
        ReviewClaim.due_at >= claim_time(),
    )))


def claim_review(resume_id, reviewer_id, hours):
    """Free expired claims for the reviewer or résumé and reserve a new claim atomically.

    Returns None when the résumé is already claimed. Raises ReviewerAlreadyHasClaim
    when the reviewer is already working on a claim.
    """
    db = get_db()
    db.rollback()  # End the request's read transaction before competing for the write lock.
    try:
        db.execute(update(ReviewClaim).where(
            ReviewClaim.status == "open", ReviewClaim.due_at < claim_time(),
            (ReviewClaim.resume_id == resume_id) | (ReviewClaim.reviewer_id == reviewer_id),
        ).values(status="expired"))
        claim = ReviewClaim(resume_id=resume_id, reviewer_id=reviewer_id,
                            due_at=claim_time(hours))
        db.add(claim)
        db.flush()
        db.refresh(claim)
        result = claim_data(claim)
        db.commit()
    except IntegrityError:
        db.rollback()
        active = db.scalar(select(ReviewClaim.id).where(
            ReviewClaim.reviewer_id == reviewer_id, ReviewClaim.status == "open",
            ReviewClaim.due_at >= claim_time(),
        ))
        if active is not None:
            raise ReviewerAlreadyHasClaim() from None
        if get_open_claim(resume_id) is not None:
            return None
        raise ClaimUnavailable() from None
    except OperationalError as error:
        db.rollback()
        raise ClaimUnavailable() from error
    except SQLAlchemyError:
        db.rollback()
        raise
    return result


def get_reliability(user_id):
    """Count claimed reviews finished on time versus missed, and the on-time percentage."""
    rows = dict(get_db().execute(
        select(ReviewClaim.status, func.count(ReviewClaim.id))
        .where(ReviewClaim.reviewer_id == user_id,
               (ReviewClaim.status != "open") | (ReviewClaim.due_at < claim_time()))
        .group_by(ReviewClaim.status)
    ).all())
    done = rows.get("done", 0)
    expired = rows.get("expired", 0) + rows.get("open", 0)
    total = done + expired
    return {"done": done, "expired": expired, "total": total,
            "percentage": round(100 * done / total) if total else None}


def review_credit_count(user_id):
    """A SQL expression counting one member's earned review credits."""
    return select(func.count(ReviewCredit.id)).where(ReviewCredit.reviewer_id == user_id).scalar_subquery()


def review_balance(user_id):
    """Read earned and spent posts from the same database snapshot."""
    posted_count = select(User.resumes_posted).where(User.id == user_id).scalar_subquery()
    given, posted = get_db().execute(select(review_credit_count(user_id), posted_count)).one()
    return {"given": given, "posted": posted}


def is_ready():
    """Check the database file, schema version and mapped columns without writing."""
    engine = current_app.extensions["database_engine"]
    sqlite = engine.dialect.name == "sqlite"
    if sqlite and not Path(current_app.config["DATABASE"]).is_file():
        return False
    try:
        with engine.connect() as connection:
            if sqlite and connection.exec_driver_sql("PRAGMA user_version").scalar() != SCHEMA_VERSION:
                return False
            for table in Base.metadata.sorted_tables:
                connection.execute(select(table).limit(0))
            if not sqlite and postgres_timestamp_upgrades(connection):
                return False
    except SQLAlchemyError:
        return False
    return True


def update_display_name(user_id, display_name):
    """Save an account name atomically."""
    db = get_db()
    try:
        user = db.get(User, user_id)
        if user is None:
            return False
        user.display_name = display_name
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def update_profile(user_id, display_name, bio, review_fields):
    """Save all validated reviewer profile settings in one transaction."""
    db = get_db()
    try:
        user = db.get(User, user_id)
        if user is None:
            return False
        user.display_name = display_name
        user.expertise_bio = bio
        user.review_fields = "\n".join(review_fields)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def snapshot(resume):
    """Copy the résumé and its feedback request as they appear now."""
    return ResumeRevision(
        resume_id=resume.id, content=resume.content, content_format=resume.content_format,
        target_field=resume.target_field, feedback_request=resume.feedback_request,
    )


def revision_data(revision):
    """Copy a stored snapshot into a plain record."""
    if revision is None:
        return None
    return {
        "id": revision.id, "resume_id": revision.resume_id,
        "content": revision.content, "content_format": revision.content_format,
        "target_field": revision.target_field, "feedback_request": revision.feedback_request,
        "created_at": utc_timestamp(revision.created_at),
    }


def get_current_revision(resume_id):
    """Return the latest saved snapshot for this résumé."""
    query = select(ResumeRevision).where(ResumeRevision.resume_id == resume_id)
    query = query.order_by(ResumeRevision.id.desc()).limit(1)
    return revision_data(get_db().scalar(query))


def get_revision(resume_id, revision_id):
    """Look up a snapshot only within the specified résumé."""
    query = select(ResumeRevision).where(
        ResumeRevision.id == revision_id, ResumeRevision.resume_id == resume_id,
    )
    return revision_data(get_db().scalar(query))


def update_expertise_bio(user_id, bio):
    """Save the authenticated member's plain-text expertise bio atomically."""
    db = get_db()
    try:
        user = db.get(User, user_id)
        if user is None:
            return False
        user.expertise_bio = bio
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def replace_password(user_id, expected_hash, new_hash):
    """Only one concurrent use of a recovery code can replace the expected hash."""
    db = get_db()
    try:
        result = db.execute(update(User).where(
            User.id == user_id, User.password_hash == expected_hash
        ).values(password_hash=new_hash))
        db.commit()
        return result.rowcount == 1
    except Exception:
        db.rollback()
        raise
