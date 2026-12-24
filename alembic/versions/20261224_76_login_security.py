"""Shared login attempt windows; no existing user changes."""
from alembic import op

revision = "20261224_76"
down_revision = "20261222_75"
branch_labels = depends_on = None


def upgrade():
    from models import LoginAttemptWindow
    LoginAttemptWindow.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Preserve short-lived security counters on application rollback.
    pass
