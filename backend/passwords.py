"""Password changes and short-lived codes issued by the verified local operator."""

import hmac
from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.security import generate_password_hash

from backend import database

RESET_SECONDS = 15 * 60


def valid_password(value):
    """Accept a password of 8 to 128 characters containing at least one non-whitespace character."""
    return 8 <= len(value) <= 128 and bool(value.strip())


def password_stamp(user):
    """Bind a login to the current password without sending its stored hash."""
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode()
    value = f"login:{user['id']}:{user['password_hash']}".encode()
    return hmac.digest(key, value, "sha256").hex()


def reset_signer(user):
    """Changing the stored hash invalidates every outstanding code for this account."""
    return URLSafeTimedSerializer(current_app.secret_key, salt="reset:" + password_stamp(user))


def accepts_code(user, code):
    """Check the exact account, current hash and maximum age."""
    if not user or not code or len(code) > 512:
        return False
    try:
        return reset_signer(user).loads(code, max_age=RESET_SECONDS) == user["id"]
    except BadData:
        return False


def replace_password(user, new_password, confirmation):
    """Return a form error or save once against the hash that was checked."""
    if not valid_password(new_password):
        return "Use a password with 8 to 128 characters."
    if new_password != confirmation:
        return "The new passwords do not match."
    if not database.replace_password(user["id"], user["password_hash"], generate_password_hash(new_password)):
        return "The password has changed. Start again."
    return None
