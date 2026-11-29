"""Add lifecycle policy/audit and optional independent opportunity metadata. No backfill."""
from alembic import op
import sqlalchemy as sa
revision='20261129_63'
down_revision='20261127_62'
branch_labels=depends_on=None

def upgrade():
    bind=op.get_bind();columns={c['name'] for c in sa.inspect(bind).get_columns('sales_opportunities')}
    for name,type_,target in [('customer_id',sa.Integer(),'customers.id'),('assigned_user_id',sa.Integer(),'users.id'),('channel',sa.String(20),None),('independent',sa.Integer(),None)]:
        if name not in columns:
            with op.batch_alter_table('sales_opportunities') as b:
                b.add_column(sa.Column(name,type_,nullable=name!='independent',server_default='0' if name=='independent' else None))
                if target:b.create_foreign_key('fk_opportunity_'+name,target.split('.')[0],[name],[target.split('.')[1]])
            if name!='independent':op.create_index('ix_sales_opportunities_'+name,'sales_opportunities',[name])
    nullable={c['name']:c['nullable'] for c in sa.inspect(bind).get_columns('sales_opportunities')}
    if not nullable['conversation_id'] or not nullable['lead_id']:
        with op.batch_alter_table('sales_opportunities') as b:
            b.alter_column('conversation_id',existing_type=sa.Integer(),nullable=True)
            b.alter_column('lead_id',existing_type=sa.Integer(),nullable=True)
    from sales_pipeline_models import CustomerLifecyclePolicy,CustomerLifecycleEvent
    for cls in [CustomerLifecyclePolicy,CustomerLifecycleEvent]:cls.__table__.create(bind,checkfirst=True)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("CREATE FUNCTION customer_lifecycle_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'customer_lifecycle_audit_immutable'; END $$")
        bind.exec_driver_sql('CREATE TRIGGER customer_lifecycle_immutable BEFORE UPDATE OR DELETE ON customer_lifecycle_events FOR EACH ROW EXECUTE FUNCTION customer_lifecycle_immutable()')
    else:
        for action in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER lifecycle_no_{action.lower()} BEFORE {action} ON customer_lifecycle_events BEGIN SELECT RAISE(ABORT,'customer_lifecycle_audit_immutable'); END")

def downgrade():
    bind=op.get_bind()
    if bind.execute(sa.text('SELECT 1 FROM customer_lifecycle_events LIMIT 1')).first() or bind.execute(sa.text('SELECT 1 FROM sales_opportunities WHERE independent=1 LIMIT 1')).first():raise RuntimeError('Retain lifecycle history; use compatible code rollback')
    op.drop_table('customer_lifecycle_events');op.drop_table('customer_lifecycle_policy')
    if bind.dialect.name=='postgresql':bind.exec_driver_sql('DROP FUNCTION customer_lifecycle_immutable()')
    foreign_keys={fk['constrained_columns'][0]:fk['name'] for fk in sa.inspect(bind).get_foreign_keys('sales_opportunities')}
    convention={'fk':'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s'}
    with op.batch_alter_table('sales_opportunities',naming_convention=convention) as b:
        b.alter_column('conversation_id',existing_type=sa.Integer(),nullable=False)
        b.alter_column('lead_id',existing_type=sa.Integer(),nullable=False)
        for name in ['customer_id','assigned_user_id']:
            b.drop_constraint(foreign_keys.get(name) or ('fk_sales_opportunities_'+name+'_'+('customers' if name=='customer_id' else 'users')),type_='foreignkey');b.drop_index('ix_sales_opportunities_'+name);b.drop_column(name)
        b.drop_index('ix_sales_opportunities_channel');b.drop_column('channel');b.drop_column('independent')
