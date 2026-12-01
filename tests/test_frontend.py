"""Frontend checks: page wiring, display settings (dark mode + text size), colour contrast, and the JS unit tests."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aitutor.app import create_app
from aitutor.config import Settings

from .fakes import BASE_URL, FakeLLM

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "aitutor" / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "style.css").read_text(encoding="utf-8")


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "data"), FakeLLM()), base_url=BASE_URL) as c:
        yield c


# ---------------------------------------------------------------- page wiring

def test_prefs_load_before_first_paint_and_scripts_are_external():
    head = INDEX.split("</head>")[0]
    assert '<script src="/static/prefs.js"></script>' in head  # blocking on purpose: no theme flash
    assert head.index("prefs.js") < head.index("core.js")
    # CSP forbids inline scripts/styles: every <script> must have src, and no style="" attributes.
    assert all("src=" in tag for tag in re.findall(r"<script[^>]*>", INDEX))
    assert "style=" not in INDEX


def test_every_referenced_static_file_is_served(client):
    refs = re.findall(r'(?:src|href)="(/static/[^"]+)"', INDEX)
    assert len(refs) >= 9
    for ref in refs:
        r = client.get(ref)
        assert r.status_code == 200, ref
    assert "script-src 'self'" in client.get("/").headers["content-security-policy"]


def test_display_controls_present_and_accessible():
    for needed in ['id="display-toggle"', 'aria-controls="display-panel"', 'aria-expanded="false"',
                   'name="theme" value="light"', 'name="theme" value="dark"', 'name="theme" value="system"',
                   'id="text-size"', 'id="text-smaller"', 'id="text-larger"', 'id="text-reset"']:
        assert needed in INDEX, needed
    assert 'aria-label="Smaller text"' in INDEX and 'aria-label="Larger text"' in INDEX


def test_text_size_scales_the_whole_layout():
    assert "html { font-size: calc(100% * var(--text-scale)); }" in CSS
    # Sizes are rem-based so they follow the text-size setting; px is only for hairlines/shadows.
    rules = "\n".join(l for l in CSS.splitlines() if not l.lstrip().startswith("@media"))  # breakpoints stay px
    px_sizes = re.findall(r"(?:font-size|padding|width|height|gap|margin)[^;{}]*?\b(\d{2,})px", rules)
    assert px_sizes == [], f"fixed px sizes found: {px_sizes}"


# ---------------------------------------------------------------- colour contrast (WCAG AA)

def _block(selector: str) -> str:
    start = CSS.index(selector)
    return CSS[start: CSS.index("}", start)]


def _vars(block: str) -> dict:
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block))


def _lum(hex_: str) -> float:
    rgb = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


LIGHT = _vars(_block(":root {"))
DARK = {**LIGHT, **_vars(_block(':root[data-theme="dark"] {'))}
PAIRS = [("text", "bg"), ("text", "surface"), ("text", "surface-2"), ("muted", "surface"), ("muted", "bg"),
         ("accent", "surface"), ("accent-text", "accent"), ("accent", "accent-soft"), ("teal", "teal-soft"),
         ("amber", "amber-soft"), ("coral", "coral-soft"), ("violet", "violet-soft"), ("green", "green-soft")]


@pytest.mark.parametrize("theme,tokens", [("light", LIGHT), ("dark", DARK)])
@pytest.mark.parametrize("fg,bg", PAIRS)
def test_text_colours_meet_wcag_aa(theme, tokens, fg, bg):
    ratio = contrast(tokens[fg], tokens[bg])
    assert ratio >= 4.5, f"{theme}: --{fg} on --{bg} is {ratio:.2f}:1"


def test_dark_theme_follows_system_unless_light_is_chosen():
    media = CSS[CSS.index("@media (prefers-color-scheme: dark)"):]
    assert media.lstrip("@media (prefers-color-scheme: dark) {").lstrip().startswith(':root:not([data-theme="light"])')
    assert _vars(_block(':root:not([data-theme="light"]) {')) == _vars(_block(':root[data-theme="dark"] {'))


@pytest.mark.parametrize("selector", [":root {", ':root[data-theme="dark"] {'])
def test_white_text_readable_on_hero_and_sidebar(selector):
    block = _block(selector)
    hero = re.search(r"--hero: linear-gradient\(([^;]+)\);", block).group(1)
    for stop in re.findall(r"#[0-9a-fA-F]{6}", hero):
        assert contrast("#ffffff", stop) >= 4.5, f"hero stop {stop}"
    side = re.search(r"--sidebar: linear-gradient\(([^;]+)\);", block).group(1)
    muted = re.search(r"--sidebar-muted: (#[0-9a-fA-F]{6})", block).group(1)
    for stop in re.findall(r"#[0-9a-fA-F]{6}", side):
        assert contrast(muted, stop) >= 4.5, f"sidebar text on {stop}"


# ---------------------------------------------------------------- JavaScript unit tests

@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_javascript_unit_tests_pass():
    files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests" / "js").glob("*.test.mjs"))
    assert files, "no JavaScript test files found"
    # Explicit file list: older Node versions (e.g. 22) don't accept a directory after --test.
    r = subprocess.run(["node", "--test", *files], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
