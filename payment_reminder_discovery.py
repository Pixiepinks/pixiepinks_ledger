"""Propose a contract from read-only provider evidence; never save or authorize it."""
import copy,re,json
from datetime import datetime,timedelta
from fastapi import HTTPException
from settings import settings
import payment_reminder_meta as meta

SUPPLIED_CHOICES={'0_ගෙවීම_කරන්නම්':'WILL_PAY','1_පසුව_මිලදී_ගන්නම්':'LATER','2_දැනට_අවශ්‍ය_නැහැ':'NOT_REQUIRED'}
EXPR=re.compile(r'\$\{form\.([A-Za-z_][A-Za-z0-9_]*)\}')

def walk(value,depth=0):
    if depth>25:meta.fail('Flow nesting is unsupported; review Advanced Configuration')
    if isinstance(value,dict):
        yield value
        for v in value.values():yield from walk(v,depth+1)
    elif isinstance(value,list):
        for v in value:yield from walk(v,depth+1)

def extract(components,flow,flow_id):
    if not isinstance(components,list) or any(not isinstance(v,dict) for v in components):meta.fail('Template components are missing')
    types=[v.get('type') for v in components]
    if types.count('BODY')!=1 or types.count('BUTTONS')!=1 or types.count('HEADER')>1 or types.count('FOOTER')>1:meta.fail('Unsupported repeated template components')
    if any(v not in {'BODY','BUTTONS','HEADER','FOOTER'} for v in types):meta.fail('Unsupported template component; separate implementation review required')
    for part in components:
        if part['type'] in {'HEADER','FOOTER','BODY'} and not isinstance(part.get('text'),str):meta.fail('Exact static template text required')
        if part['type']=='HEADER' and (part.get('format')!='TEXT' or '{{' in part['text']):meta.fail('Only a static text header is supported')
        if part['type']=='FOOTER' and '{{' in part['text']:meta.fail('Dynamic footer is unsupported')
    body=next(v['text'] for v in components if v['type']=='BODY')
    variables=list(dict.fromkeys(re.findall(r'\{\{\s*(\d+)\s*\}\}',body)))
    if variables!=['1'] or '{{' in re.sub(r'\{\{\s*1\s*\}\}','',body):meta.fail('Guided setup requires exactly numbered body variable {{1}} for the order reference; review Advanced Configuration for other supported mappings')
    buttons=next(v.get('buttons') for v in components if v['type']=='BUTTONS')
    if not isinstance(buttons,list) or any(not isinstance(v,dict) for v in buttons):meta.fail('Template button metadata is missing')
    matches=[(i,v) for i,v in enumerate(buttons) if v.get('type')=='FLOW']
    if len(matches)!=1:meta.fail('Exactly one approved navigate Flow button required')
    index,button=matches[0]
    if str(button.get('flow_id'))!=flow_id or button.get('flow_action') not in {None,'NAVIGATE','navigate'}:meta.fail('Approved Flow button does not match the requested published navigate Flow')
    if not isinstance(flow,dict) or len(json.dumps(flow))>150000:meta.fail('Unsupported published Flow JSON')
    screens=flow.get('screens')
    if not isinstance(screens,list) or len(screens)!=1 or not isinstance(screens[0],dict) or screens[0].get('terminal') is not True:meta.fail('Guided setup supports one static terminal screen; multi-screen/data-exchange contracts require review')
    screen=screens[0];start=button.get('navigate_screen') or screen.get('id')
    if not isinstance(start,str) or start!=screen.get('id'):meta.fail('Template starting screen does not match the published Flow')
    nodes=list(walk(screens))
    if any(v.get('name')=='data_exchange' or v.get('type') in {'If','Switch'} for v in nodes):meta.fail('Dynamic Flow contracts require separate review')
    completions=[v for v in nodes if v.get('name')=='complete']
    forms=[v for v in nodes if v.get('type')=='Form']
    if len(completions)!=1 or len(forms)!=1 or not isinstance(completions[0].get('payload'),dict):meta.fail('One nested Form with one terminal completion payload is required')
    payload=completions[0]['payload'];form_nodes=list(walk(forms[0]));choices=[]
    if completions[0] not in form_nodes:meta.fail('Completion must belong to the same Form as the choices')
    for field,expr in payload.items():
        match=EXPR.fullmatch(expr) if isinstance(expr,str) else None
        if not match:continue
        controls=[v for v in form_nodes if v.get('name')==match[1] and v.get('type') in {'RadioButtonsGroup','Dropdown'}]
        if len(controls)==1:choices.append((field,controls[0]))
    if len(choices)!=1:meta.fail('Exactly one static response choice field must appear in the completion payload')
    field,control=choices[0];options=control.get('data-source')
    if not isinstance(options,list) or len(options)!=3 or any(not isinstance(v,dict) or not isinstance(v.get('id'),str) or not 1<=len(v['id'])<=100 or not isinstance(v.get('title'),str) for v in options) or len({v['id'] for v in options})!=3:meta.fail('Three distinct static response choices required')
    if set(payload)!={field}:meta.fail('Additional completion fields require explicit Advanced Configuration review; no dates will be inferred')
    exact_supplied={v['id'] for v in options}==set(SUPPLIED_CHOICES) and all(v['title']==meta.CHOICE_TITLES[SUPPLIED_CHOICES[v['id']]] for v in options)
    known=SUPPLIED_CHOICES if exact_supplied else {}
    if set(v['title'] for v in options)!=set(meta.CHOICE_TITLES.values()):meta.fail('Published choices do not match the three supported Sinhala response meanings')
    return {'body_variables':variables,'button_index':index,'starting_screen':start,'response_field':field,'choices':[{'value':v['id'],'title':v['title'],'suggested_action':known.get(v['id'],'')} for v in options]}

def discover(waba,flow_id,saved=None,get=None,asset=None):
    try:
        found=meta.retrieve(waba,flow_id,get,asset)
        details=extract(found['template'].get('components'),found['flow_json'],flow_id)
        proposed=copy.deepcopy({**meta.DEFAULT,**(saved or {})})
        # Discovery cannot enable either policy or unconfirmed-draft eligibility.
        proposed.update(waba_id=waba,flow_id=flow_id,components=found['template']['components'],flow_json=found['flow_json'],body_mapping=['ORDER_REFERENCE'],button_index=details['button_index'],response_field=details['response_field'],response_mapping={v['value']:v['suggested_action'] for v in details['choices']},payment_date_field='',purchase_date_field='',flow_action_data={},enabled=False,allow_draft_confirmation=False)
        # Every proposal must still fit the existing exact contract, after explicit action review.
        validation=copy.deepcopy(proposed)
        validation['response_mapping']={v['value']:next(k for k,title in meta.CHOICE_TITLES.items() if title==v['title']) for v in details['choices']}
        meta.validate(validation)
        return {'proposed_config':proposed,'extracted':details,'metadata':{'waba_id':waba,'account_name':found['account_name'],'phone_id':settings.META_WHATSAPP_PHONE_NUMBER_ID,'template_name':meta.NAME,'template_id':meta.TEMPLATE_ID,'language':meta.LANGUAGE,'category':'UTILITY','approval_status':'APPROVED','flow_id':flow_id,'flow_name':str(found['flow'].get('name',''))[:120],'publication_status':'PUBLISHED','retrieved_at':datetime.utcnow().isoformat()+'Z'},'review_required':True,'saved':False,'verified':False,'sending_authorized':False}
    except HTTPException:raise
    except Exception:raise HTTPException(409,'Metadata discovery unavailable or unsupported; no configuration saved. Review WABA/API access and the exact published contract.') from None

def readiness(config,evidence):
    try:meta.validate(config);complete=True
    except HTTPException:complete=False
    expiry=None
    try:expiry=(datetime.fromisoformat(evidence['checked_at'])+timedelta(hours=config['verification_hours'])).isoformat()+'Z'
    except (KeyError,TypeError,ValueError,OverflowError):pass
    return {'complete':complete,'phone_id':settings.META_WHATSAPP_PHONE_NUMBER_ID,'verification_expires_at':expiry}
