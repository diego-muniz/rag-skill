import json

from rag_skill.known_specs import known_catalog_for, known_specs_for
from rag_skill.specfind import (
    candidate_paths,
    catalog_spec_urls,
    config_urls,
    embedded_specs_from_html,
    spec_urls_from_docs_config,
    spec_urls_from_html,
    spec_urls_from_js,
)


def test_redoc_spec_url_attribute():
    html = '<redoc spec-url="/openapi/cloud.json"></redoc>'
    assert spec_urls_from_html(html, "https://docs.x.dev/") == [
        "https://docs.x.dev/openapi/cloud.json"]


def test_scalar_data_url_attribute():
    html = '<script id="api-reference" data-url="https://cdn.x.dev/spec.yaml"></script>'
    assert spec_urls_from_html(html, "https://docs.x.dev/") == ["https://cdn.x.dev/spec.yaml"]


def test_swagger_ui_bundle_url():
    html = 'SwaggerUIBundle({ url: "/v3/api-docs.json", dom_id: "#ui" })'
    assert spec_urls_from_html(html, "https://x.dev/docs") == ["https://x.dev/v3/api-docs.json"]


def test_download_link_labelled_as_spec():
    html = '<a href="/files/payments.yaml">Download the OpenAPI spec</a>'
    assert spec_urls_from_html(html, "https://x.dev/") == ["https://x.dev/files/payments.yaml"]


def test_unrelated_json_assets_are_not_specs():
    html = '<link href="/manifest.json"><script src="/data/prices.json"></script>'
    assert spec_urls_from_html(html, "https://x.dev/") == []


def test_js_bundle_constant():
    js = 'const c={specPath:"/openapi-spec/cloud.json",theme:"dark",data:"/x/prices.json"};'
    assert spec_urls_from_js(js, "https://docs.x.dev/_next/chunk.js") == [
        "https://docs.x.dev/openapi-spec/cloud.json"]


def test_mintlify_docs_config_openapi_key():
    config = {"name": "X", "openapi": "https://x.dev/openapi.json"}
    assert spec_urls_from_docs_config(config, "https://x.dev/docs.json") == [
        "https://x.dev/openapi.json"]


def test_mintlify_docs_config_nested_and_list():
    config = {"navigation": [{"group": "API", "openapi": ["/spec/a.json", "/spec/b.yaml"]},
                             {"group": "Guides", "pages": ["intro"]}]}
    assert spec_urls_from_docs_config(config, "https://x.dev/docs/docs.json") == [
        "https://x.dev/spec/a.json", "https://x.dev/spec/b.yaml"]


def test_mintlify_docs_config_source_object():
    config = {"openapi": {"source": "/openapi/v2.json"}}
    assert spec_urls_from_docs_config(config, "https://x.dev/mint.json") == [
        "https://x.dev/openapi/v2.json"]


def test_embedded_spec_in_next_data():
    spec = {"openapi": "3.0.0", "paths": {"/things": {"get": {}}}}
    html = ('<script id="__NEXT_DATA__" type="application/json">'
            + json.dumps({"props": {"pageProps": {"spec": spec}}}) + "</script>")
    found = embedded_specs_from_html(html)
    assert len(found) == 1 and found[0]["paths"] == {"/things": {"get": {}}}


def test_embedded_spec_deduped():
    spec = {"openapi": "3.0.0", "info": {"title": "X"}, "paths": {"/a": {"get": {}}}}
    html = ('<script type="application/json">' + json.dumps({"a": spec, "b": spec})
            + "</script>")
    assert len(embedded_specs_from_html(html)) == 1


def test_catalog_spec_urls_hubspot_shape():
    catalog = {"results": [
        {"name": "Notes",
         "versions": [{"version": "3", "openApi": "https://api.x.dev/api/spec/v2/notes"}]},
        {"name": "Tasks",
         "versions": [{"version": "4", "openApi": "https://api.x.dev/api/spec/v2/tasks"}]},
    ]}
    assert catalog_spec_urls(json.dumps(catalog), "https://api.x.dev/catalog") == [
        "https://api.x.dev/api/spec/v2/notes", "https://api.x.dev/api/spec/v2/tasks"]


def test_catalog_does_not_mine_an_actual_spec():
    spec = {"openapi": "3.0.0", "paths": {"/a": {"get": {}}}, "servers": [{"url": "https://a"}]}
    assert catalog_spec_urls(json.dumps(spec), "https://x.dev/openapi.json") == []


def test_candidate_paths_cover_seed_subpath():
    paths = candidate_paths("https://developers.x.dev/docs/api/overview")
    assert "https://developers.x.dev/openapi.json" in paths
    assert "https://developers.x.dev/docs/openapi.json" in paths
    assert "https://developers.x.dev/docs/api/openapi.json" in paths


def test_config_urls_cover_seed_subpath():
    urls = config_urls("https://developers.x.dev/docs/api/overview")
    assert "https://developers.x.dev/docs.json" in urls
    assert "https://developers.x.dev/docs/docs.json" in urls
    assert "https://developers.x.dev/docs/mint.json" in urls


def test_known_specs_match_by_host_suffix():
    assert known_specs_for("https://docs.stripe.com/api")[0].endswith("spec3.json")
    assert known_specs_for("https://api.stripe.com/v1") == known_specs_for("https://stripe.com/")
    assert known_specs_for("https://example.com/api") == []


def test_known_catalog_lookup():
    assert known_catalog_for("https://developers.hubspot.com/docs/api/overview")
    assert known_catalog_for("https://example.com") is None


def test_escaped_json_props_are_scanned():
    # Next.js inlines page props as an escaped JSON string.
    html = r'<script>self.__next_f.push([1,"{\"specUrl\":\"/openapi-spec/cloud.json\"}"])</script>'
    assert spec_urls_from_html(html, "https://docs.x.dev/") == [
        "https://docs.x.dev/openapi-spec/cloud.json"]


def test_double_escaped_json_props_are_scanned():
    # JSON inside a JS string inside JSON: the quotes are escaped twice.
    html = r'<script>push("{\\"openapi\\":\\"/api-reference/derivatives/cde-spec.json\\"}")</script>'
    assert spec_urls_from_html(html, "https://docs.x.dev/") == [
        "https://docs.x.dev/api-reference/derivatives/cde-spec.json"]


def test_rfc9727_api_catalog_linkset():
    catalog = {"linkset": [
        {"anchor": "https://api.x.dev/meetings",
         "service-desc": [{"href": "https://api.x.dev/specs/meetings.json"}]},
        {"anchor": "https://api.x.dev/users",
         "service-desc": [{"href": "/specs/users.yaml", "type": "application/yaml"}]},
    ]}
    assert catalog_spec_urls(json.dumps(catalog),
                             "https://x.dev/.well-known/api-catalog") == [
        "https://api.x.dev/specs/meetings.json", "https://x.dev/specs/users.yaml"]


def test_catalog_skips_documentation_pages():
    """Zoom's RFC 9727 service-desc links point at HTML guides, not descriptions."""
    catalog = {"linkset": [
        {"anchor": "https://x.dev/docs/api/meetings",
         "service-desc": [{"href": "https://x.dev/docs/api/meetings"}]},
        {"anchor": "https://x.dev/docs/api/phone",
         "service-desc": [{"href": "https://x.dev/openapi/phone.json"}]},
    ]}
    assert catalog_spec_urls(json.dumps(catalog),
                             "https://x.dev/.well-known/api-catalog") == [
        "https://x.dev/openapi/phone.json"]


def test_spec_value_that_continues_past_the_filename():
    # Coinbase writes "openapi":"/api-reference/x/cde-spec.json get /private/foo"
    html = r'<script>d("{\\"openapi\\":\\"/api-reference/x/cde-spec.json get /private/foo\\"}")</script>'
    assert spec_urls_from_html(html, "https://docs.x.dev/") == [
        "https://docs.x.dev/api-reference/x/cde-spec.json"]
