from rag_skill.textutil import (
    endpoint_filename,
    front_matter,
    path_slug,
    set_front_matter_field,
    slugify,
)


def test_slugify():
    assert slugify("Account Programs") == "account-programs"
    assert slugify("  Café -- API!! ") == "cafe-api"


def test_path_slug():
    assert path_slug("/accounts/{account_id}/relationships") == "accounts-account-id-relationships"
    assert path_slug("/cob/{txid}") == "cob-txid"


def test_endpoint_filename():
    assert endpoint_filename("GET", "/accounts/{account_id}") == "GET-accounts-account-id.md"
    assert endpoint_filename("PUT", "/cob/{txid}", "v2") == "PUT-cob-txid--v2.md"


def test_front_matter_order_and_quoting():
    fm = front_matter({"module": "accounts", "summary": "Create: an account", "deprecated": False})
    assert fm.startswith("---\n")
    assert 'summary: "Create: an account"' in fm
    assert "deprecated: false" in fm
    lines = fm.strip().splitlines()
    assert lines[1].startswith("module:")  # ordem de inserção preservada


def test_set_front_matter_field_inserts_and_replaces():
    doc = "---\ntitle: X\n---\n\n# Body\n"
    out = set_front_matter_field(doc, "module", "accounts")
    assert "module: accounts" in out
    out2 = set_front_matter_field(out, "module", "cards")
    assert "module: cards" in out2 and "module: accounts" not in out2
    assert out2.count("---") == 2


def test_front_matter_quotes_yaml_ambiguous_values():
    import yaml

    fm = front_matter({"flag": "no", "status": "on", "code": "3.0", "win": "C:\\temp"})
    parsed = yaml.safe_load(fm.strip().strip("-"))
    assert parsed == {"flag": "no", "status": "on", "code": "3.0", "win": "C:\\temp"}


def test_set_front_matter_field_no_trailing_newline():
    out = set_front_matter_field("---\ntitle: X\n---", "module", "accounts")
    assert out.count("---") == 2
    assert "module: accounts" in out


def test_set_front_matter_field_first():
    doc = "---\ntitle: X\n---\n\n# Body\n"
    out = set_front_matter_field(doc, "module", "accounts", first=True)
    assert out.startswith("---\nmodule: accounts\ntitle: X\n")


def test_long_titles_and_paths_produce_writable_filenames(tmp_path):
    """Mercado Livre's titles exceed the 255-byte filename limit."""
    from rag_skill.textutil import clamp_stem, endpoint_filename, slugify

    title = "Como consultar o status de uma ordem de venda " * 8
    stem = clamp_stem(slugify(title))
    assert len(stem) <= 100
    assert not stem.endswith("-")

    name = endpoint_filename("POST", "/" + "/".join(["segmento-muito-longo"] * 20))
    assert len(name) <= 120
    (tmp_path / name).write_text("x")  # must be writable on a real filesystem


def test_short_names_are_untouched():
    from rag_skill.textutil import endpoint_filename

    assert endpoint_filename("GET", "/v1/things") == "GET-v1-things.md"
