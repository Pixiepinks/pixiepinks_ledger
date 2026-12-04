"""Provisional Business Messaging contract. Live IO is blocked pending official review."""
# Not an environment setting: changing this requires a reviewed code change with
# current official documentation, supported windows and contract tests.
DOCUMENTATION_VERIFIED=False
SUBMISSION_WINDOW_SECONDS=None

def payload(intent,snapshot,*,masked=False):
    return {'data':[{'event_name':'Purchase','event_time':int(intent.event_time.replace(tzinfo=__import__('datetime').timezone.utc).timestamp()),
        'event_id':intent.id,'action_source':'business_messaging','messaging_channel':'whatsapp',
        'user_data':{'whatsapp_business_account_id':snapshot['waba_id'],'ctwa_clid':'[masked]' if masked else snapshot['ctwa_clid']},
        'custom_data':{'currency':snapshot['currency'],'value':snapshot['value']}}],
        '_contract_status':'PROVISIONAL_NOT_FOR_SUBMISSION'}

def send(intent,snapshot):
    # No token is loaded, URL constructed or transport opened until verified.
    raise RuntimeError('OFFICIAL_BUSINESS_MESSAGING_CONTRACT_NOT_VERIFIED')
