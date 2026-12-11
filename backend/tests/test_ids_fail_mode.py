"""What a login does when the IDS cannot be reached."""
import pytest
import requests

from app import auth_routes


class _Reply:
    status_code = 200

    def __init__(self, prediction="BENIGN"):
        self._p = prediction

    def json(self):
        return {"prediction": self._p}


@pytest.fixture()
def with_ids(app, monkeypatch, make_user):
    app.config["IDS_BASE"] = "http://ids.invalid"
    monkeypatch.setitem(auth_routes._screening, "skipped", 0)
    make_user("s", "s@uog.edu.pk")
    return app


def _login(client):
    return client.post("/auth/login", json={"email": "s@uog.edu.pk", "password": "Password@123"})


def _down(*a, **kw):
    raise requests.ConnectionError("asleep")


def test_open_mode_lets_the_login_through_and_counts_it(with_ids, client, monkeypatch):
    monkeypatch.delenv("IDS_FAIL_MODE", raising=False)
    monkeypatch.setattr(auth_routes.requests, "post", _down)
    assert _login(client).status_code == 200
    health = client.get("/health/ids").get_json()
    assert health["fail_mode"] == "open" and health["logins_not_screened"] == 1


def test_closed_mode_refuses_the_login_with_503(with_ids, client, monkeypatch):
    monkeypatch.setenv("IDS_FAIL_MODE", "closed")
    monkeypatch.setattr(auth_routes.requests, "post", _down)
    r = _login(client)
    assert r.status_code == 503 and "access_token" not in r.get_json()
    assert auth_routes._screening["skipped"] == 1


def test_an_ids_error_reply_counts_as_unavailable(with_ids, client, monkeypatch):
    monkeypatch.setenv("IDS_FAIL_MODE", "closed")
    bad = _Reply()
    bad.status_code = 502
    monkeypatch.setattr(auth_routes.requests, "post", lambda *a, **kw: bad)
    assert _login(client).status_code == 503


@pytest.mark.parametrize("mode", ["open", "closed"])
def test_a_working_ids_behaves_the_same_in_both_modes(with_ids, client, monkeypatch, mode):
    monkeypatch.setenv("IDS_FAIL_MODE", mode)
    monkeypatch.setattr(auth_routes.requests, "post", lambda *a, **kw: _Reply())
    assert _login(client).status_code == 200
    monkeypatch.setattr(auth_routes.requests, "post", lambda *a, **kw: _Reply("XSS Attempt"))
    assert _login(client).status_code == 403
    assert auth_routes._screening["skipped"] == 0
