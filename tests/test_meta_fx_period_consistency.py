from datetime import timedelta
from decimal import Decimal
import pytest
from test_meta_ad_payments import ledger, configured, system, reminder, inbox, default, Daily, R, s, report


def activity_without_period_spend(db):
    # Historical association remains visible when its cached spending is outside
    # a narrower report. It is not a NULL spend observation within that period.
    for referral in db.query(R):referral.source_id='99'
    d=s.today()-timedelta(days=10)
    db.add(Daily(account_id='act_123',level='ad',entity_id='99',ad_id='99',campaign_id='12',ad_name='SYNTHETIC prior-period ad',campaign_name='SYNTHETIC prior campaign',report_date=d,currency='USD',spend=Decimal('50'),source_start=d,source_stop=d,synced_at=s.datetime.utcnow()))
    default(db);db.commit()


def test_narrow_period_kpis_equal_resolved_cost_basis_despite_activity_only_ad(ledger):
    with ledger.sessions() as db:
        activity_without_period_spend(db)
        wide=report.report(db,str(s.today()-timedelta(days=29)),str(s.today()))
        narrow=report.report(db,str(s.today()-timedelta(days=1)),str(s.today()))
        assert Decimal(wide['kpis']['spend'])==Decimal('87500')
        assert Decimal(narrow['cost_basis']['estimated_lkr'])==Decimal('70000')
        assert Decimal(narrow['kpis']['spend'])==Decimal('70000')
        assert Decimal(narrow['kpis']['blended_historical_roas'])==(Decimal('1000')/Decimal('70000')).quantize(Decimal('.01'))
        assert narrow['fx']['missing_dates']==[]
        assert wide['kpis']['historical_roas']=='0.06'
        assert narrow['kpis']['historical_roas'] is None and narrow['kpis']['historical_cpl'] is None
        assert Decimal(narrow['kpis']['cost_per_attributed_order'])==Decimal('70000')

@pytest.mark.parametrize('start,end',[(0,0),(-1,-1),(-6,0),(-13,0),(-29,0),(-10,-1),(-1,0)])
def test_intervals_single_and_custom_use_same_resolved_facts(ledger,start,end):
    with ledger.sessions() as db:
        activity_without_period_spend(db)
        default(db,'330',s.today());db.commit()
        a=s.today()+timedelta(days=start);b=s.today()+timedelta(days=end)
        r=report.report(db,str(a),str(b));facts=s.facts(db,'act_123',a,b)
        expected=sum((f.spend*(Decimal('330') if f.report_date==s.today() else Decimal('350')) for f in facts),Decimal(0))
        assert Decimal(r['kpis']['spend'])==expected
        assert r['kpis']['spend']==r['cost_basis']['total_lkr']
        assert Decimal(r['cost_basis']['estimated_lkr'])==expected and r['cost_basis']['actual_lkr']=='0'
        assert r['fx']['missing_dates']==[]
        assert sum(Decimal(d['spend']) for d in r['daily'] if d['spend'] is not None)==expected
        workspace=s.workspace(db,str(a),str(b));assert Decimal(workspace['kpis']['estimated_lkr'])==expected
        for level in ['ad','campaign','adset']:
            grouped=report.report(db,str(a),str(b),level=level)
            assert Decimal(grouped['kpis']['spend'])==expected
            assert sum(Decimal(v['spend']) for v in grouped['rows'] if v['spend'] is not None)==expected

@pytest.mark.parametrize('condition',['missing_fx','null_spend','unsupported_currency','no_facts','zero','zero_orders'])
def test_unknown_is_not_zero_and_activity_rows_do_not_mask_missing_observations(ledger,condition):
    from test_meta_ad_payments import O
    with ledger.sessions() as db:
        activity_without_period_spend(db)
        if condition=='missing_fx':
            from settings import settings
            # Avoid editing immutable approved policy records even in this fixture.
            from unittest.mock import patch
            with patch.object(settings,'META_DEFAULT_FX_FALLBACK_ENABLED',False):r=report.report(db)
        else:
            fs=db.query(Daily).filter(Daily.ad_id=='33').all()
            if condition=='null_spend':fs[0].spend=None
            if condition=='unsupported_currency':fs[0].currency='EUR'
            if condition=='no_facts':db.query(Daily).delete()
            if condition=='zero':
                for f in db.query(Daily):f.spend=0
            if condition=='zero_orders':
                for o in db.query(O):o.payment_status='UNPAID'
            db.commit();r=report.report(db)
        if condition in {'missing_fx','null_spend','unsupported_currency','no_facts'}:
            assert r['kpis']['spend'] is None and r['cost_basis']['total_lkr'] is None
            assert r['kpis']['blended_historical_roas'] is None and r['kpis']['cost_per_attributed_order'] is None
        elif condition=='zero':
            assert Decimal(r['kpis']['spend'])==0 and r['kpis']['blended_historical_roas'] is None
        else:assert r['kpis']['cost_per_attributed_order'] is None

@pytest.mark.parametrize('filters',[{'ad':'33'},{'campaign':'11'},{'channel':'UNKNOWN'},{'tracking':'untracked'},{'q':'SYNTHETIC 33'},{'channel':'WEBSITE'},{'ad':'99'}])
def test_cross_tab_filter_and_csv_costs_share_selected_fact_scope(ledger,filters):
    import csv,io
    with ledger.sessions() as db:
        activity_without_period_spend(db)
        params={'date_from':str(s.today()-timedelta(days=1)),'date_to':str(s.today()),**filters}
        r=report.report(db,params['date_from'],params['date_to'],**filters)
    client=ledger.client
    response=client.get('/api/meta-intelligence/unified-report',params=params);assert response.status_code==200,response.text
    assert response.json()['kpis']['spend']==r['kpis']['spend']
    attr=client.get('/api/meta-intelligence/sales-attribution',params=params);assert attr.status_code==200,attr.text
    assert attr.json()['reporting_costs']['total_lkr']==r['kpis']['spend']
    export=client.get('/api/meta-intelligence/unified-export',params=params);assert export.status_code==200
    rows=list(csv.DictReader(io.StringIO(export.text.split('\n',1)[1])))
    known=[Decimal(row['spend']) for row in rows if row['spend']]
    if r['kpis']['spend'] is not None:assert sum(known,Decimal(0))==Decimal(r['kpis']['spend'])
    else:assert not known


def test_partial_actual_costs_not_duplicated_when_activity_only_row_is_present(ledger):
    from test_meta_ad_payments import approve,allocate,payment,user
    with ledger.sessions() as db:
        activity_without_period_spend(db);p=approve(db,s.create(db,user(db),payment()));allocate(db,p);db.commit()
        a=str(s.today()-timedelta(days=1));b=str(s.today())
        r=report.report(db,a,b)
        assert Decimal(r['kpis']['spend'])==Decimal('67850')
        assert Decimal(r['cost_basis']['actual_lkr'])==Decimal('32850')
        assert Decimal(r['cost_basis']['estimated_lkr'])==Decimal('35000')
        assert sum(Decimal(v['actual_spend_lkr']) for v in r['rows'])==Decimal('32850')


def test_strict_api_scope_does_not_require_spend_on_activity_only_api_ad(ledger):
    from meta_phase2_models import MetaAdDestination
    from test_meta_ad_payments import user
    with ledger.sessions() as db:
        activity_without_period_spend(db)
        for aid in ['33','99']:db.add(MetaAdDestination(account_id='act_123',ad_id=aid,channel='WHATSAPP_API',version=1,reason='SYNTHETIC reviewed destination',actor_id=user(db).id))
        db.commit();r=report.report(db,str(s.today()-timedelta(days=1)),str(s.today()))
        assert Decimal(r['kpis']['tracked_spend_lkr'])==Decimal('49086.38')
        assert Decimal(r['kpis']['spend'])==Decimal('70000')
        assert r['kpis']['roas']=='0.00' and r['kpis']['cost_per_inquiry'] is None
        assert r['kpis']['cost_per_qualified_opportunity'] is None
