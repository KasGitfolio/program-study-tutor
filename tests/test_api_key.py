"""API key setup: first run, valid/invalid keys, restart, replace/remove, env precedence, request protection,
and proof that the key never leaks into responses, logs or the database."""
import logging
import uuid

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from aitutor import credentials as cred_mod, llm as llm_mod
from aitutor.app import create_app
from aitutor.config import Settings
from aitutor.credentials import CredentialStoreError, Credentials, KeyringStore, MemoryStore
from aitutor.llm import AnthropicLLM, KeyCheck, check_key

from .fakes import BASE_URL, FakeLLM

GOOD = "sk-ant-test-GOODKEY" + "x" * 40
CANARY = "sk-ant-test-LEAKCANARY7f3a9" + "z" * 40  # a key that must never appear anywhere
ORIGIN = {"Origin": BASE_URL}


class FakeChecker:
    """Stands in for the real Anthropic check. Keys containing 'GOOD' or 'CANARY' are valid."""

    def __init__(self):
        self.calls = 0
        self.offline = False

    def __call__(self, key, model):
        self.calls += 1
        if self.offline:
            return KeyCheck(False, "Couldn't reach Anthropic to check the key.", retryable=True)
        if "GOOD" in key or "CANARY" in key:
            return KeyCheck(True, "Connected.")
        return KeyCheck(False, "Anthropic didn't accept this key.")


@pytest.fixture
def env(tmp_path):
    store = MemoryStore()
    creds = Credentials(store, env={})
    checker = FakeChecker()
    settings = Settings(data_dir=tmp_path / "data")
    app = create_app(settings, FakeLLM(), creds, checker)
    with TestClient(app, base_url=BASE_URL) as client:
        yield client, store, creds, checker, settings


def post_key(client, key, headers=ORIGIN):
    return client.post("/api/ai/key", json={"api_key": key}, headers=headers)


# ---------------------------------------------------------------- the user journeys

def test_first_time_setup_shows_not_configured(env):
    client, *_ = env
    st = client.get("/api/ai/status").json()
    assert st == {"configured": False, "source": "none", "verified_at": None, "can_remove": False,
                  "store_error": None, "model": "claude-sonnet-5-5"}
    assert client.get("/api/health").json()["credentials"] is False


def test_valid_key_is_saved_and_never_returned(env):
    client, store, creds, checker, _ = env
    r = post_key(client, f"  {GOOD}\n")  # pasted with whitespace
    assert r.status_code == 200
    body = r.json()
    assert body["configured"] and body["source"] == "credential_store" and body["can_remove"] and body["verified_at"]
    assert GOOD not in r.text and "GOODKEY" not in r.text
    assert store.get(cred_mod.KEY_USER) == GOOD and creds.get_key() == GOOD
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/api/health").json()["credentials"] is True


@pytest.mark.parametrize("key,status,fragment", [
    ("sk-ant-test-BADKEY" + "y" * 40, 400, "didn't accept"),   # rejected by Anthropic
    ("hello world", 400, "doesn't look like"),                  # wrong format: Anthropic is not even called
    ("short", 400, "doesn't look like"),
])
def test_invalid_key_is_not_saved(env, key, status, fragment):
    client, store, _, checker, _ = env
    r = post_key(client, key)
    assert r.status_code == status and fragment in r.json()["detail"]
    assert store.data == {}
    assert key not in r.text
    assert checker.calls == (1 if key.startswith("sk-ant") else 0)


def test_network_failure_is_retryable_and_saves_nothing(env):
    client, store, _, checker, _ = env
    checker.offline = True
    r = post_key(client, GOOD)
    assert r.status_code == 502 and r.json()["retryable"] is True
    assert store.data == {}


def test_restart_finds_the_saved_key(env, tmp_path):
    client, store, *_ = env
    post_key(client, GOOD)
    app2 = create_app(Settings(data_dir=tmp_path / "data"), FakeLLM(), Credentials(store, env={}), FakeChecker())
    with TestClient(app2, base_url=BASE_URL) as c2:
        assert c2.get("/api/ai/status").json()["configured"] is True


def test_replace_and_remove(env):
    client, store, creds, *_ = env
    post_key(client, GOOD)
    v = creds.version
    new = "sk-ant-test-GOODSECOND" + "q" * 40
    assert post_key(client, new).status_code == 200
    assert store.get(cred_mod.KEY_USER) == new and creds.version == v + 1
    r = client.delete("/api/ai/key", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["configured"] is False
    assert store.data == {} and creds.get_key() is None
    assert client.delete("/api/ai/key", headers=ORIGIN).status_code == 200  # removing twice is harmless


def test_environment_variable_takes_precedence(tmp_path):
    creds = Credentials(MemoryStore(), env={"ANTHROPIC_API_KEY": GOOD})
    app = create_app(Settings(data_dir=tmp_path / "d"), FakeLLM(), creds, FakeChecker())
    with TestClient(app, base_url=BASE_URL) as c:
        st = c.get("/api/ai/status").json()
        assert st["configured"] and st["source"] == "environment" and st["can_remove"] is False
        assert post_key(c, GOOD).status_code == 409
        assert c.delete("/api/ai/key", headers=ORIGIN).status_code == 409
        assert GOOD not in c.get("/api/ai/status").text


def test_credential_store_failure_is_reported_safely(tmp_path):
    class BrokenStore(MemoryStore):
        def set(self, user, value):
            raise CredentialStoreError("Could not save to the system credential store (OSError).")

    app = create_app(Settings(data_dir=tmp_path / "d"), FakeLLM(), Credentials(BrokenStore(), env={}), FakeChecker())
    with TestClient(app, base_url=BASE_URL) as c:
        r = post_key(c, GOOD)
        assert r.status_code == 500 and "credential store" in r.json()["detail"] and GOOD not in r.text


# ---------------------------------------------------------------- the LLM client uses the saved key

def test_llm_client_uses_saved_key_and_rebuilds_after_changes():
    creds = Credentials(MemoryStore(), env={})
    llm = AnthropicLLM(Settings(), creds)
    creds.save(GOOD)
    first = llm.client
    assert first.api_key == GOOD and llm.client is first  # cached while unchanged
    other = "sk-ant-test-GOODTHIRD" + "w" * 40
    creds.save(other)
    assert llm.client.api_key == other and llm.client is not first


def _status_error(cls, code):
    req = httpx2.Request("GET", "https://api.anthropic.com/v1/models/x")
    return cls("err", response=httpx2.Response(code, request=req), body=None)


@pytest.mark.parametrize("exc,ok,fragment,retry", [
    (None, True, "Connected", False),
    (_status_error(anthropic.AuthenticationError, 401), False, "didn't accept", False),
    (_status_error(anthropic.PermissionDeniedError, 403), False, "isn't allowed", False),
    (_status_error(anthropic.NotFoundError, 404), False, "isn't available", False),
    (_status_error(anthropic.RateLimitError, 429), False, "rate-limiting", True),
    (anthropic.APIConnectionError(request=httpx2.Request("GET", "https://api.anthropic.com")), False, "Couldn't reach", True),
    (RuntimeError(CANARY), False, "Something went wrong", True),  # unexpected error text is never echoed
])
def test_check_key_maps_results_without_leaking(monkeypatch, exc, ok, fragment, retry):
    seen = {}

    class FakeModels:
        def retrieve(self, model):
            seen["model"] = model
            if exc:
                raise exc

    class FakeClient:
        def __init__(self, api_key, **kw):
            seen["key"] = api_key
            self.models = FakeModels()

        def close(self):
            pass

    monkeypatch.setattr(llm_mod.anthropic, "Anthropic", FakeClient)
    r = check_key(CANARY, "claude-sonnet-5-5")
    assert (r.ok, r.retryable) == (ok, retry) and fragment in r.message
    assert CANARY not in r.message and seen == {"key": CANARY, "model": "claude-sonnet-5-5"}


# ---------------------------------------------------------------- request protection

@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": "http://127.0.0.1:9999"},           # different port = different origin
    {"Referer": "https://evil.example/page"},
])
def test_cross_site_requests_are_blocked(env, headers):
    client, store, *_ = env
    r = post_key(client, GOOD, headers=headers)
    assert r.status_code == 403 and store.data == {}
    assert client.delete("/api/ai/key", headers=headers).status_code == 403
    assert client.post("/api/courses", json={"name": "x"}, headers=headers).status_code == 403  # whole app


def test_dns_rebinding_host_is_rejected(env):
    client, *_ = env
    assert client.get("/api/ai/status", headers={"Host": "evil.example:8765"}).status_code == 400
    assert client.get("/", headers={"Host": "attacker.test"}).status_code == 400
    for ok_host in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
        assert client.get("/api/ai/status", headers={"Host": ok_host}).status_code == 200


def test_same_origin_requests_work(env):
    client, *_ = env
    assert post_key(client, GOOD, headers={"Origin": BASE_URL}).status_code == 200
    assert client.post("/api/courses", json={"name": "SE"}, headers={"Referer": BASE_URL + "/"}).status_code == 201


# ---------------------------------------------------------------- the key never leaks

def test_key_never_appears_in_responses_logs_or_database(env, caplog):
    client, store, creds, checker, settings = env
    caplog.set_level(logging.DEBUG)
    seen = []

    def record(r):
        seen.append(r.text + " " + " ".join(f"{k}:{v}" for k, v in r.headers.items()))
        return r

    record(post_key(client, CANARY + " extra words"))                        # bad format
    record(client.post("/api/ai/key", json={"api_key": CANARY * 20}, headers=ORIGIN))   # too long -> 422
    record(client.post("/api/ai/key", json={"key": CANARY}, headers=ORIGIN))            # wrong field -> 422
    record(client.post("/api/ai/key", content=f'{{"api_key": "{CANARY}"', headers={**ORIGIN, "Content-Type": "application/json"}))  # bad JSON
    record(post_key(client, CANARY, headers={"Origin": "https://evil.example"}))        # blocked
    record(post_key(client, CANARY))                                         # success
    record(client.get("/api/ai/status"))
    record(client.get("/api/health"))
    record(client.get("/"))
    record(client.delete("/api/ai/key", headers=ORIGIN))

    for text in seen:
        assert CANARY not in text and "LEAKCANARY" not in text
    assert all("LEAKCANARY" not in rec.getMessage() for rec in caplog.records)
    for path in settings.data_dir.rglob("*"):
        if path.is_file():
            assert b"LEAKCANARY" not in path.read_bytes(), path


def test_secret_model_hides_value_in_repr():
    from aitutor.app import ApiKeyIn
    m = ApiKeyIn(api_key=CANARY)
    assert "LEAKCANARY" not in repr(m) and "LEAKCANARY" not in str(m.model_dump())


# ---------------------------------------------------------------- the real Windows credential store

def test_real_credential_store_round_trip():
    """Uses a throwaway entry (never the user's key) in the real OS keyring; skipped if none is available."""
    import keyring
    from keyring.backends import fail

    if isinstance(keyring.get_keyring(), fail.Keyring):
        pytest.skip("no OS credential store available")
    store = KeyringStore(service=f"AITutor-test-{uuid.uuid4().hex[:8]}")
    try:
        assert store.get(cred_mod.KEY_USER) is None
        store.set(cred_mod.KEY_USER, "sk-ant-test-roundtrip-not-a-real-key")
        assert store.get(cred_mod.KEY_USER) == "sk-ant-test-roundtrip-not-a-real-key"
    finally:
        store.delete(cred_mod.KEY_USER)
    assert store.get(cred_mod.KEY_USER) is None
