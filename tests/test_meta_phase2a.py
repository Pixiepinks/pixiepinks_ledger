"""Synthetic GET-only contract regressions; never production event submissions."""
import json
from datetime import datetime,timedelta
import httpx,pytest
from test_meta_phase2 import configured,system,reminder,inbox,CONFIG,read_transport
import meta_capi_verification as v


def transport(status=400,code=100,stage='metadata',body=None):
    base=read_transport()
    def handler(r):
        target=r.url.path.endswith('/300') if stage=='metadata' else r.url.path.endswith('/'+stage)
        if target:return httpx.Response(status,json=body if body is not None else {'error':{'code':code,'error_subcode':33,'fbtrace_id':'safe_trace','message':'DO_NOT_EXPOSE_RAW_PROVIDER_MESSAGE'}})
        return base.handle_request(r)
    return httpx.MockTransport(handler)


def test_optional_metadata_missing_permission_preserves_three_required_checks(configured):
    artifact=v.verify(CONFIG,transport=transport());e=artifact['evidence']
    assert v.valid_artifact(artifact,CONFIG)
    assert e['token_permissions_verified'] and e['waba_access_verified'] and e['dataset_waba_verified'] and e['phone_verified']
    assert not e['dataset_access_verified'] and e['direct_dataset_metadata_status']=='UNAVAILABLE'
    assert e['purchase_submission_authorization']=='UNTESTED' and e['purchase_api_acceptance']=='UNVERIFIED'
    assert len(e['stages'])==e['external_api_requests']==4 and e['database_write_count']==0
    assert all(s['success'] and s['mandatory'] for s in e['stages'][:3])
    assert e['stages'][-1]=={'stage':'direct_dataset_metadata','mandatory':False,'http_status':400,'success':False,'meta_error_code':100,'meta_error_subcode':33,'trace_id':'safe_trace','classification':'DIRECT_DATASET_METADATA_UNAVAILABLE'}
    assert 'DO_NOT_EXPOSE' not in json.dumps(artifact)
    artifact['evidence']['phone_verified']=False
    assert not v.valid_artifact(artifact,CONFIG)


@pytest.mark.parametrize('status,code,stage',[(400,100,'dataset'),(400,190,'metadata'),(403,200,'metadata'),(500,100,'metadata'),(429,4,'metadata'),(400,10,'permissions')])
def test_only_optional_metadata_100_is_tolerated(configured,status,code,stage):
    with pytest.raises(v.VerificationError) as caught:v.verify(CONFIG,transport=transport(status,code,stage))
    error=caught.value
    assert error.stages and not error.stages[-1]['success']
    assert error.stages[-1]['http_status']==status and error.stages[-1]['meta_error_code']==code
    assert 'DO_NOT_EXPOSE' not in str(error)+json.dumps(error.stages)


def test_new_evidence_requires_fresh_schema_and_retains_expiry_binding(configured):
    artifact=v.verify(CONFIG,transport=transport())
    assert not v.valid_artifact(artifact,CONFIG,now=datetime.utcnow()+timedelta(hours=25))
    assert not v.valid_artifact(artifact,{**CONFIG,'phone_id':'999'})
    del artifact['evidence']['schema_version'];artifact['signature']=v.sign(artifact['evidence'])
    assert not v.valid_artifact(artifact,CONFIG)


def test_optional_success_requires_exact_dataset(configured):
    e=v.verify(CONFIG,transport=read_transport())['evidence'];assert e['dataset_access_verified']
    with pytest.raises(v.VerificationError,match='DATASET_ACCESS_MISMATCH'):
        v.verify(CONFIG,transport=transport(200,body={'id':'999'}))


def test_raw_credentials_in_trace_are_redacted(configured):
    from settings import settings
    e=v.verify(CONFIG,transport=transport(body={'error':{'code':100,'fbtrace_id':settings.META_CONVERSIONS_ACCESS_TOKEN}}))['evidence']
    assert e['stages'][-1]['trace_id'] is None
