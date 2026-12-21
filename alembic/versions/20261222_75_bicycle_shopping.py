"""Isolated bicycle shopping state. No activation, backfill or existing row changes."""
from alembic import op
revision='20261222_75'
down_revision='20261221_74'
branch_labels=depends_on=None

def upgrade():
    import bicycle_shopping_models as m
    for model in [m.BicycleShoppingSession,m.BicycleShoppingMessage,m.BicyclePreferenceReceipt]:model.__table__.create(op.get_bind(),checkfirst=True)

def downgrade():
    # Retain cart/receipt history and references during application rollback.
    pass
