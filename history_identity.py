"""Read-only identity resolution for history. Never use aliases for sends."""
from collections import Counter, defaultdict
import re

import phonenumbers

from models import Customer, WhatsAppConversation as Chat, WhatsAppConversationMessage as Message
from settings import settings


def normalize_whatsapp_phone(value):
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("0") and len(digits) == 10:
        digits = "94" + digits[1:]
    return digits


def key(value):
    raw = (value or "").strip()
    if not re.fullmatch(r"\+?[0-9(). -]+", raw):
        return None
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+") and digits.startswith("0"):
        return None
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = normalize_whatsapp_phone(raw)
    elif not raw.startswith("+") and len(digits) <= 10:
        return None  # Unknown domestic prefix
    try:
        parsed = phonenumbers.parse("+" + digits, None)
    except phonenumbers.NumberParseException:
        return None
    if phonenumbers.is_possible_number(parsed) and (
            phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164) == "+" + digits):
        return digits
    return None


def conflicts(db):
    chats = Counter(key(phone) for phone, in db.query(Chat.phone_number))
    customers = defaultdict(set)
    inconsistent = set()
    for cid, phone, normalized in db.query(Customer.id, Customer.phone, Customer.normalized_mobile):
        keys = {key(phone), key(normalized)} - {None}
        if len(keys) > 1:
            inconsistent.update(keys)
        for k in keys:
            customers[k].add(cid)
    return ({k for k, count in chats.items() if k and count > 1},
            inconsistent | {k for k, ids in customers.items() if len(ids) > 1})


def scope(db, chat):
    exact = Message.phone_number == chat.phone_number
    if not settings.WHATSAPP_HISTORY_IDENTITY_MAPPING_ENABLED:
        return exact
    canonical = key(chat.phone_number)
    if not canonical:
        return exact
    ambiguous, collisions = conflicts(db)
    if canonical in ambiguous or canonical in collisions:
        return exact
    variants = [p for p, in db.query(Message.phone_number).distinct()
                if p != chat.phone_number and key(p) == canonical]
    if not variants:
        return exact
    # Recheck ownership in the actual read, including newly claimed aliases.
    return exact | (Message.phone_number.in_(variants) &
                    ~db.query(Chat.id).filter(Chat.phone_number == Message.phone_number).exists())
