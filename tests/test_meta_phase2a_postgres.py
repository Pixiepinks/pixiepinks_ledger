from sqlalchemy import text
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_phase2 import CONFIG
from test_meta_phase2a import transport
from models import User
from meta_intelligence_models import MetaIntelligencePolicy
from meta_phase2_models import MetaReadinessEvidence
from settings import settings
import meta_capi_verification as verification
import meta_phase2_service as service


def test_optional_metadata_evidence_readonly_then_explicit_import(phase,monkeypatch):
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','synthetic-capi-pg-token')
    monkeypatch.setattr(settings,'META_CONVERSIONS_GRAPH_API_VERSION','v27.0')
    with phase.sessions() as db:
        db.add(MetaIntelligencePolicy(id=1,version=1,data=CONFIG));db.commit()
    # This transport asserts the original dedicated fixture token.
    from test_meta_phase2 import read_transport
    import httpx
    def handler(request):
        if request.url.path.endswith('/permissions'):body={'data':[{'permission':p,'status':'granted'} for p in verification.REQUIRED]}
        elif request.url.path.endswith('/dataset'):body={'data':[{'id':'300'}]}
        elif request.url.path.endswith('/phone_numbers'):body={'data':[{'id':'80001'}]}
        else:return httpx.Response(400,json={'error':{'code':100}})
        return httpx.Response(200,json=body)
    with phase.sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        artifact=verification.verify(db.get(MetaIntelligencePolicy,1).data,transport=httpx.MockTransport(handler))
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        assert not db.new and not db.dirty and db.query(MetaReadinessEvidence).count()==0
        assert artifact['evidence']['database_write_count']==0
        db.rollback()
    with phase.sessions() as db:
        service.import_api_evidence(db,db.get(User,phase.uid),artifact);db.commit()
        state=service.readiness(db)
        assert state['api_verified'] and not state['live_ready'] and not state['live_enabled']
        assert state['verification_states']['direct_dataset_metadata_status']=='UNAVAILABLE'
        assert state['verification_states']['purchase_api_acceptance']=='UNVERIFIED'
