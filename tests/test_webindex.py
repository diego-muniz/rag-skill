from rag_skill.webindex import endpoint_slug_from_path, parse_llms_txt, parse_sitemap

LLMS = """# Mini Docs

## Docs

- [Guide One](/docs/guide-one): First guide about accounts
- [Guide Two](https://other.host/docs/guide-two): Second guide

## OpenAPI Specs

- [Spec](/openapi-v2.json): the spec

## Reference

- [List accounts](/reference/listaccounts): Endpoint page
"""


def test_parse_llms_txt():
    entries = parse_llms_txt(LLMS, "http://h.local")
    urls = [e.url for e in entries]
    assert "http://h.local/docs/guide-one" in urls
    assert "https://other.host/docs/guide-two" in urls          # absoluta preservada
    assert not any(u.endswith(".json") for u in urls)           # spec ignorado
    one = next(e for e in entries if e.title == "Guide One")
    assert one.section == "Docs" and one.description.startswith("First")


def test_parse_sitemap():
    xml = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           "<url><loc>http://s.local/a</loc></url><url><loc>http://s.local/b</loc></url></urlset>")
    assert parse_sitemap(xml) == ["http://s.local/a", "http://s.local/b"]


def test_endpoint_slug_from_path():
    assert endpoint_slug_from_path("/reference/listaccounts") == "listaccounts"
    assert endpoint_slug_from_path("/v2/reference/Create-Account") == "createaccount"
    assert endpoint_slug_from_path("/docs/guide-one") is None
    assert endpoint_slug_from_path("/reference/a/b") is None
