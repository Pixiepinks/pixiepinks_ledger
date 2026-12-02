"""No startup, mutations, uploads or messages. --verify-meta makes read-only Meta GETs."""
import argparse,json
from sqlalchemy import text,func
from database import SessionLocal
from settings import settings
from courier_models import CourierSlip as Slip,CourierSend as Send,CourierImage as Image,CourierPolicy as Policy
import courier_meta as meta

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--verify-meta',action='store_true');args=parser.parse_args()
    with SessionLocal() as db:
        if db.bind.dialect.name!='postgresql':raise ValueError('Disposable/production PostgreSQL read-only connection required')
        db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text("SET LOCAL statement_timeout='15s'"))
        p=db.get(Policy,1);config=meta.effective_config(p.data if p else {})
        out={'status':'READ_ONLY_CHECK_COMPLETE','mode':'READ_ONLY','transaction_read_only':db.execute(text('SHOW transaction_read_only')).scalar()=='on','migration':db.execute(text('SELECT version_num FROM alembic_version')).scalar(),'flags':{k:getattr(settings,k) for k in ['COURIER_DISPATCH_ENABLED','COURIER_WHATSAPP_SEND_ENABLED','COURIER_SHOPIFY_TRACKING_SYNC_ENABLED']},'configured':{'signature_secret':bool(settings.META_APP_SECRET),'token':bool(settings.META_WHATSAPP_ACCESS_TOKEN),'phone_number_id':bool(settings.META_WHATSAPP_PHONE_NUMBER_ID),'waba':bool(config['waba_id']),'care_phone':bool(config['care_phone'])},'template_name':meta.NAME,'template_id':meta.TEMPLATE_ID,'language':meta.LANGUAGE,'slips':db.query(Slip).count(),'notifications':dict(db.query(Send.status,func.count()).group_by(Send.status)),'private_image_bytes':db.query(func.coalesce(func.sum(func.length(Image.raw)),0)).scalar(),'stored_verification':meta.current_verification(config,p.verification if p else {}),'stored_verification_requires_refresh':bool(p and p.verification and not meta.current_verification(config,p.verification)),'messages_sent':0,'shopify_mutations':0,'database_mutations':False,'live_preflight':'NOT_REQUESTED'}
        if args.verify_meta:
            try:out['live_preflight']=meta.verify(config)
            except Exception as e:out['live_preflight']={'verified':False,'reason':getattr(e,'detail','Read-only Meta verification unavailable'),'sending':'BLOCKED'}
        db.rollback();print(json.dumps(out,default=str,indent=2))
if __name__=='__main__':
    try:main()
    except Exception:print(json.dumps({'mode':'READ_ONLY','status':'UNAVAILABLE','database_mutations':False,'messages_sent':0,'shopify_mutations':0}));raise SystemExit(1)
