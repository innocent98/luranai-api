"""An expired 30-day Trial drops the tenant onto the permanent Free plan instead of locking it.

Spec: docs/superpowers/specs/2026-12-07-free-tier-design.md §3. The three places that used to
flip a lapsed trial to `trial_expired` (the staff-API dependency, the chat endpoint and the daily
sweep) now move the tenant to tier "free" with an active, non-lapsed status, sync its stored
capabilities to the Free plan, and let the request carry on.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.db.models.subscription import SubscriptionHistory
from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import User, UserRole
from app.services.entitlements import is_lapsed
from app.services.plan_catalog import plan_capabilities
from app.services.subscription_service import move_tenant_to_free
from tests.entitlements.helpers import caps_of, make_tenant
from tests.whatsapp.conftest import llm  # noqa: F401  (fixture)

FREE_CONVERSATIONS = plan_capabilities("free")["max_conversations_per_month"]


def _expired_trial(db, *, days_ago: int = 1, raised_conversations: int | None = None):
    """A Trial tenant whose trial ended `days_ago` days back and whose status is still trialing.
    With `raised_conversations` a platform admin raised the conversation cap by hand."""
    tenant = make_tenant(db, "trial")
    if raised_conversations is not None:
        caps = caps_of(db, tenant)  # expires the session, so before the date is set
        caps.max_conversations_per_month = raised_conversations
        caps.override_flags = {"max_conversations_per_month": True}
    tenant.trial_ends_at = datetime.now(UTC) - timedelta(days=days_ago)
    db.commit()
    return tenant


def _assert_on_free(db, tenant):
    db.expire_all()
    row = db.get(Tenant, tenant.id)
    assert row.subscription_tier == "free"
    assert row.subscription_status == "active"
    assert row.subscription_ends_at is None
    assert is_lapsed(row.subscription_status, row.trial_ends_at, row.subscription_ends_at) is False
    caps = caps_of(db, tenant)
    assert caps.max_conversations_per_month == FREE_CONVERSATIONS == 50
    assert caps.can_use_ai_chat_automation is False
    assert caps.can_use_whatsapp is True


def _history(db, tenant) -> list[SubscriptionHistory]:
    return list(
        db.execute(select(SubscriptionHistory).where(SubscriptionHistory.tenant_id == tenant.id))
        .scalars()
        .all()
    )


# --------------------------------------------------------------------------- the helper


def test_move_tenant_to_free_lands_on_free_and_records_history(db_session):
    tenant = _expired_trial(db_session, raised_conversations=900)
    ended = db_session.get(Tenant, tenant.id).trial_ends_at

    assert move_tenant_to_free(db_session, tenant) is True
    db_session.commit()

    _assert_on_free(db_session, tenant)
    # A manual trial-period raise must not leak onto the ₦0 plan: the flag goes with the value.
    assert "max_conversations_per_month" not in (caps_of(db_session, tenant).override_flags or {})
    # The trial end date is kept as history (analytics and win-back read it).
    assert db_session.get(Tenant, tenant.id).trial_ends_at == ended
    [entry] = _history(db_session, tenant)
    assert (entry.action, entry.changed_by_type) == ("trial_to_free", "system")
    assert (entry.previous_tier, entry.new_tier) == ("trial", "free")
    assert (entry.previous_status, entry.new_status) == ("trialing", "active")


def test_move_tenant_to_free_is_idempotent(db_session):
    tenant = _expired_trial(db_session)
    assert move_tenant_to_free(db_session, tenant) is True
    db_session.commit()

    assert move_tenant_to_free(db_session, tenant) is False
    db_session.commit()
    _assert_on_free(db_session, tenant)
    assert len(_history(db_session, tenant)) == 1


def test_a_running_trial_and_a_paid_plan_are_left_alone(db_session):
    running = make_tenant(db_session, "trial")
    running.trial_ends_at = datetime.now(UTC) + timedelta(days=5)
    paid = make_tenant(db_session, "lite")
    db_session.commit()

    assert move_tenant_to_free(db_session, running) is False
    assert move_tenant_to_free(db_session, paid) is False
    db_session.commit()
    db_session.expire_all()
    assert (running.subscription_tier, running.subscription_status) == ("trial", "trialing")
    assert (paid.subscription_tier, paid.subscription_status) == ("lite", "active")
    assert _history(db_session, running) == [] and _history(db_session, paid) == []


def test_a_stored_trial_expired_status_also_moves(db_session):
    tenant = _expired_trial(db_session)
    tenant.subscription_status = "trial_expired"
    db_session.commit()
    assert move_tenant_to_free(db_session, tenant) is True
    db_session.commit()
    _assert_on_free(db_session, tenant)


def test_missing_free_plan_row_fails_loudly_and_changes_nothing(db_session):
    tenant = _expired_trial(db_session)
    db_session.execute(delete(SubscriptionPlan).where(SubscriptionPlan.tier == "free"))
    db_session.flush()

    with pytest.raises(ValueError, match="free"):
        move_tenant_to_free(db_session, tenant)
    row = db_session.get(Tenant, tenant.id)
    assert (row.subscription_tier, row.subscription_status) == ("trial", "trialing")
    assert caps_of(db_session, tenant).max_conversations_per_month == 100


# --------------------------------------------------------------------------- spot 1: deps


async def test_staff_api_dependency_moves_an_expired_trial_to_free_without_a_402(db_session):
    from app.api.deps import verify_subscription_active

    tenant = _expired_trial(db_session)

    result = await verify_subscription_active(
        current_user=SimpleNamespace(tenant_id=tenant.id), db=db_session
    )

    assert result.id == tenant.id
    _assert_on_free(db_session, tenant)


# --------------------------------------------------------------------------- spot 2: chat


async def test_chat_moves_an_expired_trial_to_free_and_still_answers(db_session, llm):  # noqa: F811
    from app.api.v1.endpoints.chat import send_message
    from app.schemas.conversation import MessageRequest

    tenant = _expired_trial(db_session)

    response = await send_message(
        MessageRequest(message="When do you open?", tenant_id=tenant.id, user_identifier="anon-1"),
        db_session,
    )

    # No 402: the message is answered and stored, now on the Free plan.
    assert response.session_id is not None and response.message.content
    _assert_on_free(db_session, tenant)


# --------------------------------------------------------------------------- spot 3: the sweep


class _NoCloseSession:
    """The worker closes its session; keep the shared test session open."""

    def __init__(self, session):
        self._session = session

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._session, name)


async def test_daily_sweep_moves_expired_trials_to_free_and_leaves_running_ones(
    db_session, monkeypatch
):
    import app.workers.document_processor as worker

    monkeypatch.setattr(worker, "SessionLocal", lambda: _NoCloseSession(db_session))
    expired = _expired_trial(db_session, days_ago=3)
    running = make_tenant(db_session, "trial")
    running.trial_ends_at = datetime.now(UTC) + timedelta(days=4)
    db_session.commit()

    result = await worker.expire_lapsed_trials({})

    assert result["status"] == "success"
    assert result["transitioned"] >= 1
    _assert_on_free(db_session, expired)
    row = db_session.get(Tenant, running.id)
    assert (row.subscription_tier, row.subscription_status) == ("trial", "trialing")
    assert caps_of(db_session, running).max_conversations_per_month == 100
    assert [h.action for h in _history(db_session, expired)] == ["trial_to_free"]


async def test_one_broken_tenant_does_not_stop_the_sweep_or_undo_earlier_ones(
    pg_engine, monkeypatch
):
    """Real commits and rollbacks (not the savepoint test session, whose rollback would wipe the
    whole test): the sweep rolls back after the broken tenant, keeps going to the next one, and
    the tenant committed before it stays on Free.

    The sweep is scoped to this test's own tenants: its selection query gets an extra
    `Tenant.id IN (...)` filter, so other expired trials committed in the database are never
    touched. Every tenant the setup session flushes is tracked from the first flush, and the
    cleanup sits in a `finally` opened before setup, so a failed setup cannot leak rows."""
    import app.workers.document_processor as worker
    from sqlalchemy import Select, event
    from sqlalchemy.orm import Session

    from app.db.models.tenant import TenantAIConfig

    ids: list = []

    class _ScopedSweepSession(Session):
        """Adds `Tenant.id IN ids` to the sweep's selection query (`SELECT tenants.id ...`)."""

        def execute(self, statement, *args, **kwargs):
            if isinstance(statement, Select) and [c.key for c in statement.selected_columns] == [
                "id"
            ]:
                if statement.get_final_froms() == [Tenant.__table__]:
                    statement = statement.where(Tenant.id.in_(ids))
            return super().execute(statement, *args, **kwargs)

    setup = Session(pg_engine)

    @event.listens_for(setup, "after_flush")
    def _track_tenants(session, _ctx):
        ids.extend(obj.id for obj in session.new if isinstance(obj, Tenant))

    try:
        # Trial end dates order the sweep: before, then broken, then after.
        before = _expired_trial(setup, days_ago=3)
        broken = _expired_trial(setup, days_ago=2)
        after = _expired_trial(setup, days_ago=1)
        setup.execute(delete(TenantCapabilities).where(TenantCapabilities.tenant_id == broken.id))
        setup.commit()
        assert set(ids) == {before.id, broken.id, after.id}
        monkeypatch.setattr(worker, "SessionLocal", lambda: _ScopedSweepSession(pg_engine))

        result = await worker.expire_lapsed_trials({})

        assert result == {"status": "partial", "transitioned": 2, "failed": 1}
        check = Session(pg_engine)
        try:
            _assert_on_free(check, before)  # not undone by the later failure
            _assert_on_free(check, after)  # the sweep kept going past the broken tenant
            row = check.get(Tenant, broken.id)
            assert (row.subscription_tier, row.subscription_status) == ("trial", "trialing")
        finally:
            check.close()
    finally:
        setup.rollback()
        if ids:
            for model in (SubscriptionHistory, TenantCapabilities, TenantAIConfig):
                setup.execute(delete(model).where(model.tenant_id.in_(ids)))
            setup.execute(delete(Tenant).where(Tenant.id.in_(ids)))
            setup.commit()
        setup.close()


# --------------------------------------------------------------------------- fix round 1


async def test_staff_api_dependency_self_heals_a_stored_trial_expired(db_session):
    from app.api.deps import verify_subscription_active

    tenant = _expired_trial(db_session)
    tenant.subscription_status = "trial_expired"
    db_session.commit()

    result = await verify_subscription_active(
        current_user=SimpleNamespace(tenant_id=tenant.id), db=db_session
    )

    assert result.id == tenant.id
    _assert_on_free(db_session, tenant)


@pytest.mark.parametrize("lapsed", ["canceled", "past_due"])
async def test_staff_api_dependency_still_402s_a_billing_lapse(db_session, lapsed):
    from fastapi import HTTPException

    from app.api.deps import verify_subscription_active

    tenant = make_tenant(db_session, "lite")
    tenant.subscription_status = lapsed
    db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await verify_subscription_active(
            current_user=SimpleNamespace(tenant_id=tenant.id), db=db_session
        )
    assert exc.value.status_code == 402
    assert exc.value.detail["error"] == "subscription_inactive"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"


async def test_chat_self_heals_a_stored_trial_expired(db_session, llm):  # noqa: F811
    from app.api.v1.endpoints.chat import send_message
    from app.schemas.conversation import MessageRequest

    tenant = _expired_trial(db_session)
    tenant.subscription_status = "trial_expired"
    db_session.commit()

    response = await send_message(
        MessageRequest(message="Hello", tenant_id=tenant.id, user_identifier="anon-2"),
        db_session,
    )

    assert response.session_id is not None
    _assert_on_free(db_session, tenant)


@pytest.mark.parametrize("stored", ["trialing", "trial_expired"])
def test_websocket_guard_moves_an_ended_trial_to_free_and_lets_it_through(db_session, stored):
    from app.api.v1.endpoints.websocket import _is_subscription_inactive

    tenant = _expired_trial(db_session)
    tenant.subscription_status = stored
    db_session.commit()

    assert _is_subscription_inactive(db_session, db_session.get(Tenant, tenant.id)) is False
    _assert_on_free(db_session, tenant)


@pytest.mark.parametrize("lapsed", ["canceled", "past_due"])
def test_websocket_guard_still_blocks_a_billing_lapse(db_session, lapsed):
    from app.api.v1.endpoints.websocket import _is_subscription_inactive

    tenant = make_tenant(db_session, "lite")
    tenant.subscription_status = lapsed
    db_session.commit()

    assert _is_subscription_inactive(db_session, db_session.get(Tenant, tenant.id)) is True


@pytest.mark.parametrize("stored", ["trialing", "trial_expired"])
def test_whatsapp_inbound_guard_moves_an_ended_trial_to_free_and_lets_it_through(
    db_session, stored
):
    from app.services.whatsapp_inbound import _plan_blocks_conversation

    tenant = _expired_trial(db_session)
    tenant.subscription_status = stored
    db_session.commit()
    conn = SimpleNamespace(tenant_id=tenant.id)

    assert _plan_blocks_conversation(db_session, conn, new_session=True) is False
    _assert_on_free(db_session, tenant)


@pytest.mark.parametrize("lapsed", ["canceled", "past_due"])
def test_whatsapp_inbound_guard_still_blocks_a_billing_lapse(db_session, lapsed):
    from app.services.whatsapp_inbound import _plan_blocks_conversation

    tenant = make_tenant(db_session, "lite")
    tenant.subscription_status = lapsed
    db_session.commit()
    conn = SimpleNamespace(tenant_id=tenant.id)

    assert _plan_blocks_conversation(db_session, conn, new_session=False) is True
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"


def test_settle_releases_the_row_lock_when_the_race_was_lost(db_session, monkeypatch):
    import app.services.subscription_service as svc

    tenant = _expired_trial(db_session)
    monkeypatch.setattr(svc, "move_tenant_to_free", lambda db, t: False)
    commits: list[int] = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(1))

    assert svc.settle_ended_trial(db_session, tenant) is False
    assert commits == [1]


def test_settle_does_nothing_for_a_running_trial(db_session, monkeypatch):
    import app.services.subscription_service as svc

    running = make_tenant(db_session, "trial")
    running.trial_ends_at = datetime.now(UTC) + timedelta(days=3)
    db_session.commit()
    commits: list[int] = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(1))

    assert svc.settle_ended_trial(db_session, running) is False
    assert commits == []


# --------------------------------------------------------------------------- dashboard reads
# The dashboard's first calls after login are entitlements and my-subscription. An ended trial
# must already read as Free there, not as a lapsed trial with every feature off (Task 6 live run).

ENTITLEMENTS = "/api/v1/tenant/entitlements"
MY_SUBSCRIPTION = "/api/v1/subscription/my-subscription"


def _ended_trial_with_login(db, stored: bool):
    from tests.entitlements.helpers import make_user

    tenant = _expired_trial(db, days_ago=2)
    if stored:
        tenant.subscription_status = "trial_expired"
        db.commit()
    _, headers = make_user(db, tenant)
    return tenant, headers


@pytest.mark.parametrize("stored", [False, True], ids=["trialing_past_end", "trial_expired"])
def test_entitlements_read_first_moves_an_ended_trial_to_free(pg_client, db_session, stored):
    tenant, headers = _ended_trial_with_login(db_session, stored)

    r = pg_client.get(ENTITLEMENTS, headers=headers)

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["tier"], body["subscription_status"]) == ("free", "active")
    features = body["features"]
    assert features["whatsapp"]["enabled"] is True and features["whatsapp"]["limit"] == 1
    assert features["offerings"]["enabled"] is True and features["offerings"]["limit"] == 10
    assert features["ai_actions"]["enabled"] is False and features["ai_actions"]["limit"] == 0
    assert features["sales_close"] == {"enabled": False, "min_tier": "professional"}
    _assert_on_free(db_session, tenant)
    assert [e.action for e in _history(db_session, tenant)] == ["trial_to_free"]


@pytest.mark.parametrize("stored", [False, True], ids=["trialing_past_end", "trial_expired"])
def test_my_subscription_read_first_moves_an_ended_trial_to_free(pg_client, db_session, stored):
    tenant, headers = _ended_trial_with_login(db_session, stored)

    r = pg_client.get(MY_SUBSCRIPTION, headers=headers)

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["subscription_tier"], body["subscription_status"]) == ("free", "active")
    assert body["is_trial"] is False
    assert body["days_until_expiry"] is None
    _assert_on_free(db_session, tenant)
    assert [e.action for e in _history(db_session, tenant)] == ["trial_to_free"]


def test_dashboard_reads_leave_a_running_trial_alone(pg_client, db_session):
    from tests.entitlements.helpers import make_user

    tenant = make_tenant(db_session, "trial")
    tenant.trial_ends_at = datetime.now(UTC) + timedelta(days=5)
    db_session.commit()
    _, headers = make_user(db_session, tenant)

    assert pg_client.get(ENTITLEMENTS, headers=headers).json()["tier"] == "trial"
    body = pg_client.get(MY_SUBSCRIPTION, headers=headers).json()
    assert (body["subscription_tier"], body["subscription_status"], body["is_trial"]) == (
        "trial",
        "trialing",
        True,
    )
    assert _history(db_session, tenant) == []


# --------------------------------------------------------------------------- reminder copy


@pytest.fixture
def sent(monkeypatch):
    outbox: list[dict] = []

    def fake_send(self, to_email, subject, html_content, **kw):
        outbox.append({"subject": subject, "html": html_content})
        return True

    monkeypatch.setattr("app.services.email_service.EmailService._send_email", fake_send)
    return outbox


def _trial_with_admin(db, ends_in_days: int):
    tenant = make_tenant(db, "trial")
    tenant.trial_ends_at = datetime.now(UTC) + timedelta(days=ends_in_days, hours=1)
    db.add(
        User(
            tenant_id=tenant.id,
            email=f"admin-{tenant.id.hex[:6]}@example.com",
            full_name="Placeholder Admin",
            role=UserRole.TENANT_ADMIN,
            is_active=True,
            hashed_password="x",
        )
    )
    db.commit()
    return tenant


async def test_day_zero_reminder_says_the_tenant_moves_to_free(db_session, sent):
    from app.services.email_notification_service import EmailNotificationService

    tenant = _trial_with_admin(db_session, 0)
    assert await EmailNotificationService(db_session).send_trial_expiration_reminder(tenant.id, 0)

    [mail] = sent
    assert "Free plan" in mail["subject"]
    html = mail["html"]
    assert "Free plan" in html
    assert f"{FREE_CONVERSATIONS} conversations a month" in html
    assert "WhatsApp" in html
    assert "stop responding" not in html


async def test_earlier_reminders_no_longer_threaten_a_lockout(db_session, sent):
    from app.services.email_notification_service import EmailNotificationService

    tenant = _trial_with_admin(db_session, 3)
    assert await EmailNotificationService(db_session).send_trial_expiration_reminder(tenant.id, 3)

    html = sent[0]["html"]
    assert "stop responding" not in html
    assert "Free plan" in html
