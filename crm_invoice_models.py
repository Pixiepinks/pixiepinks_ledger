"""Document-only ledger. No accounting, payment, stock or customer identity writes."""
from datetime import datetime
from uuid import uuid4
from sqlalchemy import Column,Integer,String,DateTime,ForeignKey,JSON,LargeBinary,UniqueConstraint,event
from database import Base

class InvoicePolicy(Base):
    __tablename__='crm_invoice_policy'
    id=Column(Integer,primary_key=True)
    version=Column(Integer,nullable=False,default=0)
    data=Column(JSON,nullable=False,default=dict)

class InvoiceSequence(Base):
    __tablename__='crm_invoice_sequences'
    kind=Column(String(3),primary_key=True)
    year=Column(Integer,primary_key=True)
    next_value=Column(Integer,nullable=False,default=1)

class Invoice(Base):
    __tablename__='crm_invoices'
    __table_args__=(UniqueConstraint('kind','source_key','revision',name='uq_crm_invoice_revision'),)
    id=Column(String(32),primary_key=True,default=lambda:uuid4().hex)
    number=Column(String(40),nullable=False,unique=True)
    kind=Column(String(3),nullable=False)
    source_key=Column(String(120),nullable=False,index=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),index=True)
    checkout_run_id=Column(Integer,ForeignKey('customer_question_runs.id'),index=True)
    checkout_step=Column(Integer)
    revision=Column(Integer,nullable=False)
    supersedes=Column(String(32),ForeignKey('crm_invoices.id'))
    reason=Column(String(500),nullable=False,default='Initial issue')
    snapshot=Column(JSON,nullable=False)
    fingerprint=Column(String(64),nullable=False)
    settings_binding=Column(String(64),nullable=False)
    template_binding=Column(String(64),nullable=False)
    state=Column(String(16),nullable=False) # ISSUED / FAILED, immutable once committed.
    sha256=Column(String(64))
    size_bytes=Column(Integer)
    created_by=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class InvoiceArtifact(Base):
    __tablename__='crm_invoice_artifacts'
    invoice_id=Column(String(32),ForeignKey('crm_invoices.id'),primary_key=True)
    staged=Column(LargeBinary)
    state=Column(String(20),nullable=False,default='PENDING')
    object_key=Column(String(128))
    failure=Column(String(40))
    lease=Column(String(32))
    updated_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class InvoiceAssociation(Base):
    __tablename__='crm_invoice_associations'
    source_key=Column(String(120),primary_key=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),nullable=False,unique=True)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class InvoiceSend(Base):
    __tablename__='crm_invoice_sends'
    invoice_id=Column(String(32),ForeignKey('crm_invoices.id'),primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    state=Column(String(24),nullable=False,default='CLAIMED')
    attempt_key=Column(String(160),nullable=False,unique=True)
    failure=Column(String(60))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class InvoiceCheckoutJob(Base):
    __tablename__='crm_invoice_checkout_jobs'
    source_key=Column(String(120),primary_key=True)
    run_id=Column(Integer,ForeignKey('customer_question_runs.id'),nullable=False,index=True)
    step=Column(Integer,nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    invoice_id=Column(String(32),ForeignKey('crm_invoices.id'))
    state=Column(String(20),nullable=False,default='PENDING')
    failure=Column(String(60))
    lease=Column(String(32))
    lease_until=Column(DateTime)
    review_reason=Column(String(500))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class InvoiceAudit(Base):
    __tablename__='crm_invoice_audit'
    id=Column(Integer,primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id'))
    invoice_id=Column(String(32),ForeignKey('crm_invoices.id'))
    action=Column(String(40),nullable=False)
    detail=Column(JSON,nullable=False,default=dict)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

for model in (Invoice,InvoiceAudit,InvoiceAssociation):
    @event.listens_for(model,'before_update')
    @event.listens_for(model,'before_delete')
    def immutable(*args):raise ValueError('Invoice history is immutable; issue a revision')
