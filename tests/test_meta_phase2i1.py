"""Synthetic consent scope and normal Shopify lifecycle; no real events/shops."""
from copy import deepcopy
from datetime import datetime
import json
import pytest
from models import SalesOrder
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaPurchaseIntent as Intent
from meta_phase2_models import MetaReadinessEvidence as Evidence
from test_meta_capi_readiness import ready_purchase,configured,system,reminder,inbox,user,policy_payload,approve_local_reviews
from test_meta_phase2 import CONFIG
from test_meta_customer_permission import payload
from test_meta_intelligence import attach,pay
import meta_customer_permission as manual
import meta_capi_readiness as capi
import meta_phase2i1_diagnostics as diag


@pytest.mark.parametrize('recording_path',['manual','administrator'])
def test_consent_before_payment_survives_real_draft_sync_and_fulfillment(configured,monkeypatch,recording_path):
    v=configured
    from test_shopify_draft_order_sync import FakeShopify
    import shopify_draft_order_service as sync
    from sales_order_service import transition_order
    with v.sessions() as db:
        db.add(Policy(id=1,version=1,data={**CONFIG,'page_id':'400','api_number':'+94700000000'}));db.commit()
    monkeypatch.setattr(sync,'resolve_inbox_product',lambda *a:{'id':'gid://shopify/Product/1','variant_id':'gid://shopify/ProductVariant/1','title':'Synthetic product','price':3500,'available':True,'taxable':True})
    attach(v)
    with v.sessions() as db:
        capi.save_review(db,user(v,db),policy_payload());db.flush()
        if recording_path=='manual':row,_=manual.save(db,user(v,db),v.order,payload(db,v))
        else:row=capi.save_review(db,user(v,db),{'action':'sharing','decision':'APPROVE','order_id':v.order,'expected_id':0,'reference':'SYNTHETIC explicit customer measurement permission review','confirmation':'SAVE_REVIEWED_CAPI_EVIDENCE'})
        db.commit();saved=deepcopy(row.data)
        assert capi.sharing_status(db,db.get(SalesOrder,v.order))['verified'] and db.query(Intent).count()==0
    pay(v)
    with v.sessions() as db:
        order=db.get(SalesOrder,v.order);actor=user(v,db).username
        intent=db.query(Intent).one();original=intent.event_time
        assert order.order_status=='CONFIRMED' and capi.sharing_status(db,order)['verified']
        order.delivery_method='PICKUP';db.commit()
        sync.create_shopify_draft(db,order,actor,FakeShopify(total='3500.00'))
        assert order.shopify_draft_order_id and capi.sharing_status(db,order)['verified']
        sync.refresh_shopify_draft(db,order,actor,FakeShopify(total='3500.00',completed=True))
        assert order.shopify_order_id and capi.sharing_status(db,order)['verified']
        for status in ['PROCESSING','DISPATCHED','DELIVERED']:
            transition_order(db,order,status,actor,'Synthetic fulfillment transition')
            assert capi.sharing_status(db,order)['verified']
        result=capi.preflight(db,order.id)
        assert not result['ownership']['verified'] and 'SHOPIFY_DUPLICATE_OWNERSHIP_UNVERIFIED' in result['blockers']
        assert db.get(Evidence,row.id).data==saved and db.query(Intent).one().event_time==original and db.query(Intent).count()==1
        assert result['readiness_distinctions']['permission_currently_verified'] and not result['live_ready']
    assert not v.sends


@pytest.mark.parametrize('change',['total','currency','line','asset','policy','identity'])
def test_consent_related_context_changes_require_fresh_review(ready_purchase,change):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);row,_=manual.save(db,user(v,db),v.order,payload(db,v));db.commit();saved=deepcopy(row.data)
        order=db.get(SalesOrder,v.order)
        if change=='total':order.grand_total+=1
        elif change=='currency':order.currency='USD'
        elif change=='line':order.lines[0].quantity+=1
        elif change=='asset':p=db.get(Policy,1);p.data={**p.data,'page_id':'401'}
        elif change=='policy':p=policy_payload();p['expected_id']=capi.privacy_policy(db)['evidence_id'];capi.save_review(db,user(v,db),p)
        elif change=='identity':order.customer_id=None
        db.commit()
        assert not capi.sharing_status(db,order)['verified'] and db.get(Evidence,row.id).data==saved
        if change!='identity':assert not all(manual.binding_checks(db,order,row)['component_matches'].values())


def test_legacy_invalidated_consent_is_not_restored_or_rewritten(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);order=db.get(SalesOrder,v.order)
        row,_=manual.save(db,user(v,db),v.order,payload(db,v));db.flush()
        # A retained legacy record has only the historical mixed hash, no V2 snapshot.
        data={key:value for key,value in row.data.items() if key not in {'consent_scope_version','consent_scope_components','request_key'}}
        legacy=Evidence(kind=capi.SHARING,binding=capi.scope_binding(db,order),actor_id=v.uid,data=data);db.add(legacy);db.commit();snapshot=deepcopy(legacy.data)
        order.shopify_order_id='gid://shopify/Order/99';db.commit()
        assert not capi.sharing_status(db,order)['verified']
        checks=manual.binding_checks(db,order,legacy)
        assert not checks['historical_component_difference_reconstructable'] and not checks['automatic_historical_rebinding']
        assert legacy.data==snapshot


def test_linked_order_diagnostic_includes_missing_intent_without_writes(ready_purchase):
    v=ready_purchase
    with v.sessions() as db:
        # Delete synthetic intent to model an historical missing hook; never a production operation.
        db.query(Intent).delete();db.commit()
        before=db.query(Evidence).count();result=diag.summary(db);row=result['attribution_linked_orders']['rows'][0]
        assert result['attribution_linked_orders']['total']==1 and row['order_id']==v.order
        assert not row['purchase_intent_present'] and row['missing_intent_reasons'] and not row['historical_intent_creation_permitted']
        assert row['attribution']['selected_capture']['click_present'] and row['opportunity_created_at'] and row['verified_payment_completion_at']
        assert db.query(Intent).count()==0 and db.query(Evidence).count()==before and not db.new and not db.dirty
        output=json.dumps(result)
        for private in ['private-click','Never transmit','"customer_id":','"phone_number":']:assert private not in output


def test_purchase_edit_invalidates_open_permission_form(ready_purchase):
    from fastapi import HTTPException
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);request=payload(db,v)
        order=db.get(SalesOrder,v.order);order.grand_total+=1;db.commit()
        with pytest.raises(HTTPException) as exc:manual.save(db,user(v,db),v.order,request)
        assert exc.value.status_code==409


def test_api_refresh_and_ownership_review_do_not_replace_customer_agreement(ready_purchase):
    from test_meta_phase2 import read_transport
    import meta_phase2_service as phase2
    import meta_capi_verification as verification
    v=ready_purchase
    with v.sessions() as db:
        approve_local_reviews(v,db);row,_=manual.save(db,user(v,db),v.order,payload(db,v));db.commit();saved=deepcopy(row.data)
        phase2.import_api_evidence(db,user(v,db),verification.verify(phase2.config(db),transport=read_transport()))
        order=db.get(SalesOrder,v.order)
        from meta_phase2_models import MetaPurchaseOwnership
        version=db.query(MetaPurchaseOwnership).filter_by(order_id=order.id).one().version
        phase2.save_ownership(db,user(v,db),{'order_id':order.id,'decision':'BLOCKED','version':version,'expected_binding':phase2.ownership_binding(order,phase2.config(db)),'evidence':'SYNTHETIC updated independent reporting responsibility review'})
        db.commit()
        assert capi.sharing_status(db,order)['verified'] and row.data==saved and not capi.duplicate_ownership(db,order)['verified']
