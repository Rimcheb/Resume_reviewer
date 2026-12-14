"""Handle account input, password hashing, and authentication routes."""

import unicodedata

import click
from flask.cli import with_appcontext

from email_validator import EmailNotValidError, validate_email
from functools import wraps
from urllib.parse import urlsplit, unquote

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from backend import database, passwords
from backend.models import FIELDS
from backend.review_credits import remaining_posts

bp = Blueprint("auth", __name__)


def normalize_email(value):
    """Check address syntax without contacting an email server."""
    address = validate_email(value.strip(), check_deliverability=False)
    return address.normalized.lower()


def chosen_fields(form):
    """Keep only known fields from the checkboxes, in list order."""
    picked = set(form.getlist("review_fields"))
    return [field for field in FIELDS if field in picked]


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Create an account after validating the email and password."""
    email = ""
    display_name = ""
    error = None
    status = 200
    next_url = safe_next(request.args["next"]) if request.args.get("next") else None
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        try:
            email = normalize_email(email)
        except EmailNotValidError:
            error = "Enter a valid email address."

        if error is None and not passwords.valid_password(password):
            error = "Use a password with 8 to 128 characters."

        display_name = request.form.get("display_name", "").strip()
        if error is None and not valid_display_name(display_name):
            error = "Use a display name with 1 to 80 characters, without @ or control characters."

        if error is None:
            password_hash = generate_password_hash(password)
            user = database.create_user(email, password_hash, display_name,
                                        review_fields=chosen_fields(request.form))
            if user is None:
                error = "That email is already registered."
                status = 409
            else:
                flash("Your account is ready.", "success")
                return redirect(url_for("auth.login", next=next_url), code=303)
        if status == 200:
            status = 400
    return render_template("register.html", email=email, display_name=display_name, error=error,
                           next_url=next_url, fields=FIELDS, chosen=chosen_fields(request.form)), status


@bp.before_app_request
def load_user():
    """Read identity from the signed session, never from submitted form IDs."""
    g.user = None
    if request.endpoint in ("health", "ready", "version", "static"):
        return
    user_id = session.get("user_id")
    if isinstance(user_id, int):
        g.user = database.get_user_by_id(user_id)
        stamp = session.get("password_stamp")
        if g.user is None or (stamp is not None and stamp != passwords.password_stamp(g.user)):
            session.clear()
            g.user = None


def login_required(view):
    """Protect a route while keeping its original function name."""
    @wraps(view)
    def protected_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return protected_view


def safe_next(value):
    """Accept only a local absolute path for the post-login redirect."""
    decoded = value
    for _ in range(3):
        decoded = unquote(decoded)
    if decoded.startswith("//") or "\\" in decoded or any(ord(c) < 32 or ord(c) == 127 for c in decoded):
        return url_for("resumes.feed")
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return url_for("resumes.feed")
    for character in value:
        if ord(character) < 32 or ord(character) == 127:
            return url_for("resumes.feed")
    try:
        parts = urlsplit(value)
    except ValueError:
        return url_for("resumes.feed")
    if parts.scheme or parts.netloc:
        return url_for("resumes.feed")
    return value


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Check credentials and start a fresh signed session."""
    if request.args.get("reset") == "1":
        return reset_password()
    email = ""
    error = None
    next_url = safe_next(request.args.get("next", ""))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = None
        try:
            email = normalize_email(email)
        except EmailNotValidError:
            pass
        else:
            user = database.get_user_by_email(email)

        if user is not None and 8 <= len(password) <= 128:
            if check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["password_stamp"] = passwords.password_stamp(user)
                return redirect(next_url, code=303)
        error = "Email or password is incorrect."
    status = 400 if error else 200
    return render_template("login.html", email=email, error=error, next_url=next_url), status


@click.command("issue-reset")
@with_appcontext
def issue_reset():
    """Issue a private code only after an operator has verified account ownership."""
    click.confirm("Have you independently verified control of the registered mailbox?", abort=True)
    try:
        email = normalize_email(click.prompt("Registered address", hide_input=True))
    except EmailNotValidError:
        raise click.ClickException("Check the registered address.") from None
    user = database.get_user_by_email(email)
    if user is None:
        raise click.ClickException("Check the registered address.")
    click.echo("Private, single-use code. Deliver only to the verified mailbox within 15 minutes.")
    click.echo(passwords.reset_signer(user).dumps(user["id"]))


def save_password(user):
    return passwords.replace_password(
        user, request.form.get("new_password", ""), request.form.get("confirmation", "")
    )


def password_changed():
    session.clear()
    flash("Password updated. Log in with your new password.", "success")
    return redirect(url_for("auth.login"), code=303)


def reset_password():
    """Only a valid code can distinguish an existing account from a missing one."""
    if request.method == "GET":
        return render_template("reset_password.html")
    try:
        email = normalize_email(request.form.get("email", ""))
    except EmailNotValidError:
        user = None
    else:
        user = database.get_user_by_email(email)
    if not passwords.accepts_code(user, request.form.get("code", "").strip()):
        error = "Check the email and recovery code or ask for a new code."
    else:
        error = save_password(user)
    if error:
        return render_template("reset_password.html", error=error), 400
    return password_changed()


@bp.post("/logout")
@login_required
def logout():
    """Clear the session so this browser loses account access."""
    session.clear()
    return redirect(url_for("auth.login"), code=303)


def valid_display_name(value):
    """Accept a bounded public name without email addresses or control characters."""
    return 1 <= len(value) <= 80 and "@" not in value and all(
        not unicodedata.category(c).startswith("C") for c in value
    )


def account_page(error=None, bio_value=None):
    """Show posting credits and profile settings, including after a validation error."""
    balance = database.review_balance(g.user["id"])
    return render_template("account.html", balance=balance, remaining_posts=remaining_posts(balance),
                           fields=FIELDS, chosen=g.user["review_fields"], error=error, bio_value=bio_value)


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    """Show the current user's account without exposing password data."""
    if request.method == "POST" and request.form.get("action") == "change_password":
        current = request.form.get("current_password", "")
        if not passwords.valid_password(current) or not check_password_hash(g.user["password_hash"], current):
            return account_page(error="Check your current password."), 400
        error = save_password(g.user)
        if error:
            return account_page(error=error), 400
        return password_changed()
    if request.method == "POST":
        display_name = request.form.get("display_name", "").strip()
        if not valid_display_name(display_name):
            return account_page(error="Use a display name with 1 to 80 characters, without @ or control characters."), 400
        database.update_display_name(g.user["id"], display_name)
        flash("Display name updated.")
        return redirect(url_for("auth.account"), code=303)
    return account_page()


@bp.get("/")
def index():
    """Send users to the appropriate starting page."""
    if g.user is None:
        return redirect(url_for("auth.login"))
    return redirect(url_for("resumes.feed"))


@bp.post("/account/fields")
@login_required
def review_fields():
    """Save the existing field preferences for the authenticated member."""
    database.update_review_fields(g.user["id"], chosen_fields(request.form))
    flash("Your review fields were saved.")
    return redirect(url_for("auth.account"), code=303)


@bp.post("/account/bio")
@login_required
def expertise_bio():
    """Allow members to change only their own optional public expertise bio."""
    bio = request.form.get("expertise_bio", "").strip()
    if len(bio) > 500 or any(unicodedata.category(c).startswith("C") and c not in "\n\t\r" for c in bio):
        return account_page(
            bio_value=bio, error="Keep your expertise bio within 500 characters and remove unsupported control characters."), 400
    database.update_expertise_bio(g.user["id"], bio)
    flash("Your expertise bio was saved.")
    return redirect(url_for("auth.account", _anchor="expertise"), code=303)
