"""Exact, conversation-scoped carousel selection evidence and CRM quote previews."""
from collections import defaultdict
import re

from sqlalchemy import inspect
from bicycle_shopping_models import BicycleShoppingMessage as Send, BicycleShoppingSession as Session
from models import CustomerQuestionRun as Run, CustomerQuestionEvent as Event, WhatsAppConversationMessage as Message
from whatsapp_carousel_preview import _card

TAP = 'SHOP_CARD_TAP'
DIRECT = 'SHOP_DIRECT_SELECTION'
KINDS = {'question_reply', 'question_card_reply'}


def _tables_ready(db):
    return all(inspect(db.connection()).has_table(t.__tablename__) for t in (Send, Session))


def _retained(row, index):
    if (not row or row.kind != 'CAROUSEL' or row.state != 'SENT' or not row.provider_id
            or not isinstance(row.data, dict) or not row.data.get('direct_selection')):
        return None
    cards = row.data.get('cards')
    if (not isinstance(cards, list) or not 1 <= len(cards) <= 10
            or row.data.get('format') != ('single' if len(cards) == 1 else 'carousel')
            or type(index) is not int or not 0 <= index < len(cards)):
        return None
    card = cards[index]
    if (not isinstance(card, dict) or card.get('carousel_receipt') != row.id
            or card.get('carousel_index') != index or card.get('provider_id') != row.provider_id
            or not card.get('product_id') or not card.get('variant_id')):
        return None
    return card


def record_tap(db, conversation, incoming, button):
    """Capture the signed exact card identifier independently of advancing a flow.

    Called only by the verified question callback path, in the inbound receipt
    transaction. Even an older/stopped/consumed card tap can be shown to staff
    without restarting the flow or representing it as an accepted order.
    """
    if (incoming.direction != 'inbound' or incoming.phone_number != conversation.phone_number
            or incoming.response_kind not in KINDS):
        return
    match = re.fullmatch(r'ppb:([0-9a-f]{32}):([0-9]{1,2})', button)
    if not match or not _tables_ready(db):
        return
    row = db.get(Send, match[1])
    index = int(match[2])
    card = _retained(row, index)
    if not card:
        return
    source = db.get(Run, row.run_id)
    session = db.get(Session, row.run_id)
    if (not source or not session or source.conversation_id != conversation.id
            or session.conversation_id != conversation.id):
        return
    from bicycle_shopping import product_reply_matches, valid_time, verified_card
    try:
        if (not product_reply_matches(db, conversation, source, row, incoming)
                or not valid_time(row, incoming) or not verified_card(db, conversation, source, card)):
            return
    except (KeyError, TypeError, ValueError, IndexError):
        return
    # The receipt/index is internal evidence only, never part of the inbox API.
    db.add(Event(run_id=source.id, action=TAP, actor='Customer',
                 detail={'inbound_id': incoming.id, 'receipt_id': row.id, 'card_index': index}))


def selected_carousel_replies(db, conversation, messages):
    """Resolve exact selected cards without guessing or re-querying Shopify."""
    wanted = {m.id: m for m in messages if m.direction == 'inbound'
              and m.phone_number == conversation.phone_number and m.response_kind in KINDS}
    if not wanted or not _tables_ready(db):
        return {}
    # Events are immutable and scoped to the recipient's question runs.
    event_query = db.query(Event).join(Run, Run.id == Event.run_id).filter(
        Run.conversation_id == conversation.id, Event.action.in_([TAP, DIRECT]))
    events = event_query.filter(Event.detail['inbound_id'].as_integer().in_(wanted)).order_by(Event.id).all()
    explicit = {}
    legacy = {}
    for event in events:
        detail = event.detail
        if not isinstance(detail, dict) or type(detail.get('inbound_id')) is not int:
            continue
        inbound_id = detail['inbound_id']
        if event.action == TAP:
            receipt_id = detail.get('receipt_id')
            if isinstance(receipt_id, str) and re.fullmatch(r'[0-9a-f]{32}', receipt_id):
                explicit[inbound_id] = (event.run_id, receipt_id, detail.get('card_index'))
        elif inbound_id not in legacy:
            legacy[inbound_id] = event.run_id
    if not explicit and not legacy:
        return {}
    # Historical accepted taps may have only an audit event and a list of
    # consumed card indexes. Map in append order ONLY when all consumed indexes
    # have exactly one accepted direct event quoting that very carousel. A
    # failed/recovered/unknown-context tap makes this ambiguous: leave generic.
    run_ids = {v[0] for v in explicit.values()} | set(legacy.values())
    rows = db.query(Send).join(Session, Session.run_id == Send.run_id).join(
        Run, Run.id == Send.run_id).filter(
        Send.run_id.in_(run_ids), Session.conversation_id == conversation.id,
        Run.conversation_id == conversation.id, Send.kind == 'CAROUSEL', Send.state == 'SENT').all()
    by_id = {r.id: r for r in rows}
    by_parent = {(r.run_id, r.provider_id): r for r in rows if r.provider_id}
    matches = {}
    for inbound_id, (run_id, receipt_id, index) in explicit.items():
        row = by_id.get(receipt_id)
        if row and row.run_id == run_id and _retained(row, index):
            matches[inbound_id] = (row, index)
    legacy_runs = {rid for mid, rid in legacy.items() if mid not in explicit}
    if legacy_runs:
        history = db.query(Event.run_id, Message.id, Message.reply_to_whatsapp_message_id).join(
            Run, Run.id == Event.run_id).join(
            Message, Message.id == Event.detail['inbound_id'].as_integer()).filter(
            Run.conversation_id == conversation.id, Event.run_id.in_(legacy_runs),
            Event.action == DIRECT, Message.phone_number == conversation.phone_number,
            Message.direction == 'inbound', Message.response_kind.in_(KINDS)).order_by(Event.id).all()
        accepted = defaultdict(list)
        for run_id, message_id, parent in history:
            if parent:
                accepted[(run_id, parent)].append(message_id)
        for key, ids in accepted.items():
            row = by_parent.get(key)
            if not row or not isinstance(row.data, dict):
                continue
            indices = row.data.get('consumed_indexes')
            if (not isinstance(indices, list) or len(indices) != len(ids)
                    or not all(type(i) is int and _retained(row, i) for i in indices)
                    or len(set(indices)) != len(indices) or len(set(ids)) != len(ids)):
                continue
            for message_id, index in zip(ids, indices):
                if message_id in legacy and message_id not in explicit:
                    matches[message_id] = (row, index)
    if not matches:
        return {}
    parents = defaultdict(list)
    provider_ids = {row.provider_id for row, _ in matches.values()}
    for m in db.query(Message).filter(
            Message.phone_number == conversation.phone_number, Message.direction == 'outbound',
            Message.response_kind == 'question_carousel', Message.whatsapp_message_id.in_(provider_ids)).all():
        parents[m.whatsapp_message_id].append(m)
    result = {}
    for message_id, (row, index) in matches.items():
        source = parents[row.provider_id]
        card = _card(_retained(row, index))
        if len(source) != 1 or not card:
            continue
        result[message_id] = {
            'available': True, 'message_id': source[0].id, 'author': 'PixiePinks',
            'type': 'carousel_selection', 'text': card['title'], 'preview_url': card['image'],
            'variant': card['variant'], 'price': card['price'], 'currency': card['currency'],
            'card_number': index + 1,
        }
    return result
