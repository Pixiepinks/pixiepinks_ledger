"""Counts/readiness only: PostgreSQL READ ONLY, no external API or private output."""
import json,sys
from sqlalchemy import text,inspect,func
from database import SessionLocal
from settings import settings
from bicycle_shopping_models import BicycleShoppingSession as Cart,BicycleShoppingMessage as Send,BicyclePreferenceReceipt as Receipt
from models import CustomerQuestionRun as Run,CustomerQuestionFlow as Flow
from bicycle_shopping import FLAGS,enrollment_eligibility,FAILURE_STAGES,FAILURE_REASONS


def report(db):
    tables={t.__tablename__:inspect(db.connection()).has_table(t.__tablename__) for t in [Cart,Send,Receipt]}
    out={'schema_ready':all(tables.values()),'tables':tables,'flags':{flag:bool(getattr(settings,flag)) for flag in FLAGS.values()},'recipient_separation_ready':bool(settings.BICYCLE_FLOW_RECIPIENT_SEPARATION_ENABLED),'quote_validation_ready':bool(settings.BICYCLE_FLOW_VALIDATION_ENABLED),'database_write_count':0,'external_api_request_count':0}
    out['direct_selection']={'enabled':bool(settings.BICYCLE_FLOW_DIRECT_SELECTION_ENABLED),'new_cart_sessions_only':True}
    out['carousel']={'enabled':bool(settings.BICYCLE_FLOW_CAROUSEL_ENABLED),'new_cart_sessions_only':True}
    out['smart_reply_recovery']={'enabled':bool(settings.BICYCLE_FLOW_SMART_REPLY_RECOVERY_ENABLED),'notice_only_during_active_checkout':True}
    out['staff_cart_summary']={'enabled':bool(settings.BICYCLE_FLOW_STAFF_CART_SUMMARY_ENABLED),'explicit_staff_action_only':True}
    # Library definitions only: never expose question text, options or identities.
    flows=[]
    for flow in db.query(Flow).filter_by(archived=False).order_by(Flow.id):
        check=enrollment_eligibility(flow.definition)
        flows.append({'flow_id':flow.id,**check,'enrollment_enabled':check['eligible'] and any(out['flags'].values())})
    out['enrollment']={'new_runs_only':True,'flows':flows,'eligible_flows':sum(x['eligible'] for x in flows),'flags_enabled':any(out['flags'].values())}
    if out['schema_ready']:
        out.update(carts=db.query(Cart).count(),preference_receipts=db.query(Receipt).count(),
            send_states={state:n for state,n in db.query(Send.state,func.count()).group_by(Send.state)},
            orphaned_carts=db.query(Cart).outerjoin(Run,Run.id==Cart.run_id).filter((Run.id.is_(None)) | (Run.conversation_id!=Cart.conversation_id)).count())
        categories={};unclassified=0
        for state,data in db.query(Send.state,Send.data).filter(Send.state.in_(['SKIPPED','FAILED','UNCERTAIN'])):
            failure=data.get('failure',{})
            stage=failure.get('stage');reason=failure.get('reason')
            if stage not in FAILURE_STAGES or reason not in FAILURE_REASONS:unclassified+=1;continue
            key=state+':'+stage+':'+reason;categories[key]=categories.get(key,0)+1
        out.update(dispatch_failure_categories=categories,unclassified_dispatch_failures=unclassified)
        modes={};lines=0;quantity=0;groups=0;halted=0;deferred=0
        for (d,) in db.query(Cart.data):
            modes[d.get('mode','UNKNOWN')]=modes.get(d.get('mode','UNKNOWN'),0)+1
            lines+=len(d.get('lines',[]));quantity+=sum(l['quantity'] for l in d.get('lines',[]));groups+=len(d.get('groups',{}));halted+=bool(d.get('halted'));deferred+=bool(d.get('deferred_correction'))
        out.update(cart_modes=modes,cart_lines=lines,bicycle_quantities=quantity,recommendation_groups=groups,halted_carts=halted,deferred_corrections=deferred)
    return out


def main():
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise RuntimeError('PostgreSQL required')
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'));db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='30s'"))
        out={'status':'READ_ONLY_CHECK_COMPLETE','transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on','migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),**report(db)}
        print(json.dumps(out,indent=2));db.rollback()

if __name__=='__main__':
    try:main()
    except Exception:print(json.dumps({'status':'READ_ONLY_CHECK_UNAVAILABLE','database_write_count':0,'external_api_request_count':0}));sys.exit(1)
