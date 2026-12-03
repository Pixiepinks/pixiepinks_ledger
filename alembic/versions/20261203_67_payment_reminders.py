"""Add isolated payment reminder outbox; no seeds, sends, backfills or balance changes."""
from alembic import op
from sqlalchemy import text
revision='20261203_67'
down_revision='20261202_66'
branch_labels=depends_on=None
TABLES=['payment_reminder_policy','payment_reminder_permissions','payment_reminder_batches','payment_reminder_operations','payment_reminder_responses','payment_reminder_events']
def upgrade():
    import payment_reminder_models as m
    bind=op.get_bind()
    for name in TABLES:m.Base.metadata.tables[name].create(bind,checkfirst=True)
    for table in ['payment_reminder_events','payment_reminder_responses']:
        if bind.dialect.name=='postgresql':
            bind.exec_driver_sql("CREATE OR REPLACE FUNCTION payment_reminder_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'payment_reminder_immutable'; END $$")
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS payment_reminder_immutable ON {table}')
            bind.exec_driver_sql(f'CREATE TRIGGER payment_reminder_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION payment_reminder_immutable()')
        else:
            for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'payment_reminder_immutable'); END")
    protected={
        'payment_reminder_operations':['id','batch_id','actor_id','opportunity_id','conversation_id','customer_id','order_id','token_hash','snapshot','created_at'],
        'payment_reminder_batches':['id','actor_id','request_key','request_hash','selection','config_hash','created_at'],
    }
    for table,fields in protected.items():
        trigger=table+'_snapshot_immutable'
        if bind.dialect.name=='postgresql':
            condition=' OR '.join(f'to_jsonb(NEW.{f}) IS DISTINCT FROM to_jsonb(OLD.{f})' for f in fields)
            bind.exec_driver_sql(f"CREATE OR REPLACE FUNCTION {trigger}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF {condition} THEN RAISE EXCEPTION 'payment_reminder_snapshot_immutable'; END IF; RETURN NEW; END $$")
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS {trigger} ON {table}')
            bind.exec_driver_sql(f'CREATE TRIGGER {trigger} BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION {trigger}()')
        else:
            condition=' OR '.join(f'NEW.{f} IS NOT OLD.{f}' for f in fields)
            bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {trigger} BEFORE UPDATE ON {table} WHEN {condition} BEGIN SELECT RAISE(ABORT,'payment_reminder_snapshot_immutable'); END")

def downgrade():
    bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in TABLES):raise RuntimeError('Retain reminder history; disable sending flags and use compatible application rollback')
    for name in reversed(TABLES):op.drop_table(name)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql('DROP FUNCTION IF EXISTS payment_reminder_immutable()')
        for name in ['payment_reminder_operations','payment_reminder_batches']:bind.exec_driver_sql(f'DROP FUNCTION IF EXISTS {name}_snapshot_immutable()')
