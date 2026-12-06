"""Operational order permission recording; no Meta settings or messaging rights."""
from fastapi import APIRouter,Depends,Request,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from models import SalesOrder
from settings import settings
import meta_customer_permission as service
import meta_phase2_service as phase2

def build(get_db,require_user,csrf,csrf_token):
    r=APIRouter()
    def gate():
        if not settings.SALES_ORDERS_ENABLED:raise HTTPException(404,'Sales Orders disabled')
    def response(data):return JSONResponse(data,headers={'Cache-Control':'private, no-store'})
    @r.get('/api/sales-orders/permission/config')
    def config(request:Request,db=Depends(get_db),user=Depends(require_user)):
        gate();return response({**service.configuration(db,user),'csrf_token':csrf_token(request)})
    @r.get('/api/sales-orders/{order_id}/capi-permission')
    def state(order_id:int,db=Depends(get_db),user=Depends(require_user)):
        gate();order=db.get(SalesOrder,order_id)
        if not order:raise HTTPException(404,'Order not found')
        return response(service.state(db,user,order))
    @r.post('/api/sales-orders/{order_id}/capi-permission')
    async def record(order_id:int,request:Request,db=Depends(get_db),user=Depends(require_user)):
        gate();csrf(request)
        if not phase2.ready(db):raise HTTPException(409,'Existing CAPI evidence migration required; order processing remains available')
        raw=await request.body()
        if len(raw)>4000:raise HTTPException(413,'Permission evidence too large')
        try:p=await request.json()
        except ValueError:raise HTTPException(422,'Manual decision object required') from None
        try:
            row,retry=service.save(db,user,order_id,p);db.commit();return response({'saved':True,'idempotent':retry,'evidence_id':row.id,'permission_authorizes_transmission':False})
        except DBAPIError:
            db.rollback();raise HTTPException(409,'Permission changed concurrently; refresh and review') from None
    return r
