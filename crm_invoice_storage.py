"""Separate invoice-prefix worker. Never replaces archive read-only credentials/keys."""
import os
import re
import time
from hashlib import sha256
from dataclasses import replace
from datetime import datetime,timedelta
from uuid import uuid4
from sqlalchemy import select,or_,and_
from settings import settings
from crm_invoice_models import Invoice,InvoiceArtifact
from media_archive_config import resolve
from media_archive_storage import PrivateS3,verified

class InvoiceStore(PrivateS3):
    def __init__(self,*,write=False):
        cfg=resolve(vars(settings))
        if cfg.provider!='railway':
            raise ValueError('Invoices require reviewed encrypted Railway storage')
        if write:
            access=os.getenv('CRM_INVOICE_STORAGE_WRITE_ACCESS_KEY_ID','')
            secret=os.getenv('CRM_INVOICE_STORAGE_WRITE_SECRET_ACCESS_KEY','')
            if not access or not secret:raise ValueError('Separate invoice-prefix worker credentials required')
            cfg=replace(cfg,access=access,secret=secret)
        super().__init__(cfg)
    def _params(self,key):
        if not re.fullmatch(r'invoice/v1/[0-9a-f]{32}',key):raise ValueError('Invalid invoice object reference')
        return dict(Bucket=self.bucket,Key=key)
    def candidate(self):
        self._candidate='invoice/v1/'+uuid4().hex;return self._candidate


def process_one(sessions,storage=InvoiceStore):
    if not settings.CRM_INVOICE_ENABLED or not settings.CRM_INVOICE_ARCHIVE_ENABLED:return False
    with sessions() as db:
        from customer_questions import write_transaction
        write_transaction(db)
        due=or_(InvoiceArtifact.state=='PENDING',and_(InvoiceArtifact.state=='PROCESSING',InvoiceArtifact.updated_at<datetime.utcnow()-timedelta(minutes=30)))
        row=db.execute(select(InvoiceArtifact).where(due).order_by(InvoiceArtifact.updated_at).with_for_update(skip_locked=True)).scalars().first()
        if not row:return False
        # Failed storage requires explicit staff requeue; no unbounded worker retry loop.
        if row.state=='FAILED':return False
        token=uuid4().hex;row.state='PROCESSING';row.lease=token;row.updated_at=datetime.utcnow();iid=row.invoice_id;db.commit()
    try:
        with sessions() as db:
            row=db.get(InvoiceArtifact,iid);doc=db.get(Invoice,iid);raw=row.staged
            if row.lease!=token or not raw:raise ValueError('Source unavailable')
            size,checksum=doc.size_bytes,doc.sha256;previous=row.object_key
            if len(raw)!=size or sha256(raw).hexdigest()!=checksum:raise ValueError('Staged invoice integrity mismatch')
        store=storage(write=True)
        recovered=False
        if previous:
            try:verified(store,previous,size,checksum);recovered=True
            except Exception:pass
        key=previous if recovered else store.candidate()
        with sessions() as db:
            row=db.get(InvoiceArtifact,iid)
            if row.lease!=token:return True
            row.object_key=key;db.commit()  # Fresh one-write candidate persisted before PUT.
        if not recovered:store.put(key,raw,'application/pdf')
        verified(store,key,size,checksum)
        with sessions() as db:
            row=db.get(InvoiceArtifact,iid)
            if row.lease==token:
                row.state='ARCHIVED';row.staged=None;row.failure=None;row.lease=None;row.updated_at=datetime.utcnow();db.commit()
    except Exception:
        with sessions() as db:
            row=db.get(InvoiceArtifact,iid)
            if row and row.lease==token:row.state='FAILED';row.failure='PRIVATE_STORAGE_FAILED';row.lease=None;db.commit()
    return True

if __name__=='__main__':
    from database import SessionLocal
    while True:
        try:
            if process_one(SessionLocal):continue
        except Exception:pass
        time.sleep(5)
