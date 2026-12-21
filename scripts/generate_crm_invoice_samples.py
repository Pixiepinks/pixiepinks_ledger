"""Generate clearly marked review PDFs from synthetic data only; no DB/network."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from crm_invoice_service import DEFAULT
from crm_invoice_settings import sample_snapshot
from crm_invoice_pdf import render


def main():
    directory=Path(__file__).resolve().parents[1]/'docs/crm-invoices/phase2/samples'
    directory.mkdir(parents=True,exist_ok=True)
    for name,kind,paid in [('unpaid-proforma','PI','0.00'),('partial-proforma','PI','10000.00'),('fully-paid-final','INV','23550.00')]:
        snapshot=sample_snapshot(kind);snapshot['paid']=paid;snapshot['outstanding']=str(Decimal(snapshot['total'])-Decimal(paid))
        snapshot['payment_status']='PAID' if snapshot['outstanding']=='0.00' else 'PARTIALLY PAID' if Decimal(paid) else 'PAYMENT PENDING'
        snapshot['reference']='SO-20261221-ORIGINAL-ORDER-REFERENCE-LONG-123456789'
        snapshot['lines'][0]['quantity']='1.000';snapshot['lines'][0]['variant']='Default Title'
        directory.joinpath(name+'.pdf').write_bytes(render(snapshot,deepcopy(DEFAULT),kind+'-SAMPLE',kind,[None],sample=True))
    snapshot=sample_snapshot();snapshot['purchaser']['name']='Synthetic Overseas Purchaser / අමායා / அருண்'
    snapshot['recipient']['name']='අමායා පෙරේරා / அருண் குமார்';snapshot['recipient']['address']='123 පන්සල පාර\nHomagama, Sri Lanka'
    snapshot['lines']=[{**deepcopy(snapshot['lines'][0]),'title':f'Controlled item {i+1}: '+('Long English product description with Sinhala සිංහල and Tamil தமிழ். '*4),'quantity':'1.250' if i==0 else '1.000','unit_price':'1000.00','amount':'1250.00' if i==0 else '1000.00','variant':'Default Title' if i%2 else 'Pink / රෝස / இளஞ்சிவப்பு'} for i in range(12)]
    total=sum(Decimal(row['amount']) for row in snapshot['lines']);snapshot.update(subtotal=str(total),total=str(total+1500),paid='0.00',outstanding=str(total+1500))
    directory.joinpath('multipage-unicode-proforma.pdf').write_bytes(render(snapshot,deepcopy(DEFAULT),'PI-MULTIPAGE-SAMPLE','PI',[None]*12,sample=True))

if __name__=='__main__':main()
