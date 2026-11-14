"""What the install banner tells each phone to do.

iPhone has no install API, so no website can install itself with one tap: the
only route is Safari > Share > Add to Home Screen, and only Safari can do it.
Chrome on iPhone and the browsers inside WhatsApp, Instagram, Facebook or TikTok
cannot. The banner used to show a sentence that looked tappable and did nothing.

installAdvice() is a pure function, so it is run for real under Node with real
user-agent strings. The static checks below run even when Node is missing.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
PWA = (WEB / "pwa.js").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

IOS = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
UA = {
    "iphone-safari": IOS + "Version/17.5 Mobile/15E148 Safari/604.1",
    "iphone-chrome": IOS + "CriOS/126.0.6478.153 Mobile/15E148 Safari/604.1",
    "iphone-firefox": IOS + "FxiOS/127.0 Mobile/15E148 Safari/605.1.15",
    "iphone-edge": IOS + "EdgiOS/126.2592.87 Mobile/15E148 Safari/605.1.15",
    "iphone-whatsapp": IOS + "Mobile/15E148 WhatsApp/24.10.80 Safari/604.1",
    "iphone-instagram": IOS + "Mobile/15E148 Instagram 330.0.0.20.113 (iPhone14,5; iOS 17_5; en_US)",
    "iphone-facebook": IOS + "Mobile/15E148 [FBAN/FBIOS;FBAV/450.0.0.38.108]",
    "iphone-tiktok": IOS + "Mobile/15E148 musical_ly_33.4.0 BytedanceWebview/d8a21c6",
    "ipad-safari": "Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
    "android-chrome": "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.122 Mobile Safari/537.36",
    "android-facebook": "Mozilla/5.0 (Linux; Android 14; SM-A546B; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/126.0.6478.122 Mobile Safari/537.36 [FB_IAB/FB4A;FBAV/450.0.0.38.108;]",
    "android-instagram": "Mozilla/5.0 (Linux; Android 14; SM-A546B; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/126.0.6478.122 Mobile Safari/537.36 Instagram 330.0.0.20.113 Android",
    "desktop-chrome": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
}


def advice(ua_key, can_prompt=False):
    match = re.search(r"function installAdvice\(ua, canPrompt\) \{[\s\S]*?\n    \}\n\n    function wasDismissed", PWA)
    assert match, "installAdvice() not found in pwa.js"
    body = match.group(0).rsplit("\n\n    function wasDismissed", 1)[0]
    script = f"{body}\nconsole.log(JSON.stringify(installAdvice({json.dumps(UA[ua_key])}, {str(can_prompt).lower()})));"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


@needs_node
def test_iphone_safari_gets_the_share_steps():
    a = advice("iphone-safari")
    assert a["kind"] == "ios-safari" and a["needsSafari"] is False
    text = " ".join(a["steps"])
    assert "Share" in text and "Add to Home Screen" in text and "Add" in a["steps"][-1]


@needs_node
@pytest.mark.parametrize("key", ["iphone-chrome", "iphone-firefox", "iphone-edge", "iphone-whatsapp",
                                 "iphone-instagram", "iphone-facebook", "iphone-tiktok"])
def test_iphone_browsers_that_cannot_install_are_told_to_use_safari(key):
    a = advice(key)
    assert a["kind"] == "ios-wrong-browser" and a["needsSafari"] is True
    assert any("Safari" in s for s in a["steps"]) and any("Copy link" in s for s in a["steps"])


@needs_node
def test_ipad_is_treated_like_an_iphone():
    assert advice("ipad-safari")["kind"] == "ios-safari"


@needs_node
@pytest.mark.parametrize("key", [k for k in UA if k.startswith(("iphone", "ipad"))])
def test_an_iphone_never_gets_a_fake_one_tap_install(key):
    """Even if a prompt were somehow present, iOS cannot use it, and must still get
    the iPhone instructions (not desktop or Android ones)."""
    with_prompt, without = advice(key, can_prompt=True), advice(key, can_prompt=False)
    assert with_prompt["kind"] in ("ios-safari", "ios-wrong-browser")
    assert with_prompt == without, "a prompt flag must not change what an iPhone is told"


@needs_node
def test_android_chrome_with_the_install_event_gets_the_one_tap_button():
    assert advice("android-chrome", can_prompt=True)["kind"] == "android-prompt"


@needs_node
def test_android_chrome_without_the_event_gets_menu_steps():
    a = advice("android-chrome")
    assert a["kind"] == "android-menu" and any("Install app" in s for s in a["steps"])


@needs_node
@pytest.mark.parametrize("key", ["android-facebook", "android-instagram"])
def test_android_in_app_browsers_are_told_to_open_chrome(key):
    a = advice(key)
    assert a["kind"] == "android-wrong-browser" and any("Chrome" in s for s in a["steps"])


@needs_node
def test_every_step_list_is_short_and_plain():
    for key in UA:
        for s in advice(key)["steps"]:
            assert 0 < len(s) <= 140, (key, s)


def test_the_banner_no_longer_shows_text_that_looks_like_a_button():
    assert "On iPhone or iPad, tap Share" not in PWA, "the old dead-text line is back"
    assert "Show me how" in PWA and "Copy link" in PWA


def test_the_banner_keeps_the_brand_class_names_and_the_dismiss_button():
    assert "melodexs-install-banner" in PWA and "melodexs-install-dismiss" in PWA and "Not now" in PWA
    assert re.search(r"melodexs-install-steps", PWA)


def test_the_steps_are_collapsed_until_asked_for_and_announce_their_state():
    assert "steps.hidden = true" in PWA
    assert 'setAttribute("aria-expanded"' in PWA
