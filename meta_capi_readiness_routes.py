"""No send endpoint: final readiness reviews and one-purchase preparation only."""
from fastapi import Depends,Request,HTTPException
from sqlalchemy.exc import IntegrityError,DBAPIError
import meta_capi_readiness as service
import meta_phase2_service as phase2

def build(router,get_db,admin,csrf,body,response):
    def gate(db):
        if not phase2.ready(db):raise HTTPException(409,'Existing Phase 2 evidence migration required')
    @router.get('/api/meta-intelligence/capi-readiness')
    def readiness(db=Depends(get_db),user=Depends(admin)):
        gate(db);return response(service.workspace(db))
    @router.get('/api/meta-intelligence/purchase-candidates')
    def candidates(offset:int=0,q:str='',db=Depends(get_db),user=Depends(admin)):
        gate(db);return response(service.candidates(db,offset,q))
    @router.get('/api/meta-intelligence/purchase-preflight/{order_id}')
    def preflight(order_id:int,db=Depends(get_db),user=Depends(admin)):
        gate(db);return response(service.preflight(db,order_id))
    @router.get('/api/meta-intelligence/capi-readiness/history')
    def history(order_id:int|None=None,offset:int=0,db=Depends(get_db),user=Depends(admin)):
        gate(db)
        if not 0<=offset<=10000:raise HTTPException(422,'Invalid history page')
        from meta_phase2_models import MetaReadinessEvidence as Evidence
        query=db.query(Evidence).filter(Evidence.kind.in_([service.POLICY,service.SHARING,service.OWNER,service.OPTOUT,service.AUTH,'CAPI_DUAL_REPORTING_RISK','CAPI_PROSPECTIVE_AUTHORIZATION']))
        if order_id is not None:query=query.filter(Evidence.data['order_id'].as_integer()==order_id)
        else:query=query.filter(Evidence.kind.in_([service.POLICY,'CAPI_PROSPECTIVE_AUTHORIZATION']))
        records=query.order_by(Evidence.id.desc()).offset(offset).limit(50).all()
        return response({'total':query.count(),'offset':offset,'scope':'Private immutable administrator evidence; not a sending authorization','rows':[{'id':row.id,'kind':row.kind,'actor_id':row.actor_id,'at':row.created_at.isoformat()+'Z','data':row.data} for row in records]})
    @router.post('/api/meta-intelligence/capi-readiness/review')
    async def review(request:Request,db=Depends(get_db),user=Depends(admin)):
        gate(db);csrf(request)
        try:
            record=service.save_review(db,user,await body(request));db.flush();result={'saved':True,'evidence_id':record.id,'transmission_authorized':False};db.commit();return response(result)
        except (IntegrityError,DBAPIError):
            db.rollback();raise HTTPException(409,'Concurrent evidence change; refresh and review again') from None
    @router.post('/api/meta-intelligence/prepare-one-purchase')
    async def prepare(request:Request,db=Depends(get_db),user=Depends(admin)):
        gate(db);csrf(request)
        try:
            record=service.prepare_one(db,user,await body(request));db.flush();result={'status':'PREPARED_NOT_QUEUED_OR_SENT','evidence_id':record.id,'maximum_events':1,'transmission_authorized':False,'expires_at':record.data['expires_at']};db.commit();return response(result)
        except (IntegrityError,DBAPIError):
            db.rollback();raise HTTPException(409,'Concurrent preparation; no duplicate authorization') from None
