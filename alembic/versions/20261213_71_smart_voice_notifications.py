"""Add optional staff voice preferences; no activation or commercial data changes."""
from alembic import op
from sqlalchemy import Column, JSON, inspect
revision = '20261213_71'
down_revision = '20261206_70'
branch_labels = depends_on = None


def upgrade():
    if 'voice_settings' not in {c['name'] for c in inspect(op.get_bind()).get_columns('staff_notification_preferences')}:
        op.add_column('staff_notification_preferences', Column('voice_settings', JSON(), nullable=True))


def downgrade():
    # Retain staff choices during application rollback. Old releases ignore this nullable column.
    pass
