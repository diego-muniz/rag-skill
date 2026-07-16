from rag_skill.adapters.platform import fetch_page_markdown, fingerprint, md_variant_valid
from rag_skill.net import FetchSession


def test_fingerprint_mintlify_header():
    assert fingerprint({"x-mintlify-client-version": "1.0"}, "") == ("mintlify", 0.9)


def test_fingerprint_mintlify_assets():
    assert fingerprint({}, '<link href="/mintlify-assets/x.css">') == ("mintlify", 0.6)


def test_fingerprint_docusaurus_and_none():
    assert fingerprint({}, '<meta name="generator" content="Docusaurus v3.1">') == ("docusaurus", 0.8)
    assert fingerprint({}, "<html><body>plain</body></html>") == (None, 0.0)


def test_md_variant_valid_rules():
    html = "<article><p>" + "real content here " * 30 + "</p></article>"
    good_md = "real content here " * 25
    assert md_variant_valid(good_md, html)
    assert not md_variant_valid("<!doctype html><html>app shell</html>", html)
    assert not md_variant_valid("tiny", html)                      # < 70%


def test_fetch_page_markdown_uses_md_variant(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, _ = fetch_page_markdown(s, f"{site_url}/docs/guide-one", "mintlify")
    assert md.startswith("# Guide One")
    assert title == "Guide One"


def test_fetch_page_markdown_falls_back_to_html(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, _ = fetch_page_markdown(s, f"{site_url}/docs/guide-one", None)  # sem plataforma
    assert "accounts" in md.lower()
    assert title == "Guide One"
