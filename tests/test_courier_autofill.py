"""Exact-order auto-fill safety. Synthetic records; provider calls mocked."""
from uuid import uuid4
import pytest
from sqlalchemy import event, text
from fastapi import HTTPException
from models import SalesFulfillment as F, SalesDeliveryDetail as D, SalesOrder, User
from courier_models import CourierSlip as Slip, CourierEvent as Audit
from test_courier import courier, inbox, pg, BASE, save, preview, post, send, seed, current_review
import courier_fulfillments as shipments


def context(v, suffix=''):
    r=v.client.get(BASE+f'/orders/{v.oid}'+suffix)
    assert r.status_code==200,r.text
    return r.json()


def delivery(v, fid=None, **values):
    with v.sessions() as db:
        d=db.query(D).filter_by(fulfillment_id=fid or v.fid).one()
        for k,value in values.items():setattr(d,k,value)
        db.commit()


def another(v, status='DISPATCHED'):
    with v.sessions() as db:
        f=F(sales_order_id=v.oid,fulfillment_reference='FUL-'+uuid4().hex,status=status,created_by='synthetic')
        db.add(f);db.flush();fid=f.id
        db.add(D(fulfillment_id=fid,delivery_method='COURIER',courier_name='Prompt Xpress',tracking_number='MC00000002'))
        db.commit();return fid


def test_exact_projection_and_read_only_get(courier):
    v=courier;delivery(v,tracking_number='MC00000001',tracking_url='https://synthetic.invalid/old')
    with v.sessions() as db:
        f=db.get(F,v.fid);f.shopify_fulfillment_id='gid://shopify/Fulfillment/123';f.shopify_sync_status='SYNCED';db.commit()
    writes=[];engine=v.sessions.kw['bind']
    def inspect(conn,cursor,statement,parameters,ctx,many):
        if statement.lstrip().split()[0].upper() in {'INSERT','UPDATE','DELETE'}:writes.append(statement.split()[0])
    event.listen(engine,'before_cursor_execute',inspect)
    try:
        page=v.client.get(f'/crm/courier/orders/{v.oid}');assert page.status_code==200
        d=context(v);f=d['shipments'][0]
    finally:event.remove(engine,'before_cursor_execute',inspect)
    assert not writes and not v.outbound and not v.uploads
    assert d['selection']=={'fulfillment_id':v.fid,'source':'single'}
    assert f['tracking_number']=='MC00000001' and f['courier_company']=='Prompt Xpress'
    assert f['tracking_url']=='https://synthetic.invalid/old'
    assert f['shopify_fulfillment_id']=='gid://shopify/Fulfillment/123' and f['shopify_sync_status']=='SYNCED'
    assert f['reference'] and f['version']==f['review']['version'] and len(f['review']['fingerprint'])==64 and f['delivery_updated_at']
    assert d['tracking_url']=='https://web.promptxpress.lk/PublicTracking/TrackingStatus'


def test_multiple_explicit_and_cross_order_selection(courier):
    v=courier;fid=another(v)
    assert context(v)['selection']=={'fulfillment_id':None,'source':'multiple'}
    assert context(v,f'?fulfillment={v.fid}')['selection']=={'fulfillment_id':v.fid,'source':'explicit'}
    assert context(v,f'?fulfillment={fid}')['selection']['fulfillment_id']==fid
    oid,foreign,_=seed(v.sessions,v.cid,v.uid)
    for route in [BASE+f'/orders/{v.oid}',f'/crm/courier/orders/{v.oid}']:
        assert v.client.get(route+f'?fulfillment={foreign}').status_code==404
    assert not v.outbound


@pytest.mark.parametrize('status',['CANCELLED','RETURNED'])
def test_ineligible_never_falls_back(courier,status):
    v=courier;fid=another(v,status)
    assert context(v)['selection']['fulfillment_id']==v.fid
    assert v.client.get(BASE+f'/orders/{v.oid}?fulfillment={fid}').status_code==409


def test_no_fulfillment_and_other_courier(courier):
    v=courier
    with v.sessions() as db:db.query(D).delete();db.query(F).delete();db.commit()
    assert context(v)['shipments']==[] and context(v)['selection']=={'fulfillment_id':None,'source':'none'}
    s=save(v,fid=False);assert s['fulfillment_id'] is None


def test_missing_tracking_and_different_courier(courier):
    v=courier;assert context(v)['shipments'][0]['tracking_number']==''
    delivery(v,courier_name='Other Courier',tracking_number='MC00000001')
    assert context(v)['selection']['source']=='none'
    assert v.client.get(BASE+f'/orders/{v.oid}?fulfillment={v.fid}').status_code==409
    assert post(v,f'/orders/{v.oid}/slips',{'tracking':'MC00000001','fulfillment_id':v.fid}).status_code==409


@pytest.mark.parametrize('change',['version','tracking','url','company','status','shopify','owner'])
def test_stale_review_blocks_save_without_side_effects(courier,change):
    v=courier;old=current_review(v,v.fid)
    with v.sessions() as db:
        f=db.get(F,v.fid);d=db.query(D).filter_by(fulfillment_id=v.fid).one()
        if change=='version':f.version+=1
        if change=='tracking':d.tracking_number='MC00000002'
        if change=='url':d.tracking_url='https://synthetic.invalid/changed'
        if change=='company':d.courier_name='Another Courier'
        if change=='status':f.status='RETURNED'
        if change=='shopify':f.shopify_fulfillment_id='gid://shopify/Fulfillment/42'
        if change=='owner':
            oid,_,_=seed(v.sessions,v.cid,v.uid);f.sales_order_id=oid
        db.commit()
    r=post(v,f'/orders/{v.oid}/slips',{'tracking':'MC00000001','fulfillment_id':v.fid,'fulfillment_review':old,'tracking_reviewed':True})
    assert r.status_code in {409,422},r.text
    with v.sessions() as db:assert db.query(Slip).count()==0 and db.query(Audit).count()==0
    assert not v.outbound and not v.uploads


def test_missing_review_fails_closed_and_conflict_needs_boolean_ack(courier):
    v=courier;delivery(v,tracking_number='MC00000002')
    p={'tracking':'MC00000001','fulfillment_id':v.fid,'fulfillment_review':None}
    assert post(v,f'/orders/{v.oid}/slips',p).status_code==409
    p['fulfillment_review']=current_review(v,v.fid)
    assert post(v,f'/orders/{v.oid}/slips',p).status_code==409
    p['tracking_reviewed']='true';assert post(v,f'/orders/{v.oid}/slips',p).status_code==422
    p['tracking_reviewed']=True;r=post(v,f'/orders/{v.oid}/slips',p);assert r.status_code==200,r.text
    with v.sessions() as db:assert db.query(D).filter_by(fulfillment_id=v.fid).one().tracking_number=='MC00000002'


@pytest.mark.parametrize('moment',['before_preview','before_send','during_upload'])
def test_tracking_changed_at_each_send_boundary(courier,monkeypatch,moment):
    import courier_meta as meta
    v=courier;s=save(v);old=current_review(v,v.fid)
    if moment=='before_preview':
        delivery(v,tracking_number='MC00000002')
        r=post(v,f'/slips/{s["id"]}/preview',{'version':s['version'],'resend':False,'reason':'','fulfillment_review':old})
        assert r.status_code==409 and not v.uploads
    else:
        n=preview(v,s)
        if moment=='before_send':delivery(v,tracking_number='MC00000002')
        else:
            def upload(raw,data):delivery(v,tracking_number='MC00000002');return 'synthetic-upload'
            monkeypatch.setattr(meta,'upload_media',upload)
        r=send(v,n)
        if moment=='before_send':assert r.status_code==409 and not v.uploads
        else:assert r.status_code==200 and r.json()['status']=='FAILED'
    assert not v.outbound


def test_projection_in_postgresql_readonly_transaction(pg):
    from sqlalchemy.orm import sessionmaker
    from test_courier import seed as seed_order
    # Projection itself must operate under enforced read-only PostgreSQL.
    with pg[0].connect() as conn:
        tx=conn.begin();conn.execute(text('SET TRANSACTION READ ONLY'))
        from types import SimpleNamespace
        from sqlalchemy.orm import Session
        with Session(bind=conn) as db:assert shipments.project(db,SimpleNamespace(id=-987654))==[]
        assert conn.execute(text('SHOW transaction_read_only')).scalar()=='on';tx.rollback()


def test_old_linked_preview_requires_fresh_review(courier):
    from courier_models import CourierSend
    v=courier;s=save(v);n=preview(v,s)
    with v.sessions() as db:
        row=db.get(CourierSend,n['id']);snapshot=dict(row.snapshot);snapshot.pop('fulfillment_review');row.snapshot=snapshot;db.commit()
    assert send(v,n).status_code==409 and not v.uploads and not v.outbound


def test_stale_tracking_edit_preserves_saved_slip_and_image(courier):
    v=courier;s=save(v);old=current_review(v,v.fid);delivery(v,tracking_number='MC00000002')
    r=post(v,f'/slips/{s["id"]}/tracking',{'version':s['version'],'tracking':'MC00000003','fulfillment_review':old,'tracking_reviewed':True})
    assert r.status_code==409
    with v.sessions() as db:
        row=db.get(Slip,s['id']);assert row.version==s['version'] and row.tracking==s['tracking'] and row.image_id==s['image_id']
