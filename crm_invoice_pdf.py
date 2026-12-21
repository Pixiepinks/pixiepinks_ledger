"""Approved A4 invoice layout; all remote content is resolved before rendering."""
from io import BytesIO
import base64
from pathlib import Path
from decimal import Decimal
from hashlib import sha256
from fpdf import FPDF
from fpdf.enums import MethodReturnValue

ROOT=Path(__file__).resolve().parent
LOGO=ROOT/'static/invoices/logo.png'
FONTS=ROOT/'static/retail-fonts'
PINK=(193,24,104); INK=(36,49,66); MUTED=(105,119,139); LINE=(225,220,225)
VERSION='approved-a4-v2'


def binding():
    files=[Path(__file__),LOGO]+[FONTS/name for name in ['NotoSans-Regular.ttf','NotoSans-Bold.ttf','NotoSansSinhala-Regular.ttf','NotoSansTamil-Regular.ttf']]
    return sha256(b''.join(p.read_bytes() for p in files)).hexdigest()


def money(value):return format(Decimal(str(value)),',.2f')

def quantity(value):
    value=format(Decimal(str(value)), 'f')
    return value.rstrip('0').rstrip('.') if '.' in value else value

class Document(FPDF):
    def __init__(self,snapshot,company,number,kind,sample):
        super().__init__('P','mm','A4')
        self.s=snapshot;self.c=company;self.number=number;self.kind=kind;self.sample=sample
        self.set_margins(12.7,10,12.7);self.set_auto_page_break(False)
        self.add_font('Noto',fname=str(FONTS/'NotoSans-Regular.ttf'));self.add_font('Noto','B',str(FONTS/'NotoSans-Bold.ttf'))
        self.add_font('Sinhala',fname=str(FONTS/'NotoSansSinhala-Regular.ttf'));self.add_font('Tamil',fname=str(FONTS/'NotoSansTamil-Regular.ttf'))
        self.set_fallback_fonts(['Sinhala','Tamil'],exact_match=False);self.set_text_shaping(True)
        self.set_title(('Proforma' if kind=='PI' else 'Final')+' Invoice '+number)
        self.set_creator('PixiePinks CRM');self.alias_nb_pages()

    def textblock(self,x,y,w,text,size=8,bold=False,color=INK):
        self.set_font('Noto','B' if bold else '',size);self.set_text_color(*color);self.set_xy(x,y)
        self.multi_cell(w,size*.53,str(text),new_x='LMARGIN',new_y='NEXT')
        return self.get_y()

    def height(self,w,text,size=8,bold=False):
        self.set_font('Noto','B' if bold else '',size)
        return self.multi_cell(w,size*.53,str(text),dry_run=True,output=MethodReturnValue.HEIGHT)

    def rule(self,y):self.set_draw_color(*LINE);self.set_line_width(.5);self.line(12.7,y,197.3,y)

    def header(self):
        self.image(BytesIO(base64.b64decode(self.c['logo_data'])) if self.c.get('logo_data') else str(LOGO),x=12.7,y=10,w=29,h=40,keep_aspect_ratio=True)
        self.textblock(47,14,148,self.c['legal_name'],10,True)
        self.textblock(47,21,148,self.c['address'],8)
        self.textblock(47,27,148,self.c['website']+' | '+self.c['email'],8)
        self.textblock(47,33,148,'WhatsApp: '+self.c['whatsapp'],8)
        title='PROFORMA INVOICE' if self.kind=='PI' else 'FINAL INVOICE'
        self.set_font('Noto','B',20);width=self.get_string_width(title)+4
        self.textblock(197.3-width,38,width,title,20,True,PINK);self.set_char_spacing(0)
        self.set_draw_color(*PINK);self.set_line_width(1);self.line(12.7,54.2,197.3,54.2)
        for x,label,value,w in [(12.7,'INVOICE NO.',self.number,60),(75,'ISSUED DATE',self.s['issued_date'],70)]:
            self.textblock(x,59.5,w,label,6.5,True,MUTED);self.textblock(x,65,w,value,9,True)
        self.set_fill_color(253,238,246);self.rect(153,59,44,13,style='F',round_corners=True,corner_radius=2)
        self.textblock(155,62,40,self.s['payment_status'],6.2,True,PINK)
        self.textblock(12.7,75,25,'ORDER REF.',6.5,True,MUTED)
        end=self.textblock(39,74.5,158,self.s['reference'],8,True)
        self.body_top=max(86,end+6)
        self.rule(self.body_top-5);self.set_y(self.body_top)

    def footer(self):
        self.rule(257)
        self.textblock(12.7,260,184,self.c['footer'],10,True,PINK)
        self.textblock(12.7,266,184,'Issued by '+self.c['legal_name'],6.5,False,MUTED)
        self.textblock(12.7,278,160,'SAMPLE • NOT A LIVE INVOICE OR PAYMENT REQUEST' if self.sample else 'Computer-generated document • Not a tax invoice',6,True,MUTED)
        self.textblock(184,278,14,str(self.page_no())+'/{nb}',6,False,MUTED)

    def table_header(self):
        y=self.get_y();self.set_fill_color(*PINK);self.rect(12.7,y,184.6,8.8,style='F',round_corners=True,corner_radius=1.5)
        for x,w,t in [(16,95,'PRODUCT / DESCRIPTION'),(119,14,'QTY'),(138,24,'UNIT PRICE'),(169,28,'AMOUNT (LKR)')]:self.textblock(x,y+2,w,t,7,True,(255,255,255))
        self.set_y(y+11)

    def ensure(self,h,table=False):
        if self.get_y()+h>253:
            self.add_page()
            if table:self.table_header()


def render(snapshot,company,number,kind,images,*,sample=False):
    p=Document(snapshot,company,number,kind,sample);p.add_page()
    buyer=snapshot['purchaser'];recipient=snapshot['recipient']
    top=p.body_top
    p.textblock(12.7,top,88,'BILL TO',7,True,PINK);p.textblock(107,top,90,'DELIVER TO',7,True,PINK)
    by=p.textblock(12.7,top+6,88,buyer['name']+'\nWhatsApp: '+buyer['phone'],8.5)
    recipient_text=recipient['name']+'\n'+recipient['address']+('\n'+recipient['city'] if recipient['city'].casefold() not in recipient['address'].casefold() else '')+'\nPhone: '+recipient['phone1']+(' / '+recipient['phone2'] if recipient.get('phone2') else '')
    p.set_font('Noto',size=8)
    recipient_lines=p.multi_cell(90,4.24,recipient_text,dry_run=True,output=MethodReturnValue.LINES)
    ry=top+6
    for start in range(0,len(recipient_lines),35):
        if start:p.add_page();top=p.body_top;p.textblock(107,top,90,'DELIVER TO (CONTINUED)',7,True,PINK);by=top
        ry=p.textblock(107,top+6,90,'\n'.join(recipient_lines[start:start+35]),8)
    p.set_y(max(top+22.5,by+4,ry+4));p.table_header()
    for index,row in enumerate(snapshot['lines']):
        variant=(row.get('variant') or '').strip()
        description=row['title']+('\n'+variant if variant and variant.casefold()!='default title' else '')
        if Decimal(row.get('discount','0')):description+='\nLine discount: LKR '+money(row['discount'])
        h=max(28,p.height(68,description,8.5,True)+8)
        p.ensure(h,table=True);y=p.get_y()
        raw=images[index] if index<len(images) else None
        if raw:
            p.image(BytesIO(raw),x=16,y=y+2,w=28,h=min(28,h-4),keep_aspect_ratio=True)
        else:
            p.set_fill_color(249,246,249);p.rect(16,y+2,28,25,style='F');p.textblock(18,y+8,24,'Image\nunavailable',6.5,False,MUTED)
        p.textblock(49,y+4,68,description,8.5,True)
        for x,w,value in [(122,12,quantity(row['quantity'])),(139,25,money(row['unit_price'])),(173,24,money(row['amount']))]:p.textblock(x,y+10,w,value,8)
        p.rule(y+h);p.set_y(y+h+2)
    if Decimal(snapshot['service']):
        p.ensure(11,table=True);y=p.get_y();p.textblock(16,y+1,105,'Initial greasing / additional service charges',8);p.textblock(173,y+1,24,money(snapshot['service']),8);p.rule(y+8);p.set_y(y+10)
    summary=[('Subtotal',money(snapshot['subtotal'])),('Discounts','− '+money(snapshot['discount'])),('Tax',money(snapshot['tax'])),('Delivery','FREE' if not Decimal(snapshot['shipping']) else money(snapshot['shipping'])),('Verified Payment',money(snapshot['paid'])),('Balance Due',money(snapshot['outstanding']))]
    summary=[r for r in summary if r[0] not in {'Discounts','Tax'} or Decimal(snapshot['discount' if r[0]=='Discounts' else 'tax'])]
    balance=Decimal(snapshot['outstanding']);request_payment=kind=='PI' and balance>0
    instruction_text=(company['payment_instructions']+'\n' if request_payment else 'Payment fully verified. No further payment is due.\n' if balance==0 else '')+company['delivery_instructions']
    instruction_height=4+sum(p.height(184,line,7.5)+1 for line in instruction_text.splitlines())
    required=len(summary)*4.2+17+(40 if request_payment else 0)+instruction_height
    p.ensure(required);y=p.get_y()
    for label,value in summary:
        p.textblock(132,y,38,label,8,False,MUTED);p.textblock(173,y,24,value,8);y+=4.2
    p.set_fill_color(253,238,246);p.rect(12.7,y+2,184.6,13,style='F',round_corners=True,corner_radius=2)
    p.textblock(17,y+6,85,'TOTAL AMOUNT / LKR',9,True,PINK)
    p.textblock(142,y+4,54,'Rs. '+money(snapshot['total']),17,True,PINK);p.set_y(y+17)
    if request_payment:
        p.ensure(40);y=p.get_y();p.textblock(12.7,y,184,'BANK TRANSFER DETAILS',8,True,PINK)
        p.set_fill_color(255,246,237);p.rect(12.7,y+7,184.6,32,style='F',round_corners=True,corner_radius=2)
        p.textblock(17,y+10,120,company['bank_name'].upper(),10,True,(184,77,0));p.textblock(17,y+17,110,company['bank_branch'],7.5)
        p.textblock(17,y+24,120,'Beneficiary\n'+company['bank_beneficiary'],7.5,True)
        p.textblock(151,y+14,44,'ACCOUNT NUMBER',6.5,True,MUTED);p.textblock(145,y+20,51,company['bank_account'],14,True);p.set_y(y+40)
    p.ensure(instruction_height);y=p.get_y();p.textblock(12.7,y,184,'PAYMENT & DELIVERY',8,True,PINK)
    text=instruction_text
    # Keep long administrator-reviewed instructions flowing without clipping.
    for line in text.splitlines():
        h=p.height(184,line,7.5);p.ensure(h+1);p.textblock(12.7,p.get_y(),184,line,7.5);p.set_y(p.get_y()+1)
    return bytes(p.output())
