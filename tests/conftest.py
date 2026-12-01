"""Shared test setup: never touch the real Windows Credential Manager or a real ANTHROPIC_API_KEY."""
import pytest

from aitutor import credentials


@pytest.fixture(autouse=True)
def isolated_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store = credentials.MemoryStore()
    # Every Credentials() created during a test uses this shared in-memory store instead of the OS keyring.
    monkeypatch.setattr(credentials, "KeyringStore", lambda *a, **k: store)
    return store
