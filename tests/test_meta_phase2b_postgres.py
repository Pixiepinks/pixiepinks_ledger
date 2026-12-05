from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from test_meta_phase2_postgres import phase,pg,pg_reminder
from test_meta_phase2b import CONFIG,PAGE,NUMBER,meta_reads
from models import User
from settings import settings
from meta_intelligence_models import MetaIntelligencePolicy as Policy,MetaIntelligenceAudit
from meta_intelligence_routes import build_router
import meta_capi_verification as verification

def test_actual_endpoint_postgres_persistence(phase,monkeypatch):
    v=phase
    monkeypatch.setattr(settings,'META_AD_INTELLIGENCE_DASHBOARD_ENABLED',True)
    monkeypatch.setattr(settings,'META_CONVERSIONS_ACCESS_TOKEN','synthetic-postgres-token')
    def db():
        with v.sessions() as session:yield session
    def user():
        with v.sessions() as session:return session.get(User,v.uid)
    def csrf(request):
        if request.headers.get('X-CSRF-Token')!='synthetic-csrf':raise HTTPException(403)
    app=FastAPI();app.include_router(build_router(db,user,csrf,lambda r:'synthetic-csrf',None))
    with v.sessions() as session:session.add(Policy(id=1,version=1,data={**CONFIG,'thresholds':{'minimum_paid_orders':40}}));session.commit()
    with TestClient(app) as client:
        r=client.post('/api/meta-intelligence/settings',json={'version':1,'configuration':{'page_id':PAGE,'api_number':NUMBER}},headers={'X-CSRF-Token':'synthetic-csrf'})
        assert r.status_code==200,r.text
        saved=client.get('/api/meta-intelligence/settings').json()['configuration']
        assert saved['page_id']==PAGE and saved['api_number']==NUMBER and saved['thresholds']['minimum_paid_orders']==40
        assert all(saved[k]==value for k,value in CONFIG.items())
        artifact=verification.verify(saved,transport=meta_reads())
        assert len(artifact['evidence']['assets'])==8
        imported=client.post('/api/meta-intelligence/phase2/api-evidence',json=artifact,headers={'X-CSRF-Token':'synthetic-csrf'})
        assert imported.status_code==200,imported.text
        state=client.get('/api/meta-intelligence/settings').json();assert state['api_verified'] and not state['live_ready']
    with v.sessions() as session:
        assert session.get(Policy,1).version==2
        assert session.query(MetaIntelligenceAudit).count()>=1
