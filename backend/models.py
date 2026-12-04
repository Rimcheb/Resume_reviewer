"""Define the tables and constraints used for new databases and ORM queries."""

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, Text, UniqueConstraint, func, text
from sqlalchemy.orm import declarative_base

Base = declarative_base()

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
    __table_args__ = (CheckConstraint(func.length(func.trim(email)) > 0),)


class Resume(Base):
    """Pasted resume text belonging to one user."""

    __tablename__ = "resumes"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(Text, nullable=False, server_default=func.current_timestamp())
    target_field = Column(Text, nullable=False, server_default="")
    feedback_request = Column(Text, nullable=False, server_default="")
    __table_args__ = (
        CheckConstraint(func.length(func.trim(content)) > 0),
        Index("ix_resumes_created_at_id", "created_at", "id"),
        Index("ix_resumes_user_created_at_id", "user_id", "created_at", "id"),
    )


class Comment(Base):
    """Feedback or a follow-up written by a user on a resume."""

    __tablename__ = "comments"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    applied = Column(Integer, nullable=False, server_default="0")  # owner used this advice
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    # Set by the resume owner when advice pushes them to exaggerate or invent results.
    pushes_exaggeration = Column(Integer, nullable=False, server_default="0")
    created_at = Column(Text, nullable=False, server_default=func.current_timestamp())
    __table_args__ = (
        CheckConstraint(func.length(func.trim(content)) > 0),
        Index("ix_comments_resume_author", "resume_id", "author_id"),
        Index("ix_comments_resume_created_id", "resume_id", "created_at", "id"),
        Index("ix_comments_author_id", "author_id", "id"),
    )


class ReviewClaim(Base):
    """A reviewer's promise to review a resume within 48 hours.

    status is open, done (reviewed in time) or expired (missed the deadline). The partial
    unique index lets each resume have only one open claim at a time.
    """

    __tablename__ = "review_claims"
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("resumes.id"), nullable=False)
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    claimed_at = Column(Text, nullable=False, server_default=func.current_timestamp())
    due_at = Column(Text, nullable=False)  # UTC 'YYYY-MM-DD HH:MM:SS', like CURRENT_TIMESTAMP
    status = Column(Text, nullable=False, server_default="open")
    __table_args__ = (
        CheckConstraint("status IN ('open', 'done', 'expired')"),
        Index("ix_review_claims_one_open", "resume_id", unique=True, sqlite_where=text("status = 'open'")),
        Index("ix_review_claims_reviewer", "reviewer_id", "status"),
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
