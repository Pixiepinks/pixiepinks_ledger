"""Saved greasing audio precedes the exact cart service decision, with no live sends."""
import pytest

import customer_questions as q
from bicycle_shopping_models import BicycleShoppingMessage as Send
from models import SavedVoice, WhatsAppConversationMessage as Message
from test_bicycle_shopping import shopper, browsing
from test_question_payment_followup import paying, collecting, greasing, voices, inbox
from test_bicycle_direct_selection import card
from test_bicycle_carousel import setup, receipt

import question_greasing_service as service


def queue_selection(v, carousel, monkeypatch):
    if carousel:
        setup(v,monkeypatch)
        rid,provider,_=receipt(v)
        button=f'ppb:{rid}:4'
    else:
        browsing(v)
        button,provider=card(v)
    v.wire(button,provider,reply_type='button_reply')
    return button,provider


def audio_calls(v):return v.collection[0][4]
def uploads(v):return v.collection[0][5]
def buttons(v):return v.collection[0][3][-1]


@pytest.mark.parametrize('shopper,carousel',[({'direct':True},False),({'direct':True,'carousel':True},True)],indirect=['shopper'])
def test_saved_voice_precedes_buttons_and_playback(shopper,carousel,monkeypatch):
    v=shopper;button,provider=queue_selection(v,carousel,monkeypatch);before=len(buttons(v))
    assert not audio_calls(v)
    with v.sessions() as db:
        voice=db.query(Send).filter_by(kind='GREASE_VOICE',state='QUEUED').one()
        prompt=db.query(Send).filter_by(kind='GREASE',state='QUEUED').one()
        assert voice.sequence<prompt.sequence and prompt.data['voice_receipt']==voice.id
        config=v.state().run.definition['steps'][v.state().run.step]['service']
        assert (voice.data['voice_id'],voice.data['revision'])==(config['voice_id'],config['revision'])
    assert q.dispatch_one(v.sessions)
    assert len(audio_calls(v))==1 and len(buttons(v))==before and v.state().run.status=='QUEUED'
    assert q.dispatch_one(v.sessions)
    assert len(buttons(v))==before+1 and v.state().run.status=='WAITING'
    with v.sessions() as db:
        prompt=db.query(Send).filter_by(kind='GREASE',state='SENT').one()
        voice=db.get(Send,prompt.data['voice_receipt'])
        assert voice.state=='SENT' and voice.sent_at<=prompt.sent_at
        message=db.query(Message).filter_by(whatsapp_message_id=voice.provider_id,response_kind='question_voice').one()
        message_id=message.id
        assert message.analytics_actor_kind=='automatic'
    played=v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[0]}/messages/{message_id}/media')
    assert played.status_code==200 and played.content==uploads(v)[0]
    assert v.client.get(f'/crm/whatsapp/api/conversations/{v.ids[1]}/messages/{message_id}/media').status_code==404
    v.wire(button,provider,reply_type='button_reply');v.dispatch()
    assert len(audio_calls(v))==1
    v.action('yes')
    assert v.state().data['lines'][0]['greasing'] is True


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
def test_second_bicycle_gets_its_own_voice_and_separate_decision(shopper,monkeypatch):
    v=shopper;queue_selection(v,False,monkeypatch);v.dispatch();v.action('yes')
    v.action('another');v.action('age');v.action('1')
    button,provider=card(v,1);v.wire(button,provider,reply_type='button_reply');v.dispatch();v.action('no')
    assert len(audio_calls(v))==2
    with v.sessions() as db:
        voices_sent=db.query(Send).filter_by(kind='GREASE_VOICE',state='SENT').order_by(Send.sequence).all()
        prompts=db.query(Send).filter_by(kind='GREASE',state='SENT').order_by(Send.sequence).all()
        assert len(voices_sent)==len(prompts)==2
        assert [p.data['voice_receipt'] for p in prompts]==[x.id for x in voices_sent]
        assert len({x.provider_id for x in voices_sent})==2
    assert [x['greasing'] for x in v.state().data['lines']]==[True,False]


@pytest.mark.parametrize('shopper',[{'direct':True}],indirect=True)
@pytest.mark.parametrize('failure',['revision','unknown','failed_callback'])
def test_no_paid_service_buttons_when_voice_not_confirmed(shopper,monkeypatch,failure):
    v=shopper;queue_selection(v,False,monkeypatch)
    before=len(buttons(v))
    if failure=='revision':
        with v.sessions() as db:
            voice=db.query(Send).filter_by(kind='GREASE_VOICE').one()
            db.get(SavedVoice,voice.data['voice_id']).revision+=1;db.commit()
    elif failure=='unknown':
        monkeypatch.setattr(service,'send_whatsapp_audio',lambda *a,**kw:audio_calls(v).append(1) or ('UNKNOWN',None))
    assert q.dispatch_one(v.sessions)
    if failure=='failed_callback':
        with v.sessions() as db:
            voice=db.query(Send).filter_by(kind='GREASE_VOICE').one()
            db.query(Message).filter_by(whatsapp_message_id=voice.provider_id).one().send_status='failed';db.commit()
        assert q.dispatch_one(v.sessions)
    assert not q.dispatch_one(v.sessions)
    assert len(buttons(v))==before and not v.state().data['lines']
    assert v.state().run.status in {'PAUSED','UNCERTAIN'}
    with v.sessions() as db:
        assert not db.query(Send).filter_by(kind='GREASE',state='SENT').count()
    assert len(audio_calls(v))==(0 if failure=='revision' else 1)
