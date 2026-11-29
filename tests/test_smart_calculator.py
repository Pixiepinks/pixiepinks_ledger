"""Execute the actual reusable JavaScript engine/storage with synthetic inputs."""
import json,subprocess
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]

def js(code):
    prelude="const E=require('./static/calculator/engine.js'),S=require('./static/calculator/storage.js');"
    result=subprocess.run(['node','-e',prelude+code],cwd=ROOT,capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)

@pytest.mark.parametrize('a,op,b,expected',[
 ('0.1','+','0.2','0.3'),('10','-','13','-3'),('3.25','*','4','13'),('1','/','3','0.33333333'),('-1','/','6','-0.16666667'),('999999999998','+','1','999999999999'),('1.23456789','*','2','2.46913578'),('1','/','8','0.125')])
def test_decimal_operations(a,op,b,expected):
    assert js(f'console.log(JSON.stringify(E.text(E.operation(E.decimal({json.dumps(a)}),{json.dumps(op)},E.decimal({json.dumps(b)})))));')==expected

@pytest.mark.parametrize('value',['NaN','Infinity','1e9','abc','1.234567891','1,00','9999999999999','<script>','', '0x10'])
def test_invalid_numeric_values(value):
    assert js(f'try{{E.decimal({json.dumps(value)});console.log(false)}}catch(e){{console.log(true)}}') is True

@pytest.mark.parametrize('a,op,b',[('1','/','0'),('999999999999','*','2'),('999999999999.99999999','+','0.00000001')])
def test_division_zero_and_boundaries(a,op,b):
    assert js(f'try{{E.operation(E.decimal("{a}"),"{op}",E.decimal("{b}"));console.log(false)}}catch(e){{console.log(true)}}') is True

@pytest.mark.parametrize('op,result',[('+','11000'),('-','9000'),('*','1000'),('/','100000')])
def test_commercial_percentage(op,result):
    assert js(f'let s=new E.Standard();for(const k of "10000")s.input(k);s.operator("{op}");for(const k of "10")s.input(k);s.percent();console.log(JSON.stringify(s.equals().result))')==result


def test_standard_chain_clear_sign_memory_and_keyboard_keys():
    result=js('''let s=new E.Standard();s.input('5');s.operator('+');s.input('2');s.percent();s.operator('*');s.input('2');let chain=s.equals().result;s.memoryAction('M+');s.clear();s.memoryAction('MR');let memory=s.entry;s.sign();let sign=s.entry;s.ce();s.input('1');s.input('00');s.back();let back=s.entry;s.memoryAction('MC');s.memoryAction('MR');console.log(JSON.stringify({chain,memory,sign,back,mc:s.entry}));''')
    assert result==dict(chain='10.2',memory='10.2',sign='-10.2',back='10',mc='0')


def state(**kw):
    return {'lines':[{'name':'Synthetic Bicycle','price':'60450','quantity':'1','discount':'13350','discountType':'fixed'}],'discount':'0','discountType':'fixed','delivery':'0','freeDelivery':True,'advance':'10000','language':'en',**kw}


def calculate(v):
    return js('const r=E.sales('+json.dumps(v)+');console.log(JSON.stringify(r,(_,v)=>typeof v==="bigint"?E.text(v):v))')


def test_bicycle_quotation_and_advance():
    r=calculate(state());assert r['gross']=='60450' and r['totalDiscount']=='13350' and r['final']=='47100' and r['outstanding']=='37100' and r['overpayment']=='0'
    quote=js('console.log(JSON.stringify(E.quotation('+json.dumps(state())+')))')
    assert '*Special Price: Rs. 47,100.00*' in quote and '*Balance Payable: Rs. 37,100.00*' in quote and 'Delivery: FREE' in quote


def test_multiple_lines_discount_delivery_rounding_and_overpayment():
    v=state(lines=[dict(name='A',price='100.15',quantity='3',discount='10',discountType='percent'),dict(price='20',quantity='1.5',discount='1',discountType='fixed')],discount='5',discountType='percent',freeDelivery=False,delivery='25',advance='400')
    r=calculate(v)
    assert r['gross']=='330.45' and r['lineDiscount']=='31.05' and r['additional']=='14.97' and r['final']=='309.43'
    assert r['outstanding']=='0' and r['overpayment']=='90.57'

@pytest.mark.parametrize('field,value',[('discount','999999'),('discount','-1'),('discountType','script'),('delivery','-5'),('advance','-1'),('discount','105')])
def test_invalid_sale_level_values(field,value):
    v=state(**{field:value});v['discountType']='percent' if value=='105' else v['discountType']
    assert js('try{E.sales('+json.dumps(v)+');console.log(false)}catch(e){console.log(true)}')

@pytest.mark.parametrize('line',[dict(price='-1',quantity='1'),dict(price='10',quantity='0'),dict(price='10',quantity='-1'),dict(price='10',quantity='1.00001'),dict(price='10',quantity='1',discount='11'),dict(price='10',quantity='1',discount='101',discountType='percent')])
def test_invalid_product_lines(line):
    assert js('try{E.sales('+json.dumps(state(lines=[line]))+');console.log(false)}catch(e){console.log(true)}')

@pytest.mark.parametrize('language,title',[('en','Price Quotation'),('si','මිල ගණන්'),('ta','விலை மேற்கோள்')])
def test_quotation_languages_and_optional_fields(language,title):
    quote=js('console.log(JSON.stringify(E.quotation('+json.dumps(state(language=language,advance='0',discount='0'))+')))')
    assert title in quote and '10,000' not in quote
    assert not any(v in quote for v in ['Advance Payment','අත්තිකාරම් මුදල:','முன்பணம்:'])


def test_history_is_bounded_scoped_restorable_and_has_no_product_names():
    output=js('''const memory={};const storage={getItem:k=>memory[k],setItem:(k,v)=>memory[k]=v};let a=new S.LocalStore(storage,7),b=new S.LocalStore(storage,8);let state='''+json.dumps(state())+''';for(let i=0;i<55;i++)a.add({expression:'100 - 10',result:'90',mode:'sales',at:new Date().toISOString(),snapshot:S.salesSnapshot(state)});a.preferences('sales',{x:10,y:20});console.log(JSON.stringify({count:a.read().history.length,other:b.read().history.length,mode:a.read().mode,raw:JSON.stringify(memory),restored:E.text(E.sales(a.read().history[0].snapshot).final)}));''')
    assert output['count']==50 and output['other']==0 and output['mode']=='sales'
    assert 'Synthetic Bicycle' not in output['raw'] and 'name' not in output['raw'] and output['restored']=='47100'


def test_history_rejects_customer_text_and_handles_unavailable_storage():
    out=js('''let s=new S.LocalStore({getItem(){throw Error()},setItem(){throw Error()}},1);let good={expression:'1 + 1',result:'2',at:new Date().toISOString(),mode:'standard'};console.log(JSON.stringify({read:s.read(),saved:s.add(good),pii:s.safe({...good,expression:'Customer Bob +94770000000'})}));''')
    assert out['read']['history']==[] and out['saved'] is False and out['pii'] is False


def test_currency_unit_rounding_and_discounted_line_quotation_are_consistent():
    data=state(lines=[dict(price='1.005',quantity='2',discount='0',name='A'),dict(price='10',quantity='1',discount='2',name='B')],advance='0')
    assert calculate(data)['gross']=='12.02'
    quote=js('console.log(JSON.stringify(E.quotation('+json.dumps(data)+')))')
    assert 'Rs. 1.01 × 2 = Rs. 2.02' in quote
    assert 'Rs. 10.00 × 1 − Rs. 2.00 = Rs. 8.00' in quote


def test_unknown_history_metadata_is_rejected():
    assert js("const s=new S.LocalStore({getItem(){return null},setItem(){}},1);console.log(JSON.stringify(s.safe({expression:'1 + 1',result:'2',at:new Date().toISOString(),mode:'standard',customer_name:'Must not persist'})))") is False


def test_decimal_entry_backspace_and_new_expression_display():
    result=js("let s=new E.Standard();s.input('1');s.input('.');s.input('0');let typed=E.entryDisplay(s.entry);s.operator('+');s.input('2');s.equals();s.back();let deleted=s.entry;s.input('4');s.operator('+');s.input('1');s.equals();s.input('9');console.log(JSON.stringify({typed,deleted,expression:s.expression,entry:s.entry}))")
    assert result==dict(typed='1.0',deleted='0',expression='',entry='9')
    assert js("console.log(JSON.stringify(E.entryDisplay('1234.00')))")=='1,234.00'


def test_percentage_does_not_round_fraction_before_large_base():
    result=js("const s=new E.Standard();for(const k of '100000000000')s.input(k);s.operator('+');for(const k of '0.00000001')s.input(k);s.percent();console.log(JSON.stringify(s.equals().result))")
    assert result=='100000000010'
    assert js("const s=new E.Standard();for(const k of '0.00000001')s.input(k);try{s.percent();console.log(false)}catch(e){console.log(true)}") is True
