"""Real PostgreSQL claims, multiple workers and crash ambiguity; no external HTTP."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import pytest
from test_ad_flows_postgres_review import postgres_review
from test_whatsapp_outbound_media import png
from models import CustomerQuestionFlow as Flow,CustomerQuestionRun as Run,CustomerQuestionProductSend as Item,User,WhatsAppConversation as C
import customer_questions as engine
import question_uploaded_images as images
import outbound_media_service as media


def test_workers_claim_each_image_once_and_keep_crashed_send_blocked(postgres_review,monkeypatch,tmp_path):
    _,sessions=postgres_review;monkeypatch.setattr(images.settings,'SAVED_VOICES_DIR',str(tmp_path/'persistent'))
    ref=images.store(png(),'image/png');sent=[]
    monkeypatch.setattr(media,'upload_media',lambda *a:'synthetic-image')
    monkeypatch.setattr(media,'send_media',lambda *a:sent.append(a) or ('SENT','wamid.pg.'+str(len(sent))))
    with sessions() as db:
        f=db.get(Flow,1);f.definition={'title':'Postgres images','steps':[{'key':'photos','type':'images','images':[{'image_ref':ref,'caption':'one'},{'image_ref':ref,'caption':'two'}]}]}
        c=db.query(C).first();c.last_customer_message_at=datetime.utcnow();db.flush();run=engine.start(db,c,db.query(User).first());rid=run.id;db.commit()
    with ThreadPoolExecutor(4) as pool:
        for _ in range(3):list(pool.map(lambda _:engine.dispatch_one(sessions),range(4)))
    with sessions() as db:
        assert db.get(Run,rid).status=='COMPLETE' and len(sent)==2
        assert db.query(Item).filter_by(run_id=rid,status='SENT').count()==2
        run=engine.start(db,db.query(C).first(),db.query(User).first());rid=run.id;assert images.claim(db,run);run.status='SENDING';db.commit()
    with ThreadPoolExecutor(4) as pool:assert not any(pool.map(lambda _:engine.dispatch_one(sessions),range(4)))
    assert len(sent)==2
