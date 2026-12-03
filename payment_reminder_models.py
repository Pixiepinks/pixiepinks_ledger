"""Prospective reminder outbox and audit; canonical commercial records remain authoritative."""
from datetime import datetime
from uuid import uuid4
from sqlalchemy import Column,Integer,String,DateTime,JSON,ForeignKey,Boolean,Index
from database import Base

def uid():return uuid4().hex
class PaymentReminderPolicy(Base):
    __tablename__='payment_reminder_policy'
    id=Column(Integer,primary_key=True)
    version=Column(Integer,nullable=False,default=0)
    data=Column(JSON,nullable=False,default=dict)
    verification=Column(JSON,nullable=False,default=dict)
    next_dispatch_at=Column(DateTime)
    last_success_at=Column(DateTime)
    last_success_hash=Column(String(64))
class PaymentReminderPermission(Base):
    __tablename__='payment_reminder_permissions'
    opportunity_id=Column(Integer,ForeignKey('sales_opportunities.id'),primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    allowed=Column(Boolean,nullable=False,default=False)
    evidence=Column(String(500),nullable=False)
    commitment=Column(String(1000),nullable=False)
    version=Column(Integer,nullable=False,default=1)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
class PaymentReminderBatch(Base):
    __tablename__='payment_reminder_batches'
    id=Column(String(32),primary_key=True,default=uid)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False,index=True)
    request_key=Column(String(100),nullable=False,unique=True)
    request_hash=Column(String(64),nullable=False)
    status=Column(String(24),nullable=False,default='PREVIEW',index=True)
    reason=Column(String(120))
    approved_by_id=Column(Integer,ForeignKey('users.id'))
    approved_at=Column(DateTime)
    selection=Column(JSON,nullable=False)
    config_hash=Column(String(64),nullable=False)
    version=Column(Integer,nullable=False,default=0)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    expires_at=Column(DateTime,nullable=False)
class PaymentReminderOperation(Base):
    __tablename__='payment_reminder_operations'
    id=Column(String(32),primary_key=True,default=uid)
    batch_id=Column(String(32),ForeignKey('payment_reminder_batches.id'),nullable=False,index=True)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    opportunity_id=Column(Integer,ForeignKey('sales_opportunities.id'),nullable=False,index=True)
    conversation_id=Column(Integer,ForeignKey('whatsapp_conversations.id'),nullable=False)
    customer_id=Column(Integer,ForeignKey('customers.id'),nullable=False)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),nullable=False,index=True)
    active_obligation=Column(String(80),unique=True)
    token_hash=Column(String(64),nullable=False,unique=True)
    snapshot=Column(JSON,nullable=False)
    status=Column(String(24),nullable=False,default='PREVIEW',index=True)
    provider_id=Column(String(255),unique=True,index=True)
    delivery_status=Column(String(20))
    delivery_at=Column(DateTime)
    response_status=Column(String(30),nullable=False,default='NO_RESPONSE')
    response_review=Column(Boolean,nullable=False,default=False)
    reason=Column(String(120))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    sending_at=Column(DateTime)
    sent_at=Column(DateTime)
    __table_args__=(Index('ix_payment_reminder_queue','status','created_at'),)
class PaymentReminderResponse(Base):
    __tablename__='payment_reminder_responses'
    id=Column(Integer,primary_key=True)
    message_id=Column(String(255),nullable=False,unique=True)
    operation_id=Column(String(32),ForeignKey('payment_reminder_operations.id'),index=True)
    conversation_id=Column(Integer,ForeignKey('whatsapp_conversations.id'),nullable=False,index=True)
    message_row_id=Column(Integer,ForeignKey('whatsapp_conversation_messages.id'),nullable=False)
    category=Column(String(30),nullable=False)
    requires_review=Column(Boolean,nullable=False,default=False)
    reason=Column(String(120))
    before=Column(JSON,nullable=False,default=dict)
    after=Column(JSON,nullable=False,default=dict)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    received_at=Column(DateTime,nullable=False)
class PaymentReminderEvent(Base):
    __tablename__='payment_reminder_events'
    id=Column(Integer,primary_key=True)
    actor_id=Column(Integer,ForeignKey('users.id'))
    batch_id=Column(String(32),ForeignKey('payment_reminder_batches.id'),index=True)
    operation_id=Column(String(32),ForeignKey('payment_reminder_operations.id'),index=True)
    action=Column(String(60),nullable=False)
    detail=Column(JSON,nullable=False,default=dict)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
