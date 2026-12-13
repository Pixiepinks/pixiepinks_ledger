"""Read-only, minimal voice descriptors. Never project message bodies or infer ownership."""
import math
import re
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlsplit
from fastapi import HTTPException
from sqlalchemy import func
from settings import settings
from models import Customer, SalesOrder, WhatsAppConversation as Conversation, WhatsAppConversationMessage as Message, AdAssignmentRule
from staff_notification_models import StaffNotificationPreference as Preference, StaffNotification as Notice, StaffNotificationInbound as Live
import staff_notifications as notifications


def enabled():
    return bool(settings.SMART_VOICE_NOTIFICATIONS_ENABLED)


def name(value):
    """Allow names, not markup, addresses, URLs, numbers, or format controls."""
    value = str(value or '')[:500]
    value = re.sub(r'https?://\S+|www\.\S+|\S+@\S+|\+?\d[\d\s().-]{4,}\d', ' ', value, flags=re.I)
    value = ''.join(c if (unicodedata.category(c)[0] in 'LM' or c in " '-") else ' ' for c in value)
    return ' '.join(value.split())[:60].strip()


def preferences(db, user):
    defaults = dict(enabled=False, preferred_name=name(user.username), language='en', voice='', volume=0.8,
        rate=1.0, pitch=1.0, customer=True, advertisement=True, subsequent=True, suppress_open=True,
        grouping_seconds=30, quiet=False, quiet_start='22:00', quiet_end='07:00', timezone='Asia/Colombo')
    row = db.get(Preference, user.id)
    if row and isinstance(row.voice_settings, dict):
        defaults.update({k: v for k, v in row.voice_settings.items() if k in defaults})
    return defaults


def validate(data):
    bools = {'enabled', 'customer', 'advertisement', 'subsequent', 'suppress_open', 'quiet'}
    keys = bools | {'preferred_name', 'language', 'voice', 'volume', 'rate', 'pitch', 'grouping_seconds', 'quiet_start', 'quiet_end', 'timezone'}
    if not data or set(data) - keys:
        raise HTTPException(422, 'Unknown or missing voice preference')
    for k, v in data.items():
        valid = True
        if k in bools: valid = type(v) is bool
        elif k in {'volume', 'rate', 'pitch', 'grouping_seconds'}:
            bounds = {'volume': (0, 1), 'rate': (.5, 2), 'pitch': (0, 2), 'grouping_seconds': (5, 120)}[k]
            valid = type(v) in (int, float) and math.isfinite(v) and bounds[0] <= v <= bounds[1]
            if k == 'grouping_seconds': valid = valid and type(v) is int
        elif k == 'language': valid = v in ('en', 'si')
        elif k in {'quiet_start', 'quiet_end'}: valid = isinstance(v, str) and bool(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', v))
        elif k == 'timezone':
            try: ZoneInfo(v)
            except (ValueError, TypeError, ZoneInfoNotFoundError): valid = False
        elif k == 'preferred_name': valid = isinstance(v, str) and len(v) <= 60 and name(v) == v.strip()
        elif k == 'voice': valid = isinstance(v, str) and len(v) <= 240 and not any(unicodedata.category(c).startswith('C') for c in v)
        if not valid: raise HTTPException(422, 'Invalid voice preference: ' + k)
    return data


def customer_name(db, conversation):
    from sales_pipeline_models import SalesOpportunity
    from opportunity_identity import resolve_many
    from inbox_customer_panel import confirmed_customer_id
    # Examine all established associations, including reviewed historical identities.
    # Bound work and fail to profile on ambiguity/truncation, never choose a phone match.
    rows = db.query(SalesOpportunity).filter_by(conversation_id=conversation.id).order_by(SalesOpportunity.id.desc()).limit(21).all()
    orders = db.query(SalesOrder).filter_by(crm_conversation_id=conversation.id).order_by(SalesOrder.id.desc()).limit(21).all()
    resolved = list(resolve_many(db, rows).values())
    candidates = {r['customer_id'] for r in resolved if r['customer_id'] is not None}
    candidates.update(cid for o in orders if (cid := confirmed_customer_id(db, o)) is not None)
    if len(rows) <= 20 and len(orders) <= 20 and not any(r['identity_conflicts'] for r in resolved) and len(candidates) == 1:
        customer = db.get(Customer, next(iter(candidates)))
        if customer and name(customer.name): return name(customer.name), 'REGISTERED'
    return name(conversation.customer_name), 'WHATSAPP_PROFILE' if name(conversation.customer_name) else 'UNIDENTIFIED'


def advertisement(db, message, conversation):
    from meta_intelligence_models import MetaReferralEvidence
    from meta_ads_models import MetaAdsDaily
    from meta_ads_client import account_id
    evidence = db.query(MetaReferralEvidence).filter_by(message_id=message.id, conversation_id=conversation.id, provider_id=message.whatsapp_message_id).first()
    if not evidence or evidence.data.get('source_type') != 'ad': return ''
    ad_id = evidence.data.get('source_id')
    if not isinstance(ad_id, str) or not re.fullmatch(r'\d{1,40}', ad_id): return ''
    rule = db.query(AdAssignmentRule).filter_by(ad_id=ad_id).first()
    if rule and name(rule.label): return name(rule.label)
    row = db.query(MetaAdsDaily).filter_by(account_id=account_id(), level='ad', ad_id=ad_id).order_by(MetaAdsDaily.report_date.desc(), MetaAdsDaily.id.desc()).first()
    if row and name(row.ad_name): return name(row.ad_name)
    # This URL is part of the signed message's allowlisted referral snapshot.
    host = (urlsplit(evidence.data.get('source_url') or '').hostname or '').lower()
    for domain, label in [('facebook.com', 'Facebook advertisement'), ('instagram.com', 'Instagram advertisement')]:
        if host == domain or host.endswith('.' + domain): return label
    return ''


def query(db, user):
    return notifications.history_query(db, user).join(Live, (Live.message_id == Notice.message_id) & (Live.conversation_id == Notice.conversation_id)).filter(
        Notice.kind == 'MESSAGE', Message.direction == 'inbound', Message.created_at >= datetime.utcnow() - timedelta(seconds=60), Notice.created_at >= datetime.utcnow() - timedelta(seconds=60),
        Live.created_at >= datetime.utcnow() - timedelta(seconds=60))


def descriptor(db, user, notice):
    if not notifications.deliverable(db, notice, user): return None
    c = db.get(Conversation, notice.conversation_id)
    m = db.get(Message, notice.message_id)
    p = preferences(db, user)
    customer, source = customer_name(db, c) if p['customer'] else ('', 'DISABLED')
    return dict(id=notice.id, message_id=m.id, conversation_id=c.id, customer=customer, identity_source=source,
        advertisement=advertisement(db, m, c) if p['advertisement'] else '', created_at=notice.created_at.isoformat() + 'Z')


def feed(db, user, after):
    p = preferences(db, user)
    cursor = db.query(func.max(Notice.id)).filter_by(user_id=user.id).scalar() or 0
    result = dict(enabled=enabled(), preferences=p, scope=notifications.digest(f'voice:{user.id}:{user.session_version}'), cursor=cursor, events=[])
    if enabled() and p['enabled'] and after is not None:
        rows = query(db, user).filter(Notice.id > after).order_by(Notice.id).limit(50).all()
        result['events'] = [d for row in rows if (d := descriptor(db, user, row)) is not None]
        # Bounded result overflow is discarded, never spoken as a backlog.
    return result
