"""Blocking happens only when an admin asks for it."""
import jwt

import routes.blacklist as bl
import routes.detect as detect_route
from app import app as flask_app


class _Reply:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def _admin(monkeypatch):
    monkeypatch.setattr(bl, "JWT_SECRET_KEY", "test-secret-that-is-long-enough-1234")
    token = jwt.encode({"role": "admin"}, bl.JWT_SECRET_KEY, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def test_detect_never_blocks_on_its_own(monkeypatch):
    posts = []
    monkeypatch.setattr(detect_route, "log_intrusion", lambda *a, **kw: None)
    monkeypatch.setattr("requests.post", lambda *a, **kw: posts.append(a) or _Reply(201))
    client = flask_app.test_client()
    for _ in range(5):
        client.post("/detect", json={"email": "' OR 1=1 --", "password": "x"},
                    environ_overrides={"REMOTE_ADDR": "192.0.2.77"})
    assert posts == []


def test_blocking_needs_an_admin():
    client = flask_app.test_client()
    assert client.post("/block", json={"ip_address": "1.2.3.4"}).status_code == 401
    assert client.get("/suggested-blocks").status_code == 401


def test_admin_sees_repeat_offenders_and_can_block(monkeypatch):
    headers = _admin(monkeypatch)
    logs = [{"ip_address": "1.2.3.4", "attack_type": "XSS Attempt"}] * 3
    logs += [{"ip_address": "5.6.7.8", "attack_type": "XSS Attempt"}] * 2
    logs += [{"ip_address": "9.9.9.9", "attack_type": "XSS Attempt"}] * 4
    tables = {"intrusion_logs": logs, "blacklisted_ips": [{"ip_address": "9.9.9.9"}]}
    monkeypatch.setattr(bl.requests, "get",
                        lambda url, **kw: _Reply(200, tables[url.rsplit("/", 1)[1]]))
    sent = []
    monkeypatch.setattr(bl.requests, "post",
                        lambda url, **kw: sent.append(kw["json"]) or _Reply(201))
    client = flask_app.test_client()

    waiting = client.get("/suggested-blocks", headers=headers).get_json()
    assert [(w["ip_address"], w["attempts"]) for w in waiting] == [("1.2.3.4", 3)]

    assert client.post("/block", json={"ip_address": "1.2.3.4"}, headers=headers).status_code == 200
    assert sent == [{"ip_address": "1.2.3.4"}]
    assert client.post("/block", json={"ip_address": "x&limit=0"}, headers=headers).status_code == 400
