import json

import pytest

from rag_skill.organize.provider import CopilotCLIProvider, ProviderCallError

SCHEMA = {"type": "object", "required": ["x"], "properties": {"x": {"type": "integer"}}}


def _call(provider, tmp_path):
    call_dir = tmp_path / "call"
    call_dir.mkdir(exist_ok=True)
    return provider.complete("do it", call_dir, call_dir / "out" / "module-map.json", SCHEMA)


def test_available_and_ok(fake_copilot, tmp_path):
    payload = tmp_path / "p.json"
    payload.write_text(json.dumps({"x": 1}))
    fake_copilot("ok", payload)
    p = CopilotCLIProvider()
    assert p.available()
    assert _call(p, tmp_path) == {"x": 1}


def test_unavailable_without_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))      # PATH sem copilot
    assert not CopilotCLIProvider().available()


def test_garbage_json_raises(fake_copilot, tmp_path):
    fake_copilot("garbage")
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)


def test_schema_violation_raises(fake_copilot, tmp_path):
    payload = tmp_path / "p.json"
    payload.write_text(json.dumps({"x": "not-an-int"}))
    fake_copilot("ok", payload)
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)


def test_timeout_kills_and_raises(fake_copilot, tmp_path):
    fake_copilot("hang")
    with pytest.raises(ProviderCallError, match="timeout"):
        _call(CopilotCLIProvider(timeout=1.0), tmp_path)


def test_nonzero_exit_raises(fake_copilot, tmp_path):
    fake_copilot("fail")
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)
