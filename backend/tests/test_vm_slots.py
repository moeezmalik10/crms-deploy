"""VM slot pool: the server picks a free VM for each remote session and never gives one VM to two."""
import json

from app.allocation_engine import allocate_task, stop_task, requeue_task
from app.models import Node, TaskRequest

SLOTS = {"windows_10": ["dev_cpp", "vs_code"], "windows_10.2": ["oracle", "sumo"]}


def _pc(make_node, name="LAB-1", slots=SLOTS, **kw):
    kw.setdefault("total_cores", 16)
    kw.setdefault("total_ram_mb", 32768)
    return make_node(name, vm_slots=json.dumps(slots) if slots else None,
                     free_storage_gb=200, **kw)


def _session(db, user, task_type):
    t = TaskRequest(user_id=user.id, task_type=task_type, mode="remote", status="pending",
                    duration_minutes=60)
    db.session.add(t)
    db.session.commit()
    allocate_task(t.id)
    return db.session.get(TaskRequest, t.id)


def test_two_sessions_get_two_vms_and_a_third_waits(db, make_user, make_node):
    _pc(make_node, slots={"vm_a": ["vs_code"], "vm_b": ["vs_code"]})
    user = make_user("s", "s@uog.edu.pk")
    first, second, third = (_session(db, user, "vs_code") for _ in range(3))
    assert {first.vm_slot, second.vm_slot} == {"vm_a", "vm_b"}
    assert third.status == "pending" and third.vm_slot is None


def test_a_task_only_gets_a_vm_that_serves_it(db, make_user, make_node):
    _pc(make_node)
    user = make_user("s", "s@uog.edu.pk")
    assert _session(db, user, "oracle").vm_slot == "windows_10.2"
    assert _session(db, user, "sumo").status == "pending"      # its only VM is taken
    assert _session(db, user, "dev_cpp").vm_slot == "windows_10"


def test_a_slot_frees_when_the_session_ends_or_is_requeued(db, make_user, make_node):
    pc = _pc(make_node)
    user = make_user("s", "s@uog.edu.pk")
    first = _session(db, user, "oracle")
    stop_task(first.id)
    second = _session(db, user, "oracle")
    assert second.vm_slot == "windows_10.2"
    requeue_task(second, db.session.get(Node, pc.id), "test")
    db.session.commit()
    assert second.vm_slot is None
    assert _session(db, user, "oracle").vm_slot == "windows_10.2"


def test_a_docker_pc_without_slots_works_as_before(db, make_user, make_node):
    _pc(make_node, slots=None, sandbox_mode="docker")
    task = _session(db, make_user("s", "s@uog.edu.pk"), "vs_code")
    assert task.status == "allocated" and task.vm_slot is None


def test_a_pc_with_neither_gets_no_session(db, make_user, make_node):
    _pc(make_node, slots=None)
    assert _session(db, make_user("s", "s@uog.edu.pk"), "vs_code").status == "pending"


def test_pool_view_counts_slots(db, client, make_user, make_node, auth):
    _pc(make_node, device_key_hash="x")
    admin = make_user("a", "a@uog.edu.pk", role="admin")
    _session(db, admin, "oracle")
    counts = {"total": 2, "reserved": 1, "in_use": 0, "free": 1}
    assert client.get("/pool/overview", headers=auth(admin)).get_json()["vm_slots"] == counts
    assert client.get("/pool/ledger", headers=auth(admin)).get_json()[0]["vm_slots"] == counts


def test_heartbeat_keeps_only_well_formed_slots(db, client):
    body = {"name": "LAB-9", "total_cores": 8, "total_ram_mb": 8192, "hardware": {"vm_slots": {
        "windows_10": ["dev_cpp", 5], "bad'; Remove-Item x": ["oracle"], "no_list": "oracle"}}}
    assert client.post("/register_node", json=body).status_code == 200
    node = Node.query.filter_by(name="LAB-9").first()
    assert json.loads(node.vm_slots) == {"windows_10": ["dev_cpp"]}
    body["hardware"]["vm_slots"] = {}          # Hyper-V switched off again
    client.post("/register_node", json=body)
    db.session.refresh(node)
    assert node.vm_slots is None


def test_poll_names_the_slot_and_a_stopped_session_is_not_revived(db, client, make_user, make_node):
    _pc(make_node)
    task = _session(db, make_user("s", "s@uog.edu.pk"), "oracle")
    sent = client.get("/agent/tasks/poll/LAB-1").get_json()
    assert sent["vm_slot"] == "windows_10.2"
    stop_task(task.id)
    r = client.post(f"/agent/tasks/{task.id}/ready", json={"pc_name": "LAB-1", "password": "p"})
    assert r.status_code == 409
    assert db.session.get(TaskRequest, task.id).status == "completed"
