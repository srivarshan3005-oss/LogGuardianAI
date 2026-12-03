"""Tests for app.services.infrastructure.events: creation, filtering,
pagination, and organization isolation of infrastructure events."""
import uuid
from datetime import datetime, timedelta

import pytest

from app.services.infrastructure import events as events_service


@pytest.fixture()
def org_a(db_session):
    from app.models import Organization
    org = Organization(slug=f"evt-org-a-{uuid.uuid4().hex[:8]}", name="Evt Org A")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org


@pytest.fixture()
def org_b(db_session):
    from app.models import Organization
    org = Organization(slug=f"evt-org-b-{uuid.uuid4().hex[:8]}", name="Evt Org B")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org


def test_record_event_persists_all_fields(db_session, org_a):
    event = events_service.record_event(
        db_session, organization_id=org_a.id, source="docker", event_type="container_restart",
        severity="warning", status="restarting", service="api", resource="api-1", message="restarted",
        metadata={"restart_count": 3},
    )
    assert event.id.startswith("IEV-")
    fetched, total = events_service.list_events(db_session, org_a.id)
    assert total == 1
    assert fetched[0].event_metadata == {"restart_count": 3}


def test_list_events_filters_by_type_and_severity(db_session, org_a):
    events_service.record_event(db_session, organization_id=org_a.id, source="docker",
                                 event_type="container_restart", severity="warning")
    events_service.record_event(db_session, organization_id=org_a.id, source="kubernetes",
                                 event_type="pod_restart", severity="critical")
    events_service.record_event(db_session, organization_id=org_a.id, source="github_actions",
                                 event_type="cicd_failure", severity="critical")

    page, total = events_service.list_events(db_session, org_a.id, severity="critical")
    assert total == 2
    assert {e.event_type for e in page} == {"pod_restart", "cicd_failure"}

    page, total = events_service.list_events(db_session, org_a.id, source="docker")
    assert total == 1
    assert page[0].event_type == "container_restart"


def test_list_events_pagination(db_session, org_a):
    for i in range(25):
        events_service.record_event(
            db_session, organization_id=org_a.id, source="docker", event_type="build",
            occurred_at=datetime.utcnow() - timedelta(minutes=i),
        )
    page1, total = events_service.list_events(db_session, org_a.id, limit=10, offset=0)
    page2, _ = events_service.list_events(db_session, org_a.id, limit=10, offset=10)
    assert total == 25
    assert len(page1) == 10
    assert len(page2) == 10
    assert {e.id for e in page1}.isdisjoint({e.id for e in page2})
    # Most recent (offset=0) event should sort before the second page's newest.
    assert page1[0].occurred_at >= page2[0].occurred_at


def test_list_events_limit_is_clamped_to_200(db_session, org_a):
    events_service.record_event(db_session, organization_id=org_a.id, source="docker", event_type="build")
    page, _ = events_service.list_events(db_session, org_a.id, limit=10_000)
    # Clamped internally; just confirm it doesn't error and returns available rows.
    assert len(page) == 1


def test_events_are_isolated_by_organization(db_session, org_a, org_b):
    events_service.record_event(db_session, organization_id=org_a.id, source="docker", event_type="build")
    events_service.record_event(db_session, organization_id=org_b.id, source="docker", event_type="build")

    page_a, total_a = events_service.list_events(db_session, org_a.id)
    page_b, total_b = events_service.list_events(db_session, org_b.id)
    assert total_a == 1
    assert total_b == 1
    assert page_a[0].organization_id == org_a.id
    assert page_b[0].organization_id == org_b.id


def test_serialize_event_is_json_safe(db_session, org_a):
    event = events_service.record_event(
        db_session, organization_id=org_a.id, source="jenkins", event_type="build",
        metadata={"nested": {"a": 1}},
    )
    serialized = events_service.serialize_event(event)
    import json
    json.dumps(serialized)  # must not raise
    assert serialized["metadata"] == {"nested": {"a": 1}}
    assert isinstance(serialized["occurred_at"], str)


def test_record_event_if_changed_is_safe_under_true_concurrency(org_a):
    """Regression test for a real, empirically-confirmed race:
    record_event_if_changed is read-then-write (SELECT the latest row for a
    fingerprint, decide whether to INSERT), which is only safe against two
    truly concurrent callers because of the pg_advisory_xact_lock added in
    events.py. Before that lock existed, running this exact scenario
    reproduced duplicate rows in 9 of 10 iterations (two separate DB
    sessions/OS threads, so both could be mid-transaction — past their
    SELECT, before their INSERT/commit — at the same wall-clock instant;
    asyncio.gather alone can't force that for purely-synchronous DB calls
    with no internal await point).

    Every real call site (sync.py's _record_risk_events/_record_cicd_events)
    happens to also be serialized by an earlier UPDATE to the owning
    InfrastructureConnection row, which is why this specific race was easy
    to miss — this test exercises record_event_if_changed directly, without
    that accidental protection, to prove the primitive itself is safe.
    """
    import asyncio
    import concurrent.futures

    from app.database import SessionLocal
    from app.models import InfrastructureConnection, InfrastructureEvent

    db_setup = SessionLocal()
    try:
        conn = InfrastructureConnection(
            organization_id=org_a.id, name="race-conn", connection_type="docker", config={},
        )
        db_setup.add(conn)
        db_setup.commit()
        db_setup.refresh(conn)
        conn_id = conn.id
    finally:
        db_setup.close()

    def _call_once():
        db = SessionLocal()
        try:
            events_service.record_event_if_changed(
                db, organization_id=org_a.id, source="docker", event_type="container_restart",
                connection_id=conn_id, severity="warning", status="restart_loop",
                resource="race-container", message="restarting",
            )
        finally:
            db.close()

    async def _race_once():
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            loop = asyncio.get_event_loop()
            await asyncio.gather(
                loop.run_in_executor(pool, _call_once),
                loop.run_in_executor(pool, _call_once),
            )

    for _ in range(10):
        asyncio.run(_race_once())

    check = SessionLocal()
    try:
        n = check.query(InfrastructureEvent).filter(
            InfrastructureEvent.organization_id == org_a.id,
            InfrastructureEvent.connection_id == conn_id,
            InfrastructureEvent.resource == "race-container",
        ).count()
    finally:
        check.close()

    assert n == 1, f"expected exactly 1 deduped event across 10 concurrent-pair races, got {n}"
