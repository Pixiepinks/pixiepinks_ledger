import os,subprocess,sys,json
from pathlib import Path
from sqlalchemy import text
from test_meta_phase2_postgres import phase,pg,pg_reminder


def test_diagnostic_command_enforces_read_only_and_redacts_customer(phase,monkeypatch):
    with phase.sessions() as db:schema=db.execute(text('SELECT current_schema()')).scalar()
    url=phase.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    result=subprocess.run([sys.executable,'-m','scripts.diagnose_ad_intelligence_reconciliation_readonly','--date-from','2026-11-06','--date-to','2026-12-05','--opportunity-id',str(phase.op)],env={**os.environ,'DATABASE_URL':url},text=True,capture_output=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    data=json.loads(result.stdout)
    assert data['transaction_read_only'] and data['database_write_count']==data['external_api_requests']==0
    assert data['target_opportunity']['status']=='LOCAL_RECORD_FOUND'
    assert '94770012301' not in result.stdout and 'Synthetic PG' not in result.stdout
    data['provenance']='SYNTHETIC LOCAL POSTGRESQL ONLY; NOT OP-923 OR PRODUCTION EVIDENCE'
    Path('docs/meta-phase2d/synthetic-readonly.json').write_text(json.dumps(data,indent=2)+'\n')


def test_target_with_retained_click_pending_payment_and_multiple_candidates(phase):
    from datetime import datetime,timedelta
    from decimal import Decimal
    from models import SalesOrder,SalesPayment,WhatsAppConversationMessage,WhatsAppMessageReferral
    from sales_pipeline_models import SalesOpportunity
    from scripts.diagnose_ad_intelligence_reconciliation_readonly import investigate
    with phase.sessions() as db:
        op=db.get(SalesOpportunity,phase.op);order=db.get(SalesOrder,phase.order)
        op.agreed=Decimal('38550');when=op.created_at-timedelta(days=1)
        msg=WhatsAppConversationMessage(phone_number=order.whatsapp_phone,direction='inbound',message_text='PRIVATE_MESSAGE_SENTINEL',whatsapp_message_id='synthetic-investigation-message',created_at=when);db.add(msg);db.flush()
        db.add(WhatsAppMessageReferral(message_id=msg.id,source_id='33',source_type='ad',ctwa_clid='PRIVATE_CLICK_SENTINEL'))
        db.add(SalesPayment(sales_order_id=order.id,payment_method='BANK_TRANSFER',amount=3500,currency='LKR',payment_date=datetime.utcnow().date(),verification_status='PENDING'))
        db.add(SalesOrder(internal_order_number='SO-2',idempotency_key='synthetic-investigation-second',crm_conversation_id=op.conversation_id,customer_name='PRIVATE_NAME_SENTINEL',whatsapp_phone=order.whatsapp_phone,created_by='synthetic',order_status='DRAFT',grand_total=3500,subtotal=3500,currency='LKR'))
        db.commit()
    with phase.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        result=investigate(db,opportunity_id=phase.op,ad_id='33');target=result['target_opportunity']
        assert target['retained_formatted_click_count']==1 and target['agreed_amount_lkr']=='38550.00'
        assert target['multiple_candidate_orders_require_review'] and len(target['order_candidates'])==2
        assert not target['current_local_eligibility'] and not target['diagnostic_authorizes_submission']
        linked=next(row for row in target['order_candidates'] if row['order_id']==phase.order)
        assert 'EXPLICIT_OPPORTUNITY_ORDER' in linked['association_basis']
        assert linked['receipt_evidence'][0]['verification_status']=='PENDING'
        assert target['retained_referral_timing'][0]['within_local_30_days_before_opportunity']
        output=json.dumps(result)
        for secret in ['PRIVATE_MESSAGE_SENTINEL','PRIVATE_CLICK_SENTINEL','PRIVATE_NAME_SENTINEL','94770012301']:assert secret not in output
        assert not db.new and not db.dirty
