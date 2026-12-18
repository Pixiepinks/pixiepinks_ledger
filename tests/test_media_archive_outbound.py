from media_archive import process_one
from media_archive_models import MediaArchive
from models import WhatsAppMessageAttachment
from test_media_archive import enabled
from test_whatsapp_outbound_media import inbox, pdf


def test_outbound_private_document_and_range(inbox, enabled):
    client, sessions, ids, post, uploads, sends = inbox
    response = post("invoice.pdf", pdf())
    assert response.status_code == 200
    with sessions() as db:
        item = db.query(MediaArchive).one()
        assert item.staged == uploads[0][0] and item.source == "outgoing"
        a = db.query(WhatsAppMessageAttachment).one()
        url = f"/crm/whatsapp/api/conversations/{ids[0]}/messages/{a.message_id}/attachments/{a.id}/media"
    assert process_one(sessions, lambda: enabled)
    response = client.get(url, headers={"Range": "bytes=0-3"})
    assert response.status_code == 206 and response.content == b"%PDF"
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert "no-store" in response.headers["Cache-Control"]
