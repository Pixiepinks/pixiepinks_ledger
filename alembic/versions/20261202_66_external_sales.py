"""Prospective external channels; no attribution seeds, backfills or balances."""
from alembic import op
from sqlalchemy import text
revision='20261202_66'
down_revision='20261201_65'
branch_labels=depends_on=None

def upgrade():
    from external_sales_models import SalesChannelAccount,SalesChannelStaff,SalesAttribution,SalesEvidence,SalesTarget,ExternalSalesEvent
    bind=op.get_bind()
    for cls in [SalesChannelAccount,SalesChannelStaff,SalesAttribution,SalesEvidence,SalesTarget,ExternalSalesEvent]:cls.__table__.create(bind,checkfirst=True)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE OR REPLACE FUNCTION external_sales_event_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'external_sales_event_immutable'; END $$")
        bind.exec_driver_sql('DROP TRIGGER IF EXISTS external_sales_event_immutable ON external_sales_events')
        bind.exec_driver_sql('CREATE TRIGGER external_sales_event_immutable BEFORE UPDATE OR DELETE ON external_sales_events FOR EACH ROW EXECUTE FUNCTION external_sales_event_immutable()')
    else:
        for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS external_sales_event_no_{verb.lower()} BEFORE {verb} ON external_sales_events BEGIN SELECT RAISE(ABORT,'external_sales_event_immutable'); END")

def downgrade():
    names=['external_sales_events','sales_payment_evidence','sales_attribution','sales_targets','sales_channel_staff','sales_channel_accounts'];bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in names):raise RuntimeError('Retain external sales and audit history; disable flags and roll back compatible code instead')
    for name in names:op.drop_table(name)
    if bind.dialect.name=='postgresql':bind.exec_driver_sql('DROP FUNCTION external_sales_event_immutable()')
