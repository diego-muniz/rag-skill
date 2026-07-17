import base64
import json

import pytest

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.fis_codeconnect import (
    FisCodeConnectAdapter,
    _catalog_entries,
    anon_token,
    catalog_body,
    parse_tag,
)


def test_catalog_body_templated_from_tag():
    body = catalog_body("HORIZON-REST")
    prod = body["selectedCatalogProductsModel"]["products"][0]
    assert prod["tagName"] == "HORIZON-REST-group" and prod["name"] == "HORIZON-REST"


def test_catalog_entries_flattens_available_versions():
    # shape REAL: cada api tem context version-less + availableVersions (guids v1)
    catalog = {"productApiModelList": [{"apiList": {"list": [
        {"id": "g2", "name": "Acct", "version": "v2", "context": "/rest/horizon/acct",
         "availableVersions": [{"version": "v1", "id": "g1"}]}]}}]}
    rows = _catalog_entries(catalog)
    assert len(rows) == 2                                   # v2 principal + v1 alternativa
    assert {(r["guid"], r["version"]) for r in rows} == {("g2", "v2"), ("g1", "v1")}
    assert all(r["context"] == "/rest/horizon/acct" for r in rows)  # mesmo context version-less


def test_anon_token_shape():
    tok = anon_token(123)
    payload = json.loads(base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)))
    assert payload["apiString"] == "CC-MARKETPLACE-UI"
    assert payload["accessLevel"] == "Guest" and payload["isAnonymous"] is True


def test_parse_tag():
    assert parse_tag("https://codeconnect.fisglobal.com/app/apigroup/HORIZON-REST:API%20Catalog/abc") \
        == "HORIZON-REST"
    assert parse_tag("https://x/app/apigroup/FOO/xyz") == "FOO"
    assert parse_tag("https://x/other") is None


def test_probe(fake_fis):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    good = Source(id="s1", adapter="fis-codeconnect",
                  location="https://codeconnect.fisglobal.com/app/apigroup/HORIZON-REST:Cat/abc")
    assert a.probe(good).score == 0.9
    bad = Source(id="s1", adapter="fis-codeconnect", location="https://other.com/x")
    assert a.probe(bad).score == 0.0


def test_ingest_via_fake(fake_fis, tmp_path):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    src = Source(id="s1", adapter="fis-codeconnect", options={"now_ms": 1},
                 location=f"{fake_fis}/app/apigroup/HORIZON-REST:Cat/abc")
    docs = a.ingest(src, Workspace(root=tmp_path / ".r"))
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(ops) == 1
    assert ops[0].content["operation"]["operationId"] == "listCustomers"
    assert "app/apigroup/HORIZON-REST" in ops[0].source_url
    assert src.options["recipe_version"] == "fis-anon-v2"


def test_ingest_fast_fail_on_401(fake_fis, tmp_path, monkeypatch):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    # token inválido: sobrescreve anon_token para gerar payload sem o apiString
    import rag_skill.adapters.fis_codeconnect as mod
    monkeypatch.setattr(mod, "anon_token", lambda now_ms: "bm90LXZhbGlk")   # "not-valid"
    src = Source(id="s1", adapter="fis-codeconnect", options={"now_ms": 1},
                 location=f"{fake_fis}/app/apigroup/HORIZON-REST:Cat/abc")
    with pytest.raises(ValueError, match="recipe outdated"):
        a.ingest(src, Workspace(root=tmp_path / ".r"))
