"""Off-campus access: a session's address is handed out only by a checked, logged call."""
from datetime import datetime, timedelta, timezone

from app.models import Node, TaskExecutionLog, TaskRequest

LINK = "https://quiet-river-1234.trycloudflare.com"


def _running(db, user, node, minutes_left=30, mode="remote"):
    now = datetime.now(timezone.utc)
    t = TaskRequest(user_id=user.id, task_type="vs_code", mode=mode, status="running",
                    assigned_node_id=node.id, assigned_pc=node.name, link=LINK,
                    vm_username="workspace", created_at=now - timedelta(seconds=40),
                    allocated_at=now - timedelta(seconds=30), start_time=now - timedelta(minutes=5),
                    expiry_time=now + timedelta(minutes=minutes_left), duration_minutes=60)
    db.session.add(t)
    db.session.commit()
    return t


def _log(db, task_id):
    return [l.message for l in TaskExecutionLog.query.filter_by(task_id=task_id).all()]


def test_the_owner_gets_the_link_and_it_is_logged(db, client, make_user, make_node, auth):
    owner = make_user("a", "a@uog.edu.pk")
    task = _running(db, owner, make_node("LAB-1"))
    r = client.get(f"/tasks/{task.id}/open", headers={**auth(owner), "X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 200 and r.get_json()["link"] == LINK
    assert any(m.startswith("Opened by a from 203.0.113.9") for m in _log(db, task.id))


def test_other_students_and_logged_out_callers_are_refused(db, client, make_user, make_node, auth):
    owner, other = make_user("a", "a@uog.edu.pk"), make_user("b", "b@uog.edu.pk")
    task = _running(db, owner, make_node("LAB-1"))
    assert client.get(f"/tasks/{task.id}/open", headers=auth(other)).status_code == 403
    assert client.get(f"/tasks/{task.id}/open").status_code == 401
    assert _log(db, task.id) == []


def test_an_ended_or_stopped_session_gives_no_link(db, client, make_user, make_node, auth):
    owner = make_user("a", "a@uog.edu.pk")
    node = make_node("LAB-1")
    old = _running(db, owner, node, minutes_left=-1)
    assert client.get(f"/tasks/{old.id}/open", headers=auth(owner)).status_code == 409
    stopped = _running(db, owner, node)
    stopped.status = "completed"
    db.session.commit()
    assert client.get(f"/tasks/{stopped.id}/open", headers=auth(owner)).status_code == 409


def test_the_session_list_no_longer_carries_the_address(db, client, make_user, make_node, auth):
    owner = make_user("a", "a@uog.edu.pk")
    _running(db, owner, make_node("LAB-1"))
    rows = client.get("/tasks/my/a", headers=auth(owner)).get_json()
    assert rows[0]["has_link"] is True and "link" not in rows[0]


def test_a_new_tunnel_address_does_not_restart_the_clock(db, client, make_user, make_node):
    owner = make_user("a", "a@uog.edu.pk")
    task = _running(db, owner, make_node("LAB-1"))
    started, ends = task.start_time, task.expiry_time
    r = client.post(f"/agent/tasks/{task.id}/ready",
                    json={"mode": "remote", "link": "https://new-one.trycloudflare.com", "pc_name": "LAB-1"})
    assert r.status_code == 200
    db.session.refresh(task)
    assert task.link == "https://new-one.trycloudflare.com"
    assert (task.start_time, task.expiry_time) == (started, ends)
    assert any("Access address changed" in m for m in _log(db, task.id))


def test_time_to_ready_is_logged(db, client, make_user, make_node):
    owner = make_user("a", "a@uog.edu.pk")
    task = _running(db, owner, make_node("LAB-1"))
    task.status, task.start_time = "starting", None
    db.session.commit()
    client.post(f"/agent/tasks/{task.id}/ready",
                json={"mode": "remote", "link": LINK, "username": "workspace", "password": "p", "pc_name": "LAB-1"})
    assert any(m.startswith("Node Agent reported success. Session live. Ready 4") for m in _log(db, task.id))


def test_an_agent_can_give_the_reason_a_session_was_closed(db, client, make_user, make_node):
    owner = make_user("a", "a@uog.edu.pk")
    task = _running(db, owner, make_node("LAB-1"))
    client.post(f"/agent/tasks/{task.id}/stop",
                json={"pc_name": "LAB-1", "reason": "closed after 31 minutes with nobody connected"})
    assert any("nobody connected" in m for m in _log(db, task.id))
