"""Add audited collection selection/worker configuration; no data backfill."""
from alembic import op
import sqlalchemy as sa
revision='20261130_64'
down_revision='20261129_63'
branch_labels=depends_on=None

def upgrade():
    from collection_send_queue import CollectionSendPolicy,CollectionSendPolicyAudit
    bind=op.get_bind()
    for cls in [CollectionSendPolicy,CollectionSendPolicyAudit]:cls.__table__.create(bind,checkfirst=True)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE FUNCTION collection_policy_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'collection_policy_audit_immutable'; END $$")
        bind.exec_driver_sql('CREATE TRIGGER collection_policy_immutable BEFORE UPDATE OR DELETE ON collection_send_policy_audits FOR EACH ROW EXECUTE FUNCTION collection_policy_immutable()')
    else:
        for action in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER collection_policy_no_{action.lower()} BEFORE {action} ON collection_send_policy_audits BEGIN SELECT RAISE(ABORT,'collection_policy_audit_immutable'); END")

def downgrade():
    bind=op.get_bind()
    if bind.execute(sa.text('SELECT 1 FROM collection_send_policy_audits LIMIT 1')).first():raise RuntimeError('Retain collection policy audits; use compatible code rollback')
    op.drop_table('collection_send_policy_audits');op.drop_table('collection_send_policy')
    if bind.dialect.name=='postgresql':bind.exec_driver_sql('DROP FUNCTION collection_policy_immutable()')
