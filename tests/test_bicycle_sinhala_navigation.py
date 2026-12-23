"""Customer-approved Sinhala navigation, signed replies and safe carousel fallback."""
from copy import deepcopy
import pytest
import bicycle_shopping as shopping
import customer_questions as q
from bicycle_shopping_models import BicycleShoppingMessage as Send, BicycleShoppingSession as Session
from test_bicycle_shopping import shopper,paying,collecting,greasing,voices,inbox,browsing
from test_bicycle_carousel import setup,tap


def active(v):
    with v.sessions() as db:
        item=db.get(Send,v.state().data['active'])
        return item.kind,deepcopy(item.data)


@pytest.mark.parametrize('shopper',[{'legacy':True,'direct':True,'carousel':True}],indirect=True)
def test_sinhala_carousel_menu_exact_approved_labels_no_duplicate_selection(shopper,monkeypatch):
    v=shopper;calls=[];original=q.send_buttons
    def capture(phone,body,controls,**kw):
        calls.append((body,deepcopy(controls),kw));return original(phone,body,controls,**kw)
    monkeypatch.setattr(q,'send_buttons',capture)
    sends,_=setup(v,monkeypatch)
    assert v.state().data['language']=='si' and sends[0][2][0]['button']['title']=='තෝරන්න'
    assert active(v)[0]=='NAV'
    rows=dict(active(v)[1]['rows'])
    assert rows=={'age':'වයස වෙනස් කරන්න','gender':'දුව / පුතා වෙනස් කරන්න',
        'history':'කලින් බැලූ බයිසිකල්','size':'සයිස් එක වෙනස් කරන්න','cart':'තෝරාගත් බයිසිකල්',
        'help':'කාර්යමණ්ඩලය සමඟ චැට්','language':'භාෂාව වෙනස් කරන්න'}
    body,controls,kw=calls[-1]
    assert body.startswith('මිලදී ගැනීමේ විකල්ප\n') and kw['list_button']=='තෝරන්න'
    assert any(c['title']==rows['help'] for c in controls)
    assert all('description' not in c for c in controls)
    assert all(len(c['title'])<=24 for c in controls)
    tap(v,2);assert active(v)[0]=='GREASE' and dict(active(v)[1]['rows'])=={'yes':'ඔව්','no':'නැහැ'}
    v.action('no');assert dict(active(v)[1]['rows'])=={'another':'තවත් බයිසිකලයක්','cart':'තෝරාගත් බයිසිකල්','checkout':'ඇණවුම සම්පූර්ණ කරන්න'}
    v.action('cart');assert 'මුළු මුදල' in active(v)[1]['body'] and 'නොමිලේ බෙදාහැරීම' in active(v)[1]['body']


@pytest.mark.parametrize('shopper',[{'legacy':True,'direct':True}],indirect=True)
def test_single_product_and_revisited_groups_retain_fallback(shopper):
    v=browsing(shopper)
    assert dict(active(v)[1]['rows'])['select']=='බයිසිකලය තෝරන්න'
    v.action('size')
    assert 'inch' not in active(v)[1]['body']
    assert all('අඟල්' in label for _,label in active(v)[1]['rows'])


@pytest.mark.parametrize('shopper',[{'legacy':True,'direct':True,'carousel':True}],indirect=True)
def test_existing_english_default_session_migrates_to_sinhala_but_explicit_english_is_respected(shopper,monkeypatch):
    v=shopper
    with v.sessions() as db:
        s=db.get(Session,v.state().run.id);s.data={**s.data,'language':'en'};db.commit()
    setup(v,monkeypatch)
    assert v.state().data['language']=='si'
    v.action('language');v.action('en')
    assert v.state().data['language']=='en' and v.state().data['language_explicit']
    assert dict(active(v)[1]['rows'])['age']=='Another age'


@pytest.mark.parametrize('shopper',[{'direct':True,'carousel':True}],indirect=True)
def test_english_flow_remains_english_and_carousel_menu_has_no_duplicate_select(shopper,monkeypatch):
    v=shopper;setup(v,monkeypatch)
    assert v.state().data['language']=='en'
    assert 'select' not in dict(active(v)[1]['rows']) and dict(active(v)[1]['rows'])['age']=='Another age'


def test_tamil_route_infers_tamil_and_explicit_choice_is_authoritative():
    definition={'steps':[{'key':'gender','body':'ஆண் அல்லது பெண்?','options':['ஆண்','பெண்']}]}
    assert shopping.language_for(definition,{})=='ta'
    assert shopping.language_for(definition,{'language':'en','language_explicit':True})=='en'
