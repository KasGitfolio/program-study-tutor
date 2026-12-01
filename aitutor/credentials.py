"""Anthropic API key storage — backend only.

The key lives in the operating system's credential store (Windows Credential Manager via `keyring`), never in
SQLite, config files, the browser, URLs or logs. An ANTHROPIC_API_KEY environment variable, if set, takes
precedence (useful for development) and cannot be removed from the app.

Nothing in this module logs or returns the key except `get_key()`, which only the LLM client calls.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

SERVICE = "AITutor"
KEY_USER = "anthropic_api_key"
VERIFIED_USER = "anthropic_api_key_verified_at"  # timestamp only, not secret
ENV_VAR = "ANTHROPIC_API_KEY"

# Anthropic keys look like "sk-ant-..." — validated loosely so future formats still work.
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{20,300}$")


class CredentialStoreError(RuntimeError):
    """The OS credential store is unavailable or refused the operation (message never contains the key)."""


class Store(Protocol):
    def get(self, user: str) -> str | None: ...
    def set(self, user: str, value: str) -> None: ...
    def delete(self, user: str) -> None: ...


class KeyringStore:
    """Windows Credential Manager (or the platform's keyring) via the `keyring` package."""

    def __init__(self, service: str = SERVICE):
        self.service = service

    def get(self, user: str) -> str | None:
        import keyring
        try:
            return keyring.get_password(self.service, user)
        except Exception as exc:  # never include values in the message
            raise CredentialStoreError(f"Could not read from the system credential store ({exc.__class__.__name__}).") from None

    def set(self, user: str, value: str) -> None:
        import keyring
        try:
            keyring.set_password(self.service, user, value)
        except Exception as exc:
            raise CredentialStoreError(f"Could not save to the system credential store ({exc.__class__.__name__}).") from None

    def delete(self, user: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError
        try:
            keyring.delete_password(self.service, user)
        except PasswordDeleteError:
            pass  # already gone
        except Exception as exc:
            raise CredentialStoreError(f"Could not delete from the system credential store ({exc.__class__.__name__}).") from None


class MemoryStore:
    """In-memory store for tests."""

    def __init__(self):
        self.data: dict[str, str] = {}

    def get(self, user):
        return self.data.get(user)

    def set(self, user, value):
        self.data[user] = value

    def delete(self, user):
        self.data.pop(user, None)


@dataclass
class Status:
    configured: bool
    source: str            # "environment" | "credential_store" | "none"
    verified_at: str | None
    can_remove: bool
    store_error: str | None = None

    def as_dict(self) -> dict:
        return {"configured": self.configured, "source": self.source, "verified_at": self.verified_at,
                "can_remove": self.can_remove, "store_error": self.store_error}


def looks_like_key(key: str) -> bool:
    return bool(_KEY_RE.match(key))


class Credentials:
    """Single place the app asks for the key. Thread-safe; the version number lets the LLM client rebuild
    itself when the key is replaced or removed."""

    def __init__(self, store: Store | None = None, env: dict | None = None):
        self.store = store or KeyringStore()
        self._env = env if env is not None else os.environ
        self._lock = threading.Lock()
        self.version = 0

    def _env_key(self) -> str | None:
        v = (self._env.get(ENV_VAR) or "").strip()
        return v or None

    def get_key(self) -> str | None:
        env = self._env_key()
        if env:
            return env
        try:
            return self.store.get(KEY_USER)
        except CredentialStoreError:
            return None

    def status(self) -> Status:
        if self._env_key():
            return Status(True, "environment", None, can_remove=False)
        try:
            key = self.store.get(KEY_USER)
            verified = self.store.get(VERIFIED_USER) if key else None
        except CredentialStoreError as exc:
            return Status(False, "none", None, can_remove=False, store_error=str(exc))
        return Status(bool(key), "credential_store" if key else "none", verified, can_remove=bool(key))

    def save(self, key: str) -> None:
        with self._lock:
            self.store.set(KEY_USER, key)
            self.store.set(VERIFIED_USER, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            self.version += 1

    def delete(self) -> None:
        with self._lock:
            self.store.delete(KEY_USER)
            self.store.delete(VERIFIED_USER)
            self.version += 1
