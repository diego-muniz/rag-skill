import pytest

from rag_skill.adapters.openapi_discovery import discover_specs, select_specs
from rag_skill.net import FetchSession


def _discover(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        return discover_specs(f"{site_url}/reference/listaccounts", s)


def test_discover_finds_both_specs(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    tokens = {c.version_token for c in cands}
    assert tokens == {None, "v2"}
    v2 = next(c for c in cands if c.version_token == "v2")
    assert v2.operations == 2 and v2.info_version == "2.1.0"


def test_select_prefers_seed_version(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    chosen = select_specs(f"{site_url}/v2/reference/intro", cands, None)
    assert [c.version_token for c in chosen] == ["v2"]


def test_select_highest_token_without_seed_hint(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    assert select_specs(f"{site_url}/reference/intro", cands, None)[0].version_token == "v2"


def test_select_explicit_and_all(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    assert select_specs("x", cands, "legacy")[0].version_token is None
    assert len(select_specs("x", cands, "all")) == 2
    with pytest.raises(ValueError):
        select_specs("x", cands, "v9")
