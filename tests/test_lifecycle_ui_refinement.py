import re
"""Synthetic UI/read-only projection regressions. No external services or production data."""
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from sqlalchemy import event
from models import Customer,User,Lead,SalesOrder,SalesPayment,JournalEntry,WhatsAppConversation as C
from loyalty_models import LoyaltyOrderIdentity,LoyaltyMember
from sales_pipeline_models import SalesOpportunity as O
from test_customer_lifecycle import enabled,fixture,inbox,order
from test_retail_postgres import pg
from test_loyalty_browser import browser
import multiple_opportunities as multi
import customer_lifecycle_views as views
from settings import settings

@pytest.fixture
def workspace(enabled,monkeypatch):
    client,sessions,ids,csrf,old_id=enabled
    monkeypatch.setattr(settings,'SALES_ORDERS_ENABLED',True)
    with sessions() as db:
        c=db.get(C,ids[0]);c.customer_name='Synthetic Returning Customer'
        customer=Customer(name='Synthetic Returning Customer',phone=c.phone_number);db.add(customer);db.flush();customer_id=customer.id
        sale=order(db,customer_id,crm_conversation_id=c.id);sale.whatsapp_phone=c.phone_number;sale.order_status='DELIVERED';sale.fulfillment_status='FULFILLED';sale.shopify_order_name='#SYNTHETIC'
        prior=db.get(O,old_id);prior.order_id=sale.id;prior.data={**prior.data,'order_id':sale.id};db.commit()
        user=db.query(User).filter_by(username='quick-admin').one()
        active=multi.create(db,user,c.id,{'product':'Birthday stationery pack','estimated':'1860.00'},uuid4().hex)
        prior=db.get(O,old_id);prior.data={**prior.data,'stage':'CONFIRMED','closed_at':datetime(2026,11,28,10).isoformat()};db.commit();active_id=active.id;sale_id=sale.id
    return SimpleNamespace(client=client,sessions=sessions,ids=ids,csrf=csrf,customer_id=customer_id,sale_id=sale_id,active_id=active_id,old_id=old_id)


def test_reviewed_identity_badges_match_panel_without_association_write(workspace):
    v=workspace
    with v.sessions() as db:
        sale=db.get(SalesOrder,v.sale_id);sale.customer_id=None
        db.get(O,v.active_id).customer_id=None
        db.add(LoyaltyOrderIdentity(order_id=sale.id,customer_id=v.customer_id,actor_id=db.query(User).filter_by(username='quick-admin').one().id,reason='Reviewed synthetic association'));db.commit()
    panel=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}/customer-panel').json()
    listing=v.client.get('/crm/whatsapp/api/conversations').json()
    row=next(c for c in listing['conversations'] if c['id']==v.ids[0])
    assert panel['lifecycle']['classification']==row['customer_lifecycle']['classification']=='PAID'
    board=v.client.get('/crm/sales-pipeline/api').json()
    projected=[o for column in board['columns'].values() for o in column]
    assert all(o['lifecycle']['classification']=='PAID' for o in projected if o['id'] in {v.old_id,v.active_id})
    with v.sessions() as db:assert db.get(SalesOrder,v.sale_id).customer_id is None and db.query(Customer).count()==1


def test_summary_permissions_and_actual_fulfillment_are_separate(workspace):
    v=workspace
    from loyalty_models import LoyaltyConfig
    with v.sessions() as db:
        assert db.query(LoyaltyMember).filter_by(customer_id=v.customer_id).one_or_none() is None
        configuration=db.get(LoyaltyConfig,1);assert not configuration or not configuration.enabled
    data=v.client.get(f'/crm/sales-pipeline/api/conversations/{v.ids[0]}/opportunities').json()
    assert data['customer']['lifecycle']['classification']=='PAID' and data['active_count']==1
    old=next(o for o in data['opportunities'] if o['id']==v.old_id)
    assert old['stage']=='CONFIRMED' and old['order']['payment']=='PAID' and old['order']['fulfillment']=='FULFILLED'
    assert data['selected_id']==v.active_id

@pytest.mark.parametrize('width',[1920,1366,768,412,360])
def test_responsive_modal_form_history_and_stability(workspace,width):
    from playwright.sync_api import expect
    v=workspace;folder=Path('docs/images/lifecycle-ui-refinement');folder.mkdir(parents=True,exist_ok=True)
    with browser(v,width) as (page,errors,calls):
        page.set_viewport_size({'width':width,'height':900})
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]))
        expect(page.locator('#op-sidebar-count')).to_contain_text('1 active')
        expect(page.locator('#inbox-lifecycle-panel')).to_contain_text('Paid Customer')
        expect(page.locator('[data-conversation-id="'+str(v.ids[0])+'"] .lifecycle-paid')).to_have_count(1)
        assert page.locator('#customer-panel-fields [data-field=lifecycle]').count()==0
        if width<=700:page.locator('#mobile-chat-menu').click()
        page.locator('#opportunities-open').click();modal=page.locator('#opportunities-dialog');expect(modal).to_be_visible()
        expect(page.locator('#op-paid-orders')).to_have_text('1');expect(page.locator('#op-active-heading')).to_have_text('Active Opportunities (1)');expect(page.locator('#op-history-heading')).to_have_text('Previous Opportunities (1)')
        expect(page.locator('#op-history-list')).to_contain_text('FULFILLED');expect(page.locator('#op-history-list')).to_contain_text('Confirmed Order');expect(page.locator('#op-history-list')).to_contain_text('Closing date')
        assert page.locator('#op-close').evaluate('e=>getComputedStyle(e).width')=='44px'
        assert modal.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        original=page.locator('[data-op-id="'+str(v.active_id)+'"]').element_handle()
        before=sum(path.endswith('/opportunities') for method,path in calls if method=='GET')
        current=v.client.get('/crm/whatsapp/api/conversations/'+str(v.ids[0])).json()
        payload={'id':v.ids[0],'conversation':current['conversation'],'customer_id':v.customer_id}
        for _ in range(4):page.evaluate("detail=>document.getElementById('inbox').dispatchEvent(new CustomEvent('inbox-conversation-data',{detail}))",payload)
        page.wait_for_timeout(250)
        assert page.locator('[data-op-id="'+str(v.active_id)+'"]').evaluate('(e,old)=>e===old',original)
        assert sum(path.endswith('/opportunities') for method,path in calls if method=='GET')==before
        expect(modal).to_be_visible()
        page.screenshot(path=str(folder/f'{width}-opportunities.png'),full_page=True)
        page.locator('#op-history-list').scroll_into_view_if_needed();page.screenshot(path=str(folder/f'{width}-previous-opportunities.png'),full_page=True)
        page.locator('#op-new').click();expect(page.locator('#op-create-form')).to_be_visible();page.locator('#op-create-submit').click();expect(page.locator('#op-product-error')).to_contain_text('Enter a product')
        page.locator('#op-product').fill('Second synthetic gift');page.locator('#op-estimated').fill('NaN');page.locator('#op-create-submit').click();expect(page.locator('#op-estimated-error')).to_contain_text('nonnegative')
        page.locator('#op-estimated').fill('350.00');page.screenshot(path=str(folder/f'{width}-new-opportunity.png'),full_page=True)
        if width==360:
            page.set_viewport_size({'width':360,'height':550});page.locator('#op-estimated').scroll_into_view_if_needed();expect(page.locator('#op-done')).to_be_visible()
            assert page.locator('#op-done').evaluate('e=>e.getBoundingClientRect().bottom<=innerHeight')
        page.locator('#op-create-submit').dblclick();expect(page.locator('#op-feedback')).to_contain_text('Created and selected OP-')
        expect(page.locator('#op-active-heading')).to_have_text('Active Opportunities (2)');expect(page.locator('#op-paid-orders')).to_have_text('1')
        posts=[path for method,path in calls if method=='POST' and path.endswith('/new')];assert len(posts)==1
        import json
        metrics_path=folder/'browser-request-metrics.json';metrics=json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
        metrics[str(width)]={'initial_opportunity_gets':before,'additional_gets_for_four_unchanged_refresh_events':0,'creation_posts_for_double_click':len(posts),'horizontal_overflow':modal.evaluate('e=>e.scrollWidth>e.clientWidth+1')}
        metrics_path.write_text(json.dumps(metrics,indent=2)+'\n')
        with v.sessions() as db:assert db.query(SalesOrder).count()==1 and db.query(SalesPayment).count()==1 and db.query(JournalEntry).count()==0 and db.get(O,v.old_id).order_id==v.sale_id
        if width==360:page.set_viewport_size({'width':360,'height':900})
        page.locator('#op-close').click();expect(modal).not_to_be_visible()
        if width==1920:
            page.locator('#inbox-lifecycle-panel').scroll_into_view_if_needed();page.screenshot(path=str(folder/'1920-lifecycle-and-badges.png'),full_page=True)
        expect(page.locator('body')).not_to_have_class(re.compile(r'.*\bop-modal-open\b.*'))
        page.goto('https://loyalty.test/crm/sales-pipeline');expect(page.locator('.pl-card')).to_have_count(3);page.screenshot(path=str(folder/f'{width}-pipeline.png'),full_page=True)
        assert not errors,errors


def test_unregistered_no_badge_and_staff_visibility(workspace):
    v=workspace
    row=v.client.get('/crm/whatsapp/api/conversations').json()['conversations']
    unregistered=next(c for c in row if c['id']==v.ids[1]);assert 'customer_lifecycle' not in unregistered
    with v.sessions() as db:
        user=db.query(User).filter_by(username='quick-agent').one();user.section_access=['whatsapp','sales_orders'];db.get(C,v.ids[0]).assigned_to_user_id=user.id;db.commit()
    v.client.post('/login',data={'username':'quick-agent','password':'password'})
    data=v.client.get('/crm/sales-pipeline/api/conversations/'+str(v.ids[0])+'/opportunities').json()
    assert data['can_manage'] and data['customer']['lifecycle']['classification']=='PAID'
    with v.sessions() as db:db.get(C,v.ids[0]).assigned_to_user_id=None;db.commit()
    assert v.client.get('/crm/sales-pipeline/api/conversations/'+str(v.ids[0])+'/opportunities').status_code==404


def test_summary_query_count_is_batched_for_sparse_large_inbox(workspace):
    import time,json
    v=workspace;results=[]
    with v.sessions() as db:
        extra=[C(phone_number='synthetic-'+str(n),customer_name='Synthetic '+str(n)) for n in range(500)];db.add_all(extra);db.flush()
        for n,conversation in enumerate(extra[:8]):
            customer=Customer(name='Synthetic registered '+str(n),phone='9477002000'+str(n));db.add(customer);db.flush();order(db,customer.id,crm_conversation_id=conversation.id)
        db.commit()
        for size in [100,500]:
            conversations=db.query(C).order_by(C.id).limit(size).all();queries=[]
            def record(*args):queries.append(1)
            event.listen(db.bind,'before_cursor_execute',record)
            start=time.perf_counter()
            try:result=views.summaries(db,conversations)
            finally:event.remove(db.bind,'before_cursor_execute',record)
            elapsed=time.perf_counter()-start
            assert len(result)==size
            results.append({'conversations':size,'sql_statements':len(queries),'elapsed_seconds':round(elapsed,5),'lifecycle_customers':9})
        assert results[1]['sql_statements']<=results[0]['sql_statements']+2
    Path('docs/lifecycle-ui-performance.json').write_text(json.dumps({'environment':'Disposable SQLite, synthetic Inbox, nine qualifying registered customers','summary_projection':results,'production_latency_verified':False},indent=2)+'\n')


def test_stale_opportunity_response_cannot_replace_new_conversation(workspace):
    from playwright.sync_api import expect
    v=workspace
    with browser(v,1366) as (page,errors,calls):
        page.add_init_script("""(()=>{const real=window.fetch.bind(window);window.pauseOpportunity=false;window.fetch=async(input,options)=>{const response=await real(input,options);if(window.pauseOpportunity&&String(input).includes('/conversations/1/opportunities'))await new Promise(resolve=>window.releaseOpportunity=resolve);return response;};})();""")
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('1 active')
        page.evaluate("window.pauseOpportunity=true;document.getElementById('inbox').dispatchEvent(new CustomEvent('inbox-opportunity-selected',{detail:{id:1}}))")
        page.wait_for_function('typeof window.releaseOpportunity==="function"')
        page.locator('[data-conversation-id="'+str(v.ids[1])+'"]').click();expect(page.locator('#op-sidebar-count')).to_contain_text('0 active')
        page.locator('#opportunities-open').click();expect(page.locator('#opportunities-dialog')).to_be_visible();expect(page.locator('#op-active-count')).to_have_text('0')
        before=page.locator('#op-customer-name').inner_text();page.evaluate('window.releaseOpportunity()');page.wait_for_timeout(200)
        expect(page.locator('#op-customer-name')).to_have_text(before);expect(page.locator('#op-active-count')).to_have_text('0');assert page.locator('[data-op-id]').count()==0
        assert not errors,errors


def test_creation_recovery_uses_existing_intent_after_uncertain_response(workspace):
    from playwright.sync_api import expect
    v=workspace
    with browser(v,1366) as (page,errors,calls):
        page.add_init_script("""(()=>{const real=window.fetch.bind(window);window.loseOne=true;window.fetch=async(input,options)=>{const response=await real(input,options);if(window.loseOne&&options?.method==='POST'&&String(input).endsWith('/new')){window.loseOne=false;throw Error('Synthetic response interrupted');}return response;};})();""")
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('1 active');page.locator('#opportunities-open').click();page.locator('#op-new').click();page.locator('#op-product').fill('Recover this purchase');page.locator('#op-create-submit').click();expect(page.locator('#op-feedback')).to_contain_text('request identity is retained')
        page.locator('#op-create-submit').click();expect(page.locator('#op-feedback')).to_contain_text('Recovered existing OP-')
        assert sum(method=='POST' and path.endswith('/new') for method,path in calls)==1
        with v.sessions() as db:assert db.query(O).count()==3 and db.query(SalesOrder).count()==1 and db.query(JournalEntry).count()==0
        assert not errors,errors


def test_selected_historical_opportunity_is_not_active(workspace):
    from playwright.sync_api import expect
    v=workspace
    with v.sessions() as db:
        current=db.get(O,v.active_id);current.data={**current.data,'stage':'CLOSED','closed_reason':'Synthetic cancelled intent'};db.commit()
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('0 active');page.locator('#opportunities-open').click()
        expect(page.locator('#op-active-list')).to_contain_text('No active opportunities. Create a new opportunity')
        expect(page.locator('#op-history-heading')).to_have_text('Previous Opportunities (2)')
        expect(page.locator('#op-history-list [data-selected=true]')).to_have_count(1)
        expect(page.locator('#op-paid-orders')).to_have_text('1');assert not errors,errors


def test_missing_estimate_and_internal_followup_remain_distinct(workspace):
    from playwright.sync_api import expect
    v=workspace
    with v.sessions() as db:
        o=db.get(O,v.active_id);o.data={**o.data,'estimated':None,'payment_date':'2026-12-15','followup_date':'2026-12-10','stage':'PAYMENT'};db.commit()
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('1 active');page.locator('#opportunities-open').click()
        card=page.locator('#op-active-list [data-op-id="'+str(v.active_id)+'"]');expect(card).to_contain_text('Estimated value not recorded');expect(card).to_contain_text('15 Dec 2026');expect(card).to_contain_text('Internal follow-up');expect(card).to_contain_text('10 Dec 2026')
        history=page.locator('#op-history-list');expect(history).to_contain_text('Recorded order value');expect(history).to_contain_text('Closing date');assert not errors,errors


def test_new_ui_is_flag_gated_without_migration(workspace,monkeypatch):
    v=workspace
    monkeypatch.setattr(settings,'CUSTOMER_LIFECYCLE_ENABLED',False);monkeypatch.setattr(settings,'MULTIPLE_SALES_OPPORTUNITIES_ENABLED',False)
    text=v.client.get('/crm/whatsapp?conversation='+str(v.ids[0])).text
    assert 'id="opportunities-dialog"' not in text and 'id="inbox-lifecycle-panel"' not in text
    assert '/static/multiple_opportunities.js' not in text
    assert 'id="inbox-customer-panel"' in text


def test_postgresql_display_identity_is_readonly_and_consistent(pg,monkeypatch):
    from sqlalchemy import text
    engine,sessions,uid=pg
    for flag in ['CUSTOMER_LIFECYCLE_ENABLED','MULTIPLE_SALES_OPPORTUNITIES_ENABLED','SALES_PIPELINE_ENABLED','SALES_ORDERS_ENABLED']:monkeypatch.setattr(settings,flag,True)
    with sessions() as db:
        c=C(phone_number='94770012301',customer_name='Synthetic PostgreSQL purchaser',assigned_to_user_id=uid);db.add(c);db.flush();cid=c.id
        customer=Customer(name='Synthetic PostgreSQL purchaser',phone=c.phone_number);db.add(customer);db.flush();customer_id=customer.id
        sale=order(db,customer.id,crm_conversation_id=cid);sale.customer_id=None;oid=sale.id
        db.add(LoyaltyOrderIdentity(order_id=oid,customer_id=customer.id,actor_id=uid,reason='Reviewed synthetic mapping'));db.commit()
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'));c=db.get(C,cid);u=db.get(User,uid)
        compact=views.summaries(db,[c])[cid];detail=views.conversation(db,u,c)
        assert compact['customer_lifecycle']['classification']==detail['customer']['lifecycle']['classification']=='PAID'
        assert detail['customer']['customer_id']==customer_id and detail['active_count']==0
        assert db.get(SalesOrder,oid).customer_id is None
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on';db.rollback()


def test_dispatched_conversation_does_not_rewrite_crm_fulfillment(workspace):
    from playwright.sync_api import expect
    v=workspace
    with v.sessions() as db:
        lead=db.query(Lead).filter_by(whatsapp_conversation_id=v.ids[0]).one();lead.status='DISPATCHED'
        sale=db.get(SalesOrder,v.sale_id);sale.order_status='CONFIRMED';sale.fulfillment_status='UNFULFILLED';db.commit()
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('1 active');page.locator('#opportunities-open').click();expect(page.locator('#op-history-list')).to_contain_text('UNFULFILLED')
        with v.sessions() as db:
            assert db.get(SalesOrder,v.sale_id).fulfillment_status=='UNFULFILLED' and db.get(SalesOrder,v.sale_id).order_status=='CONFIRMED'
            assert db.query(Lead).filter_by(whatsapp_conversation_id=v.ids[0]).one().status=='DISPATCHED'
        assert not errors,errors


def test_repeated_asset_initialization_does_not_duplicate_handlers(workspace):
    from playwright.sync_api import expect
    v=workspace
    with browser(v,1366) as (page,errors,calls):
        page.goto('https://loyalty.test/crm/whatsapp?conversation='+str(v.ids[0]));expect(page.locator('#op-sidebar-count')).to_contain_text('1 active')
        before=sum(method=='GET' and path.endswith('/opportunities') for method,path in calls)
        page.add_script_tag(content=Path('static/multiple_opportunities.js').read_text());page.wait_for_timeout(100)
        assert page.locator('#opportunities-open').count()==1
        assert sum(method=='GET' and path.endswith('/opportunities') for method,path in calls)==before
        page.locator('#opportunities-open').click();expect(page.locator('#opportunities-dialog')).to_be_visible()
        for _ in range(6):
            page.keyboard.press('Tab');assert page.evaluate("document.getElementById('opportunities-dialog').contains(document.activeElement)")
        page.keyboard.press('Escape');expect(page.locator('#opportunities-dialog')).not_to_be_visible()
        assert page.evaluate("document.activeElement.id==='opportunities-open'")
        assert not errors,errors
