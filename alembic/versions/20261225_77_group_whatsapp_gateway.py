"""Add isolated metadata-only group WhatsApp gateway tables."""
from alembic import op

revision = "20261225_77"
down_revision = "20261224_76"
branch_labels = None
depends_on = None

def upgrade():
    from group_whatsapp_gateway import GroupSLISRoute, GroupSLISSend, GroupSLISInbound
    for model in (GroupSLISRoute, GroupSLISSend, GroupSLISInbound):
        model.__table__.create(op.get_bind(), checkfirst=True)

def downgrade():
    # Keep routing receipts across rollback; never drop delivery evidence.
    pass
