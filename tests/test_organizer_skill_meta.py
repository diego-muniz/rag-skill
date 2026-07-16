import pytest

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet
from rag_skill.organize.organizer import OrganizeError, llm_skill_meta
from tests.test_organizer_module_map import FakeProvider


def _ds(auth=None):
    return DocSet(name="t", facts={
        "authSchemes": auth if auth is not None else
        [{"type": "http", "scheme": "bearer", "name": "bearerAuth", "sourceId": "s1"}],
        "servers": [], "apiVersions": [], "counts": {"endpoint": 1, "guide": 0, "concept": 0}})


GOOD_META = {"description": "Use when integrating with the Mini API. Extract schemas and "
                            "generate faithful clients. Triggers: mini api, contas, accounts.",
             "overviewMd": "Faithful mirror of the Mini API docs.",
             "authMd": "Bearer token — send Authorization: Bearer <API_KEY>.",
             "rules": ["Copy schemas exactly."], "antiPatterns": ["Do not invent fields."]}


def test_happy_path(tmp_path):
    meta = llm_skill_meta(FakeProvider([GOOD_META]), _ds(), Workspace(root=tmp_path / ".r"))
    assert meta.description.startswith("Use when")
    assert meta.rules == ["Copy schemas exactly."]


def test_auth_mention_not_in_facts_retries(tmp_path):
    bad = dict(GOOD_META, authMd="OAuth 2.0 client credentials flow.")   # facts só têm bearer
    provider = FakeProvider([bad, GOOD_META])
    meta = llm_skill_meta(provider, _ds(), Workspace(root=tmp_path / ".r"))
    assert len(provider.prompts) == 2
    assert "oauth" in provider.prompts[1].lower()
    assert "Bearer" in meta.auth_md


def test_missing_use_when_retries_then_fails(tmp_path):
    bad = dict(GOOD_META, description="Integrates with the Mini API for banking flows etc.")
    with pytest.raises(OrganizeError):
        llm_skill_meta(FakeProvider([bad, bad, bad]), _ds(), Workspace(root=tmp_path / ".r"))
