"""Define the tables and constraints used for new databases and ORM queries."""

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint, func, text
from sqlalchemy.orm import declarative_base

Base = declarative_base()

# SQLite CURRENT_TIMESTAMP stores UTC text; Postgres can sort timestamp instants directly.
CREATED_AT_TYPE = DateTime(timezone=True).with_variant(Text(), "sqlite")

# The choices for Resume.target_field.
FIELDS = (
    "Software engineering", "Data science", "Product management", "Design (UX/UI)",
    "Finance", "Consulting", "Marketing", "Research", "Other",
)


class User(Base):
    """An account identified by its email address."""

    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(Text, nullable=False, unique=True)
    display_name = Column(Text, nullable=False, server_default="")
    password_hash = Column(Text, nullable=False)
    # Fields from FIELDS this member can review, one per line (a short, fixed list).
    review_fields = Column(Text, nullable=False, server_default="")
    expertise_bio = Column(Text, nullable=False, server_default="")
    # Only ever goes up, so deleting a resume does not free a post for reuse.
    resumes_posted = Column(Integer, nullable=False, server_default="0")
    __table_args__ = (CheckConstraint(func.length(func.trim(email)) > 0),)


class Resume(Base):
    """Pasted resume text belonging to one user."""

    __tablename__ = "resumes"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content_format = Column(Text, nullable=False, server_default="plain")
    content = Column(Text, nullable=False)
    created_at = Column(CREATED_AT_TYPE, nullable=False, server_default=func.current_timestamp())
    target_field = Column(Text, nullable=False, server_default="")
    feedback_request = Column(Text, nullable=False, server_default="")
    share_token = Column(Text)  # set = private: hidden from the feed, readable via its share link
    __table_args__ = (
        CheckConstraint(func.length(func.trim(content)) > 0),
        Index("ix_resumes_created_at_id", "created_at", "id"),
        Index("ix_resumes_user_created_at_id", "user_id", "created_at", "id"),
        Index("ix_resumes_share_token", "share_token",
              sqlite_where=share_token.is_not(None), postgresql_where=share_token.is_not(None)),
    )


class ResumeRevision(Base):
    """An immutable snapshot created when résumé content or context changes."""
    __tablename__ = "resume_revisions"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    content = Column(Text, nullable=False)
    content_format = Column(Text, nullable=False)
    target_field = Column(Text, nullable=False)
    feedback_request = Column(Text, nullable=False)
    created_at = Column(CREATED_AT_TYPE, nullable=False, server_default=func.current_timestamp())
    __table_args__ = (Index("ix_revisions_resume_id", "resume_id", "id"),)


class Comment(Base):
    """Feedback or a follow-up written by a user on a resume."""

    __tablename__ = "comments"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    applied = Column(Integer, nullable=False, server_default="0")  # owner used this advice
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    revision_id = Column(Integer, ForeignKey("resume_revisions.id"), nullable=True)
    parent_id = Column(Integer, ForeignKey("comments.id"), nullable=True)
    is_deleted = Column(Integer, nullable=False, server_default="0")
    content = Column(Text, nullable=False)
    # Set by the resume owner when advice pushes them to exaggerate or invent results.
    pushes_exaggeration = Column(Integer, nullable=False, server_default="0")
    created_at = Column(CREATED_AT_TYPE, nullable=False, server_default=func.current_timestamp())
    review_seconds = Column(Integer)  # time from opening the resume to posting; None for follow-ups
    line_number = Column(Integer)  # resume line the comment is about; None for follow-ups
    line_text = Column(Text)  # that line's text when reviewed, to notice later edits
    __table_args__ = (
        CheckConstraint(func.length(func.trim(content)) > 0),
        Index("ix_comments_resume_author", "resume_id", "author_id"),
        Index("ix_comments_resume_created_id", "resume_id", "created_at", "id"),
        Index("ix_comments_author_id", "author_id", "id"),
    )


class ReviewClaim(Base):
    """A reviewer's promise to review a resume within 48 hours.

    Status is open, done (reviewed in time) or expired (missed the deadline).
    The partial unique indexes allow one open claim per résumé and per reviewer.
    """

    __tablename__ = "review_claims"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    claimed_at = Column(CREATED_AT_TYPE, nullable=False, server_default=func.current_timestamp())
    due_at = Column(Text, nullable=False)  # UTC 'YYYY-MM-DD HH:MM:SS', like CURRENT_TIMESTAMP
    status = Column(Text, nullable=False, server_default="open")
    __table_args__ = (
        CheckConstraint("status IN ('open', 'done', 'expired')"),
        Index("ix_review_claims_one_open", "resume_id", unique=True,
              sqlite_where=text("status = 'open'"), postgresql_where=text("status = 'open'")),
        Index("ix_review_claims_one_open_per_reviewer", "reviewer_id", unique=True,
              sqlite_where=text("status = 'open'"), postgresql_where=text("status = 'open'")),
        Index("ix_review_claims_reviewer", "reviewer_id", "status"),
    )


class ReviewStart(Base):
    """When a member first opened a resume to review it; removed once the review is posted.

    Kept on the server, not in the session cookie, so an old cookie cannot be replayed
    to skip the minimum review time.
    """

    __tablename__ = "review_starts"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    started_at = Column(Integer, nullable=False)  # Unix seconds
    __table_args__ = (UniqueConstraint("resume_id", "reviewer_id"),)


class ReviewCredit(Base):
    """A resume this member reviewed for someone else; earns them one resume post.

    resume_id has no foreign key on purpose: when the owner deletes the resume it is set
    to NULL, so the credit stays and a later resume that reuses the id is credited anew.
    """

    __tablename__ = "review_credits"
    id = Column(Integer, primary_key=True)
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    resume_id = Column(Integer)
    __table_args__ = (
        UniqueConstraint("reviewer_id", "resume_id"),  # NULLs never clash
        Index("ix_review_credits_resume_id", "resume_id",
              sqlite_where=resume_id.is_not(None), postgresql_where=resume_id.is_not(None)),
    )


class CommentRating(Base):
    """One owner's helpfulness decision about a peer's comment."""

    __tablename__ = "comment_ratings"
    id = Column(Integer, primary_key=True)
    comment_id = Column(Integer, ForeignKey("comments.id"), nullable=False)
    rater_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    helpful = Column(Integer, nullable=False)
    specific = Column(Integer, CheckConstraint("specific IN (0, 1)"))  # 1 specific, 0 vague, None not rated yet
    __table_args__ = (
        CheckConstraint("helpful IN (0, 1)"),
        UniqueConstraint("comment_id", "rater_id"),
    )
