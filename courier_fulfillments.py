"""Read-only exact-shipment projection and optimistic review binding."""
from fastapi import HTTPException
from models import SalesFulfillment,SalesDeliveryDetail
from sales_fulfillment_service import STATUSES
import courier_meta as meta
import re,json,hashlib

ELIGIBLE=STATUSES-{'CANCELLED','RETURNED'}

def project(db,order):
    fulfillments=db.query(SalesFulfillment).filter_by(sales_order_id=order.id).populate_existing().order_by(SalesFulfillment.id).all()
    details={d.fulfillment_id:d for d in db.query(SalesDeliveryDetail).filter(SalesDeliveryDetail.fulfillment_id.in_([f.id for f in fulfillments] or [-1])).populate_existing()}
    rows=[]
    for f in fulfillments:
        d=details.get(f.id)
        company=d.courier_name if d else None
        supported=not company or re.sub(r'[^a-z]','',company.lower()) in {'promptxpress','promptexpress'}
        values={'id':f.id,'reference':f.fulfillment_reference,'status':f.status,'version':f.version,'courier_company':company,'tracking_number':d.tracking_number or '' if d else '', 'tracking_url':d.tracking_url if d else None,'delivery_updated_at':d.updated_at.isoformat()+'Z' if d and d.updated_at else None,'shopify_fulfillment_id':f.shopify_fulfillment_id,'shopify_sync_status':f.shopify_sync_status}
        fingerprint=hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()
        rows.append({**values,'eligible':f.status in ELIGIBLE and supported,'ineligible_reason':'Different courier' if not supported else 'Shipment is cancelled or returned' if f.status not in ELIGIBLE else None,'review':{'version':f.version,'fingerprint':fingerprint}})
    return rows

def selection(rows,explicit=None):
    if explicit is not None:
        row=next((f for f in rows if f['id']==explicit),None)
        if not row:raise HTTPException(404,'Fulfillment does not belong to this exact order')
        if not row['eligible']:raise HTTPException(409,row['ineligible_reason'])
        return {'fulfillment_id':row['id'],'source':'explicit'}
    eligible=[f for f in rows if f['eligible']]
    return {'fulfillment_id':eligible[0]['id'] if len(eligible)==1 else None,'source':'single' if len(eligible)==1 else 'multiple' if eligible else 'none'}

def validate(db,order,fid,review,tracking,reviewed=False):
    if type(reviewed) is not bool:raise HTTPException(422,'Tracking review confirmation must be true or false')
    if fid is None:
        if review is not None:raise HTTPException(422,'A separate slip cannot carry another shipment review')
        return None
    row=next((f for f in project(db,order) if f['id']==fid),None)
    if not row:raise HTTPException(409,'Fulfillment no longer belongs to this order')
    if not row['eligible']:raise HTTPException(409,row['ineligible_reason'])
    if not isinstance(review,dict) or set(review)!={'version','fingerprint'} or type(review['version']) is not int or review!=row['review']:raise HTTPException(409,'Fulfillment or tracking changed. Refresh and review the exact shipment before saving or sending.')
    if row['tracking_number'] and row['tracking_number'].strip()!=tracking.strip() and not reviewed:raise HTTPException(409,'Tracking information conflict: explicitly review the slip and fulfillment values. Neither record was overwritten.')
    return row['review']
