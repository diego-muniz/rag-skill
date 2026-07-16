import json

import pytest

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet, DocumentMeta
from rag_skill.organize.organizer import OrganizeError, llm_module_map


def _ds():
    return DocSet(name="t", documents=[
        DocumentMeta(id="GET-a", kind="endpoint", title="List A", source_id="s1",
                     source_url="https://x", tag="Accounts", filename="GET-a.md"),
        DocumentMeta(id="guide-one", kind="guide", title="Guide One", source_id="s1",
                     source_url="https://x/g", filename="guide-one.md"),
    ])


class FakeProvider:
    name = "fake"
    model = None

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def available(self):
        return True

    def complete(self, prompt, call_dir, expect, schema):
        self.prompts.append(prompt)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


GOOD = {"modules": [{"slug": "accounts", "title": "Accounts"},
                    {"slug": "docs", "title": "Docs"}],
        "assignments": {"GET-a": "accounts", "guide-one": "docs"}}


def test_happy_path(tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    mm = llm_module_map(FakeProvider([GOOD]), _ds(), ws)
    assert mm.assignments["GET-a"] == "accounts"
    inv = json.loads((ws.root / "llm" / "module-map" / "attempt-1" / "inventory.json").read_text())
    assert {d["id"] for d in inv} == {"GET-a", "guide-one"}


def test_semantic_retry_then_success(tmp_path):
    bad = {"modules": [{"slug": "accounts", "title": "A"}],
           "assignments": {"GET-a": "accounts"}}          # falta guide-one
    provider = FakeProvider([bad, GOOD])
    mm = llm_module_map(provider, _ds(), tmp_path_ws(tmp_path))
    assert len(provider.prompts) == 2
    assert "Previous attempt failed validation" in provider.prompts[1]
    assert mm.assignments["guide-one"] == "docs"


def tmp_path_ws(tmp_path):
    return Workspace(root=tmp_path / ".r")


def test_exhausted_retries_raise(tmp_path):
    bad = {"modules": [{"slug": "m", "title": "M"}], "assignments": {"GET-a": "nope"}}
    with pytest.raises(OrganizeError):
        llm_module_map(FakeProvider([bad, bad, bad]), _ds(), tmp_path_ws(tmp_path))
