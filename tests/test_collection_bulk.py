"""Synthetic bulk selection, durable sending and configuration safeguards."""
import copy,json,subprocess
from pathlib import Path
from datetime import datetime,timedelta
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from models import User,WhatsAppManualSend as Send,WhatsAppConversation as C,WhatsAppConversationMessage as M
from collection_send_queue import CollectionSendJob as Job,CollectionSendPolicy as Policy,CollectionSendPolicyAudit as Audit
import collection_send_queue as queue
import collection_send_policy as policy
import shopify_collection_service as service
from test_shopify_collection_sends import inbox,catalog,product,listing,preview,BASE,COLLECTION
from test_background_collection_sends import ready,start
from test_retail_postgres import pg


def js(code):
    p=subprocess.run(['node','-e',"const {Selection,price}=require('./static/collection_selection.js');"+code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=10)
    assert p.returncode==0,p.stderr
    return json.loads(p.stdout)

@pytest.mark.parametrize('count',[1,20,21,52,100,200,250])
def test_global_selection_not_limited_to_rendered_page(count):
    out=js(f'''const products=Array.from({{length:{count}}},(_,i)=>({{id:String(i),title:'Item '+i,variants:[{{variant_id:String(i),price:String(i%5+1),sku:'SKU'+i,barcode:'000'+i}}]}}));const s=new Selection(products,300);s.quick('all',s.matching());const all=s.chosen.size;s.quick('none',[]);const none=s.chosen.size;s.quick('first',s.matching(),20);const first=s.items();s.quick('highest',s.matching(),5);const high=s.items();s.quick('lowest',s.matching(),5);console.log(JSON.stringify({{all,none,first,high,low:s.items()}}));''')
    assert out['all']==count and out['none']==0 and len(out['first'])==min(count,20)
    assert out['low'][0]['product_id']=='0'


def test_selected_variant_prices_ties_search_sort_and_selection_persistence():
    out=js('''const p=[{id:'a',title:'Alpha',variants:[{variant_id:'a1',price:'10.00',sku:'A',barcode:'001'},{variant_id:'a2',price:'100.00',sku:'ALT',barcode:'002'}]},{id:'b',title:'Beta',variants:[{variant_id:'b1',price:'10.00',sku:'B',barcode:'003'}]},{id:'c',title:'Gamma',variants:[{variant_id:'c1',price:'5.00'}]}];const s=new Selection(p,3);s.quick('highest',s.matching(),2);let ties=s.items();s.chooseVariant('a','a2');s.matching('','0','200','name-desc');let retained=s.items();s.quick('lowest',s.matching(),2);const low=s.items();s.quick('invert',s.matching());console.log(JSON.stringify({ties,retained,low,inverted:s.items(),search:s.matching('002').map(p=>p.id),filtered:s.matching('','20','120').map(p=>p.id)}));''')
    assert [p['product_id'] for p in out['ties']]==['a','b']
    assert out['retained'][0]=={'product_id':'a','variant_id':'a2'}
    assert [p['product_id'] for p in out['low']]==['c','b'] and [p['product_id'] for p in out['inverted']]==['a']
    assert out['search']==out['filtered']==['a']


def test_bulk_limit_error_does_not_silently_replace_selection():
    out=js('''const p=Array.from({length:21},(_,i)=>({id:String(i),title:'Item',variants:[{variant_id:String(i),price:'10'}]}));const s=new Selection(p,20);s.toggle('0',true);let error;try{s.quick('all',s.matching())}catch(e){error=e.message}console.log(JSON.stringify({error,items:s.items()}));''')
    assert 'unchanged' in out['error'] and len(out['items'])==1


def setup_products(catalog,count):
    catalog[1][:]=[product(i+1) for i in range(count)]
    value=listing(catalog[1]);catalog[0].clear();catalog[0].update(value)


def prepare_bulk(f,catalog,count,key=None,confirmed=True):
    setup_products(catalog,count);d=preview(f[0],f[2][0])
    body={'background':True,'collection_id':COLLECTION,'preview_token':d['preview_token'],'items':[{'product_id':p['id'],'variant_id':p['variants'][0]['variant_id']} for p in d['products']]}
    if confirmed:body['confirmed']=True
    return f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches',json=body,headers={'X-CSRF-Token':f[5],'Idempotency-Key':key or uuid4().hex}),body

@pytest.mark.parametrize('count',[1,20,21,52,100,200])
def test_expanded_selection_is_atomic_idempotent_and_does_not_send_on_prepare(inbox,catalog,count):
    f=inbox;key=uuid4().hex;r,body=prepare_bulk(f,catalog,count,key);assert r.status_code==200,r.text
    assert len(r.json()['items'])==count and r.json()['counts']['QUEUED']==count
    assert r.json()['estimated_batches']==(count+19)//20
    again=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches',json=body,headers={'X-CSRF-Token':f[5],'Idempotency-Key':key})
    assert again.json()['batch_id']==r.json()['batch_id'] and not catalog[2]
    with f[1]() as db:assert db.query(Job).count()==1


def test_large_confirmation_configured_limit_and_server_permissions(inbox,catalog):
    f=inbox
    assert prepare_bulk(f,catalog,21,confirmed=False)[0].status_code==422
    assert prepare_bulk(f,catalog,201)[0].status_code==422
    cfg=f[0].get(BASE+'/collection-settings').json();assert cfg['limits']==policy.DEFAULT
    r=f[0].post(BASE+'/collection-settings',json={'version':0,'limits':{'max_products':300,'batch_size':20,'large_threshold':20}},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex});assert r.status_code==200,r.text
    assert prepare_bulk(f,catalog,201)[0].status_code==200
    f[4]('quick-agent');assert f[0].get(BASE+'/collection-settings').status_code==403
    assert f[0].post(BASE+'/collection-settings',json={'version':1,'limits':policy.DEFAULT},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex}).status_code==403


def test_chunks_continue_in_order_without_reselecting_and_cancel_only_queued(inbox,catalog):
    f=inbox;r,_=prepare_bulk(f,catalog,52);bid=r.json()['batch_id']
    for _ in range(21):ready(f[1]);assert queue.dispatch_one(f[1])
    assert len(catalog[2])==21
    r=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}/cancel',json={},headers={'X-CSRF-Token':f[5]});assert r.status_code==200,r.text
    assert r.json()['counts']['SENT']==21 and r.json()['counts']['CANCELED']==31
    ready(f[1]);assert not queue.dispatch_one(f[1]) and len(catalog[2])==21
    assert start(f,bid).status_code==409


def test_cancel_uncertain_does_not_release_later_customer_jobs(inbox,catalog):
    f=inbox;r,_=prepare_bulk(f,catalog,21);bid=r.json()['batch_id'];catalog[3]['outcome']='UNKNOWN'
    assert queue.dispatch_one(f[1]);assert len(catalog[2])==1
    r=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}/cancel',json={},headers={'X-CSRF-Token':f[5]})
    assert r.json()['counts']['UNKNOWN']==1 and r.json()['counts']['CANCELED']==20 and r.json()['background']['status']=='BLOCKED'
    assert not queue.dispatch_one(f[1]) and start(f,bid).status_code==409


def test_policy_validation_version_and_immutable_audit(inbox):
    f=inbox;uid=None
    with f[1]() as db:
        u=db.query(User).filter_by(username='quick-admin').one();uid=u.id
        values={'max_products':200,'batch_size':10,'large_threshold':10};key=uuid4().hex;p={'version':0,'limits':values}
        assert policy.update(db,u,p,key)['version']==1;db.commit()
        assert policy.update(db,u,p,key)['version']==1
        with pytest.raises(Exception):policy.update(db,u,{'version':0,'limits':values},uuid4().hex)
        db.rollback()
        with pytest.raises(DBAPIError):db.execute(text('UPDATE collection_send_policy_audits SET actor_id=:uid'),{'uid':uid});db.commit()
        db.rollback()
        assert db.query(Audit).count()==1


def test_real_graphql_pagination_beyond_200_and_barcode_search_metadata(monkeypatch):
    class Reader:
        def graphql(self,q,v):
            assert 'mutation' not in q.lower();start=int(v['after'] or 0);nodes=[]
            for i in range(start,min(start+5,250)):
                nodes.append({'id':f'gid://shopify/Product/{i+1}','title':'Synthetic','handle':'synthetic-'+str(i),'status':'ACTIVE','publishedAt':'2026-01-01','featuredImage':{'url':'https://cdn.shopify.com/synthetic.png'},'variants':{'nodes':[{'id':f'gid://shopify/ProductVariant/{i+1}','title':'Default Title','sku':'S'+str(i),'barcode':'000'+str(i),'price':'10.00','availableForSale':True,'inventoryItem':{'tracked':True},'inventoryQuantity':1}]}})
            return {'collection':{'id':COLLECTION,'title':'Synthetic large collection','products':{'nodes':nodes,'pageInfo':{'hasNextPage':start+5<250,'endCursor':str(start+5)}}}}
    result=service.load_collection(COLLECTION,Reader())
    assert result['total_products']==len(result['products'])==250
    assert result['products'][0]['variants'][0]['barcode']=='0000'


def test_worker_processing_quantum_is_bounded_serial_and_automatically_continues(inbox,monkeypatch):
    calls=[]
    monkeypatch.setattr(queue,'dispatch_one',lambda sessions:calls.append(1) or True)
    class Stop:
        def is_set(self):return False
        def wait(self,seconds):assert seconds>=1.1;return False
    assert queue.dispatch_chunk(inbox[1],Stop()) and len(calls)==20
    assert queue.dispatch_chunk(inbox[1],Stop()) and len(calls)==40


def test_reviewed_recipient_changes_pause_without_sending_to_new_number(inbox,catalog):
    f=inbox;r,_=prepare_bulk(f,catalog,21);bid=r.json()['batch_id']
    with f[1]() as db:db.get(C,f[2][0]).phone_number='94779999999';db.commit()
    assert queue.dispatch_one(f[1]) and not catalog[2]
    with f[1]() as db:assert db.get(Job,bid).status=='PAUSED' and 'recipient' in db.get(Job,bid).reason


def test_postgres_additive_policy_migration_rollback_and_readonly(pg):
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine,sessions,uid=pg
    spec=importlib.util.spec_from_file_location('collection_migration','alembic/versions/20261130_64_collection_limits.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with engine.begin() as conn:
        Audit.__table__.drop(conn);Policy.__table__.drop(conn)
        with Operations.context(MigrationContext.configure(conn)):m.upgrade();m.downgrade();m.upgrade()
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));assert policy.read(db)==policy.DEFAULT
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback()
        u=db.get(User,uid);policy.update(db,u,{'version':0,'limits':policy.DEFAULT},uuid4().hex);db.commit()
        with pytest.raises(DBAPIError):db.execute(text('DELETE FROM collection_send_policy_audits'));db.commit()
        db.rollback()
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):m.downgrade()
    with sessions() as db:assert db.query(Audit).count()==1


def test_postgres_policy_configuration_concurrency(pg):
    _,sessions,uid=pg
    from fastapi import HTTPException
    from sqlalchemy.exc import IntegrityError
    def save(_):
        with sessions() as db:
            try:policy.update(db,db.get(User,uid),{'version':0,'limits':policy.DEFAULT},uuid4().hex);db.commit();return 'saved'
            except (HTTPException,IntegrityError):db.rollback();return 'conflict'
    with ThreadPoolExecutor(2) as pool:values=list(pool.map(save,range(2)))
    assert sorted(values)==['conflict','saved']
    with sessions() as db:assert db.query(Policy).count()==db.query(Audit).count()==1


def test_three_real_serial_chunks_finish_52_in_reviewed_order(inbox,catalog):
    f=inbox;setup_products(catalog,52);d=preview(f[0],f[2][0])
    items=[{'product_id':p['id'],'variant_id':p['variants'][0]['variant_id']} for p in reversed(d['products'])]
    r=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches',json={'background':True,'confirmed':True,'collection_id':COLLECTION,'preview_token':d['preview_token'],'items':items},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex});assert r.status_code==200,r.text
    class Clock:
        def is_set(self):return False
        def wait(self,seconds):assert seconds>=1.1;ready(f[1]);return False
    for expected in [20,40,52]:assert queue.dispatch_chunk(f[1],Clock()) and len(catalog[2])==expected
    assert 'products/bicycle-52' in catalog[2][0][2] and 'products/bicycle-1' in catalog[2][-1][2]
    with f[1]() as db:assert db.get(Job,r.json()['batch_id']).status=='COMPLETE'


def test_cancel_while_verifying_cancels_current_before_provider(inbox,catalog,monkeypatch):
    from threading import Event
    import main
    f=inbox;r,_=prepare_bulk(f,catalog,21);bid=r.json()['batch_id'];entered,release=Event(),Event();original=main.resolve_inbox_product
    def resolve(*args,**kwargs):entered.set();assert release.wait(10);return original(*args,**kwargs)
    monkeypatch.setattr(main,'resolve_inbox_product',resolve)
    try:
        with ThreadPoolExecutor(2) as pool:
            future=pool.submit(queue.dispatch_one,f[1]);assert entered.wait(5)
            response=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}/cancel',json={},headers={'X-CSRF-Token':f[5]});assert response.status_code==200,response.text
            assert response.json()['background']['status']=='PAUSING'
            release.set();assert future.result(timeout=10)
    finally:release.set()
    with f[1]() as db:assert db.get(Job,bid).status=='CANCELED'
    assert not catalog[2]

@pytest.mark.parametrize('outcome,expected',[('SENT','CANCELED'),('UNKNOWN','BLOCKED')])
def test_cancel_during_provider_preserves_inflight_outcome(inbox,catalog,monkeypatch,outcome,expected):
    from threading import Event
    import main
    f=inbox;r,_=prepare_bulk(f,catalog,21);bid=r.json()['batch_id'];entered,release=Event(),Event()
    original=main.send_whatsapp_image;catalog[3]['outcome']=outcome
    def provider(*args,**kwargs):
        entered.set();assert release.wait(10);return original(*args,**kwargs)
    monkeypatch.setattr(main,'send_whatsapp_image',provider)
    try:
        with ThreadPoolExecutor(2) as pool:
            future=pool.submit(queue.dispatch_one,f[1]);assert entered.wait(5)
            response=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}/cancel',json={},headers={'X-CSRF-Token':f[5]})
            assert response.status_code==200 and response.json()['background']['status']=='PAUSING'
            release.set();assert future.result(timeout=10)
    finally:release.set()
    with f[1]() as db:
        assert db.get(Job,bid).status==expected
    state=f[0].get(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}').json()
    assert state['counts']['CANCELED']==20 and state['counts'][outcome]==1
    assert not queue.dispatch_one(f[1]) and len(catalog[2])==1

@pytest.mark.parametrize('values',[
    {'max_products':0,'batch_size':20,'large_threshold':20},
    {'max_products':1001,'batch_size':20,'large_threshold':20},
    {'max_products':200,'batch_size':21,'large_threshold':20},
    {'max_products':200,'batch_size':0,'large_threshold':20},
    {'max_products':200,'batch_size':20,'large_threshold':21},
    {'max_products':5,'batch_size':20,'large_threshold':20},
    {'max_products':True,'batch_size':20,'large_threshold':20},
])
def test_invalid_administrator_limits_never_persist(inbox,values):
    r=inbox[0].post(BASE+'/collection-settings',json={'version':0,'limits':values},headers={'X-CSRF-Token':inbox[5],'Idempotency-Key':uuid4().hex})
    assert r.status_code==422
    with inbox[1]() as db:assert db.query(Policy).count()==db.query(Audit).count()==0


def test_policy_change_invalidates_reviewed_selection(inbox,catalog):
    f=inbox;setup_products(catalog,21);d=preview(f[0],f[2][0])
    r=f[0].post(BASE+'/collection-settings',json={'version':0,'limits':{'max_products':300,'batch_size':20,'large_threshold':20}},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex});assert r.status_code==200
    r=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches',json={'background':True,'confirmed':True,'collection_id':COLLECTION,'preview_token':d['preview_token'],'items':[{'product_id':p['id'],'variant_id':p['variants'][0]['variant_id']} for p in d['products']]},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex})
    assert r.status_code==409 and not catalog[2]
    with f[1]() as db:assert db.query(Job).count()==0


def test_delivery_failure_is_separate_from_provider_acceptance(inbox,catalog):
    f=inbox;r,_=prepare_bulk(f,catalog,1);bid=r.json()['batch_id'];assert queue.dispatch_one(f[1])
    with f[1]() as db:
        message=db.query(M).filter(M.whatsapp_message_id.is_not(None)).one();message.send_status='failed';db.commit()
    state=f[0].get(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}').json()
    assert state['counts']['SENT']==1 and state['counts']['FAILED']==0 and state['delivery_counts']['failed']==1
    response=f[0].post(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}/retry-failed',json={},headers={'X-CSRF-Token':f[5],'Idempotency-Key':uuid4().hex})
    assert response.status_code==409 and len(catalog[2])==1
    state=f[0].get(f'{BASE}/conversations/{f[2][0]}/collection-batches/{bid}').json()
    assert state['counts']['QUEUED']==0 and state['counts']['SENT']==1
