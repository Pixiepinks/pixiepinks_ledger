"""Secure first-admin provisioning and shared database login throttling."""
import logging
import secrets
import time

from sqlalchemy import case, or_
from sqlalchemy.exc import IntegrityError
from utils_auth import hash_password, verify_password

logger = logging.getLogger(__name__)
LOGIN_ATTEMPT_LIMIT = 8
LOGIN_WINDOW_SECONDS = 300
# A randomly generated dummy hash keeps unknown-user verification comparable.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def ensure_admin(db, password, *, production):
    from models import User

    # Bootstrap is one-time only. Never update or reactivate an existing admin.
    any_admin = db.query(User).filter_by(role="ADMIN").first()
    if any_admin:
        return
    if db.query(User).filter_by(username="admin").first():
        raise RuntimeError("Admin bootstrap blocked: reserved username already exists")
    if not password:
        if production:
            raise RuntimeError("First admin requires a secure ADMIN_PASSWORD variable")
        logger.warning("No admin provisioned. Set ADMIN_PASSWORD for first-time local setup.")
        return
    if len(password) < 16 or len(password.encode("utf-8")) > 72 or not password.strip() or "\x00" in password:
        raise RuntimeError("ADMIN_PASSWORD must be at least 16 characters and at most 72 UTF-8 bytes")
    db.add(User(username="admin", password_hash=hash_password(password), role="ADMIN"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Two app instances may bootstrap together; never overwrite the winner.
        if not db.query(User).filter_by(username="admin", role="ADMIN").first():
            raise


def reserve_login_attempt(db, user_id, *, now=None):
    """Return 0 if reserved, otherwise seconds until another attempt is allowed.

    One bucket per real account, plus a shared unknown-account bucket. No
    caller-supplied proxy headers, unbounded usernames, or in-process counters.
    The atomic UPSERT works across concurrent workers on PostgreSQL and SQLite.
    Commit before any expensive password check so parallel guesses cannot bypass.
    """
    from models import LoginAttemptWindow

    table = LoginAttemptWindow.__table__
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError("Unsupported login throttle database")
    now = int(time.time()) if now is None else int(now)
    bucket = user_id if user_id is not None else 0
    expired = table.c.window_end <= now
    stmt = insert(table).values(bucket=bucket, attempts=1, window_end=now + LOGIN_WINDOW_SECONDS)
    stmt = stmt.on_conflict_do_update(
        index_elements=[table.c.bucket],
        set_={
            "attempts": case((expired, 1), else_=table.c.attempts + 1),
            "window_end": case((expired, now + LOGIN_WINDOW_SECONDS), else_=table.c.window_end),
        },
        where=or_(expired, table.c.attempts < LOGIN_ATTEMPT_LIMIT),
    ).returning(table.c.window_end)
    allowed = db.execute(stmt).scalar_one_or_none()
    if allowed is not None:
        db.commit()
        return 0
    window_end = db.query(LoginAttemptWindow.window_end).filter_by(bucket=bucket).scalar()
    db.commit()
    return max(1, (window_end or now + LOGIN_WINDOW_SECONDS) - now)


def verify_login_password(user, password):
    if len(password.encode("utf-8")) > 72 or "\x00" in password:
        return False
    active = user is not None and user.is_active
    candidate = user.password_hash if active else _DUMMY_HASH
    try:
        matched = verify_password(password, candidate)
    except (ValueError, TypeError):
        return False
    return bool(active and matched)


def clear_login_attempts(db, user_id):
    from models import LoginAttemptWindow
    db.query(LoginAttemptWindow).filter_by(bucket=user_id).delete(synchronize_session=False)
    db.commit()
