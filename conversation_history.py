"""Conversation-scoped message windows. No media retrieval or history mutation."""
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from itsdangerous import BadData, URLSafeSerializer
from sqlalchemy import or_, tuple_, func, case
from history_identity import scope

from models import WhatsAppConversationMessage as Message, WhatsAppMessageAttachment as Attachment
from settings import settings

LOCAL = ZoneInfo("Asia/Colombo")
ORDER = (Message.created_at, Message.id)
DESC = tuple(column.desc() for column in ORDER)
VOICE = ("customer_audio", "staff_audio", "staff_saved_voice", "question_voice",
         "payment_voice", "monara_voice")


def history_flags():
    return dict(pagination=settings.WHATSAPP_HISTORY_PAGINATION_ENABLED,
                search=settings.WHATSAPP_HISTORY_SEARCH_ENABLED,
                date=settings.WHATSAPP_HISTORY_DATE_NAVIGATION_ENABLED,
                media=settings.WHATSAPP_HISTORY_MEDIA_FILTER_ENABLED)


def legacy_kind():
    mime = func.lower(Message.media_mime_type)
    return case((mime.like("image/%"), "image"), (mime.like("video/%"), "video"),
                (mime.like("audio/%"), "audio"), (mime.like("application/%"), "document"),
                (mime.like("text/%"), "document"), (Message.response_kind.in_(VOICE), "audio"),
                (Message.media_id.isnot(None), "media"), (Message.product_title.isnot(None), "product"),
                else_="text")


class Window:
    def __init__(self, db, conversation):
        self.db = db
        self.query = db.query(Message).filter(scope(db, conversation))
        self.signer = URLSafeSerializer(settings.SECRET_KEY, salt=f"history-v1:{conversation.id}")

    def cursor(self, row):
        return self.signer.dumps([row.created_at.isoformat(), row.id])

    def boundary(self, value):
        try:
            if not value or len(value) > 256:
                raise ValueError
            stamp, mid = self.signer.loads(value)
            return datetime.fromisoformat(stamp), int(mid)
        except (BadData, ValueError, TypeError, OverflowError):
            raise HTTPException(400, "Invalid history cursor") from None

    def page(self, limit, before, after, around, day):
        if sum(x is not None for x in (before, after, around, day)) > 1:
            raise HTTPException(400, "Choose one history position")
        query = self.query
        if day is not None:
            try:
                start = datetime.combine(date.fromisoformat(day), time.min, LOCAL)
                # Database timestamps are naive UTC. Convert both local midnight boundaries.
                start, end = [t.astimezone(timezone.utc).replace(tzinfo=None)
                              for t in (start, start + timedelta(days=1))]
            except (ValueError, OverflowError):
                raise HTTPException(400, "Invalid calendar date") from None
            target = query.filter(Message.created_at >= start, Message.created_at < end).order_by(*ORDER).first()
            if target is None:
                return [], {"date_empty": True, "has_older": False, "has_newer": False}
        elif around is not None:
            target = query.filter(Message.id == around).one_or_none()
            if target is None:
                raise HTTPException(404, "Original message unavailable in this conversation")
        else:
            target = None

        if target is not None:
            point = (target.created_at, target.id)
            older = query.filter(tuple_(*ORDER) < point).order_by(*DESC).limit(41).all()
            newer = query.filter(tuple_(*ORDER) > point).order_by(*ORDER).limit(41).all()
            rows = newer[:40][::-1] + [target] + older[:40]
            more_old, more_new = len(older) > 40, len(newer) > 40
        else:
            limit = min(200, max(1, limit))
            if before is not None:
                query = query.filter(tuple_(*ORDER) < self.boundary(before))
            if after is not None:
                query = query.filter(tuple_(*ORDER) > self.boundary(after))
            rows = query.order_by(*(ORDER if after is not None else DESC)).limit(limit + 1).all()
            more = len(rows) > limit
            rows = rows[:limit]
            if after is not None:
                rows.reverse()
            more_old = after is not None or more
            more_new = before is not None or (after is not None and more)
        return rows, {
            "has_older": more_old, "has_newer": more_new,
            "before_cursor": self.cursor(rows[-1]) if rows and more_old else None,
            "after_cursor": self.cursor(rows[0]) if rows and more_new else None,
            "target_id": target.id if target else None,
        }

    def search(self, encoded, media, before, limit):
        if len(encoded) > 1440:
            raise HTTPException(400, "Search is too long")
        try:
            term = unquote(encoded, errors="strict").strip()
        except UnicodeError:
            raise HTTPException(400, "Invalid search") from None
        if len(term) > 120 or "\x00" in term or (not term and not media):
            raise HTTPException(400, "Use 1–120 characters or a media filter")
        if media not in ("", "audio", "image", "video", "document"):
            raise HTTPException(400, "Invalid media filter")
        query = self.query
        children = self.db.query(Attachment.id).filter(Attachment.message_id == Message.id)
        if media:
            match = children.filter(Attachment.media_type == media).exists()
            query = query.filter(or_(match, ~children.exists() & (legacy_kind() == media)))
        if term:
            def contains(column):
                return column.icontains(term, autoescape=True)
            query = query.filter(or_(
                *(contains(c) for c in (Message.message_text, Message.product_title,
                                        Message.variant_title, Message.product_sku)),
                children.filter(or_(contains(Attachment.filename), contains(Attachment.caption))).exists()))
        if before is not None:
            query = query.filter(tuple_(*ORDER) < self.boundary(before))
        limit = min(50, max(1, limit))
        rows = query.add_columns(legacy_kind()).order_by(*DESC).limit(limit + 1).all()
        children_by_id = {}
        if rows:
            for a in self.db.query(Attachment.message_id, Attachment.media_type,
                                   Attachment.caption, Attachment.filename).filter(
                    Attachment.message_id.in_([r.id for r, _ in rows[:limit]])).order_by(Attachment.id):
                children_by_id.setdefault(a.message_id, []).append(a)
        results = []
        for row, fallback in rows[:limit]:
            files = children_by_id.get(row.id, [])
            kind = media or (files[0].media_type if files else fallback)
            values = [row.message_text, row.product_title, row.variant_title, row.product_sku]
            details = [v for a in files for v in (a.caption, a.filename)]
            candidates = values + details if term else details + values
            value = next((v for v in candidates if v and term.lower() in v.lower()), row.message_text or "")
            pos = max(0, value.lower().find(term.lower()))
            left, right = max(0, pos - 60), pos + len(term) + 100
            excerpt = ("…" if left else "") + value[left:right] + ("…" if right < len(value) else "")
            results.append(dict(id=row.id, direction=row.direction, type=kind, excerpt=excerpt,
                                timestamp=row.created_at.replace(tzinfo=timezone.utc).isoformat()))
        return {"results": results, "before_cursor": self.cursor(rows[limit - 1][0]) if len(rows) > limit else None}
