"""Read-only CRM carousel snapshots; never expose executable button tokens."""
from decimal import Decimal, InvalidOperation
import re
from urllib.parse import urlsplit

from sqlalchemy import inspect


def _product_link(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = urlsplit(value)
        if (url.scheme == 'https' and url.hostname in {'pixiepinks.shop', 'www.pixiepinks.shop'}
                and not url.username and not url.password and url.port in {None, 443}
                and re.fullmatch(r'/products/[A-Za-z0-9_-]+', url.path) and not url.query and not url.fragment):
            return value
    except ValueError:
        pass
    return None


def _card(value):
    from shopify_collection_service import safe_image

    if not isinstance(value, dict) or not isinstance(value.get('title'), str) or not value['title'].strip():
        return None
    try:
        price = Decimal(str(value['price']))
        if not price.is_finite() or not Decimal('0') < price <= Decimal('999999999999.99') or value.get('currency') != 'LKR':
            return None
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return None
    image = value.get('image')
    try:
        image = image if isinstance(image, str) and len(image) <= 4096 and safe_image(image) else None
    except (ValueError, TypeError):
        image = None
    return {
        'title': value['title'][:500],
        'variant': value['variant_title'][:255] if isinstance(value.get('variant_title'), str) else '',
        'price': format(price, '.2f'),
        'currency': 'LKR',
        'image': image,
        'url': _product_link(value.get('url')),
    }


def carousel_previews(db, conversation, messages):
    """One batched, conversation-scoped query of retained outbound receipts.

    Do not parse product facts from message text, fetch current Shopify prices,
    or serialize the shopping session/receipt itself. Old or damaged receipts
    fall back to the original immutable text in the inbox.
    """
    from bicycle_shopping_models import BicycleShoppingMessage as Send, BicycleShoppingSession as Session
    from models import CustomerQuestionRun as Run

    outbound = [m for m in messages if m.direction == 'outbound'
                and m.response_kind == 'question_carousel'
                and m.phone_number == conversation.phone_number and m.whatsapp_message_id]
    if not outbound:
        return {}
    if not all(inspect(db.connection()).has_table(t.__tablename__) for t in (Send, Session)):
        return {}
    ids = {m.whatsapp_message_id for m in outbound}
    rows = db.query(Send.provider_id, Send.data).join(Session, Send.run_id == Session.run_id).join(
        Run, Run.id == Session.run_id).filter(
        Session.conversation_id == conversation.id, Run.conversation_id == conversation.id,
        Send.provider_id.in_(ids), Send.kind == 'CAROUSEL', Send.state == 'SENT').all()
    snapshots = {}
    for provider, data in rows:
        if not isinstance(data, dict):
            continue
        cards = data.get('cards')
        if not isinstance(cards, list) or not 1 <= len(cards) <= 10:
            continue
        if data.get('format') != ('single' if len(cards) == 1 else 'carousel'):
            continue
        checked = [_card(card) for card in cards]
        if all(checked):
            snapshots[provider] = checked
    return {
        m.id: {'intro': (m.message_text or '').split('\n\n', 1)[0][:200] or 'Bicycles sent to customer',
               'cards': snapshots[m.whatsapp_message_id]}
        for m in outbound if m.whatsapp_message_id in snapshots
    }
