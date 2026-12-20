"""The glass logo reveal and the in-app launch splash.

The splash exists only inside the Android app and must never trap anyone: a splash that
fails to leave would lock people out of a payments app. app-splash.js is run for real under
Node against a minimal fake page, with fake timers, so every safety rule is exercised.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
SCRIPT = (WEB / "app-splash.js").read_text(encoding="utf-8")
CSS = (WEB / "logo-glass.css").read_text(encoding="utf-8")
CAP = json.loads((WEB.parents[1] / "capacitor.config.json").read_text(encoding="utf-8"))
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

APP_UA = "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36 MELODEXApp"
BROWSER_UA = "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36"

HARNESS = r"""
let now = 0, timers = [], seq = 0;
const listeners = {};
const classes = () => { const s = new Set(); return { add: c => s.add(c), contains: c => s.has(c) }; };
const splash = { className: "", classList: classes(), attrs: {}, parentNode: null, listeners: {},
  setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(n, f) { this.listeners[n] = f; }, innerHTML: "" };
const body = { appendChild(c) { c.parentNode = body; body.kids.push(c); }, removeChild(c) { body.kids = body.kids.filter(k => k !== c); c.parentNode = null; }, kids: [] };
const store = {};
global.Date = { now: () => now };
global.document = { readyState: INPUT.readyState, body, documentElement: body,
  createElement: () => splash };
global.window = { navigator: { userAgent: INPUT.ua },
  sessionStorage: INPUT.noStorage ? { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } }
    : { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } },
  setTimeout: (f, ms) => { timers.push({ f, at: now + ms, id: ++seq }); return seq; },
  addEventListener: (n, f) => { listeners[n] = f; } };
if (INPUT.seen) store["melodex_splash_seen"] = "1";
if (INPUT.appendFails) body.appendChild = () => { throw new Error("no body"); };
eval(SCRIPT);
const advance = ms => { const end = now + ms; for (;;) { const due = timers.filter(t => t.at <= end).sort((a, b) => a.at - b.at)[0];
  if (!due) break; timers = timers.filter(t => t !== due); now = due.at; due.f(); } now = end; };
const snap = () => ({ present: body.kids.length, fading: splash.classList.contains("mlx-splash-out"), seen: store["melodex_splash_seen"] || null });
const out = [snap()];
for (const step of INPUT.steps) {
  if (step.load) listeners.load && listeners.load();
  if (step.error) listeners.error && listeners.error();
  if (step.tap) splash.listeners.click && splash.listeners.click();
  if (step.wait) advance(step.wait);
  out.push(snap());
}
console.log(JSON.stringify(out));
"""


def run(**kw):
    inp = {"ua": APP_UA, "readyState": "loading", "steps": [], "seen": False, "noStorage": False, "appendFails": False}
    inp.update(kw)
    script = f"const INPUT = {json.dumps(inp)}; const SCRIPT = {json.dumps(SCRIPT)};\n{HARNESS}"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


@needs_node
def test_a_normal_browser_never_sees_the_splash():
    assert run(ua=BROWSER_UA, steps=[{"wait": 5000}])[0]["present"] == 0


@needs_node
def test_the_app_shows_the_splash_straight_away():
    assert run()[0]["present"] == 1


@needs_node
def test_it_stays_long_enough_for_the_reveal_to_finish():
    r = run(steps=[{"load": True, "wait": 800}])
    assert r[1]["fading"] is False, "dismissed before the glass reveal could finish"


@needs_node
def test_it_leaves_once_the_page_has_loaded():
    r = run(steps=[{"load": True, "wait": 1500}, {"wait": 700}])
    assert r[1]["fading"] is True and r[2]["present"] == 0


@needs_node
def test_a_stalled_page_cannot_trap_the_splash():
    """The load event never comes (hung network): the hard limit still removes it."""
    r = run(steps=[{"wait": 4400}, {"wait": 700}, {"wait": 700}])
    assert r[1]["fading"] is False
    assert r[2]["fading"] is True and r[3]["present"] == 0


@needs_node
def test_a_tap_dismisses_it_immediately():
    r = run(steps=[{"tap": True, "wait": 600}])
    assert r[1]["fading"] is True and r[1]["present"] == 0


@needs_node
def test_a_script_error_removes_it_instead_of_trapping_the_user():
    assert run(steps=[{"error": True, "wait": 600}])[1]["present"] == 0


@needs_node
def test_it_is_shown_once_per_launch_not_on_every_page():
    assert run(seen=True)[0]["present"] == 0


@needs_node
def test_it_marks_itself_as_seen_when_it_goes_away():
    assert run(steps=[{"load": True, "wait": 1500}])[1]["seen"] == "1"


@needs_node
def test_blocked_storage_does_not_break_it_or_trap_it():
    r = run(noStorage=True, steps=[{"load": True, "wait": 1500}, {"wait": 700}])
    assert r[0]["present"] == 1 and r[2]["present"] == 0


@needs_node
def test_a_page_that_is_already_loaded_still_dismisses_it():
    r = run(readyState="complete", steps=[{"wait": 1500}, {"wait": 700}])
    assert r[2]["present"] == 0


@needs_node
def test_it_hides_from_screen_readers():
    script = f"const INPUT = {json.dumps({'ua': APP_UA, 'readyState': 'loading', 'steps': [], 'seen': False, 'noStorage': False, 'appendFails': False})}; const SCRIPT = {json.dumps(SCRIPT)};\n{HARNESS.replace('console.log(JSON.stringify(out));', 'console.log(JSON.stringify(splash.attrs));')}"
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out.get("aria-hidden") == "true"


# ------------------------------------------------------------- static contracts
def test_the_app_marks_itself_in_its_user_agent():
    assert CAP.get("appendUserAgent") == "MELODEXApp"
    assert re.search(r"MELODEXApp", SCRIPT), "the splash must look for the marker the app sends"


def test_the_animation_runs_once_and_respects_reduced_motion():
    assert "mlx-glass-in" in CSS and "mlx-glass-sweep" in CSS
    assert "infinite" not in CSS, "the reveal must play once, not loop"
    reduced = CSS[CSS.index("prefers-reduced-motion"):]
    assert "animation: none" in reduced


def test_the_logo_effect_only_uses_cheap_properties():
    animated = re.findall(r"@keyframes[^{]+\{([\s\S]*?\n\})\n", CSS)
    for block in animated:
        for prop in re.findall(r"([a-z-]+)\s*:", block):
            assert prop in {"opacity", "filter", "transform"}, f"{prop} animates layout and janks cheap phones"


def test_the_splash_cannot_cover_the_page_for_long():
    assert re.search(r"MAX_MS\s*=\s*4500", SCRIPT)
    assert "setTimeout(dismiss, MAX_MS)" in SCRIPT


def test_every_user_page_with_the_logo_loads_the_effect():
    for name in ("index.html", "login.html", "register.html", "forgot-password.html", "reset-password.html"):
        html = (WEB / name).read_text(encoding="utf-8")
        assert "/logo-glass.css" in html and "logo-mark" in html, name


def test_the_splash_script_is_on_the_pages_people_open_in_the_app():
    for name in ("index.html", "login.html", "dashboard.html", "wallet.html", "buy-data.html"):
        assert "/app-splash.js" in (WEB / name).read_text(encoding="utf-8"), name


def test_the_self_contained_offline_page_stays_free_of_extra_files():
    offline = (WEB / "offline.html").read_text(encoding="utf-8")
    assert "app-splash.js" not in offline and "logo-glass.css" not in offline
