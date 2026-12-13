"""Disposable PostgreSQL migration, persistence and enforced read-only projection."""
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import text, inspect
from test_ad_flows_postgres_review import postgres_review
from models import User, WhatsAppConversation as C, WhatsAppConversationMessage as M
from staff_notification_models import StaffNotificationPreference as P
from settings import settings
import staff_notifications as notifications
import smart_voice_notifications as voice


def test_postgres_legacy_migration_preferences_and_readonly_feed(postgres_review,monkeypatch):
    engine,sessions=postgres_review
    with engine.begin() as conn:conn.execute(text('ALTER TABLE staff_notification_preferences DROP COLUMN voice_settings'))
    config=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    command.stamp(config,'20261206_70');command.upgrade(config,'head');command.upgrade(config,'head')
    assert 'voice_settings' in {c['name'] for c in inspect(engine).get_columns('staff_notification_preferences')}
    monkeypatch.setattr(settings,'SMART_VOICE_NOTIFICATIONS_ENABLED',True)
    with sessions() as db:
        user=db.query(User).one();c=db.query(C).one();c.assigned_to_user_id=user.id
        db.add(P(user_id=user.id,voice_settings=voice.validate({'enabled':True,'preferred_name':'Prakash'})))
        m=M(phone_number=c.phone_number,direction='inbound',message_text='Never expose this payment or address');db.add(m);db.flush()
        notifications.inbound(db,c,m,live=True);db.commit();uid=user.id
    with sessions() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert db.execute(text('SHOW transaction_read_only')).scalar()=='on'
        result=voice.feed(db,db.get(User,uid),0)
        assert result['preferences']['preferred_name']=='Prakash' and len(result['events'])==1
        assert 'payment or address' not in str(result)
        assert db.query(C).one().unread_count==3
        db.rollback()
    command.downgrade(config,'20261206_70')
    with sessions() as db:assert db.get(P,uid).voice_settings['enabled'] is True
    command.upgrade(config,'head')
