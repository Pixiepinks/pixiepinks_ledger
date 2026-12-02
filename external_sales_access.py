"""Explicit external permissions; apply equally to alternate canonical order routes."""
import re
from fastapi import HTTPException
from sqlalchemy import or_,exists
from external_sales_models import SalesAttribution as A,SalesChannelStaff as Assignment,SalesChannelAccount as Channel
from models import SalesOrder,SalesFulfillment
from settings import settings
import staff_access

def require(user,permission='access',creation=False,admin=False):
    if not user or not user.is_active or (admin and user.role!='ADMIN') or not staff_access.allowed(user,'external.'+permission):raise HTTPException(403,'External Sales permission required')
    if creation and not settings.EXTERNAL_SALES_ENABLED:raise HTTPException(404,'External Sales capture disabled; existing obligations remain accessible')

def channels(db,user,enabled=False):
    q=db.query(Channel)
    if user.role!='ADMIN':q=q.filter(exists().where(Assignment.channel_id==Channel.id,Assignment.user_id==user.id,Assignment.active.is_(True)))
    if enabled:q=q.filter(Channel.enabled.is_(True))
    return q


def capture(db,user):
    require(user,'create',creation=True)
    if not channels(db,user,enabled=True).filter(Channel.code.notin_(['WA_API','POS'])).first():raise HTTPException(403,'An assigned enabled external channel is required for capture')

def account(db,user,cid,write=False):
    require(user,creation=write)
    if type(cid) is not int:raise HTTPException(422,'Select an assigned channel account')
    c=channels(db,user).filter(Channel.id==cid).populate_existing().with_for_update(read=not write).one_or_none()
    if not c:raise HTTPException(403,'Channel assignment required')
    if write and not c.enabled:raise HTTPException(409,'Channel disabled; new submissions are blocked')
    return c

def visible_condition(user):
    if user.role=='ADMIN':return True
    own=A.owner_id==user.id
    if staff_access.allowed(user,'external.view_all'):
        own=or_(own,exists().where(Assignment.channel_id==A.channel_id,Assignment.user_id==user.id,Assignment.active.is_(True)))
    return own

def orders(query,user):
    if user.role=='ADMIN':return query
    if not staff_access.allowed(user,'sales_orders'):return query.filter(exists().where(A.order_id==SalesOrder.id,visible_condition(user)))
    # Legacy orders keep their established access. Only attributed rows add restrictions.
    return query.filter(or_(~exists().where(A.order_id==SalesOrder.id),exists().where(A.order_id==SalesOrder.id,visible_condition(user))))

def order(db,user,oid):
    row=db.query(A).filter_by(order_id=oid).one_or_none()
    if row and not db.query(A.id).filter(A.id==row.id,visible_condition(user)).first():raise HTTPException(404,'Order not found')
    if row:require(user)
    return row

def enforce_path(db,user,path):
    match=re.match(r'^/(?:api|crm)/sales-orders/(\d+)(?:/|$)',path)
    if match:
        row=order(db,user,int(match[1]))
        if not row and not staff_access.allowed(user,'sales_orders'):raise HTTPException(403,'Canonical sales order access required')
        return
    match=re.match(r'^/api/fulfillments/(\d+)(?:/|$)',path)
    if match:
        f=db.get(SalesFulfillment,int(match[1]))
        if f:order(db,user,f.sales_order_id)
