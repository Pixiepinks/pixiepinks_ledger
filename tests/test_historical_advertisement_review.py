from test_meta_phase2 import configured,system,reminder,inbox,attach
from test_meta_intelligence import post
from settings import settings
from meta_phase2_models import MetaReadinessEvidence
from meta_intelligence_models import MetaPurchaseIntent,MetaOpportunityAttribution,MetaReferralEvidence
from models import WhatsAppMessageReferral
from sales_pipeline_models import SalesOpportunity


def test_analytics_review_notes_are_immutable_separate_and_context_bound(configured,monkeypatch):
    v=configured;monkeypatch.setattr(settings,'META_UNIFIED_REPORTING_ENABLED',True);eid=attach(v)
    with v.sessions() as db:
        capture=db.get(MetaReferralEvidence,eid);rid=capture.referral_id;before=(db.query(MetaReferralEvidence).count(),db.query(MetaPurchaseIntent).count(),db.query(MetaOpportunityAttribution).count())
    path='/api/meta-intelligence/historical-review-context?referral_id='+str(rid)+'&opportunity_id='+str(v.op)
    context=v.client.get(path).json()
    payload={'referral_id':rid,'opportunity_id':v.op,'expected_digest':context['digest'],'reference':'SYNTHETIC actual document reference for analytics review','confirmation':'RECORD_ANALYTICS_REVIEW_ONLY'}
    assert v.client.post('/api/meta-intelligence/historical-review-note',json=payload).status_code==403
    assert post(v,'historical-review-note',{**payload,'reference':'private-click-123 actual document reference'}).status_code==422
    result=post(v,'historical-review-note',payload);assert result.status_code==200 and not result.json()['attribution_changed'] and not result.json()['capi_authorized']
    assert post(v,'historical-review-note',payload).json()['id']==result.json()['id']
    with v.sessions() as db:
        assert db.query(MetaReadinessEvidence).filter_by(kind='HISTORICAL_REVIEW_NOTE').count()==1
        assert (db.query(MetaReferralEvidence).count(),db.query(MetaPurchaseIntent).count(),db.query(MetaOpportunityAttribution).count())==before
        op=db.get(SalesOpportunity,v.op);op.version+=1;db.commit()
    assert post(v,'historical-review-note',payload).status_code==409
    assert len(v.client.get(path).json()['history'])==1
    assert not v.client.get(path).json()['history'][0]['current_context']
    assert not v.sends
