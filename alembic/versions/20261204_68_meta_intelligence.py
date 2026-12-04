"""Add private prospective Meta evidence and local Purchase intents; no seeds/backfills."""
from alembic import op
from sqlalchemy import text
revision='20261204_68'
down_revision='20261203_67'
branch_labels=depends_on=None
TABLES=['meta_referral_evidence','meta_opportunity_attribution','meta_purchase_intents','meta_conversion_attempts','meta_intelligence_policy','meta_intelligence_audit']
def upgrade():
    import meta_intelligence_models as m
    bind=op.get_bind()
    for name in TABLES:m.Base.metadata.tables[name].create(bind,checkfirst=True)
    for table in ['meta_referral_evidence','meta_conversion_attempts','meta_intelligence_audit']:
        if bind.dialect.name=='postgresql':
            bind.exec_driver_sql("CREATE OR REPLACE FUNCTION meta_intelligence_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'meta_intelligence_immutable'; END $$")
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS meta_intelligence_immutable ON {table}')
            bind.exec_driver_sql(f'CREATE TRIGGER meta_intelligence_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION meta_intelligence_immutable()')
        else:
            for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'meta_intelligence_immutable'); END")
    table='meta_purchase_intents'
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE OR REPLACE FUNCTION meta_purchase_snapshot_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF OLD.attempts>0 AND (to_jsonb(NEW.snapshot) IS DISTINCT FROM to_jsonb(OLD.snapshot) OR NEW.order_id<>OLD.order_id OR NEW.event_time<>OLD.event_time OR NEW.id<>OLD.id) THEN RAISE EXCEPTION 'meta_purchase_snapshot_immutable'; END IF; RETURN NEW; END $$")
        bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS meta_purchase_snapshot_immutable ON {table}')
        bind.exec_driver_sql(f'CREATE TRIGGER meta_purchase_snapshot_immutable BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION meta_purchase_snapshot_immutable()')
    else:
        bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS meta_purchase_snapshot_immutable BEFORE UPDATE ON {table} WHEN OLD.attempts>0 AND (NEW.snapshot IS NOT OLD.snapshot OR NEW.order_id IS NOT OLD.order_id OR NEW.event_time IS NOT OLD.event_time OR NEW.id IS NOT OLD.id) BEGIN SELECT RAISE(ABORT,'meta_purchase_snapshot_immutable'); END")
def downgrade():
    bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in TABLES):raise RuntimeError('Retain Meta evidence; disable new flags and use compatible code rollback')
    for name in reversed(TABLES):op.drop_table(name)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql('DROP FUNCTION IF EXISTS meta_intelligence_immutable()')
        bind.exec_driver_sql('DROP FUNCTION IF EXISTS meta_purchase_snapshot_immutable()')
