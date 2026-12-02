"""Channel configuration and attribution, never a second commerce ledger."""
from datetime import datetime
from sqlalchemy import Column,Integer,String,Boolean,Date,DateTime,Numeric,ForeignKey,JSON,LargeBinary,UniqueConstraint,CheckConstraint,Index
from database import Base

class SalesChannelAccount(Base):
    __tablename__='sales_channel_accounts'
    id=Column(Integer,primary_key=True)
    code=Column(String(24),nullable=False,index=True)
    name=Column(String(120),nullable=False)
    account_identifier=Column(String(120),nullable=False)
    contact_number=Column(String(40))
    outlet=Column(String(120))
    icon=Column(String(24),nullable=False,default='store')
    colour=Column(String(7),nullable=False,default='#b71d66')
    enabled=Column(Boolean,nullable=False,default=False)
    sequence=Column(Integer,nullable=False,default=0)
    version=Column(Integer,nullable=False,default=1)
    activated_at=Column(DateTime)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    updated_at=Column(DateTime,nullable=False,default=datetime.utcnow,onupdate=datetime.utcnow)
    __table_args__=(UniqueConstraint('code','account_identifier',name='uq_sales_channel_account'),)

class SalesChannelStaff(Base):
    __tablename__='sales_channel_staff'
    channel_id=Column(Integer,ForeignKey('sales_channel_accounts.id',ondelete='RESTRICT'),primary_key=True)
    user_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'),primary_key=True)
    active=Column(Boolean,nullable=False,default=True)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class SalesAttribution(Base):
    __tablename__='sales_attribution'
    id=Column(Integer,primary_key=True)
    channel_id=Column(Integer,ForeignKey('sales_channel_accounts.id',ondelete='RESTRICT'),nullable=False,index=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id',ondelete='RESTRICT'),unique=True)
    opportunity_id=Column(Integer,ForeignKey('sales_opportunities.id',ondelete='RESTRICT'),unique=True)
    creator_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'),nullable=False,index=True)
    owner_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'),nullable=False,index=True)
    request_key=Column(String(100),nullable=False,unique=True)
    request_hash=Column(String(64),nullable=False)
    version=Column(Integer,nullable=False,default=1)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    __table_args__=(CheckConstraint('(order_id IS NULL) <> (opportunity_id IS NULL)',name='ck_sales_attribution_one_entity'),)

class SalesEvidence(Base):
    __tablename__='sales_payment_evidence'
    id=Column(Integer,primary_key=True)
    payment_id=Column(Integer,ForeignKey('sales_payments.id',ondelete='RESTRICT'),nullable=False,index=True)
    actor_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'),nullable=False)
    mime=Column(String(40),nullable=False)
    sha256=Column(String(64),nullable=False)
    raw=Column(LargeBinary,nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    __table_args__=(UniqueConstraint('payment_id','sha256',name='uq_sales_payment_evidence'),)

class SalesTarget(Base):
    __tablename__='sales_targets'
    id=Column(Integer,primary_key=True)
    scope=Column(String(20),nullable=False)
    scope_id=Column(Integer,nullable=False,default=0)
    channel_id=Column(Integer,ForeignKey('sales_channel_accounts.id',ondelete='RESTRICT'))
    user_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'))
    channel_code=Column(String(24))
    period=Column(String(12),nullable=False)
    start=Column(Date,nullable=False,index=True)
    end=Column(Date,nullable=False)
    metric=Column(String(30),nullable=False)
    amount=Column(Numeric(14,2),nullable=False)
    active=Column(Boolean,nullable=False,default=True)
    version=Column(Integer,nullable=False,default=1)
    __table_args__=(
        CheckConstraint('amount > 0 AND "end" >= start',name='ck_sales_target_range'),
        CheckConstraint("period IN ('DAILY','WEEKLY','MONTHLY') AND metric IN ('confirmed_value','verified_collections')",name='ck_sales_target_metric'),
        CheckConstraint("(scope='STAFF' AND user_id=scope_id AND user_id IS NOT NULL AND channel_id IS NULL AND channel_code IS NULL) OR (scope='ACCOUNT' AND channel_id=scope_id AND channel_id IS NOT NULL AND user_id IS NULL AND channel_code IS NULL) OR (scope='CHANNEL' AND scope_id=0 AND channel_code IS NOT NULL AND user_id IS NULL AND channel_id IS NULL) OR (scope='BUSINESS' AND scope_id=0 AND user_id IS NULL AND channel_id IS NULL AND channel_code IS NULL)",name='ck_sales_target_entity'),
        Index('ix_sales_target_scope','scope','scope_id','start','end'))

class ExternalSalesEvent(Base):
    __tablename__='external_sales_events'
    id=Column(Integer,primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id',ondelete='RESTRICT'))
    action=Column(String(50),nullable=False)
    entity=Column(String(80),nullable=False,index=True)
    previous=Column(JSON,nullable=False,default=dict)
    current=Column(JSON,nullable=False,default=dict)
    reason=Column(String(500))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
