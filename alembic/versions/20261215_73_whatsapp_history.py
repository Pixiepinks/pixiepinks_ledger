"""Support bidirectional conversation history seeks."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_73"
down_revision = "20261214_72"
branch_labels = depends_on = None


def upgrade():
    table = "whatsapp_conversation_messages"
    if not any(i["name"] == "ix_wam_history" for i in sa.inspect(op.get_bind()).get_indexes(table)):
        op.create_index("ix_wam_history", table, ["phone_number", "created_at", "id"])


def downgrade():
    op.drop_index("ix_wam_history", table_name="whatsapp_conversation_messages")
