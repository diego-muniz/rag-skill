import httpx


def test_site_serves(site_url):
    assert httpx.get(f"{site_url}/llms.txt").status_code == 200
    assert httpx.get(f"{site_url}/openapi-v2.json").json()["info"]["version"] == "2.1.0"
    assert "Guide One" in httpx.get(f"{site_url}/docs/guide-one.md").text
