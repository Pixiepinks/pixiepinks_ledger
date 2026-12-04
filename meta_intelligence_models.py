"""Private ad evidence, immutable attribution history and transactional Purchase outbox."""
from datetime import datetime
from sqlalchemy import Column,Integer,String,DateTime,JSON,ForeignKey,Numeric,UniqueConstraint,Index
from database import Base

class MetaReferralEvidence(Base):
    __tablename__='meta_referral_evidence'
    __table_args__=(Index('ix_meta_referral_conversation_time','conversation_id','occurred_at'),)
    id=Column(Integer,primary_key=True)
    referral_id=Column(Integer,ForeignKey('whatsapp_message_referrals.id'),unique=True,nullable=False)
    message_id=Column(Integer,ForeignKey('whatsapp_conversation_messages.id'),unique=True,nullable=False)
    provider_id=Column(String(255),unique=True,nullable=False)
    conversation_id=Column(Integer,ForeignKey('whatsapp_conversations.id'),nullable=False,index=True)
    customer_id=Column(Integer,ForeignKey('customers.id'))
    waba_id=Column(String(64),nullable=False)
    phone_id=Column(String(64),nullable=False)
    occurred_at=Column(DateTime,nullable=False,index=True)
    captured_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    # Snapshot is private; no message text, recipient delivery fields or credentials.
    data=Column(JSON,nullable=False)

class MetaOpportunityAttribution(Base):
    __tablename__='meta_opportunity_attribution'
    opportunity_id=Column(Integer,ForeignKey('sales_opportunities.id'),primary_key=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),unique=True)
    first_referral_id=Column(Integer,ForeignKey('meta_referral_evidence.id'))
    last_referral_id=Column(Integer,ForeignKey('meta_referral_evidence.id'),unique=True)
    classification=Column(String(40),nullable=False)
    reason=Column(String(100),nullable=False)
    version=Column(Integer,nullable=False,default=1)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaPurchaseIntent(Base):
    __tablename__='meta_purchase_intents'
    __table_args__=(Index('ix_meta_conversion_queue','status','next_at','created_at'),)
    id=Column(String(64),primary_key=True)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),unique=True,nullable=False)
    event_time=Column(DateTime,nullable=False,index=True)
    status=Column(String(40),nullable=False,default='PENDING',index=True)
    reason=Column(String(100))
    attempts=Column(Integer,nullable=False,default=0)
    next_at=Column(DateTime)
    processing_at=Column(DateTime)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    # Populated on preparation; cannot change after the first attempted submission.
    snapshot=Column(JSON)

class MetaConversionAttempt(Base):
    __tablename__='meta_conversion_attempts'
    __table_args__=(UniqueConstraint('intent_id','number',name='uq_meta_conversion_attempt'),)
    id=Column(Integer,primary_key=True)
    intent_id=Column(String(64),ForeignKey('meta_purchase_intents.id'),nullable=False,index=True)
    number=Column(Integer,nullable=False)
    outcome=Column(String(40),nullable=False)
    code=Column(String(100))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class MetaIntelligencePolicy(Base):
    __tablename__='meta_intelligence_policy'
    id=Column(Integer,primary_key=True)
    version=Column(Integer,nullable=False,default=0)
    data=Column(JSON,nullable=False,default=dict)

class MetaIntelligenceAudit(Base):
    __tablename__='meta_intelligence_audit'
    id=Column(Integer,primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id'))
    action=Column(String(60),nullable=False)
    detail=Column(JSON,nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
