"""Additive, auditable Phase 2 evidence. No asset provisioning or historical rewrites."""
from datetime import datetime
from sqlalchemy import Column,Integer,String,Date,DateTime,Numeric,JSON,ForeignKey,UniqueConstraint,CheckConstraint,Index
from database import Base

class MetaReadinessEvidence(Base):
    __tablename__='meta_readiness_evidence'
    id=Column(Integer,primary_key=True)
    kind=Column(String(40),nullable=False,index=True)
    binding=Column(String(64),nullable=False,index=True)
    data=Column(JSON,nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaFxRate(Base):
    __tablename__='meta_fx_rates'
    __table_args__=(UniqueConstraint('currency','effective_date','version',name='uq_meta_fx_version'),CheckConstraint('rate > 0 AND rate <= 100000',name='ck_meta_fx_positive'))
    id=Column(Integer,primary_key=True)
    currency=Column(String(3),nullable=False,default='USD')
    effective_date=Column(Date,nullable=False,index=True)
    rate=Column(Numeric(24,10),nullable=False)
    version=Column(Integer,nullable=False)
    source=Column(String(500),nullable=False)
    reason=Column(String(500),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    retrieved_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaAdDestination(Base):
    __tablename__='meta_ad_destinations'
    __table_args__=(UniqueConstraint('account_id','ad_id','version',name='uq_meta_ad_destination_version'),)
    id=Column(Integer,primary_key=True)
    account_id=Column(String(64),nullable=False,index=True)
    ad_id=Column(String(64),nullable=False,index=True)
    channel=Column(String(30),nullable=False)
    version=Column(Integer,nullable=False)
    reason=Column(String(500),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaPurchaseOwnership(Base):
    __tablename__='meta_purchase_ownership'
    __table_args__=(UniqueConstraint('order_id','version',name='uq_meta_purchase_ownership_version'),)
    id=Column(Integer,primary_key=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),nullable=False,index=True)
    decision=Column(String(30),nullable=False)
    binding=Column(String(64),nullable=False)
    version=Column(Integer,nullable=False)
    evidence=Column(String(1000),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaEventVerification(Base):
    __tablename__='meta_event_verifications'
    id=Column(Integer,primary_key=True)
    intent_id=Column(String(64),ForeignKey('meta_purchase_intents.id'),nullable=False,index=True)
    evidence=Column(String(1000),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaCapiReceipt(Base):
    __tablename__='meta_capi_receipts'
    __table_args__=(UniqueConstraint('intent_id','attempt',name='uq_meta_capi_receipt_attempt'),)
    id=Column(Integer,primary_key=True)
    intent_id=Column(String(64),ForeignKey('meta_purchase_intents.id'),nullable=False)
    attempt=Column(Integer,nullable=False)
    outcome=Column(String(40),nullable=False)
    trace_id=Column(String(200))
    http_status=Column(Integer)
    provider_code=Column(Integer)
    context=Column(JSON,nullable=False,default=dict)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaAdsMetricEvidence(Base):
    __tablename__='meta_ads_metric_evidence'
    id=Column(Integer,primary_key=True)
    digest=Column(String(64),unique=True,nullable=False)
    account_id=Column(String(64),nullable=False,index=True)
    level=Column(String(16),nullable=False)
    entity_id=Column(String(64),nullable=False,index=True)
    report_date=Column(Date,nullable=False,index=True)
    currency=Column(String(8),nullable=False)
    data=Column(JSON,nullable=False)
    retrieved_at=Column(DateTime,nullable=False,default=datetime.utcnow)
