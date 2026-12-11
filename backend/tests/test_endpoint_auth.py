"""Objective 5: no endpoint answers without authentication.

The list of routes comes from the running app, so a new route is checked automatically. Anything
that is meant to be public has to be added to PUBLIC with its reason.
"""
import re

import pytest

PUBLIC = {
    ("GET", "/"): "plain 'running' banner",
    ("GET", "/health"): "hosting health check",
    ("GET", "/health/ids"): "shows only whether the IDS answers",
    ("POST", "/auth/login"): "this is how a user gets a token",
    ("POST", "/agent/join"): "a new device trades a one-time join code for its key",
}

# Accepted without a device key only while ALLOW_LEGACY_AGENTS is on (old lab-PC agent and the
# browser device page).
LEGACY_AGENT_PREFIXES = ("/register_node", "/agent/heartbeat", "/agent/leave", "/agent/tasks/")


def _routes(app):
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        url = re.sub(r"<(?:int:)?[^>]+>", "1", rule.rule)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            yield method, rule.rule, url


def _open_routes(app, client, skip):
    assert len(list(_routes(app))) >= 40  # guards against checking nothing
    open_routes = []
    for method, rule, url in _routes(app):
        if (method, rule) in PUBLIC or skip(rule):
            continue
        status = client.open(url, method=method, json={}).status_code
        if status not in (401, 403):
            open_routes.append(f"{method} {rule} -> {status}")
    return open_routes


def test_every_route_needs_a_login_or_device_key(app, client, monkeypatch):
    from app import pool_security
    monkeypatch.setattr(pool_security, "LEGACY_AGENTS_ALLOWED", False)
    assert _open_routes(app, client, skip=lambda rule: False) == []


def test_only_old_agent_routes_are_open_when_legacy_agents_are_allowed(app, client, monkeypatch):
    from app import pool_security
    monkeypatch.setattr(pool_security, "LEGACY_AGENTS_ALLOWED", True)
    assert _open_routes(app, client, skip=lambda rule: rule.startswith(LEGACY_AGENT_PREFIXES)) == []


def test_public_list_has_no_stale_entries(app):
    existing = {(m, rule) for m, rule, _ in _routes(app)}
    assert set(PUBLIC) <= existing


@pytest.mark.parametrize("method,url", [("GET", "/pool/overview"), ("GET", "/admin/users")])
def test_a_forged_token_is_rejected(client, method, url):
    r = client.open(url, method=method, headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code in (401, 422)
