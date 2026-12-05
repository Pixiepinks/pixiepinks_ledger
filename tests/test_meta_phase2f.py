"""Display-only derived metrics retain canonical financial and FX rules."""
from decimal import Decimal
from test_unified_advertisement import sessions,configured,paid,tick,FakeClient,Daily,Sync,R
from meta_phase2_models import MetaFxRate
from models import User
import unified_advertisement_report as unified


def test_cost_per_attributed_order_requires_complete_approved_fx(sessions):
    tick(sessions,client_factory=FakeClient)
    with sessions() as db:
        paid(db)
        for ref in db.query(R):ref.source_id='33'
        for fact in db.query(Daily):fact.currency='USD'
        db.get(Sync,'act_123').currency='USD';db.commit()
        before=unified.report(db)
        assert before['kpis']['attributed_paid_orders']==1
        assert before['kpis']['cost_per_attributed_order'] is None
        user=User(username='synthetic-fx-review',password_hash='fake',role='ADMIN');db.add(user);db.flush()
        for day, in db.query(Daily.report_date).distinct():
            db.add(MetaFxRate(currency='USD',effective_date=day,rate=Decimal('310'),version=1,source='SYNTHETIC manually approved source',reason='SYNTHETIC reviewed quote',actor_id=user.id))
        db.commit();after=unified.report(db)
        assert Decimal(after['kpis']['cost_per_attributed_order'])==Decimal(after['kpis']['spend'])
        for key in ['canonical_verified_revenue','historical_verified_revenue','strict_verified_revenue','verified_paid_orders','attributed_paid_orders','accepted']:
            assert before['kpis'][key]==after['kpis'][key]
        assert not db.new and not db.dirty


def test_competing_evidence_is_visible_without_allocating_verified_revenue(sessions):
    with sessions() as db:
        paid(db);result=unified.report(db)
        order=result['orders'][0]
        assert 'COMPETING_HISTORICAL_ADVERTISEMENTS' in order['attribution_blockers']
        assert len({r['advertisement_id'] for r in order['competing_advertisement_evidence']})>1
        assert all(r['original_message_at'].endswith('Z') for r in order['competing_advertisement_evidence'])
        assert order['net_verified']=='1000.00' and order['historical_advertisement_id'] is None
        assert not order['capi_authorized_by_reporting']
