"""Private courier slips, notification intents and immutable audits; no backfill."""
from alembic import op
from sqlalchemy import text
revision='20261201_65'
down_revision='20261130_64'
branch_labels=depends_on=None

def upgrade():
    from courier_models import CourierImage,CourierSlip,CourierSend,CourierPolicy,CourierEvent
    bind=op.get_bind()
    for cls in [CourierImage,CourierSlip,CourierSend,CourierPolicy,CourierEvent]:cls.__table__.create(bind,checkfirst=True)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE OR REPLACE FUNCTION courier_event_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'courier_event_immutable'; END $$")
        bind.exec_driver_sql('DROP TRIGGER IF EXISTS courier_event_immutable ON courier_events')
        bind.exec_driver_sql('CREATE TRIGGER courier_event_immutable BEFORE UPDATE OR DELETE ON courier_events FOR EACH ROW EXECUTE FUNCTION courier_event_immutable()')
    else:
        for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS courier_event_no_{verb.lower()} BEFORE {verb} ON courier_events BEGIN SELECT RAISE(ABORT,'courier_event_immutable'); END")

def downgrade():
    bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in ['courier_events','courier_slips','courier_sends','courier_images','courier_policy']):raise RuntimeError('Retain courier evidence and audit history; use compatible code rollback')
    for name in ['courier_events','courier_policy','courier_sends','courier_slips','courier_images']:op.drop_table(name)
    if bind.dialect.name=='postgresql':bind.exec_driver_sql('DROP FUNCTION courier_event_immutable()')
