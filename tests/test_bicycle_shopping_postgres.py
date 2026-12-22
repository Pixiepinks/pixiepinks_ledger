"""Migration and signed-reply concurrency in disposable localhost PostgreSQL schemas."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import hashlib,hmac,json
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from models import CustomerQuestionRun as Run,WhatsAppConversation as C,CustomerQuestionFlow,User,SalesOrder,SalesPayment
from bicycle_shopping_models import BicycleShoppingSession as Cart,BicycleShoppingMessage as Send,BicyclePreferenceReceipt as Receipt
import bicycle_shopping as shop
from settings import settings
from test_ad_flows_postgres_review import postgres_review
from test_shopify_collection_sends import product


def migrate(engine):
    with engine.begin() as c:
        for table in ['bicycle_preference_receipts','bicycle_shopping_messages','bicycle_shopping_sessions']:c.execute(text('DROP TABLE '+table+' CASCADE'))
    cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'));command.stamp(cfg,'20261221_74');command.upgrade(cfg,'head');command.upgrade(cfg,'head');return cfg


def test_postgres_migration_default_flags_readonly_and_history_rollback(postgres_review,monkeypatch,capsys):
    engine,sessions=postgres_review;cfg=migrate(engine)
    assert not any(getattr(settings,f) for f in shop.FLAGS.values())
    with sessions() as db:
        conversation=db.query(C).one()
        run=Run(conversation_id=conversation.id,flow_id=1,definition={'title':'Retained review','steps':[]},status='PAUSED',step=0,answers={'_bicycle_shopping':True},token='private-retained-token',created_by='review-admin')
        db.add(run);db.flush();rid=run.id
        retained={'flags':{key:False for key in shop.FLAGS},'mode':'BROWSE','language':'en','halted':True,'groups':{},'lines':[{'quantity':2,'age':'4 years'}],'private_note':'DO_NOT_PRINT_SHOPPING_HISTORY'}
        db.add(Cart(run_id=rid,conversation_id=conversation.id,version=7,data=retained));db.commit()
    from scripts import validate_bicycle_shopping_readonly as diagnostic
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions);original=diagnostic.report
    def checked(db):
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        db.execute(text('SAVEPOINT cart_readonly'))
        with pytest.raises(Exception):db.execute(text("UPDATE customer_question_config SET version=version+1"))
        db.execute(text('ROLLBACK TO SAVEPOINT cart_readonly'));return original(db)
    monkeypatch.setattr(diagnostic,'report',checked)
    diagnostic.main();out=capsys.readouterr().out;report=json.loads(out)
    assert report['migration']=='20261222_75' and report['schema_ready'] and report['transaction_read_only']
    assert report['database_write_count']==report['external_api_request_count']==0 and '94770000001' not in out
    assert report['bicycle_quantities']==2 and 'DO_NOT_PRINT' not in out and '4 years' not in out and 'private-retained-token' not in out
    command.downgrade(cfg,'20261221_74');command.upgrade(cfg,'head')
    with sessions() as db:
        assert db.query(C).count()==1 and not db.query(SalesOrder).count() and not db.query(SalesPayment).count()
        assert db.get(Cart,rid).version==7 and db.get(Cart,rid).data==retained


@pytest.mark.parametrize('legacy',[False,True])
def test_postgres_concurrent_signed_cart_reply_adds_once(postgres_review,monkeypatch,legacy):
    engine,sessions=postgres_review;migrate(engine)
    for flag in shop.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    monkeypatch.setattr('shopify_catalog_service.resolve_inbox_product',lambda *a,**kw:product(1))
    with sessions() as db:
        c=db.query(C).one();cid=c.id;uid=db.query(User.id).scalar()
        definition={'title':'Bicycle shopping','steps':[{'key':'bicycles','type':'products','products':[],'choose':True,'service':{'collect_delivery':True,'charge':'1000'}}]}
        if legacy:
            from test_bicycle_shopping import production_definition
            definition=production_definition()
        run=Run(conversation_id=cid,flow_id=1,definition=definition,status='WAITING',step=0,answers={'_bicycle_shopping':True},token='original-run-token',created_by='review-admin');db.add(run);db.flush();rid=run.id
        pending={'product_id':'gid://shopify/Product/1','variant_id':'gid://shopify/ProductVariant/101','title':'Bicycle 1','variant_title':'Red','image':'https://cdn.shopify.com/one.png','age':'4 years','gender':'Boy','size':'16','quantity':1,'price':'45000.00','service_unit_charge':'1000.00','id':'line-capability'}
        if legacy:pending.update(age='අවුරුදු 2 - 3',gender='පිරිමි ළමයාට',size='12')
        sid=uuid4().hex
        data={'flags':{k:True for k in shop.FLAGS},'language':'en','mode':'BROWSE','groups':{},'lines':[],'preferences':{},'sequence':1,'halted':False,'active':sid}
        if legacy:
            run.answers={};shop.enroll(db,run);db.flush();cart=db.get(Cart,rid);assert cart is not None
            data['preferences']={'product':'පිරිමි ළමයාට','boyage':'අවුරුදු 2 - 3'}
            cart.version=1;cart.data=data
        else:db.add(Cart(run_id=rid,conversation_id=cid,version=1,data=data))
        db.flush()
        db.add(Send(id=sid,run_id=rid,sequence=1,version=1,kind='GREASE',data={'pending':pending,'rows':[['yes','Yes'],['no','No']]},state='SENT',provider_id='wamid.genuine.grease',sent_at=datetime.utcnow()));db.commit()
    def deliver(index):
        m={'id':'wamid.concurrent.cart.'+str(index),'from':'94770000001','type':'interactive','timestamp':str(int(datetime.utcnow().timestamp())),'context':{'id':'wamid.genuine.grease'},'interactive':{'type':'list_reply','list_reply':{'id':f'ppb:{sid}:0','title':'Untrusted text'}}}
        raw=json.dumps({'entry':[{'changes':[{'field':'messages','value':{'messages':[m]}}]}]}).encode()
        client=TestClient(__import__('main').app,base_url='https://testserver')
        return client.post('/webhook',content=raw,headers={'Content-Type':'application/json','X-Hub-Signature-256':'sha256='+hmac.new(b'review-pg-signature',raw,hashlib.sha256).hexdigest()}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:assert list(pool.map(deliver,[1,2]))==[200,200]
    with sessions() as db:
        assert len(db.get(Cart,rid).data['lines'])==1 and db.query(Send).filter_by(state='QUEUED').count()==1
        if legacy:assert db.get(Cart,rid).data['lines'][0]['gender']=='පිරිමි ළමයාට'
        assert not db.query(SalesOrder).count() and not db.query(SalesPayment).count()


def test_postgres_legacy_flow_diagnostic_eligibility_and_takeover(postgres_review,monkeypatch,capsys):
    from test_bicycle_shopping import production_definition
    from scripts import validate_bicycle_shopping_readonly as diagnostic
    from bicycle_flow_reliability import staff_takeover
    engine,sessions=postgres_review;migrate(engine)
    for flag in shop.FLAGS.values():monkeypatch.setattr(settings,flag,True)
    good=production_definition();bad=deepcopy(good);bad['steps'][0]['options']=['Unrelated private product','Other private product']
    with sessions() as db:
        db.get(CustomerQuestionFlow,1).definition=good
        db.add(CustomerQuestionFlow(id=2,definition=bad,created_by='review-admin',archived=False))
        c=db.query(C).one();run=Run(conversation_id=c.id,flow_id=1,definition=good,status='WAITING',step=1,answers={},token='private-diagnostic-token',created_by='review-admin')
        db.add(run);db.flush();shop.enroll(db,run);db.flush();rid=run.id
        assert staff_takeover(db,c,'review-admin');db.commit()
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions);diagnostic.main()
    raw=capsys.readouterr().out;out=json.loads(raw);flows=out['enrollment']['flows']
    assert out['transaction_read_only'] and out['enrollment']['new_runs_only']
    assert flows[0]['eligible'] and flows[0]['enrollment_enabled'] and flows[0]['preference_counts']=={'age':2,'gender':1}
    assert not flows[1]['eligible'] and flows[1]['rejection_reasons']==['LEGACY_GENDER_OPTIONS_NOT_BOY_GIRL']
    assert 'private' not in raw and 'අවුරුදු' not in raw and out['database_write_count']==out['external_api_request_count']==0
    with sessions() as db:
        assert db.get(CustomerQuestionFlow,1).definition==good and db.get(CustomerQuestionFlow,2).definition==bad
        assert db.get(Cart,rid).data['halted'] and db.get(Run,rid).status=='PAUSED'
        assert not db.query(SalesOrder).count() and not db.query(SalesPayment).count()


def test_postgres_dispatch_failure_diagnostic_categories_are_sanitized(postgres_review,monkeypatch,capsys):
    from scripts import validate_bicycle_shopping_readonly as diagnostic
    from test_bicycle_shopping import production_definition
    engine,sessions=postgres_review;migrate(engine)
    with sessions() as db:
        c=db.query(C).one();run=Run(conversation_id=c.id,flow_id=1,definition=production_definition(),status='PAUSED',step=1,answers={'_bicycle_shopping':True},token='private',created_by='review-admin')
        db.add(run);db.flush()
        db.add(Cart(run_id=run.id,conversation_id=c.id,version=0,data={'mode':'BROWSE','lines':[],'groups':{}}));db.flush()
        for seq,state,stage,reason in [(1,'SKIPPED','IMAGE','INVALID_IMAGE'),(2,'FAILED','CATALOGUE','CATALOGUE_UNAVAILABLE'),(3,'UNCERTAIN','PROVIDER','TRANSPORT_UNCERTAIN'),(4,'UNCERTAIN','private phone body','secret raw provider error')]:
            db.add(Send(run_id=run.id,sequence=seq,version=0,kind='PRODUCT',state=state,data={'failure':{'stage':stage,'reason':reason},'private':'do not print'}))
        db.commit()
    monkeypatch.setattr(diagnostic,'SessionLocal',sessions);diagnostic.main();raw=capsys.readouterr().out;out=json.loads(raw)
    assert out['transaction_read_only'] and out['database_write_count']==out['external_api_request_count']==0
    assert out['dispatch_failure_categories']=={'SKIPPED:IMAGE:INVALID_IMAGE':1,'FAILED:CATALOGUE:CATALOGUE_UNAVAILABLE':1,'UNCERTAIN:PROVIDER:TRANSPORT_UNCERTAIN':1}
    assert out['unclassified_dispatch_failures']==1 and 'private' not in raw and 'secret raw' not in raw
    with sessions() as db:assert db.query(Send).count()==4 and not db.query(SalesOrder).count() and not db.query(SalesPayment).count()
