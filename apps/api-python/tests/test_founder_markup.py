"""Google should know who founded MELODEX.

The founder is stated three ways that must agree: structured data (JSON-LD),
visible text on the landing footer, and a dedicated About page. Only facts the
owner supplied are published: name and role. Nothing is invented.
"""
import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
NAME = "Destiny Okoh Melody"


def _jsonld(page):
    html = (WEB / page).read_text(encoding="utf-8")
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert blocks, f"{page} has no JSON-LD"
    return [json.loads(b) for b in blocks]  # raises if the JSON is malformed


def test_landing_organization_names_the_founder():
    org = _jsonld("index.html")[0]
    assert org["@type"] == "Organization" and org["name"] == "MELODEX"
    assert org["url"] == "https://melodex.com.ng/"
    assert org["founder"]["@type"] == "Person"
    assert org["founder"]["name"] == NAME
    assert org["founder"]["jobTitle"] == "Founder"


def test_about_page_structured_data_matches_the_landing_page():
    about = _jsonld("about.html")[0]
    assert about["@type"] == "AboutPage"
    org = about["mainEntity"]
    landing_org = _jsonld("index.html")[0]
    assert org["@id"] == landing_org["@id"]
    assert org["founder"]["name"] == landing_org["founder"]["name"] == NAME


def test_visible_text_matches_the_structured_data():
    landing = (WEB / "index.html").read_text(encoding="utf-8")
    footer = landing[landing.index('<footer class="landing-footer">'):landing.index("</footer>")]
    assert f"Founded by" in footer and NAME in footer and 'href="/about.html"' in footer
    about = (WEB / "about.html").read_text(encoding="utf-8")
    body = about[about.index("<main"):about.index("</main>")]
    assert NAME in body and "founder of MELODEX" in body


def test_about_page_is_indexable_canonical_and_in_the_sitemap():
    about = (WEB / "about.html").read_text(encoding="utf-8")
    assert "noindex" not in about
    assert '<link rel="canonical" href="https://melodex.com.ng/about.html">' in about
    assert "https://melodex.com.ng/about.html" in (WEB / "sitemap.xml").read_text(encoding="utf-8")


def test_no_invented_biography_details():
    """Only name and role are published. No city, age, photo or social profile
    unless the owner supplies them."""
    for page in ("index.html", "about.html"):
        text = (WEB / page).read_text(encoding="utf-8")
        assert "sameAs" not in text, "add sameAs only with real profile URLs the owner gave"
        for field in ("birthDate", "address", "alumniOf", "image\": \"https://melodex.com.ng/images/founder"):
            assert field not in text


def test_the_sample_user_is_no_longer_the_founders_first_name():
    """The phone mock greeted a user called 'Destiny', which made Google's AI
    mix a sample customer up with the real founder."""
    landing = (WEB / "index.html").read_text(encoding="utf-8")
    phone = landing[landing.index('class="phone-screen"'):landing.index('class="screen-tiles"')]
    assert "Destiny" not in phone
