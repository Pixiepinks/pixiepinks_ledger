"""Shared section policy: grants are database-backed, never trusted from cookies."""
from fastapi import HTTPException

SECTIONS = (
    *tuple(('invoice.'+key,'Invoices: '+key,'/crm/invoices') for key in ['view','generate','download','send','revise','settings','bank']),
    ('payment_reminder.view','Payment Reminders: View workspace','/crm/payment-reminders'),
    ('payment_reminder.prepare','Payment Reminders: Prepare previews and permission evidence','/crm/payment-reminders'),
    ('payment_reminder.send','Payment Reminders: Send one approved reminder','/crm/payment-reminders'),
    ('payment_reminder.bulk','Payment Reminders: Send approved bulk batches','/crm/payment-reminders'),
    ('payment_reminder.drafts','Payment Reminders: Prepare reviewed canonical drafts','/crm/payment-reminders'),
    ('payment_reminder.responses','Payment Reminders: View responses','/crm/payment-reminders'),
    ('payment_reminder.history','Payment Reminders: View history','/crm/payment-reminders'),
    ('payment_reminder.team','Payment Reminders: View assigned team history','/crm/payment-reminders'),
    ('payment_reminder.retry','Payment Reminders: Start reviewed follow-up cycles','/crm/payment-reminders'),
    ('payment_reminder.review','Payment Reminders: Review uncertain outcomes','/crm/payment-reminders'),
    ('payment_reminder.settings','Payment Reminders: Administrator configuration','/crm/payment-reminders'),
    ('payment_reminder.export','Payment Reminders: Export scoped reminder reports','/crm/payment-reminders'),

    ('external.access','External Sales: assigned workspace','/crm/external-sales'),
    ('external.create','External Sales: capture orders and opportunities','/crm/external-sales'),
    ('external.view_all','External Sales: assigned-channel team reporting','/crm/external-sales'),
    ('external.export','External Sales: export permitted aggregate reports','/crm/external-sales'),
    ('loyalty.dashboard','Loyalty: View dashboard','/crm/loyalty/dashboard'),
    ('loyalty.members.view','Loyalty: View members','/crm/loyalty/members'),
    ('loyalty.members.manage','Loyalty: Manage memberships and identity','/crm/loyalty/members'),
    ('loyalty.products.manage','Loyalty: Manage loyalty products','/crm/loyalty/products'),
    ('loyalty.exceptions.approve','Loyalty: Approve profitability exceptions','/crm/loyalty/products'),
    ('loyalty.redemptions.view','Loyalty: View redemptions','/crm/loyalty/redemptions'),
    ('loyalty.reports.profit','Loyalty: View profitability reports','/crm/loyalty/reports'),
    ('loyalty.reports.export','Loyalty: Export loyalty reports','/crm/loyalty/reports'),
    ('loyalty.migration.preview','Loyalty: Preview historical migration','/crm/loyalty/migration'),
    ('loyalty.migration.execute','Loyalty: Approve and execute historical migration','/crm/loyalty/migration'),
    ('loyalty.settings.manage','Loyalty: Manage settings','/crm/loyalty/settings'),
    ('loyalty.programme.enable','Loyalty: Enable/disable programme','/crm/loyalty/settings'),

    ('retail.purchases.view','Purchasing: View','/crm/retail/purchases'),
    ('retail.purchases.prepare','Purchasing: Prepare bills and receiving','/crm/retail/purchases'),
    ('retail.purchases.pay','Purchasing: Record supplier payments','/crm/retail/purchases'),
    ('retail.purchases.approve','Purchasing: Approve and configure','/crm/retail/purchases'),
    ('pos.drawer.open','POS: authorized manual drawer opening','/crm/pos'),
    ('pos.view','POS: view','/crm/pos'),
    ('pos.sell','POS: sell','/crm/pos'),
    ('pos.discount','POS: discount','/crm/pos'),
    ('pos.hold','POS: hold','/crm/pos'),
    ('pos.refund','POS: refund','/crm/pos'),
    ('pos.void','POS: void','/crm/pos'),
    ('pos.register_open','POS: register open','/crm/pos'),
    ('pos.register_close','POS: register close','/crm/pos'),
    ('pos.reports','POS: reports','/crm/pos'),
    ('pos.admin','POS: admin','/crm/pos'),
    ('retail.inventory.view','Inventory: View stock and reports','/crm/retail/inventory'),
    ('retail.inventory.prepare','Inventory: Prepare documents and counts','/crm/retail/inventory'),
    ('retail.inventory.manage','Inventory: Manage reorder policies','/crm/retail/inventory'),
    ('retail.barcodes.shopify_sync','Retail: Approve Shopify barcode sync','/crm/retail/barcode-sync'),
    ('retail.products.view','Retail: View products','/crm/retail/products'),
    ('retail.products.audit','Retail: Audit products','/crm/retail/audit'),
    ('retail.products.manage','Retail: Manage categories / exceptions','/crm/retail/barcodes'),
    ('retail.barcodes.assign','Retail: Assign local identifiers','/crm/retail/barcodes'),
    ('retail.barcodes.print','Retail: Print labels','/crm/retail/labels'),
    ('retail.sync.run','Retail: Run read-only sync','/crm/retail/sync'),
    ('retail.sync.view','Retail: View sync history','/crm/retail/sync'),
    ('retail.settings.manage','Retail: Manage label settings','/crm/retail/labels'),
    ('ad_analytics','Ad Analytics','/crm/ad-analytics'),
    ('marketing','Consent Management','/crm/marketing-consent'),
    ('crm','CRM Dashboard','/crm'),('finance','Finance Overview','/dashboard'),
    ('whatsapp','WhatsApp Inbox','/crm/whatsapp'),('quick_messages','Quick Messages','/crm/quick-messages'),
    ('saved_voices','Saved Voices','/crm/saved-voices'),('leads','CRM / Leads','/crm/leads'),
    ('bot','AI Bot Management','/crm/bot-management'),('customers','Customers','/customers'),
    ('intents','Orders / Sales Intents','/crm/orders'),('sales_orders','Sales Orders','/crm/sales-orders'),
    ('fulfillments','Fulfillments','/crm/fulfillments'),('items','Items','/items'),
    ('suppliers','Suppliers','/suppliers'),('journal','Journal','/entries'),
    ('accounts','Chart of Accounts','/accounts'),('trial_balance','Trial Balance','/reports/trial-balance'),
    ('income_statement','Income Statement','/reports/income-statement'),('balance_sheet','Balance Sheet','/reports/balance-sheet'),
    ('capi.permission.record','CAPI: Record actual customer permission decisions','/crm/sales-orders'),
)
KEYS={key for key,_,_ in SECTIONS}


def allowed(user, section):
    if user is None or getattr(user,'is_active',True) is False:return False
    if user.role=='ADMIN':return True
    if isinstance(section,str) and section.startswith('invoice.'):
        return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('capi.'):
        return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('payment_reminder.'):
        return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('external.'):
        return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('loyalty.'):
        return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('pos.'):
        from settings import settings
        return settings.POS_ENABLED and isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if isinstance(section,str) and section.startswith('retail.'):
        from settings import settings
        return settings.RETAIL_ENABLED and (not section.startswith('retail.purchases.') or settings.PURCHASING_ENABLED and settings.INVENTORY_ENABLED) and (not section.startswith('retail.inventory.') or settings.INVENTORY_ENABLED) and isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    if section=='ad_analytics':return isinstance(getattr(user,'section_access',None),list) and section in user.section_access
    grants=getattr(user,'section_access',None)
    if grants is None and section=='quick_messages':return user.role in {'ADMIN','SALES_MANAGER'}
    return grants is None or isinstance(grants,list) and section in grants


def managed_grant(user,section):
    return getattr(user,'section_access',None) is not None and allowed(user,section)


def section_for(path):
    if path=='/crm/invoices' or path.startswith('/crm/invoices/') or path.startswith('/api/crm-invoices/'):
        return 'invoice.view'
    if path=='/crm/payment-reminders' or path.startswith('/api/payment-reminders/'):return 'payment_reminder.view'
    if path=='/crm/external-sales' or path.startswith('/api/external-sales/'):return 'external.access'
    if path=='/crm/courier' or path.startswith('/crm/courier/'):return 'sales_orders'
    if path=='/crm/customer-lifecycle' or path.startswith('/api/customer-lifecycle/'):return 'customers'
    if path.startswith('/crm/sales-pipeline'):return 'whatsapp'
    if path=='/crm/order-entry':return 'sales_orders'
    if path=='/crm/pos' or path.startswith('/crm/pos/'):return 'pos.view'
    if path.startswith('/crm/retail/'):
        page=path.split('/')[3]
        return {'purchases':'retail.purchases.view','inventory':'retail.inventory.view','products':'retail.products.view','barcodes':'retail.products.view','labels':'retail.barcodes.print','audit':'retail.products.audit','sync':'retail.sync.view','barcode-sync':'retail.barcodes.shopify_sync'}.get(page,'retail.products.view')
    if path=='/crm/notifications' or path.startswith('/crm/notifications/'):return 'whatsapp'
    if path=='/crm/ad-flows' or path.startswith('/crm/ad-flows/'):return 'quick_messages'
    if path=='/crm/ad-assignments' or path.startswith('/crm/ad-assignments/'):return 'ad_analytics'
    if path.startswith("/crm/dashboard/"):return "crm"
    if path.startswith('/api/fulfillments/') or (path.startswith('/api/sales-orders/') and '/fulfillments' in path):return 'fulfillments'
    if path=='/api/sales-orders' or path.startswith('/api/sales-orders/'):return 'sales_orders'
    # Longest path wins; /crm does not implicitly grant its child sections.
    for key,_,prefix in sorted(SECTIONS,key=lambda row:len(row[2]),reverse=True):
        if path==prefix or path.startswith(prefix+'/'):
            if key=='crm' and path!='/crm':return None
            return key
    return None


def enforce(user,path):
    if getattr(user,'section_access',None) is None or user.role=='ADMIN':return
    if path in {'/','/staff-home','/logout'}:return
    if path=='/crm/invoices' or path.startswith('/crm/invoices/') or path.startswith('/api/crm-invoices/'):
        if not any(allowed(user,'invoice.'+key) for key in ['view','generate','download','send','revise','settings','bank']):raise HTTPException(403,'Invoice access has not been granted')
        return
    if path.startswith('/api/customer-registration/'):
        if not any(allowed(user,k) for k in ('sales_orders','pos.sell','customers')):raise HTTPException(403,'Customer operational access required')
        return  # Registration router enforces the selected channel's action permissions.
    if path.startswith('/crm/retail/'):
        if not any(allowed(user,key) for key in KEYS if key.startswith('retail.')):raise HTTPException(403,'Retail access has not been granted')
        return  # Every retail endpoint enforces its granular permission.
    if path=='/crm/loyalty' or path.startswith('/crm/loyalty/'):
        if not any(allowed(user,key) for key in KEYS if key.startswith('loyalty.')):raise HTTPException(403,'Loyalty access has not been granted')
        return  # Every loyalty endpoint checks its granular permission.
    if allowed(user,'external.access') and __import__('re').match(r'^/(?:crm|api)/sales-orders/\d+(?:/|$)',path):return  # Shared require_user applies exact attributed-order ownership below.
    section=section_for(path)
    if section is None or not allowed(user,section):raise HTTPException(403,'Your administrator has not granted access to this section')
    extra=('quick_messages' if path=='/crm/whatsapp/api/quick-messages' else
           'saved_voices' if '/send-saved-voice' in path or '/saved-voice-sends/' in path else None)
    if extra and not allowed(user,extra):raise HTTPException(403,'Your administrator has not granted access to '+extra.replace('_',' '))
    user._access_section=section  # Request-local ORM object; never a persisted role change.


def landing(user):
    if user.role=='ADMIN' or getattr(user,'section_access',None) is None:return '/dashboard'
    from settings import settings
    for key,_,path in sorted(SECTIONS,key=lambda row:row[0].startswith('retail.')):
        if key.startswith('capi.'):continue
        if key.startswith('pos.') and key!='pos.view':continue
        if key.startswith('retail.') and key not in {'retail.purchases.view','retail.inventory.view','retail.products.view','retail.products.audit','retail.barcodes.print','retail.sync.view'}:continue
        if key.startswith('external.') and not settings.EXTERNAL_SALES_ENABLED:continue
        if key=='sales_orders' and not settings.SALES_ORDERS_ENABLED:continue
        if key=='fulfillments' and not settings.SALES_FULFILLMENT_ENABLED:continue
        if allowed(user,key):return path
    return '/staff-home'


def login_destination(user,next_url):
    if user.role=='ADMIN' or getattr(user,'section_access',None) is None:return next_url
    section=section_for(next_url.split('?',1)[0])
    for key,_,path in sorted(SECTIONS,key=lambda row:row[0].startswith('retail.')):
        if key==section and allowed(user,key):return path
    return landing(user)


def manager_grant(user):
    section=getattr(user,'_access_section',None)
    return section in {'quick_messages','saved_voices','bot'} and managed_grant(user,section)


def sales_permissions(user,legacy):
    if user.role=='ADMIN' or getattr(user,'section_access',None) is None:return set(legacy.get(user.role or 'STAFF',set()))
    permissions=set()
    if managed_grant(user,'sales_orders'):
        permissions|=(set(legacy.get(user.role or 'STAFF',set()))-{'fulfill_operate','fulfill_admin'})|{'create','edit','transition','record_payment_claim','dispatch'}
    if managed_grant(user,'fulfillments'):permissions.add('fulfill_operate')
    return permissions
