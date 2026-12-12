"""Durable local preparation and guarded delivery. No provider IO in business transactions."""
from datetime import datetime,timedelta
import secrets
from sqlalchemy import or_
from meta_intelligence_models import MetaPurchaseIntent as Intent,MetaConversionAttempt as Attempt
from meta_intelligence_service import eligibility,ready
from models import SalesOrder
from settings import settings
import meta_conversions_client as client

# WhatsApp-specific replay guarantees remain unverified. Never schedule an
# automatic replay after a provider submission, even for transient/rate errors.
RETRYABLE=set()
def enabled():return settings.META_AD_ATTRIBUTION_ENABLED and settings.META_CONVERSIONS_API_ENABLED and settings.META_CONVERSIONS_AUTO_PURCHASE_ENABLED

def verified_configuration(db,snapshot):
    import meta_phase2_service as phase2
    state=phase2.readiness(db)
    config=phase2.config(db)
    order=db.get(SalesOrder,snapshot['order_id'])
    from meta_capi_readiness import preflight
    return bool(state['prerequisites_ready'] and config.get('waba_id')==snapshot['waba_id'] and config.get('phone_id')==snapshot['phone_id'] and order and preflight(db,order.id)['eligible_for_preflight'])

def tick(sessions,sender=None):
    if not enabled():return False
    with sessions() as db:
        if not ready(db):return False
        stale=db.query(Intent).filter(Intent.status=='PROCESSING',Intent.processing_at<datetime.utcnow()-timedelta(minutes=10)).with_for_update(skip_locked=True).first()
        if stale:
            stale.status='REQUIRES_RECONCILIATION';stale.reason='PROCESS_CRASH_UNCERTAIN';db.add(Attempt(intent_id=stale.id,number=stale.attempts,outcome=stale.status,code=stale.reason));db.commit();return True
        import meta_prospective_authorization as prospective
        prospective_mode=bool(settings.META_CONVERSIONS_PROSPECTIVE_SEND_ENABLED)
        rollout=None
        statuses=['PENDING','FAILED_RETRYABLE']
        candidates=db.query(Intent.id)
        if settings.META_CONVERSIONS_LIVE_SEND_ENABLED:
            statuses.append('BLOCKED_CONFIGURATION')
            candidates=candidates.filter(or_(Intent.status!='BLOCKED_CONFIGURATION',Intent.attempts==0))
            if prospective_mode:
                rollout=prospective.state(db)
                if not rollout['rollout_enabled']:return False
                start=datetime.fromisoformat(rollout['starts_at'])
                candidates=candidates.join(SalesOrder,SalesOrder.id==Intent.order_id).filter(SalesOrder.id>rollout['order_watermark'],SalesOrder.created_at>=start,Intent.created_at>=start,Intent.event_time>=start)
            else:
                scope=client.activation_scope()
                if not scope['valid']:return False
                candidates=candidates.filter(Intent.order_id==scope['approved_order_id'])
        ordering=[Intent.next_at.asc().nullsfirst(),Intent.created_at] if prospective_mode and settings.META_CONVERSIONS_LIVE_SEND_ENABLED else [Intent.created_at]
        candidate=candidates.filter(Intent.status.in_(statuses),or_(Intent.next_at.is_(None),Intent.next_at<=datetime.utcnow())).order_by(*ordering).first()
        if not candidate:return False
        # Commercial order -> outbox is the same order as payment transition hooks.
        oid=db.query(Intent.order_id).filter_by(id=candidate[0]).scalar()
        order=db.query(SalesOrder).filter_by(id=oid).with_for_update(skip_locked=True).first()
        if not order:return False
        row=db.query(Intent).filter_by(id=candidate[0]).with_for_update(skip_locked=True).first()
        if not row or row.status not in statuses:return False
        if row.attempts:
            row.status='REQUIRES_RECONCILIATION';row.reason='PRIOR_SUBMISSION_REPLAY_UNVERIFIED';row.next_at=None
            db.commit();return True
        snapshot,error=eligibility(db,order)
        if error:
            row.status='BLOCKED_DUPLICATE_RISK' if error=='CROSS_CHANNEL_DUPLICATE_RISK' else 'BLOCKED_MISSING_ATTRIBUTION' if error=='MISSING_ATTRIBUTION' else 'SUPPRESSED'
            row.reason=error;db.commit();return True
        original=row.snapshot or {}
        financial_keys=['order_id','reference','currency','value']
        if any(key not in original for key in financial_keys) or any(original[key]!=snapshot[key] for key in financial_keys):
            row.status='REQUIRES_RECONCILIATION' if row.attempts else 'SUPPRESSED'
            row.reason='ORIGINAL_FINANCIAL_SNAPSHOT_CHANGED_OR_UNAVAILABLE'
            db.commit();return True
        if not (settings.META_CONVERSIONS_LIVE_SEND_ENABLED and client.DOCUMENTATION_VERIFIED and client.SUBMISSION_WINDOW_SECONDS and verified_configuration(db,snapshot)):
            row.status='BLOCKED_CONFIGURATION';row.reason='LIVE_GATE_OR_OFFICIAL_CONTRACT_UNVERIFIED';row.snapshot=snapshot
            # Local readiness rechecks are not provider retries: only untouched
            # prospective intents are deferred, so one missing consent cannot
            # monopolize the queue ahead of other newly eligible purchases.
            if prospective_mode and not row.attempts:row.next_at=datetime.utcnow()+timedelta(minutes=1)
            db.commit();return True
        if datetime.utcnow()-row.event_time>timedelta(seconds=client.SUBMISSION_WINDOW_SECONDS):row.status='EXPIRED';row.reason='SUBMISSION_WINDOW_EXPIRED';db.commit();return True
        if row.event_time>datetime.utcnow():row.status='FAILED_PERMANENT';row.reason='FUTURE_PURCHASE_EVENT';db.commit();return True
        if row.attempts>=5:row.status='FAILED_PERMANENT';row.reason='RETRY_LIMIT';db.commit();return True
        if row.attempts and row.snapshot and row.snapshot!=snapshot:
            row.status='REQUIRES_RECONCILIATION';row.reason='FROZEN_PURCHASE_CHANGED';db.commit();return True
        row.snapshot=snapshot;row.status='PROCESSING';row.processing_at=datetime.utcnow();row.attempts+=1
        eid=row.id;attempt=row.attempts
        # Claim is committed before IO. A kill-switch change still prevents sending.
        import meta_phase2_service
        current_config=meta_phase2_service.config(db)
        from meta_dual_reporting import state as dual_state
        dual_review=dual_state(db,order)
        claim=(row.id,row.attempts,row.processing_at.isoformat())
        from meta_capi_verification import binding as integration_binding
        claimed_integration=integration_binding(current_config)
        db.commit()
        def revalidate():
            with sessions() as current:
                from meta_capi_readiness import preflight
                from meta_phase2_service import config
                if integration_binding(config(current))!=claimed_integration:return False
                fresh=preflight(current,snapshot['order_id'],claim=claim)
                if dual_review['commercial_acceptance_verified']:
                    risk=fresh['ownership']['dual_reporting']
                    if not risk['commercial_acceptance_verified'] or risk['evidence_id']!=dual_review['evidence_id']:return False
                return fresh['eligible_for_preflight'] and (prospective.allows(current,current.get(SalesOrder,snapshot['order_id']),evidence_id=rollout['evidence_id']) if prospective_mode else client.activation_allows(snapshot['order_id']))
        response_details=None
        if not settings.META_CONVERSIONS_LIVE_SEND_ENABLED:
            outcome='REQUIRES_RECONCILIATION';code='KILL_SWITCH_AFTER_CLAIM'
        elif not (revalidate() if prospective_mode else client.activation_allows(snapshot['order_id'])):
            outcome='REQUIRES_RECONCILIATION';code='ACTIVATION_CHANGED_AFTER_CLAIM'
        else:
            try:
                result=('AUTHORIZATION_CHANGED' if dual_review['commercial_acceptance_verified'] and not revalidate() else sender(row,snapshot)) if sender else client.send(row,snapshot,configuration=current_config,authorization_check=revalidate,prospective=prospective_mode)
                if isinstance(result,client.Outcome):response_details=result;result=result.code
                code=result if result in {'ACCEPTED','RATE_LIMIT','REJECTED_TEMPORARY','TOKEN_EXPIRED','PERMISSION_DENIED','INVALID_PAYLOAD','AUTHORIZATION_CHANGED'} else 'UNCERTAIN'
            except Exception:code='UNCERTAIN'
            outcome='ACCEPTED_BY_API' if code=='ACCEPTED' else 'FAILED_RETRYABLE' if code in RETRYABLE else 'BLOCKED_CONFIGURATION' if code in {'TOKEN_EXPIRED','PERMISSION_DENIED'} else 'FAILED_PERMANENT' if code=='INVALID_PAYLOAD' else 'REQUIRES_RECONCILIATION'
    with sessions() as db:
        row=db.query(Intent).filter_by(id=eid).with_for_update().one()
        if row.status!='PROCESSING' or row.attempts!=attempt:return False
        row.status=outcome;row.reason=code
        row.next_at=datetime.utcnow()+timedelta(seconds=min(3600,30*2**attempt)+secrets.randbelow(30)) if outcome=='FAILED_RETRYABLE' else None
        db.add(Attempt(intent_id=eid,number=attempt,outcome=outcome,code=code))
        if code in {'TOKEN_EXPIRED','PERMISSION_DENIED'}:
            from meta_phase2_models import MetaReadinessEvidence
            import meta_capi_verification
            db.add(MetaReadinessEvidence(kind='CREDENTIAL_REJECTED',binding=meta_capi_verification.binding(current_config),data={'code':code}))
        import meta_phase2_service
        if meta_phase2_service.ready(db):
            from meta_phase2_models import MetaCapiReceipt
            db.add(MetaCapiReceipt(intent_id=eid,attempt=attempt,outcome=code,trace_id=response_details.trace_id if response_details else None,http_status=response_details.http_status if response_details else None,provider_code=response_details.provider_code if response_details else None,context={'dataset_id':current_config.get('dataset_id'),'waba_id':snapshot.get('waba_id'),'graph_version':settings.META_CONVERSIONS_GRAPH_API_VERSION,'mode':'LIVE','transport_attempted':response_details.request_attempted if response_details else False if code in {'ACTIVATION_CHANGED_AFTER_CLAIM','KILL_SWITCH_AFTER_CLAIM','AUTHORIZATION_CHANGED'} else None,'reporting_classification':dual_review['classification'] if dual_review['commercial_acceptance_verified'] else 'ORDINARY_OWNERSHIP_REVIEW','dual_reporting_evidence_id':dual_review['evidence_id'] if dual_review['commercial_acceptance_verified'] else None,'exclusive_ownership_claimed':False if dual_review['commercial_acceptance_verified'] else None,'potential_cross_dataset_duplicate':dual_review['commercial_acceptance_verified'],'prospective_authorization_id':rollout['evidence_id'] if prospective_mode else None}))
        db.commit()
    return True
