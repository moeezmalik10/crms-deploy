from app.pool_security import new_file_key, unwrap_key, wrap_key


def test_files_wrapped_before_the_separate_key_still_open(monkeypatch):
    monkeypatch.delenv("POOL_MASTER_KEY", raising=False)
    key = new_file_key()
    old = wrap_key(key)
    monkeypatch.setenv("POOL_MASTER_KEY", "a-separate-secret")
    assert unwrap_key(old) == key


def test_new_files_do_not_depend_on_the_login_secret(monkeypatch):
    monkeypatch.setenv("POOL_MASTER_KEY", "a-separate-secret")
    key = new_file_key()
    wrapped = wrap_key(key)
    monkeypatch.setenv("JWT_SECRET_KEY", "changed")
    assert unwrap_key(wrapped) == key
