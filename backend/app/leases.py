"""Per-unit leases for pool jobs.

An agent that supports leases gets one with each job unit it picks up and renews it while the
unit is running. If the renewals stop (PC off, network gone, agent crashed or restarted) only
that unit goes back to the queue. This is separate from the node heartbeat: it also catches a
unit lost on a PC that is still, or again, sending heartbeats.

Worst case from failure to restart on another PC: LEASE_SECONDS + one cleanup tick (5 s) + one
queue tick (5 s) + that PC's next poll (5 s) = 55 s with the default.
"""
import os
from datetime import datetime, timezone, timedelta

from app import db
from app.models import Node, TaskRequest
from app.allocation_engine import refresh_ledger, requeue_task

LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", "40"))   # agents renew every 10 s
_LIVE = ("starting", "running")

# While the server was down nobody could renew, so right after a start an old expiry time says
# nothing about the agent. Wait one full lease before acting on any.
_server_started = datetime.now(timezone.utc)


def new_expiry():
    return datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)


def renew(node_id, task_ids):
    """Extend the leases this node still holds. Returns (renewed ids, lost ids)."""
    held = TaskRequest.query.filter(
        TaskRequest.id.in_(task_ids),
        TaskRequest.assigned_node_id == node_id,
        TaskRequest.mode == "job",
        TaskRequest.status.in_(_LIVE),
    ).with_for_update().all()
    expiry = new_expiry()
    for t in held:
        t.lease_expires_at = expiry
    db.session.commit()
    renewed = [t.id for t in held]
    return renewed, [i for i in task_ids if i not in renewed]


def expire_leases(now=None):
    """Requeue every unit whose lease has run out. Returns how many."""
    now = now or datetime.now(timezone.utc)
    if now < _server_started + timedelta(seconds=LEASE_SECONDS):
        return 0
    overdue = (TaskRequest.mode == "job", TaskRequest.status.in_(_LIVE),
               TaskRequest.lease_expires_at < now)
    found = db.session.query(TaskRequest.id, TaskRequest.assigned_node_id).filter(*overdue).all()
    count = 0
    for task_id, node_id in found:
        # Node row first, then the task: the same lock order as everywhere else. The filter is
        # repeated because a renewal or a result may have arrived in the meantime.
        node = Node.query.with_for_update().get(node_id)
        t = TaskRequest.query.filter(TaskRequest.id == task_id, TaskRequest.assigned_node_id == node_id,
                                     *overdue).with_for_update().first()
        if node and t:
            requeue_task(t, node, "lease expired")
            node.lease_lost_at = now
            refresh_ledger([node.id])
            count += 1
        db.session.commit()
    return count
