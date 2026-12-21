"""Add isolated invoice documents/outboxes. No activation, seeds or financial changes."""
from alembic import op
revision='20261221_74'
down_revision='20261215_73'
branch_labels=depends_on=None
TABLES=['crm_invoice_policy','crm_invoice_sequences','crm_invoices','crm_invoice_artifacts','crm_invoice_associations','crm_invoice_sends','crm_invoice_checkout_jobs','crm_invoice_audit']
IMMUTABLE=['crm_invoices','crm_invoice_audit','crm_invoice_associations']
def upgrade():
    import crm_invoice_models as models
    bind=op.get_bind()
    for name in TABLES:models.Base.metadata.tables[name].create(bind,checkfirst=True)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE OR REPLACE FUNCTION crm_invoice_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'crm_invoice_history_immutable'; END $$")
    for name in IMMUTABLE:
        if bind.dialect.name=='postgresql':
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS crm_invoice_immutable ON {name}')
            bind.exec_driver_sql(f'CREATE TRIGGER crm_invoice_immutable BEFORE UPDATE OR DELETE ON {name} FOR EACH ROW EXECUTE FUNCTION crm_invoice_immutable()')
        else:
            for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {name}_no_{verb.lower()} BEFORE {verb} ON {name} BEGIN SELECT RAISE(ABORT,'crm_invoice_history_immutable'); END")
def downgrade():
    # Document history and sequence reservations must survive an application rollback.
    # Older code ignores these isolated tables. No historical documents are deleted.
    pass
