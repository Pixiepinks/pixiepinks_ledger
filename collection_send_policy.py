"""Administrator-owned durable sending limits; no production activation side effects."""
from fastapi import HTTPException
from collection_send_queue import CollectionSendPolicy as Policy,CollectionSendPolicyAudit as Audit
DEFAULT={'max_products':200,'batch_size':20,'large_threshold':20}

def read(db):
    row=db.get(Policy,1)
    return {**DEFAULT,**(row.data if row else {})}

def update(db,user,p,key):
    if not user.is_active or user.role!='ADMIN':raise HTTPException(403,'Administrator required')
    if not isinstance(key,str) or not 8<=len(key)<=100:raise HTTPException(422,'Idempotency key required')
    if not isinstance(p,dict) or set(p)!={'version','limits'} or type(p['version']) is not int:raise HTTPException(422,'Version and limits required')
    values=p['limits']
    if not isinstance(values,dict) or set(values)!=set(DEFAULT) or any(type(v) is not int for v in values.values()):raise HTTPException(422,'Integer limits required')
    if not 1<=values['max_products']<=1000 or not 1<=values['batch_size']<=20 or not 1<=values['large_threshold']<=min(20,values['max_products']):raise HTTPException(422,'Selection limit 1–1000, processing size 1–20, confirmation threshold 1–20 and no greater than selection limit')
    prior=db.query(Audit).filter_by(request_key=key).one_or_none()
    if prior:
        if prior.actor_id!=user.id or prior.detail['request']!=p:raise HTTPException(409,'Key belongs to another policy request')
        return prior.detail
    row=db.query(Policy).filter_by(id=1).with_for_update().one_or_none()
    if p['version']!=(row.version if row else 0):raise HTTPException(409,'Configuration changed; reload before saving')
    before=read(db)
    if row is None:row=Policy(id=1,version=0,data=before);db.add(row)
    row.version+=1;row.data=dict(values)
    detail={'request':p,'before':before,'after':values,'version':row.version}
    db.add(Audit(actor_id=user.id,request_key=key,detail=detail));db.flush();return detail
