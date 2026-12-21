"""Conversation/run-bound shopping state and independently validated send receipts."""
from datetime import datetime
from uuid import uuid4
from sqlalchemy import Column,Integer,String,ForeignKey,JSON,DateTime,UniqueConstraint
from database import Base

class BicycleShoppingSession(Base):
    __tablename__='bicycle_shopping_sessions'
    run_id=Column(Integer,ForeignKey('customer_question_runs.id'),primary_key=True)
    conversation_id=Column(Integer,ForeignKey('whatsapp_conversations.id'),nullable=False,index=True)
    version=Column(Integer,nullable=False,default=0)
    data=Column(JSON,nullable=False,default=dict)
    updated_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class BicycleShoppingMessage(Base):
    __tablename__='bicycle_shopping_messages'
    id=Column(String(32),primary_key=True,default=lambda:uuid4().hex)
    run_id=Column(Integer,ForeignKey('bicycle_shopping_sessions.run_id'),nullable=False,index=True)
    sequence=Column(Integer,nullable=False)
    __table_args__=(UniqueConstraint('run_id','sequence',name='uq_bicycle_shopping_sequence'),)
    version=Column(Integer,nullable=False)
    kind=Column(String(24),nullable=False)
    data=Column(JSON,nullable=False)
    state=Column(String(20),nullable=False,default='QUEUED')
    provider_id=Column(String(255),unique=True)
    consumed_at=Column(DateTime)
    sent_at=Column(DateTime)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class BicyclePreferenceReceipt(Base):
    __tablename__='bicycle_preference_receipts'
    id=Column(Integer,primary_key=True)
    run_id=Column(Integer,ForeignKey('bicycle_shopping_sessions.run_id'),nullable=False,index=True)
    token=Column(String(100),nullable=False)
    step=Column(Integer,nullable=False)
    provider_id=Column(String(255),nullable=False,unique=True)
    options=Column(JSON,nullable=False)
    kind=Column(String(12),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
