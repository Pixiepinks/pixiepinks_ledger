"""Synthetic image automation, real storage/validation, mocked WhatsApp transport."""
from datetime import datetime,timedelta
from pathlib import Path
import pytest
from fastapi import HTTPException
from test_customer_questions import questions,inbox,settings as save,act
from test_whatsapp_outbound_media import png,jpeg
from models import CustomerQuestionRun as Run,CustomerQuestionProductSend as Item,WhatsAppConversation as C,WhatsAppConversationMessage as Message,WhatsAppMessageAttachment as Attachment,CustomerQuestionFlow as Flow
import customer_questions as engine
import question_uploaded_images as images
import outbound_media_service as media

BASE='/crm/quick-messages/customer-questions'

@pytest.fixture
def photos(questions,monkeypatch,tmp_path):
    monkeypatch.setattr(images.settings,'SAVED_VOICES_DIR',str(tmp_path/'persistent-volume'))
    v=questions;calls=[]
    monkeypatch.setattr(media,'upload_media',lambda raw,data:'media-'+str(len(calls)))
    monkeypatch.setattr(media,'send_media',lambda phone,mid,data:(calls.append((mid,data['caption'])) or ('SENT','wamid.image.'+str(len(calls)))))
    refs=[images.store(png(),'image/png'),images.store(jpeg(),'image/jpeg')]
    definition={'title':'Uploaded products','steps':[{'key':'photos','type':'images','images':[{'image_ref':r,'caption':str(i)} for i,r in enumerate(refs)]},{'key':'next','body':'Choose','options':['Yes','No']}]}
    return v,definition,calls,refs


def start(p):
    v,d,_,_=p;client,_,ids,_,_,csrf,_=v
    r=save(client,csrf,enabled=True,definition=d);assert r.status_code==200,r.text
    r=act(client,ids[0],csrf);assert r.status_code==200,r.text
    return r.json()['run']['id']


def test_upload_limits_private_access_and_integrity(photos,monkeypatch):
    v,d,calls,refs=photos;client,sessions,ids,sends,login,csrf,_=v
    response=client.post(BASE+'/images',content=png(),headers={'Content-Type':'image/png','X-CSRF-Token':csrf});assert response.status_code==200,response.text
    assert client.get(response.json()['preview_url']).content==png()
    assert client.post(BASE+'/images',content=png(),headers={'Content-Type':'image/png'}).status_code==403
    for raw,mime,code in [(b'execute me','image/png',422),(png(),'text/html',415),(png(),'image/jpeg',422)]:assert client.post(BASE+'/images',content=raw,headers={'Content-Type':mime,'X-CSRF-Token':csrf}).status_code==code
    monkeypatch.setattr(media.settings,'WHATSAPP_OUTBOUND_IMAGE_MAX_BYTES',10)
    assert client.post(BASE+'/images',content=png(),headers={'Content-Type':'image/png','X-CSRF-Token':csrf}).status_code==413
    monkeypatch.setattr(media.settings,'WHATSAPP_OUTBOUND_IMAGE_MAX_BYTES',5000000)
    login('quick-staff');assert client.get(BASE+'/images/'+refs[0]).status_code==403
    assert client.post(BASE+'/images',content=png(),headers={'Content-Type':'image/png','X-CSRF-Token':csrf}).status_code==403
    assert not sends and not calls


def test_save_reload_order_replace_reference_retention_and_auto_progression(photos):
    v,d,calls,refs=photos;client,sessions,ids,sends,_,csrf,buttons=v
    d['steps'][0]['images'].reverse();start(photos)
    assert client.get(BASE+'/api').json()['definition']==d
    # Duplicate flow and pinned run retain the original references after edits.
    cfg=client.get(BASE+'/api').json()
    clone=client.post(BASE+'/flows',json={'action':'duplicate','version':cfg['version'],'flow_id':1,'title':'Retained photographs'},headers={'X-CSRF-Token':csrf});assert clone.status_code==200
    import copy
    edited=copy.deepcopy(d);edited['steps'][0]['images']=edited['steps'][0]['images'][:1]
    assert save(client,csrf,definition=edited).status_code==200
    assert len(client.get(BASE+'/api?flow_id='+str(clone.json()['flow_id'])).json()['definition']['steps'][0]['images'])==2
    assert images.read(refs[0])[0]==png()
    assert engine.dispatch_one(sessions);assert calls[0][1]=='1'
    with sessions() as db:assert engine.latest(db,ids[0]).step==0
    assert not buttons
    assert engine.dispatch_one(sessions)
    with sessions() as db:
        r=engine.latest(db,ids[0]);assert r.step==1 and r.status=='QUEUED'
        assert db.query(Item).filter_by(status='SENT').count()==2 and db.query(Attachment).count()==2
        first=db.query(Message).filter_by(response_kind='automation_image').first();assert images.image_for_message(db,ids[0],first.whatsapp_message_id)[0] in {png(),jpeg()}
        sent=db.query(Item).filter_by(provider_id=first.whatsapp_message_id).one();sent.status='UNCERTAIN';db.flush()
        assert images.image_for_message(db,ids[0],first.whatsapp_message_id)[0] in {png(),jpeg()}
        sent.status='SENT'
    assert engine.dispatch_one(sessions);assert len(buttons)==1
    assert not engine.dispatch_one(sessions) and len(calls)==2 and not sends


def test_intro_order_and_no_unnecessary_reply(photos,monkeypatch):
    v,d,calls,refs=photos;d['steps'][0]['intro']='Here are the actual photographs.';order=[]
    import whatsapp_service
    monkeypatch.setattr(whatsapp_service,'send_whatsapp_text',lambda *a,**k:order.append('intro') or 'wamid.intro')
    original=media.send_media;monkeypatch.setattr(media,'send_media',lambda *a:order.append('image') or original(*a))
    start(photos)
    for _ in range(3):engine.dispatch_one(v[1])
    assert order==['intro','image','image']
    with v[1]() as db:assert engine.latest(db,v[2][0]).step==1


@pytest.mark.parametrize('failure',['upload','rejected','uncertain'])
def test_partial_failure_only_safe_failed_image_retry(photos,monkeypatch,failure):
    v,d,calls,refs=photos;client,sessions,ids,_,_,csrf,buttons=v;start(photos);engine.dispatch_one(sessions)
    original_upload=media.upload_media;original_send=media.send_media
    if failure=='upload':monkeypatch.setattr(media,'upload_media',lambda *a:(_ for _ in ()).throw(media.MediaUploadFailed(403,{'error':{'code':190,'message':'secret-do-not-retain'}})))
    else:monkeypatch.setattr(media,'send_media',lambda *a:('SEND_FAILED' if failure=='rejected' else 'OUTCOME_UNCERTAIN',None))
    engine.dispatch_one(sessions)
    with sessions() as db:
        r=engine.latest(db,ids[0]);assert r.step==0;version=r.version
        assert db.query(Item).filter_by(status='SENT').count()==1
        assert r.status==('UNCERTAIN' if failure=='uncertain' else 'PAUSED')
        if failure=='upload':
            failed=db.query(Item).filter_by(status='FAILED').one()
            assert failed.audio_snapshot['upload_diagnostic']['http_status']==403 and 'HTTP 403' in failed.reason
            assert 'secret-do-not-retain' not in str(failed.audio_snapshot)
    assert not engine.dispatch_one(sessions) and not buttons
    assert client.post(f'/crm/whatsapp/api/conversations/{ids[0]}/customer-questions/images/retry',json={'run_id':r.id+1,'version':version},headers={'X-CSRF-Token':csrf}).status_code==409
    response=client.post(f'/crm/whatsapp/api/conversations/{ids[0]}/customer-questions/images/retry',json={'run_id':r.id,'version':version},headers={'X-CSRF-Token':csrf})
    assert response.status_code==(409 if failure=='uncertain' else 200),response.text
    if failure!='uncertain':
        monkeypatch.setattr(media,'upload_media',original_upload);monkeypatch.setattr(media,'send_media',original_send);engine.dispatch_one(sessions)
        assert len(calls)==2  # first successful image never replayed


def test_closed_window_never_sends_and_no_next_question(photos):
    v,d,calls,refs=photos;start(photos)
    with v[1]() as db:
        db.query(Message).filter_by(direction='inbound').update({'created_at':datetime.utcnow()-timedelta(hours=25)});db.get(C,v[2][0]).last_customer_message_at=datetime.utcnow()-timedelta(hours=25);db.commit()
    engine.dispatch_one(v[1]);assert not calls and not v[6]
    with v[1]() as db:
        r=engine.latest(db,v[2][0]);assert r.status=='WINDOW_CLOSED' and r.step==0
        assert db.query(Item).filter_by(status='FAILED').count()==1


def test_maximum_caption_refs_and_missing_persistent_file(photos):
    v,d,calls,refs=photos
    assert len(engine.validate({**d,'steps':[{**d['steps'][0],'images':d['steps'][0]['images']*5}]})['steps'][0]['images'])==10
    for values in [[],d['steps'][0]['images']*6,[{'image_ref':'../../bad.png','caption':''}],[{'image_ref':refs[0],'caption':'x'*1025}]]:
        candidate={**d,'steps':[{**d['steps'][0],'images':values}]}
        with pytest.raises(HTTPException):engine.validate(candidate)
    images.path(refs[0]).write_bytes(b'corrupt')
    response=save(v[0],v[5],definition=d);assert response.status_code==409


def test_railway_requires_real_persistent_mount(photos,monkeypatch):
    monkeypatch.setenv('RAILWAY_ENVIRONMENT_ID','synthetic-only');monkeypatch.setattr(images.os.path,'ismount',lambda p:False)
    with pytest.raises(HTTPException) as e:images.store(png(),'image/png')
    assert e.value.status_code==503


def test_durable_claim_crash_never_replays(photos):
    v,d,calls,refs=photos;start(photos)
    with v[1]() as db:
        run=engine.latest(db,v[2][0]);assert images.claim(db,run);run.status='SENDING';db.commit()
    assert not engine.dispatch_one(v[1]) and not calls
    with v[1]() as db:
        run=engine.latest(db,v[2][0])
        with pytest.raises(HTTPException):images.retry(db,run,db.get(C,v[2][0]),type('Actor',(),{'username':'synthetic-admin'})(),run.version)


def test_ad_specific_image_step_uses_same_worker(flows,monkeypatch,tmp_path):
    from test_ad_flows import rule,master,incoming
    from models import CustomerQuestionConfig,AdFlowExecution
    v=flows[0];monkeypatch.setattr(images.settings,'SAVED_VOICES_DIR',str(tmp_path/'volume'))
    ref=images.store(png(),'image/png');definition={'title':'Ad photographs','steps':[{'key':'photos','type':'images','images':[{'image_ref':ref,'caption':'Actual product photograph'}]}]}
    with v[1]() as db:
        f=db.get(Flow,1);f.definition=definition;f.version+=1;db.commit()
    assert rule(flows).status_code==200;assert master(flows).status_code==200
    sent=[];monkeypatch.setattr(media,'upload_media',lambda *a:'synthetic-media');monkeypatch.setattr(media,'send_media',lambda *a:sent.append(a) or ('SENT','wamid.ad.image'))
    assert incoming(flows).status_code==200
    assert engine.dispatch_one(v[1]);assert len(sent)==1
    with v[1]() as db:
        execution=db.query(AdFlowExecution).filter_by(status='STARTED').one();assert db.get(Run,execution.run_id).status=='COMPLETE'
    assert not engine.dispatch_one(v[1])

from test_ad_flows import flows,routing
