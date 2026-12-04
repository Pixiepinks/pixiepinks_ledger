# Official API evidence and activation limitations

Attempted 2026-12-04 (proxy denied, no page content available):

* https://developers.facebook.com/docs/marketing-api/conversions-api/business-messaging/
* https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/components/
* https://developers.facebook.com/docs/marketing-api/insights/parameters/
* https://www.facebook.com/legal/technology_terms

Existing implementation uses configured META_GRAPH_API_VERSION for WhatsApp and META_ADS_GRAPH_VERSION for GET-only Ads metrics. Do not change either automatically. Existing referrals provide ctwa_clid unchanged. Local 30-day attribution is a CRM reporting heuristic, not a verified Meta conversion acceptance/submission window.

Until current official documentation can be reviewed, live conversion submission must remain code-blocked, even if all environment flags are enabled. Preview payload is explicitly provisional. Before release for live sending, verify Purchase/action_source/messaging_channel/user_data naming and dataset endpoint, WABA/phone ownership, token permission scope, eligible event timestamps/submission window, response semantics, deduplication boundaries, supported Test Events flow and Business Tools Terms. Record exact documentation version/date and tests in a follow-up review. Events Manager acceptance/attribution and purchase optimization eligibility require separate administrator evidence; API acceptance alone is not attribution.
