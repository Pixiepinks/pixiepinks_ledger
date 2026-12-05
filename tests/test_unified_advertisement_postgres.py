import os,sys,json,subprocess
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
import pytest
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_ads import seed,O,R
from models import User
from meta_phase2_models import MetaReadinessEvidence
from meta_intelligence_models import MetaPurchaseIntent
import unified_advertisement_report as unified


def test_canonical_recovery_and_cli_are_read_only_without_intents(phase):
    v=phase
    with v.sessions() as db:
        _,oid=seed(db);db.get(O,oid).payment_status='PAID'
        for ref in db.query(R):ref.source_id='33'
        db.commit();schema=db.execute(text('SELECT current_schema()')).scalar()
    with v.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        before=db.query(MetaPurchaseIntent).count();result=unified.report(db)
        assert result['kpis']['canonical_verified_revenue']=='1000.00'
        assert result['kpis']['historical_verified_revenue']=='1000.00'
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert db.query(MetaPurchaseIntent).count()==before and not db.new and not db.dirty
    url=v.engine.url.update_query_dict({'options':'-csearch_path='+schema}).render_as_string(hide_password=False)
    run=subprocess.run([sys.executable,'-m','scripts.diagnose_ad_intelligence_reconciliation_readonly','--unified-preview'],env={**os.environ,'DATABASE_URL':url},text=True,capture_output=True,timeout=60)
    assert run.returncode==0,run.stdout+run.stderr
    data=json.loads(run.stdout);assert data['transaction_read_only'] and data['database_write_count']==data['external_api_requests']==0
    assert data['unified_reporting_preview']['kpis']['canonical_verified_revenue']=='1000.00'
    data['provenance']='SYNTHETIC LOCAL POSTGRESQL; NOT PRODUCTION RECONCILIATION'
    Path('docs/meta-phase2e/synthetic-acceptance.json').write_text(json.dumps(data,indent=2)+'\n')


def test_historical_notes_are_immutable_and_cannot_create_signed_evidence(phase):
    from meta_intelligence_models import MetaIntelligencePolicy
    from historical_advertisement_review import snapshot,save
    from sales_pipeline_models import SalesOpportunity
    from models import WhatsAppConversationMessage,WhatsAppMessageReferral,SalesOrder
    from datetime import datetime
    v=phase
    with v.sessions() as db:
        op=db.get(SalesOpportunity,v.op);order=db.get(SalesOrder,v.order)
        msg=WhatsAppConversationMessage(phone_number=order.whatsapp_phone,direction='inbound',whatsapp_message_id='historical-note-synthetic',message_text='PRIVATE',created_at=datetime.utcnow());db.add(msg);db.flush()
        ref=WhatsAppMessageReferral(message_id=msg.id,source_id='33',source_type='ad');db.add(ref);db.commit();rid=ref.id
        digest=snapshot(db,rid,v.op);before=db.query(MetaPurchaseIntent).count()
        row=save(db,db.get(User,v.uid),{'referral_id':rid,'opportunity_id':v.op,'expected_digest':digest,'reference':'Synthetic actual original evidence review reference','confirmation':'RECORD_ANALYTICS_REVIEW_ONLY'});db.commit()
        assert row.data['signature_certified'] is False and row.data['attribution_changed'] is False
        assert db.query(MetaPurchaseIntent).count()==before
        row.data={'altered':True}
        with pytest.raises(DBAPIError):db.commit()
        db.rollback()
