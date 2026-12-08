"""Federated learning was removed (it is out of scope in the project proposal): its endpoints
must stay gone, and tasks it left unfinished in an existing database must be closed at start-up.
"""
from app.migrations import fail_leftover_ml_tasks
from app.models import TaskRequest


def test_no_federated_learning_routes_remain(app):
    rules = [r.rule for r in app.url_map.iter_rules()]
    assert not [r for r in rules if r.startswith("/api/ml") or r == "/agent/tasks/<int:task_id>/result"]


def test_unfinished_ml_tasks_are_closed_and_everything_else_is_left_alone(db, make_user):
    user = make_user("s1", "s1@uog.edu.pk")
    rows = {name: TaskRequest(user_id=user.id, task_type=task_type, status=status)
            for name, task_type, status in [
                ("parent", "ml_job_parent", "running"),
                ("child", "ml_task", "allocated"),
                ("done", "ml_job_parent", "completed"),
                ("session", "ml_node", "pending"),
            ]}
    db.session.add_all(rows.values())
    db.session.commit()

    fail_leftover_ml_tasks(db)
    db.session.expire_all()

    assert {name: t.status for name, t in rows.items()} == {
        "parent": "failed", "child": "failed", "done": "completed", "session": "pending"}
