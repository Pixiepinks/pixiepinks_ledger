"""Add readiness/FX/destination/ownership evidence; no seeds or asset operations."""
from alembic import op
from sqlalchemy import text
revision='20261205_69'
down_revision='20261204_68'
branch_labels=depends_on=None
TABLES=['meta_readiness_evidence','meta_fx_rates','meta_ad_destinations','meta_purchase_ownership','meta_event_verifications','meta_capi_receipts','meta_ads_metric_evidence']
def upgrade():
    import meta_phase2_models as m
    bind=op.get_bind()
    for name in TABLES:m.Base.metadata.tables[name].create(bind,checkfirst=True)
    for table in TABLES:
        if bind.dialect.name=='postgresql':
            bind.exec_driver_sql("CREATE OR REPLACE FUNCTION meta_phase2_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'meta_phase2_immutable'; END $$")
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS meta_phase2_immutable ON {table}')
            bind.exec_driver_sql(f'CREATE TRIGGER meta_phase2_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION meta_phase2_immutable()')
        else:
            for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'meta_phase2_immutable'); END")
def downgrade():
    bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in TABLES):raise RuntimeError('Retain Phase 2 evidence; use compatible code rollback')
    for name in reversed(TABLES):op.drop_table(name)
    if bind.dialect.name=='postgresql':bind.exec_driver_sql('DROP FUNCTION IF EXISTS meta_phase2_immutable()')
