"""The test suite can never use the real study data folder (./data). These tests only build path strings; they never
open, list or resolve the real folder."""
import os
import tempfile

import pytest

from aitutor.config import Settings

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DATA = os.path.join(PROJECT, "data")
DEFAULT_AT_IMPORT = os.environ.get("AITUTOR_DATA_DIR", "")  # what collection-time code would get


@pytest.mark.parametrize("path", [REAL_DATA, REAL_DATA + os.sep, os.path.join(REAL_DATA, "files"),
                                  os.path.join(PROJECT, ".", "data"), REAL_DATA.upper()])
def test_settings_refuse_the_real_data_folder(path):
    with pytest.raises(RuntimeError, match="real study data"):
        Settings(data_dir=path)


def test_relative_data_path_from_the_project_folder_is_refused(monkeypatch):
    monkeypatch.chdir(PROJECT)
    with pytest.raises(RuntimeError, match="real study data"):
        Settings(data_dir="data")


def test_similarly_named_folders_are_allowed(tmp_path):
    assert Settings(data_dir=os.path.join(PROJECT, "data_backup_test_only")).data_dir  # not created, only named
    assert Settings(data_dir=tmp_path / "data").data_dir == tmp_path / "data"


def test_default_data_dir_is_temporary_at_collection_and_in_tests():
    # realpath on both sides: Windows may report the temp folder in short 8.3 form (e.g. C:\Users\RUNNER~1\...).
    # Only temporary folders are resolved here; the real data folder is compared as a plain string.
    temp = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    for path in (DEFAULT_AT_IMPORT, str(Settings().data_dir)):
        assert path and os.path.normcase(os.path.realpath(path)).startswith(temp)
        assert not os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(REAL_DATA))
