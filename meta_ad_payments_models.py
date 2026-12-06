"""Separate advertising cash-flow ledger; never customer payments or CAPI events."""
from datetime import datetime
from sqlalchemy import Column,Integer,String,Date,DateTime,Numeric,JSON,Boolean,LargeBinary,ForeignKey,UniqueConstraint,CheckConstraint,ForeignKeyConstraint
from database import Base

class AdPayment(Base):
    __tablename__='meta_ad_payments'
    __table_args__=(UniqueConstraint('account_id','reference',name='uq_meta_ad_payment_reference'),UniqueConstraint('id','account_id',name='uq_meta_ad_payment_account'))
    id=Column(String(32),primary_key=True)
    account_id=Column(String(64),nullable=False,index=True)
    reference=Column(String(160),nullable=False)
    current_version=Column(Integer,nullable=False,default=0)
    revision=Column(Integer,nullable=False,default=0)
    creator_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class AdPaymentVersion(Base):
    __tablename__='meta_ad_payment_versions'
    __table_args__=(UniqueConstraint('payment_id','version',name='uq_meta_ad_payment_version'),ForeignKeyConstraint(['payment_id','previous_version'],['meta_ad_payment_versions.payment_id','meta_ad_payment_versions.version']),CheckConstraint('(version=1 AND previous_version IS NULL) OR (version>1 AND previous_version=version-1)',name='ck_meta_ad_version_chain'),CheckConstraint("usd > 0 AND fees >= 0 AND taxes >= 0 AND fees + taxes <= lkr AND non_ad_usd >= 0 AND non_ad_usd < usd AND ((kind='PAYMENT' AND lkr>0) OR (kind='BILLING_CREDIT' AND lkr=0 AND fees=0 AND taxes=0 AND non_ad_usd=0))",name='ck_meta_ad_payment_amounts'),CheckConstraint("status IN ('DRAFT','PENDING_REVIEW','APPROVED','REVERSED')",name='ck_meta_ad_payment_status'))
    id=Column(Integer,primary_key=True)
    payment_id=Column(String(32),ForeignKey('meta_ad_payments.id'),nullable=False,index=True)
    version=Column(Integer,nullable=False)
    previous_version=Column(Integer)
    status=Column(String(30),nullable=False)
    kind=Column(String(20),nullable=False,default='PAYMENT')
    non_ad_usd=Column(Numeric(24,4),nullable=False,default=0)
    payment_date=Column(Date,nullable=False,index=True)
    usd=Column(Numeric(24,4),nullable=False)
    lkr=Column(Numeric(24,2),nullable=False)
    fees=Column(Numeric(24,2),nullable=False,default=0)
    taxes=Column(Numeric(24,2),nullable=False,default=0)
    data=Column(JSON,nullable=False,default=dict)
    reason=Column(String(500),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class AdAllocation(Base):
    __tablename__='meta_ad_allocations'
    __table_args__=(ForeignKeyConstraint(['payment_id','payment_version'],['meta_ad_payment_versions.payment_id','meta_ad_payment_versions.version']),ForeignKeyConstraint(['payment_id','account_id'],['meta_ad_payments.id','meta_ad_payments.account_id']),UniqueConstraint('account_id','request_key','spend_date',name='uq_meta_ad_allocation_request_date'),CheckConstraint('usd > 0 AND lkr >= 0',name='ck_meta_ad_allocation_amount'))
    id=Column(Integer,primary_key=True)
    account_id=Column(String(64),nullable=False,index=True)
    payment_id=Column(String(32),nullable=False,index=True)
    payment_version=Column(Integer,nullable=False)
    kind=Column(String(20),nullable=False,default='PAYMENT')
    spend_date=Column(Date,nullable=False,index=True)
    usd=Column(Numeric(24,4),nullable=False)
    lkr=Column(Numeric(24,2),nullable=False)
    request_key=Column(String(64),nullable=False)
    request_hash=Column(String(64),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class AdDefaultRate(Base):
    __tablename__='meta_ad_default_rates'
    __table_args__=(UniqueConstraint('account_id','version',name='uq_meta_ad_default_version'),CheckConstraint('rate > 0 AND rate <= 100000',name='ck_meta_ad_default_rate'),CheckConstraint('effective_to IS NULL OR effective_to >= effective_from',name='ck_meta_ad_default_dates'))
    id=Column(Integer,primary_key=True)
    account_id=Column(String(64),nullable=False,index=True)
    version=Column(Integer,nullable=False)
    effective_from=Column(Date,nullable=False,index=True)
    effective_to=Column(Date)
    rate=Column(Numeric(24,10),nullable=False)
    enabled=Column(Boolean,nullable=False)
    reason=Column(String(500),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class AdPaymentEvidence(Base):
    __tablename__='meta_ad_payment_evidence'
    __table_args__=(UniqueConstraint('payment_id','payment_version','sha256',name='uq_meta_ad_evidence'),ForeignKeyConstraint(['payment_id','payment_version'],['meta_ad_payment_versions.payment_id','meta_ad_payment_versions.version']))
    id=Column(Integer,primary_key=True)
    payment_id=Column(String(32),nullable=False,index=True)
    payment_version=Column(Integer,nullable=False)
    kind=Column(String(20),nullable=False)
    mime=Column(String(40),nullable=False)
    raw=Column(LargeBinary,nullable=False)
    sha256=Column(String(64),nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
