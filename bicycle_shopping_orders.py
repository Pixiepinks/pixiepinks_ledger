"""Canonical multi-line adapters; no Shopify orders or payment decisions here."""
from collections import Counter
from decimal import Decimal
from fastapi import HTTPException
from bicycle_shopping import validate_answer


def invoice_lines(answer):
    return [{'product_id':l['product_id'],'variant_id':l['variant_id'],'title':l['title'],
             'variant':' · '.join(str(l.get(k,'')) for k in ['variant_title','age','gender','size'] if l.get(k) and str(l[k]).casefold()!='default title')+f" · Greasing: {'Yes' if l['greasing'] else 'No'} / LKR {l['service_charge']} each",
             'quantity':str(l['quantity']),'unit_price':l['price'],'amount':f"{Decimal(l['price'])*l['quantity']:.2f}",'discount':'0.00','image_url':l['image']} for l in answer['cart_lines']]


def matching_lines(order,answer):
    expected=Counter();actual=Counter()
    for l in answer['cart_lines']:expected[(l['product_id'],l['variant_id'],Decimal(l['price']))]+=Decimal(l['quantity'])
    for l in order.lines:
        if Decimal(l.discount_amount) or Decimal(l.tax_amount) or Decimal(l.line_total)!=Decimal(l.unit_price)*Decimal(l.quantity):return False
        actual[(l.shopify_product_id,l.shopify_variant_id,Decimal(l.unit_price))]+=Decimal(l.quantity)
    return actual==expected


def prepare(db,conversation,run,key,answer,user):
    from question_payment_review import save,matching
    from sales_order_service import create_draft,transition_order
    from crm_invoice_service import link_checkout
    from question_flow_actions import quote
    from settings import settings
    import customer_questions as questions
    validate_answer(answer)
    d=answer['delivery_details'];state=dict(answer['payment']);lines={}
    for l in answer['cart_lines']:
        pair=(l['product_id'],l['variant_id']);line=lines.get(pair)
        if line:line['quantity']=str(int(line['quantity'])+l['quantity'])
        else:lines[pair]={'shopify_product_id':l['product_id'],'shopify_variant_id':l['variant_id'],'sku':l.get('sku'),
             'product_name':l['title'],'variant_name':l.get('variant_title'),'quantity':str(l['quantity']),'unit_price':l['price'],'product_image_url':l['image'],'product_url':l.get('url')}
    payload={'crm_conversation_id':conversation.id,'customer_name':d.get('purchaser_name') or conversation.customer_name or 'WhatsApp purchaser','whatsapp_phone':conversation.phone_number,
             'alternative_phone':d.get('purchaser_contact') or '', 'delivery_contact_person':d['name'],'delivery_address':d['address'],'city':d.get('city') or '',
             'delivery_phone':d['phone1'],'delivery_alternative_phone':d.get('phone2') or '', 'delivery_country':'LK',
             'customer_notes':f'Confirmed bicycle cart / question run {run.id}', 'service_total':quote(answer)['charge'],'shipping_total':'0','tax_total':'0','lines':list(lines.values())}
    order,_=create_draft(db,payload,user.username,f'question-order-{run.id}',commit=False)
    for target in ['AWAITING_CUSTOMER_CONFIRMATION','AWAITING_PAYMENT']:transition_order(db,order,target,user.username,f'Confirmed bicycle cart run {run.id}',commit=False)
    if not matching(order,conversation,answer):raise HTTPException(409,'Canonical cart order requires review')
    if settings.CRM_INVOICE_ENABLED:link_checkout(db,run,order)
    state['sales_order_id']=order.id;save(run,key,state)
    questions.audit(db,run,'ORDER_PREPARED',user.username,sales_order_id=order.id)
    return order
