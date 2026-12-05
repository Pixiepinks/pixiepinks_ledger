"""Reuse existing durable Marketing sync; no new independent campaign writer."""
import time
from settings import settings
_last_ads_check=0

def tick(sessions):
    global _last_ads_check
    import meta_operations
    try:meta_operations.scheduled_tick(sessions)
    except Exception:
        import logging
        logging.getLogger(__name__).error('Scheduled CAPI verification unavailable; inspect local health and evidence')
    import meta_fx_sync
    try:meta_fx_sync.scheduled_tick(sessions)
    except Exception:
        import logging
        logging.getLogger(__name__).error('FX synchronization unavailable; inspect sanitized source history')
    import meta_conversions_worker
    meta_conversions_worker.tick(sessions)
    if not (settings.META_MARKETING_API_ENABLED and settings.META_AD_INSIGHTS_SYNC_ENABLED):return
    if time.monotonic()-_last_ads_check<300:return
    _last_ads_check=time.monotonic()
    from meta_ads_worker import tick as sync
    sync(sessions)  # existing account lock, old sync gate, daily lease/cache/backoff


def worker(sessions,stop):
    import logging
    while not stop.is_set():
        try:tick(sessions)
        except Exception:logging.getLogger(__name__).error('Meta local outbox unavailable; inspect sanitized event history')
        stop.wait(3)
