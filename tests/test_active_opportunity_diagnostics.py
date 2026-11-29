"""Synthetic diagnostic grouping, never production identities or mutations."""
import pytest
from models import Customer,SalesOrder,User,WhatsAppConversation as C,Lead
from sales_pipeline_models import SalesOpportunity as O
from test_lifecycle_ui_refinement import workspace,enabled,fixture,inbox
import customer_lifecycle as service

@pytest.fixture
def mixed(workspace):
    v=workspace
    with v.sessions() as db:
        legacy=db.get(O,v.old_id);legacy.customer_id=None;legacy.order_id=None;legacy.independent=0
        legacy.data={'stage':'INTERESTED','product':'Legacy synthetic inquiry','priority':'MEDIUM','precision':'UNKNOWN'}
        db.commit()
    return v

def test_legacy_and_direct_customer_opportunities_share_one_group(mixed):
    with mixed.sessions() as db:
        result=service.diagnostics(db)
        assert result['multiple_active_opportunity_groups']==1


def test_customer_management_summary_includes_legacy_canonical_opportunity(mixed):
    response=mixed.client.get('/api/customer-lifecycle/customers/'+str(mixed.customer_id))
    assert response.status_code==200,response.text
    assert response.json()['opportunity_summary']['active']==2
    assert {v['id'] for v in response.json()['opportunities']}=={mixed.old_id,mixed.active_id}

import json
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from loyalty_models import LoyaltyOrderIdentity
from test_customer_lifecycle import order
from test_retail_postgres import pg
from settings import settings
from opportunity_identity import resolve_many


def details(v):
    with v.sessions() as db:
        value=service.diagnostics(db,details=True)
    return value,{r['opportunity_id']:r for r in value['opportunity_identity_details']}


@pytest.mark.parametrize('independent',[0,1])
def test_details_use_canonical_identity_and_ui_stages(mixed,independent):
    v=mixed
    with v.sessions() as db:
        db.get(O,v.old_id).independent=independent;db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==1
    assert rows[v.old_id]['identity_source']=='CONVERSATION_ORDER_CUSTOMER'
    assert rows[v.active_id]['identity_source']=='OPPORTUNITY_CUSTOMER'
    assert rows[v.old_id]['stage']=='INTERESTED' and rows[v.active_id]['stage']=='NEW'
    assert all(rows[i]['identity_group']=={'kind':'customer','id':v.customer_id} for i in [v.old_id,v.active_id])
    board=v.client.get('/crm/sales-pipeline/api').json()
    projected={o['id']:o for col in board['columns'].values() for o in col}
    assert all(rows[i]['stage']==projected[i]['stage'] and rows[i]['customer_id']==projected[i]['customer_id'] for i in rows)


def test_explicit_different_customer_is_not_merged_by_conversation_or_name(mixed):
    v=mixed
    with v.sessions() as db:
        original=db.get(Customer,v.customer_id)
        other=Customer(name=original.name,phone='0094770000000');db.add(other);db.flush()
        db.get(O,v.active_id).customer_id=other.id;other_id=other.id;db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==0
    assert rows[v.old_id]['customer_id']==v.customer_id and rows[v.active_id]['customer_id']==other_id
    assert value['opportunity_identity_conflicts']==0


@pytest.mark.parametrize('override',[False,True])
def test_reviewed_historical_identity_is_canonical_without_backfill(mixed,override):
    v=mixed
    with v.sessions() as db:
        sale=db.get(SalesOrder,v.sale_id)
        if override:
            other=Customer(name='Unrelated synthetic purchaser');db.add(other);db.flush();sale.customer_id=other.id
        else:sale.customer_id=None
        raw=sale.customer_id
        db.add(LoyaltyOrderIdentity(order_id=sale.id,customer_id=v.customer_id,actor_id=db.query(User).filter_by(username='quick-admin').one().id,reason='Reviewed synthetic evidence'));db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==1
    assert rows[v.old_id]['identity_source']=='CONVERSATION_ORDER_REVIEWED_IDENTITY'
    with v.sessions() as db:assert db.get(SalesOrder,v.sale_id).customer_id==raw
    response=v.client.get('/api/customer-lifecycle/customers/'+str(v.customer_id))
    assert response.status_code==200 and response.json()['opportunity_summary']['active']==2


@pytest.mark.parametrize('conflict',['customer','conversation','json_order'])
def test_conflicting_strong_identities_are_reported_and_not_grouped(mixed,conflict):
    v=mixed
    with v.sessions() as db:
        o=db.get(O,v.active_id);o.order_id=v.sale_id;o.data={**o.data,'order_id':v.sale_id}
        if conflict=='customer':
            other=Customer(name='Different registered purchaser');db.add(other);db.flush();o.customer_id=other.id
        elif conflict=='conversation':o.conversation_id=v.ids[1];o.active_conversation_id=None
        else:o.data={**o.data,'order_id':v.sale_id+1000}
        db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==0 and value['opportunity_identity_conflicts']==1
    assert rows[v.active_id]['identity_source']=='CONFLICT'
    assert rows[v.active_id]['identity_group']=={'kind':'opportunity','id':v.active_id}
    assert rows[v.active_id]['customer_id'] is None


def test_multiple_conversations_with_verified_customer_share_group(mixed):
    v=mixed
    with v.sessions() as db:
        c=db.get(C,v.ids[1]);order(db,v.customer_id,crm_conversation_id=c.id)
        newer=db.get(O,v.active_id);newer.customer_id=None;newer.conversation_id=c.id;newer.active_conversation_id=c.id
        db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==1
    assert rows[v.old_id]['conversation_id']!=rows[v.active_id]['conversation_id']
    assert rows[v.old_id]['identity_group']==rows[v.active_id]['identity_group']


def test_unregistered_conversations_and_unassociated_opportunities_stay_separate(mixed):
    v=mixed
    with v.sessions() as db:
        db.get(SalesOrder,v.sale_id).crm_conversation_id=None
        db.get(O,v.active_id).customer_id=None
        for _ in range(2):db.add(O(conversation_id=v.ids[1],independent=1,data={'stage':'NEW'}))
        for _ in range(2):db.add(O(independent=1,data={'stage':'NEW'}))
        db.commit()
    value,rows=details(v)
    assert value['multiple_active_opportunity_groups']==2
    groups={r['identity_group']['id'] for r in rows.values() if r['identity_group']['kind']=='conversation'}
    assert groups==set(v.ids)
    singletons=[r for r in rows.values() if r['conversation_id'] is None]
    assert len(singletons)==2 and len({r['identity_group']['id'] for r in singletons})==2
    assert all(r['identity_source']=='UNASSOCIATED_OPPORTUNITY' for r in singletons)


@pytest.mark.parametrize('stage',['CLOSED','CONFIRMED'])
def test_terminal_independent_stages_are_excluded(mixed,stage):
    with mixed.sessions() as db:
        newer=db.get(O,mixed.active_id);newer.data={**newer.data,'stage':stage};db.commit()
    value,rows=details(mixed)
    assert value['multiple_active_opportunity_groups']==0 and not rows[mixed.active_id]['active']


def test_legacy_confirmed_without_order_uses_existing_ui_projection(mixed):
    with mixed.sessions() as db:
        older=db.get(O,mixed.old_id);older.data={**older.data,'stage':'CONFIRMED'};db.commit()
        assert resolve_many(db,[older])[older.id]['stage']=='INTERESTED'
    assert details(mixed)[0]['multiple_active_opportunity_groups']==1
    with mixed.sessions() as db:assert db.get(O,mixed.old_id).data['stage']=='CONFIRMED'


def test_optional_details_are_sanitized_and_all_reads_preserve_records(mixed,monkeypatch):
    from models import Base
    v=mixed
    def snapshot(db):
        return {t.name:sorted([repr(tuple(row)) for row in db.execute(t.select())]) for t in Base.metadata.sorted_tables}
    with v.sessions() as db:
        before=snapshot(db);classification=service.projection(db,v.customer_id)
        assert service.diagnostics(db)['opportunity_identity_details'] is None
        value=service.diagnostics(db,details=True)
        assert snapshot(db)==before and service.projection(db,v.customer_id)==classification
        serialized=json.dumps(value,default=str)
        assert 'Synthetic Returning Customer' not in serialized and 'Legacy synthetic inquiry' not in serialized
        for row in value['opportunity_identity_details']:
            assert set(row)=={'opportunity_id','conversation_id','customer_id','identity_group','identity_source','identity_conflicts','stage','stage_issue','active'}
    # Reporting aggregates already count these rows; preserve those rules and gate.
    response=v.client.get('/api/customer-lifecycle/report');assert response.status_code==200,response.text
    assert response.json()['opportunities']['active']==2
    with v.sessions() as db:
        assert snapshot(db)==before
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_REPORTING_ENABLED',False)
    assert v.client.get('/api/customer-lifecycle/report').status_code==404
    assert details(v)[0]['multiple_active_opportunity_groups']==1


def test_postgres_validator_repeatable_read_details_and_database_enforced_no_writes(pg,monkeypatch,capsys):
    import scripts.validate_customer_lifecycle_readonly as validator
    engine,sessions,uid=pg
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    monkeypatch.setattr(settings,'SALES_PIPELINE_ENABLED',True)
    with sessions() as db:
        c=C(phone_number='94770000111',customer_name='Private synthetic name');customer=Customer(name='Private synthetic purchaser')
        db.add_all([c,customer]);db.flush();sale=order(db,customer.id,crm_conversation_id=c.id)
        legacy=O(conversation_id=c.id,independent=0,data={'stage':'INTERESTED'})
        newer=O(conversation_id=c.id,customer_id=customer.id,independent=1,data={'stage':'NEW'})
        db.add_all([legacy,newer]);db.commit();ids={legacy.id,newer.id};sale_id=sale.id
        db.execute(text('CREATE TABLE alembic_version (version_num varchar(32) NOT NULL)'))
        db.execute(text("INSERT INTO alembic_version VALUES ('20261129_63')"));db.commit()
    monkeypatch.setattr(validator,'SessionLocal',sessions)
    validator.main(['--details'])
    result=json.loads(capsys.readouterr().out)
    assert result['transaction_read_only'] and result['multiple_active_opportunity_groups']==1
    assert {r['opportunity_id'] for r in result['opportunity_identity_details']}==ids
    assert result['database_write_count']==result['shopify_request_count']==0
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert service.diagnostics(db)['multiple_active_opportunity_groups']==1
        with pytest.raises(DBAPIError):db.execute(text('UPDATE sales_orders SET customer_id = NULL WHERE id=:id'),{'id':sale_id})
        db.rollback()
        assert db.get(SalesOrder,sale_id).customer_id is not None


def test_customer_profile_keeps_existing_conversation_visibility(mixed):
    v=mixed
    with v.sessions() as db:
        user=db.query(User).filter_by(username='quick-agent').one();uid=user.id;db.commit()
    v.client.post('/login',data={'username':'quick-agent','password':'password'})
    response=v.client.get('/api/customer-lifecycle/customers/'+str(v.customer_id))
    assert response.status_code==200,response.text
    assert response.json()['opportunities']==[]
    with v.sessions() as db:
        db.get(C,v.ids[0]).assigned_to_user_id=uid;db.commit()
    response=v.client.get('/api/customer-lifecycle/customers/'+str(v.customer_id))
    assert response.status_code==200 and response.json()['opportunity_summary']['active']==2
