"""Shared test setup: never touch the real study data, the real Windows Credential Manager or a real
ANTHROPIC_API_KEY.

The data guard is installed when this file is imported, i.e. before pytest collects any test module, so it also
covers Settings objects created at import/collection time and Settings given an explicit data_dir. It only compares
path strings; it never opens, lists or resolves the real data folder."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from aitutor import config, credentials

REAL_DATA_DIR = os.path.normcase(os.path.abspath(Path(__file__).parent.parent / "data"))

# Default data dir for anything created before the per-test fixture below runs (e.g. during collection).
_SESSION_DIR = tempfile.mkdtemp(prefix="aitutor-tests-")
atexit.register(shutil.rmtree, _SESSION_DIR, ignore_errors=True)
os.environ["AITUTOR_DATA_DIR"] = os.path.join(_SESSION_DIR, "default-data")


def is_real_data_path(path) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    return p == REAL_DATA_DIR or p.startswith(REAL_DATA_DIR + os.sep)


_original_post_init = config.Settings.__post_init__


def _guarded_post_init(self):
    _original_post_init(self)
    if is_real_data_path(self.data_dir):
        raise RuntimeError(f"Tests must never use the real study data folder ({self.data_dir}).")


config.Settings.__post_init__ = _guarded_post_init


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    # A Settings() created without an explicit data_dir gets a fresh temporary folder for every test.
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(tmp_path / "default-data"))
    # OCR is off unless a test asks for it, so results are the same on machines with and without Tesseract.
    monkeypatch.setenv("AITUTOR_TESSERACT_CMD", str(tmp_path / "no-tesseract.exe"))


@pytest.fixture(autouse=True)
def isolated_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store = credentials.MemoryStore()
    # Every Credentials() created during a test uses this shared in-memory store instead of the OS keyring.
    monkeypatch.setattr(credentials, "KeyringStore", lambda *a, **k: store)
    return store
