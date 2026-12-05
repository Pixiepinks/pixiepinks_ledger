"""Explicit, authorized GET-only account diagnostic; never sends conversion events."""
import argparse,json
from meta_ads_client import Client,AdsError

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--verify-ads-read',action='store_true');parser.add_argument('--verify-capi-read',action='store_true');args=parser.parse_args()
    if args.verify_capi_read:
        import sys
        from scripts.verify_meta_capi_readonly import main as verify
        previous=sys.argv;sys.argv=[sys.argv[0],'--verify-capi-read']
        try:verify()
        finally:sys.argv=previous
        return
    if not args.verify_ads_read:
        print(json.dumps({'status':'NO_EXTERNAL_REQUEST_AUTHORIZED','external_api_requests':0,'database_write_count':0}));return
    client=None
    try:
        client=Client();data=client.verify()
        print(json.dumps({'status':'ADS_READ_VERIFIED','account':data,'external_api_requests':client.diagnostics['api_requests'],'database_write_count':0,'dataset_waba_verified':False,'conversion_live_ready':False}))
    except AdsError as error:print(json.dumps({'status':'FAILED','code':error.code,'database_write_count':0}))
    finally:
        if client:client.close()
if __name__=='__main__':main()
