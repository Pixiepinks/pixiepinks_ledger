"""Add the archive and durable job table. No historical writes."""
from alembic import op

revision = "20261214_72"
down_revision = "20261213_71"
branch_labels = depends_on = None


def upgrade():
    import models  # register referenced history table
    from media_archive_models import MediaArchive
    MediaArchive.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Application rollback must retain staged and archived customer data.
    pass
