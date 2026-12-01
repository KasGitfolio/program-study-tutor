"""Real-browser tests (headless Chrome/Edge over the DevTools protocol, no npm packages).

* Display panel layout — regression guard for the panel being clipped by the sidebar.
* API-key setup flow — welcome screen, invalid/valid key, reload, Settings replace/remove, and no key in the browser.

Skipped automatically when Node.js or a Chromium-based browser is not installed. Set CHROME_PATH to choose a browser.
The app runs against a temp database and an in-memory credential store (never the real Windows Credential Manager).
"""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from aitutor.app import create_app
from aitutor.config import Settings
from aitutor.credentials import Credentials, MemoryStore
from aitutor.llm import KeyCheck

from .fakes import FakeLLM

BROWSER_DIR = Path(__file__).parent / "browser"
GOOD = "sk-ant-test-GOODbrowser" + "k" * 40
BAD = "sk-ant-test-WRONGbrowser" + "b" * 40
CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_browser() -> str | None:
    for c in CANDIDATES:
        if c and Path(c).exists():
            return c
    return shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("msedge")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


BROWSER = find_browser()
pytestmark = pytest.mark.skipif(not BROWSER or not shutil.which("node"), reason="needs Node.js and Chrome/Edge")


def fake_checker(key, model):
    return KeyCheck(True, "Connected.") if "GOOD" in key else KeyCheck(False, "Anthropic didn't accept this key.")


def run_app_and_script(tmp, script, *args) -> dict:
    """Start the app on a free port, a fresh headless browser profile, run a CDP script, return its JSON."""
    app_port, cdp_port = free_port(), free_port()
    creds = Credentials(MemoryStore(), env={})
    app = create_app(Settings(data_dir=tmp / "data"), FakeLLM(), creds, fake_checker)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=app_port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    browser = subprocess.Popen([BROWSER, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                                f"--remote-debugging-port={cdp_port}", f"--user-data-dir={tmp / 'profile'}", "about:blank"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        out = subprocess.run(["node", str(BROWSER_DIR / script), str(cdp_port), f"http://127.0.0.1:{app_port}", *args],
                             capture_output=True, text=True, timeout=180)
        assert out.returncode == 0, out.stderr[-2000:]
        result = json.loads(out.stdout.strip().splitlines()[-1])
        result["_store"] = dict(creds.store.data)
        return result
    finally:
        browser.terminate()
        try:
            browser.wait(timeout=10)
        except subprocess.TimeoutExpired:
            browser.kill()
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------- Display panel

@pytest.fixture(scope="module")
def measurements(tmp_path_factory):
    return run_app_and_script(tmp_path_factory.mktemp("display"), "display_panel.mjs")


def _label(r):
    return f"{r['w']}x{r['h']} at {round(r['scale'] * 100)}%"


def test_display_panel_is_never_cut_off(measurements):
    assert len(measurements["results"]) == 6
    for r in measurements["results"]:
        assert r["visible"], _label(r)
        assert r["inViewport"], f"panel leaves the window at {_label(r)}: {r['panel']}"
        assert r["outsidePanel"] == [], f"controls spill out of the panel at {_label(r)}: {r['outsidePanel']}"
        assert r["roundButtons"], f"A-/A+ buttons squashed at {_label(r)}"
        assert r["sidebarOverflow"] == "visible", "overflow on .sidebar clips the panel"


def test_display_panel_stays_inside_the_desktop_sidebar(measurements):
    for r in measurements["results"]:
        if r["w"] > 900:  # below 900px the sidebar becomes a top bar and the panel drops down instead
            assert r["inSidebar"], f"panel wider than the sidebar at {_label(r)}: {r['panel']} vs {r['sidebar']}"


def test_display_controls_work(measurements):
    c = measurements["controls"]
    assert abs(c["largerScale"] - 1.05) < 1e-9
    assert abs(c["rootFontPx"] - 16.8) < 0.05
    assert c["resetScale"] == 1
    assert c["darkTheme"] == "dark"
    assert c["systemTheme"] is None
    assert c["closedByEscape"] is True


def test_no_javascript_errors(measurements):
    assert measurements["errors"] == []


# ---------------------------------------------------------------- API-key setup flow

@pytest.fixture(scope="module")
def setup_flow(tmp_path_factory):
    return run_app_and_script(tmp_path_factory.mktemp("setup"), "setup_flow.mjs", GOOD, BAD)


def test_first_launch_shows_welcome_with_password_field(setup_flow):
    assert setup_flow["redirectedToSetup"] is True
    assert setup_flow["inputType"] == "password"
    assert setup_flow["bannerShown"] is True


def test_invalid_key_shows_error_and_stays(setup_flow):
    assert "didn't accept" in setup_flow["invalidError"]
    assert setup_flow["stillOnSetup"] is True
    assert setup_flow["badKeyInErrorText"] is False


def test_valid_key_connects_and_opens_dashboard(setup_flow):
    assert setup_flow["wentToDashboard"] is True
    assert setup_flow["bannerHiddenAfter"] is True
    assert setup_flow["postOrigin"] and setup_flow["postOrigin"].startswith("http://127.0.0.1:")  # real Chrome Origin accepted


def test_reload_goes_straight_to_dashboard(setup_flow):
    assert setup_flow["afterReloadHash"] in ("", "#/dashboard")


def test_settings_replace_and_remove(setup_flow):
    assert setup_flow["settingsConnected"] is True
    assert "Connected" in setup_flow["settingsText"]
    assert setup_flow["replaced"] is True
    assert setup_flow["removed"] is True
    assert setup_flow["bannerBackAfterRemove"] is True
    assert setup_flow["_store"] == {}  # removed from the (in-memory) credential store


def test_key_never_kept_in_the_browser(setup_flow):
    assert setup_flow["goodKeyLeakedAfterConnect"] is False
    assert setup_flow["goodKeyLeakedOnSettings"] is False
    assert setup_flow["secondLeaked"] is False
    assert setup_flow["keyInAnyUrl"] is False
    assert setup_flow["errors"] == []
