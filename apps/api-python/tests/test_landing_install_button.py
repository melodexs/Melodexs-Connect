"""The welcome page's "Install the app on Android" button.

Android Chrome can install a web app with one tap, but only after it fires its
own install event, which can take a while or never come. The welcome page had no
install control at all, so a visitor saw nothing to press. The button is now
always present for Android visitors, never for iPhone (which has no install API)
or desktop, and falls back to steps when Chrome has not offered the prompt.

landing-install.js is run for real under Node against a minimal fake page; the
static wiring checks run even when Node is missing.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
SCRIPT = (WEB / "landing-install.js").read_text(encoding="utf-8")
PWA = (WEB / "pwa.js").read_text(encoding="utf-8")
CSS = (WEB / "styles.css").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
const classes = (hidden) => { const s = new Set(hidden ? ["hidden"] : []);
  return { add: c => s.add(c), remove: c => s.delete(c), contains: c => s.has(c),
           toggle: (c, on) => { (on === undefined ? !s.has(c) : on) ? s.add(c) : s.delete(c); } }; };
const el = (hidden) => { const handlers = {}; const children = [];
  return { classList: classes(hidden), textContent: "", disabled: false, children,
    addEventListener: (n, f) => { handlers[n] = f; }, click: () => handlers.click && handlers.click(),
    appendChild: c => { children.push(c); }, createdFrom: null }; };
const page = { landingInstall: el(true), landingInstallButton: el(false), landingInstallSteps: el(true), landingInstallCopy: el(true) };
global.document = { readyState: "complete", getElementById: id => page[id] || null,
  createElement: () => ({ textContent: "" }), addEventListener: () => {} };
const log = { prompted: 0, copied: 0, outcome: INPUT.outcome };
global.window = { MELODEXS_INSTALL: {
  platform: () => INPUT.platform, isStandalone: () => INPUT.standalone, canPrompt: () => INPUT.canPrompt,
  advice: () => ({ steps: INPUT.steps }),
  promptInstall: () => { log.prompted++; return Promise.resolve(INPUT.outcome); },
  copyLink: () => { log.copied++; } } };
eval(SCRIPT);
const out = () => ({ boxHidden: page.landingInstall.classList.contains("hidden"),
  stepsHidden: page.landingInstallSteps.classList.contains("hidden"),
  copyHidden: page.landingInstallCopy.classList.contains("hidden"),
  steps: page.landingInstallSteps.children.length, prompted: log.prompted, copied: log.copied,
  label: page.landingInstallButton.textContent, disabled: page.landingInstallButton.disabled });
(async () => { const trace = [out()];
  for (const action of INPUT.actions) { if (action === "tap") page.landingInstallButton.click();
    if (action === "copy") page.landingInstallCopy.click();
    await new Promise(r => setTimeout(r, 5)); trace.push(out()); }
  console.log(JSON.stringify(trace)); })();
"""


def run(**kw):
    inp = {"platform": "android", "standalone": False, "canPrompt": False, "steps": ["a", "b"],
           "outcome": "accepted", "actions": []}
    inp.update(kw)
    script = f"const INPUT = {json.dumps(inp)}; const SCRIPT = {json.dumps(SCRIPT)};\n{HARNESS}"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


@needs_node
def test_the_button_is_shown_to_android_visitors():
    assert run()[0]["boxHidden"] is False


@needs_node
@pytest.mark.parametrize("platform", ["ios", "desktop"])
def test_it_is_never_shown_on_iphone_or_desktop(platform):
    assert run(platform=platform)[0]["boxHidden"] is True


@needs_node
def test_it_is_hidden_once_the_app_is_already_installed():
    assert run(standalone=True)[0]["boxHidden"] is True


@needs_node
def test_a_tap_with_the_chrome_prompt_opens_the_real_install_prompt():
    trace = run(canPrompt=True, actions=["tap"])
    assert trace[-1]["prompted"] == 1
    assert trace[-1]["stepsHidden"] is True


@needs_node
def test_after_installing_the_button_confirms_and_cannot_be_pressed_again():
    last = run(canPrompt=True, outcome="accepted", actions=["tap"])[-1]
    assert last["disabled"] is True and "Installed" in last["label"]


@needs_node
def test_declining_the_prompt_shows_the_steps_instead_of_nothing():
    last = run(canPrompt=True, outcome="dismissed", actions=["tap"])[-1]
    assert last["stepsHidden"] is False and last["steps"] == 2


@needs_node
def test_without_the_chrome_prompt_a_tap_shows_steps_and_never_calls_it():
    trace = run(canPrompt=False, actions=["tap"])
    assert trace[-1]["prompted"] == 0 and trace[-1]["stepsHidden"] is False and trace[-1]["steps"] == 2


@needs_node
def test_a_second_tap_hides_the_steps_again():
    assert run(actions=["tap", "tap"])[-1]["stepsHidden"] is True


@needs_node
def test_the_copy_link_button_only_appears_when_the_steps_ask_for_it():
    with_copy = run(steps=["Tap Copy link below.", "Open Chrome."], actions=["tap"])[-1]
    without = run(steps=["Tap the menu.", "Tap Install."], actions=["tap"])[-1]
    assert with_copy["copyHidden"] is False and without["copyHidden"] is True


@needs_node
def test_copy_link_calls_the_shared_copy_function():
    assert run(steps=["Tap Copy link below."], actions=["tap", "copy"])[-1]["copied"] == 1


@needs_node
def test_a_missing_install_api_does_not_break_the_page():
    script = f"global.window = {{}}; global.document = {{ readyState: 'complete', getElementById: () => null, addEventListener() {{}} }}; eval({json.dumps(SCRIPT)}); console.log('ok');"
    assert subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30).stdout.strip() == "ok"


def test_the_welcome_page_has_the_button_and_loads_the_script():
    for element_id in ("landingInstall", "landingInstallButton", "landingInstallSteps", "landingInstallCopy"):
        assert f'id="{element_id}"' in INDEX
    assert '<script src="/landing-install.js" defer></script>' in INDEX
    assert "/pwa.js" in INDEX, "the install API comes from pwa.js"


def test_the_button_ships_hidden_so_iphone_and_desktop_never_flash_it():
    assert re.search(r'id="landingInstall"[^>]*class="[^"]*hidden|class="[^"]*hidden[^"]*"[^>]*id="landingInstall"', INDEX)


def test_the_button_sits_with_the_main_call_to_action_buttons():
    cta = INDEX.index('class="landing-cta hero-pop"')
    assert cta < INDEX.index('id="landingInstall"') < INDEX.index('class="hero-trust')


def test_pwa_exposes_the_shared_advice_and_copy_for_the_page():
    assert "advice: () => installAdvice(" in PWA and "copyLink: copyLink" in PWA


def test_the_button_is_styled_for_keyboard_users_too():
    assert ".landing-install .btn-install:focus-visible" in CSS
