"""Private courier evidence and durable manually approved notifications."""
from datetime import datetime
from uuid import uuid4
from sqlalchemy import Column,Integer,String,Text,DateTime,ForeignKey,JSON,LargeBinary,Boolean,Index,UniqueConstraint
from database import Base

def uid():return uuid4().hex

class CourierImage(Base):
    __tablename__='courier_images'
    id=Column(String(32),primary_key=True,default=uid)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),nullable=False,index=True)
    raw=Column(LargeBinary,nullable=False)
    sha256=Column(String(64),nullable=False)
    mime=Column(String(30),nullable=False,default='image/jpeg')
    width=Column(Integer,nullable=False);height=Column(Integer,nullable=False)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class CourierSlip(Base):
    __tablename__='courier_slips'
    __table_args__=(UniqueConstraint('order_id','tracking',name='uq_courier_order_tracking'),)
    id=Column(String(32),primary_key=True,default=uid)
    request_key=Column(String(100),nullable=False,unique=True)
    request_hash=Column(String(64),nullable=False)
    order_id=Column(Integer,ForeignKey('sales_orders.id'),nullable=False,index=True)
    fulfillment_id=Column(Integer,ForeignKey('sales_fulfillments.id'),index=True)
    customer_id=Column(Integer,ForeignKey('customers.id'))
    conversation_id=Column(Integer,ForeignKey('whatsapp_conversations.id'),nullable=False,index=True)
    recipient=Column(String(50),nullable=False)
    courier=Column(String(80),nullable=False,default='Prompt Xpress')
    tracking=Column(String(100),nullable=False)
    tracking_url=Column(Text,nullable=False)
    image_id=Column(String(32),ForeignKey('courier_images.id'))
    version=Column(Integer,nullable=False,default=1)
    active_send_id=Column(String(32))
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)

class CourierSend(Base):
    __tablename__='courier_sends'
    id=Column(String(32),primary_key=True,default=uid)
    request_key=Column(String(100),nullable=False,unique=True)
    slip_id=Column(String(32),ForeignKey('courier_slips.id'),nullable=False,index=True)
    actor_id=Column(Integer,ForeignKey('users.id'),nullable=False)
    version=Column(Integer,nullable=False)
    snapshot=Column(JSON,nullable=False)
    method=Column(String(20),nullable=False)
    status=Column(String(24),nullable=False,default='PREVIEWED',index=True)
    media_id=Column(String(255))
    whatsapp_message_id=Column(String(255),unique=True,index=True)
    message_id=Column(Integer,ForeignKey('whatsapp_conversation_messages.id'))
    error=Column(String(120))
    delivery_status=Column(String(20));delivery_at=Column(DateTime)
    retry_count=Column(Integer,nullable=False,default=0)
    resend=Column(Boolean,nullable=False,default=False)
    reason=Column(String(500))
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
    expires_at=Column(DateTime,nullable=False)
    sent_at=Column(DateTime)

class CourierPolicy(Base):
    __tablename__='courier_policy'
    id=Column(Integer,primary_key=True)
    version=Column(Integer,nullable=False,default=0)
    data=Column(JSON,nullable=False)
    verification=Column(JSON,nullable=False,default=dict)

class CourierEvent(Base):
    __tablename__='courier_events'
    id=Column(Integer,primary_key=True)
    slip_id=Column(String(32),ForeignKey('courier_slips.id'),index=True)
    send_id=Column(String(32),ForeignKey('courier_sends.id'),index=True)
    actor_id=Column(Integer,ForeignKey('users.id'))
    action=Column(String(60),nullable=False)
    detail=Column(JSON,nullable=False,default=dict)
    request_key=Column(String(100),unique=True)
    created_at=Column(DateTime,nullable=False,default=datetime.utcnow)
