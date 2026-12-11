"""Objective 5 for the detection service: no endpoint answers without authentication unless it is
listed here with a reason. The routes come from the running app, so a new one is checked too."""
from app import app as flask_app

PUBLIC = {
    "/detect": "the login page screens a sign-in before anyone has a token",
    "/health": "hosting health check",
    "/health/supabase": "setup diagnosis; never returns the key",
}


def test_every_other_route_needs_an_admin_login():
    client = flask_app.test_client()
    checked, open_routes = 0, []
    for rule in flask_app.url_map.iter_rules():
        if rule.endpoint == "static" or rule.rule in PUBLIC:
            continue
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            checked += 1
            status = client.open(rule.rule, method=method, json={}).status_code
            if status not in (401, 403):
                open_routes.append(f"{method} {rule.rule} -> {status}")
    assert checked >= 4
    assert open_routes == []
