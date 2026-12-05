"""Add advertising payment/default/allocation ledger without seeds or activation."""
from alembic import op
from sqlalchemy import text
revision='20261206_70'
down_revision='20261205_69'
branch_labels=depends_on=None
TABLES=['meta_ad_payments','meta_ad_payment_versions','meta_ad_allocations','meta_ad_default_rates','meta_ad_payment_evidence']
def upgrade():
    import meta_ad_payments_models as m
    bind=op.get_bind()
    for name in TABLES:m.Base.metadata.tables[name].create(bind,checkfirst=True)
    for table in TABLES[1:]:
        if bind.dialect.name=='postgresql':
            bind.exec_driver_sql("CREATE OR REPLACE FUNCTION meta_ad_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'meta_ad_immutable'; END $$")
            bind.exec_driver_sql(f'DROP TRIGGER IF EXISTS meta_ad_immutable ON {table}')
            bind.exec_driver_sql(f'CREATE TRIGGER meta_ad_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION meta_ad_immutable()')
        else:
            for verb in ['UPDATE','DELETE']:bind.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'meta_ad_immutable'); END")
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql("""CREATE OR REPLACE FUNCTION meta_ad_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE p meta_ad_payments; v meta_ad_payment_versions; used numeric; used_lkr numeric; available numeric;
        BEGIN
          PERFORM pg_advisory_xact_lock(hashtextextended(NEW.account_id, 270));
          SELECT * INTO p FROM meta_ad_payments WHERE id=NEW.payment_id FOR UPDATE;
          SELECT * INTO v FROM meta_ad_payment_versions WHERE payment_id=p.id AND version=p.current_version;
          IF p.account_id<>NEW.account_id OR v.status<>'APPROVED' OR NEW.kind<>v.kind OR v.version<>NEW.payment_version THEN RAISE EXCEPTION 'meta_ad_unapproved_allocation'; END IF;
          SELECT COALESCE(SUM(usd),0) INTO used FROM meta_ad_allocations WHERE payment_id=p.id AND payment_version=v.version;
          SELECT COALESCE(SUM(lkr),0) INTO used_lkr FROM meta_ad_allocations WHERE payment_id=p.id AND payment_version=v.version;
          IF NEW.lkr<>round(v.lkr*(used+NEW.usd)/(v.usd-v.non_ad_usd),2)-used_lkr THEN RAISE EXCEPTION 'meta_ad_allocation_cost_mismatch'; END IF;
          IF used+NEW.usd>v.usd-v.non_ad_usd THEN RAISE EXCEPTION 'meta_ad_payment_overallocated'; END IF;
          SELECT COALESCE(SUM(a.usd),0) INTO used FROM meta_ad_allocations a JOIN meta_ad_payments x ON x.id=a.payment_id JOIN meta_ad_payment_versions y ON y.payment_id=x.id AND y.version=x.current_version WHERE a.account_id=NEW.account_id AND a.spend_date=NEW.spend_date AND a.payment_version=y.version AND y.status='APPROVED';
          SELECT SUM(spend) INTO available FROM meta_ads_daily WHERE account_id=NEW.account_id AND report_date=NEW.spend_date AND level='ad' AND currency='USD';
          IF available IS NULL OR used+NEW.usd>available OR EXISTS(SELECT 1 FROM meta_ads_daily WHERE account_id=NEW.account_id AND report_date=NEW.spend_date AND level='ad' AND currency='USD' AND (spend IS NULL OR spend<0)) THEN RAISE EXCEPTION 'meta_ad_date_overallocated'; END IF;
          RETURN NEW;
        END $$""")
        bind.exec_driver_sql('''CREATE OR REPLACE FUNCTION meta_ad_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
          IF NEW.id<>OLD.id OR NEW.account_id<>OLD.account_id OR NEW.reference<>OLD.reference OR NEW.creator_id<>OLD.creator_id OR NEW.created_at<>OLD.created_at OR NEW.current_version<OLD.current_version OR NEW.current_version>OLD.current_version+1 OR NEW.revision<>OLD.revision+1 THEN RAISE EXCEPTION 'meta_ad_identity_immutable'; END IF; RETURN NEW; END $$''')
        bind.exec_driver_sql('DROP TRIGGER IF EXISTS meta_ad_identity_guard ON meta_ad_payments')
        bind.exec_driver_sql('CREATE TRIGGER meta_ad_identity_guard BEFORE UPDATE ON meta_ad_payments FOR EACH ROW EXECUTE FUNCTION meta_ad_identity_guard()')
        bind.exec_driver_sql('''CREATE OR REPLACE FUNCTION meta_ad_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE p meta_ad_payments; n integer; BEGIN SELECT * INTO p FROM meta_ad_payments WHERE id=NEW.id; SELECT MAX(version) INTO n FROM meta_ad_payment_versions WHERE payment_id=p.id; IF p.current_version IS DISTINCT FROM n THEN RAISE EXCEPTION 'meta_ad_current_version_invalid'; END IF; RETURN NEW; END $$''')
        bind.exec_driver_sql('DROP TRIGGER IF EXISTS meta_ad_version_guard ON meta_ad_payments')
        bind.exec_driver_sql('CREATE CONSTRAINT TRIGGER meta_ad_version_guard AFTER INSERT OR UPDATE ON meta_ad_payments DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION meta_ad_version_guard()')
        bind.exec_driver_sql('DROP TRIGGER IF EXISTS meta_ad_allocation_guard ON meta_ad_allocations')
        bind.exec_driver_sql('CREATE TRIGGER meta_ad_allocation_guard BEFORE INSERT ON meta_ad_allocations FOR EACH ROW EXECUTE FUNCTION meta_ad_allocation_guard()')
def downgrade():
    bind=op.get_bind()
    if any(bind.execute(text(f'SELECT 1 FROM {name} LIMIT 1')).first() for name in TABLES):raise RuntimeError('Preserve approved financial history; use compatible code rollback')
    if bind.dialect.name=='postgresql':
        for name in ['meta_ad_allocation_guard','meta_ad_identity_guard','meta_ad_version_guard','meta_ad_immutable']:bind.exec_driver_sql('DROP FUNCTION IF EXISTS '+name+'() CASCADE')
    for name in reversed(TABLES):op.drop_table(name)
    if bind.dialect.name=='postgresql':
        bind.exec_driver_sql('DROP FUNCTION IF EXISTS meta_ad_allocation_guard()');bind.exec_driver_sql('DROP FUNCTION IF EXISTS meta_ad_immutable()')
