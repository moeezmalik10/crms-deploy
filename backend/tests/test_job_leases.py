"""Per-unit leases (app.leases): only the unit whose agent stops renewing goes back to the queue,
even when the PC itself still sends heartbeats.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import leases
from app.allocation_engine import lock_online_nodes
from app.models import TaskRequest
from app.pool_security import sha256_hex


@pytest.fixture(autouse=True)
def server_has_been_up_a_while(monkeypatch):
    monkeypatch.setattr(leases, "_server_started", datetime.now(timezone.utc) - timedelta(hours=1))


@pytest.fixture()
def keyed_node(make_node):
    def _make(name):
        node = make_node(name, device_key_hash=sha256_hex(f"key-{name}"))
        return node, {"X-Device-Key": f"key-{name}"}
    return _make


@pytest.fixture()
def unit(db, make_user):
    student = make_user("lease", "lease@uog.edu.pk")

    def _make(node, status="running", mode="job", lease_in=None):
        t = TaskRequest(user_id=student.id, task_type="job_python", mode=mode, status=status,
                        assigned_node_id=node.id, assigned_pc=node.name,
                        required_cpu=1, required_ram_mb=1024,
                        lease_expires_at=None if lease_in is None
                        else datetime.now(timezone.utc) + timedelta(seconds=lease_in))
        db.session.add(t)
        db.session.commit()
        return t.id
    return _make


def _get(db, task_id):
    db.session.expire_all()
    return db.session.get(TaskRequest, task_id)


@pytest.mark.parametrize("query,leased", [("?lease=1", True), ("", False)])
def test_only_an_agent_that_asks_for_a_lease_gets_one(client, db, keyed_node, unit, query, leased):
    node, headers = keyed_node("PC-1")
    task_id = unit(node, status="allocated")

    r = client.get(f"/agent/tasks/poll/PC-1{query}", headers=headers)

    assert r.get_json()["task_id"] == task_id
    assert (_get(db, task_id).lease_expires_at is not None) is leased


def test_renewing_extends_the_lease_and_names_the_units_no_longer_held(client, db, keyed_node, unit):
    node, headers = keyed_node("PC-1")
    other, _ = keyed_node("PC-2")
    mine = unit(node, lease_in=5)
    theirs = unit(other, lease_in=5)
    finished = unit(node, status="completed", lease_in=5)
    before = _get(db, mine).lease_expires_at

    r = client.post("/agent/leases/renew", headers=headers, json={"task_ids": [mine, theirs, finished]})

    assert r.get_json() == {"renewed": [mine], "lost": [theirs, finished]}
    assert _get(db, mine).lease_expires_at > before
    assert _get(db, theirs).assigned_pc == "PC-2"


def test_renewing_needs_a_device_key_and_a_proper_list(client, keyed_node):
    _, headers = keyed_node("PC-1")
    assert client.post("/agent/leases/renew", json={"task_ids": [1]}).status_code in (401, 403)
    assert client.post("/agent/leases/renew", headers={"X-Device-Key": "wrong"},
                       json={"task_ids": [1]}).status_code == 401
    for bad in ({}, {"task_ids": "1"}, {"task_ids": ["1"]}, {"task_ids": list(range(101))}):
        assert client.post("/agent/leases/renew", headers=headers, json=bad).status_code == 400


def test_only_the_overdue_unit_is_requeued(db, keyed_node, unit):
    node, _ = keyed_node("PC-1")
    overdue = unit(node, lease_in=-1)
    renewed = unit(node, lease_in=30)
    old_agent = unit(node)                      # no lease: covered by the node heartbeat only
    session = unit(node, mode="remote", lease_in=-1)

    assert leases.expire_leases() == 1

    t = _get(db, overdue)
    assert (t.status, t.assigned_node_id, t.lease_expires_at) == ("pending", None, None)
    for task_id in (renewed, old_agent, session):
        assert _get(db, task_id).status == "running"


def test_nothing_expires_straight_after_a_server_restart(db, monkeypatch, keyed_node, unit):
    node, _ = keyed_node("PC-1")
    task_id = unit(node, lease_in=-1)
    monkeypatch.setattr(leases, "_server_started", datetime.now(timezone.utc))

    assert leases.expire_leases() == 0
    assert _get(db, task_id).status == "running"


def test_the_pc_that_lost_a_lease_gets_nothing_until_its_next_heartbeat(db, keyed_node, unit):
    node, _ = keyed_node("PC-1")
    keyed_node("PC-2")
    unit(node, lease_in=-1)
    leases.expire_leases()

    assert [n.name for n in lock_online_nodes()] == ["PC-2"]
    db.session.rollback()

    node.last_heartbeat = datetime.now(timezone.utc) + timedelta(seconds=1)
    db.session.commit()
    assert [n.name for n in lock_online_nodes()] == ["PC-1", "PC-2"]


def test_a_late_result_from_the_old_pc_is_not_accepted(client, db, keyed_node, unit):
    node, headers = keyed_node("PC-1")
    task_id = unit(node, lease_in=-1)
    leases.expire_leases()

    r = client.post(f"/agent/jobs/{task_id}/result", headers=headers,
                    data={"exit_code": "0"}, content_type="multipart/form-data")

    assert r.status_code == 403
    assert _get(db, task_id).status == "pending"
