"""The install page and the QR code that opens it.

A QR code is just a link. If the committed image ever pointed somewhere else, or
the page it opens broke, a printed code would send customers to the wrong place
and cannot be recalled. These tests pin the address, the image, the page and the
way each kind of phone is handled.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
URL = "https://melodex.com.ng/install.html"
PAGE = (WEB / "install.html").read_text(encoding="utf-8")
SCRIPT = (WEB / "install-page.js").read_text(encoding="utf-8")
SVG = (WEB / "images" / "install-qr.svg").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
SITEMAP = (WEB / "sitemap.xml").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


# ----------------------------------------------------------------- the QR image
def test_the_qr_svg_is_exactly_what_the_address_generates():
    """Regenerates the code from the address and compares it to the committed file,
    so the image cannot drift from the link without the build noticing."""
    segno = pytest.importorskip("segno")
    fresh = segno.make(URL, error="h")
    from io import BytesIO
    buf = BytesIO()
    fresh.save(buf, kind="svg", scale=10, border=4, dark="#020817", light="#ffffff",
               xmldecl=False, svgns=True, title="Scan to install MELODEX", desc="QR code that opens " + URL, nl=False)
    assert buf.getvalue().decode("utf-8").strip() == SVG.strip()


def test_the_qr_decodes_to_the_install_page():
    cv2 = pytest.importorskip("cv2")
    for name in ("install-qr.png", "install-qr-poster.png"):
        image = cv2.imread(str(WEB / "images" / name))
        assert image is not None, name
        decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
        assert decoded == URL, f"{name} points at {decoded!r}"


def test_the_qr_is_dark_on_white_with_a_quiet_zone():
    """Inverted (light on dark) codes are not reliably read by phone cameras."""
    # segno shortens #ffffff to #fff in SVG output; verified in a real browser that
    # the quiet zone renders solid white with the modules in dark navy.
    assert "#020817" in SVG, "modules must be the dark brand navy"
    assert re.search(r'fill="#(fff|ffffff)"', SVG, re.I), "the white background is missing"
    assert 'width="450"' in SVG and 'height="450"' in SVG


def test_the_address_is_the_canonical_domain_not_the_old_one():
    assert URL.startswith("https://melodex.com.ng/")
    assert "onrender.com" not in SVG and "onrender.com" not in PAGE.split("<style>")[0]


def test_the_page_names_the_address_in_text_for_people_who_cannot_scan():
    assert "melodex.com.ng/install.html" in PAGE
    assert 'alt="QR code.' in PAGE


# --------------------------------------------------------------------- the page
def test_every_install_card_ships_hidden_so_nothing_flashes():
    for card in ("instDone", "instAndroid", "instIos", "instDesktop"):
        assert re.search(rf'<section class="[^"]*hidden[^"]*" id="{card}"|<section class="[^"]*" id="{card}"[^>]*>', PAGE)
        assert re.search(rf'class="[^"]*\bhidden\b[^"]*"\s+id="{card}"', PAGE), card


def test_the_page_is_public_indexable_and_in_the_sitemap():
    assert "noindex" not in PAGE
    assert f"<loc>{URL}</loc>" in SITEMAP
    assert f'<link rel="canonical" href="{URL}">' in PAGE


def test_the_page_loads_the_shared_install_rules_before_its_own_script():
    assert PAGE.index("/pwa.js") < PAGE.index("/install-page.js")


def test_the_welcome_page_links_to_the_install_page():
    assert 'href="/install.html"' in INDEX


def test_the_page_never_asks_for_a_pin_or_password():
    assert not re.search(r'type="password"|name="pin"', PAGE, re.I)


# ------------------------------------------------------- behaviour, run under Node
HARNESS = r"""
const mk = (hidden) => { const s = new Set(hidden ? ["hidden"] : []), h = {}, kids = [];
  return { classList: { add: c => s.add(c), remove: c => s.delete(c), contains: c => s.has(c),
      toggle: (c, on) => { (on === undefined ? !s.has(c) : on) ? s.add(c) : s.delete(c); } },
    textContent: "", disabled: false, children: kids,
    addEventListener: (n, f) => { h[n] = f; }, click: () => h.click && h.click(), appendChild: c => kids.push(c) }; };
const ids = ["instDone","instAndroid","instIos","instDesktop","instButton","instSteps","instAndroidLead","instCopy","instIosTitle","instIosLead","instIosSteps","instIosCopy"];
const page = {}; ids.forEach(i => page[i] = mk(/^inst(Done|Android|Ios|Desktop|Steps|Copy|IosCopy)$/.test(i)));
global.document = { readyState: "complete", getElementById: i => page[i] || null, createElement: () => ({ textContent: "" }), addEventListener: () => {} };
const log = { prompted: 0, copied: 0 };
global.window = INPUT.noApi ? {} : { MELODEXS_INSTALL: {
  platform: () => INPUT.platform, isStandalone: () => INPUT.standalone, canPrompt: () => INPUT.canPrompt,
  advice: () => ({ steps: INPUT.steps, needsSafari: INPUT.needsSafari }),
  promptInstall: () => { log.prompted++; return Promise.resolve(INPUT.outcome); }, copyLink: () => { log.copied++; } } };
eval(SCRIPT);
const cards = () => ["instDone","instAndroid","instIos","instDesktop"].filter(c => !page[c].classList.contains("hidden"));
(async () => { for (const a of INPUT.actions) { page[a].click(); await new Promise(r => setTimeout(r, 5)); }
  console.log(JSON.stringify({ cards: cards(), prompted: log.prompted, copied: log.copied,
    iosTitle: page.instIosTitle.textContent, lead: page.instAndroidLead.textContent,
    steps: page.instSteps.children.length, stepsHidden: page.instSteps.classList.contains("hidden"),
    copyHidden: page.instCopy.classList.contains("hidden"), iosCopyHidden: page.instIosCopy.classList.contains("hidden"),
    label: page.instButton.textContent, disabled: page.instButton.disabled })); })();
"""


def run(**kw):
    inp = {"platform": "android", "standalone": False, "canPrompt": False, "steps": ["a", "b"],
           "needsSafari": False, "outcome": "accepted", "actions": [], "noApi": False}
    inp.update(kw)
    script = f"const INPUT = {json.dumps(inp)}; const SCRIPT = {json.dumps(SCRIPT)};\n{HARNESS}"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


@needs_node
@pytest.mark.parametrize("platform,card", [("android", "instAndroid"), ("ios", "instIos"), ("desktop", "instDesktop")])
def test_each_device_sees_exactly_one_card(platform, card):
    assert run(platform=platform)["cards"] == [card]


@needs_node
def test_an_installed_app_sees_only_the_done_card():
    assert run(standalone=True)["cards"] == ["instDone"]


@needs_node
def test_without_the_install_api_the_qr_card_is_the_safe_fallback():
    assert run(noApi=True)["cards"] == ["instDesktop"]


@needs_node
def test_an_iphone_in_the_wrong_browser_is_told_to_open_safari_and_gets_copy_link():
    r = run(platform="ios", needsSafari=True)
    assert r["iosTitle"] == "Open this page in Safari first" and r["iosCopyHidden"] is False


@needs_node
def test_an_iphone_in_safari_gets_no_copy_link():
    assert run(platform="ios", needsSafari=False)["iosCopyHidden"] is True


@needs_node
def test_android_with_the_chrome_prompt_installs_with_one_tap():
    r = run(canPrompt=True, actions=["instButton"])
    assert r["prompted"] == 1 and r["disabled"] is True and "Installed" in r["label"]


@needs_node
def test_android_without_the_chrome_prompt_shows_steps_and_does_not_call_it():
    r = run(canPrompt=False, actions=["instButton"])
    assert r["prompted"] == 0 and r["steps"] == 2 and r["stepsHidden"] is False


@needs_node
def test_declining_the_prompt_falls_back_to_steps():
    r = run(canPrompt=True, outcome="dismissed", actions=["instButton"])
    assert r["steps"] == 2 and r["stepsHidden"] is False and "No problem" in r["lead"]


@needs_node
def test_copy_link_appears_only_when_the_steps_ask_for_it():
    with_copy = run(steps=["Tap Copy link below.", "x"], actions=["instButton"])
    without = run(steps=["Tap the menu.", "x"], actions=["instButton"])
    assert with_copy["copyHidden"] is False and without["copyHidden"] is True
