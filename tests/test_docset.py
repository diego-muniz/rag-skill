from rag_skill.adapters.base import RawDoc
from rag_skill.docset import DocumentMeta, classify_kind, ensure_unique, sha256_text


def _raw(raw_type, url="https://x.com/p", **meta):
    return RawDoc(raw_type=raw_type, source_id="s1", source_url=url, content="x", metadata=meta)


def test_classify_kind_table():
    assert classify_kind(_raw("openapi-operation")) == "endpoint"
    assert classify_kind(_raw("pdf-section")) == "concept"
    assert classify_kind(_raw("html-page")) == "guide"
    assert classify_kind(_raw("md-file")) == "guide"


def test_classify_kind_overrides():
    assert classify_kind(_raw("html-page", url="https://x.com/concepts/auth")) == "concept"
    assert classify_kind(_raw("html-page", url="https://x.com/overview/intro")) == "concept"
    assert classify_kind(_raw("md-file", section_label="Core resources")) == "concept"


def _meta(id_, tag=None, source_id="s1"):
    return DocumentMeta(
        id=id_, kind="endpoint", title=id_, source_id=source_id,
        source_url="https://x.com", tag=tag, filename=f"{id_}.md",
    )


def test_ensure_unique_by_tag_then_source_then_counter():
    docs = [_meta("GET-a", tag="Accounts"), _meta("GET-a", tag="Cards"),
            _meta("GET-a", tag="Cards", source_id="s2"), _meta("GET-a", tag="Cards", source_id="s2")]
    out = ensure_unique(docs)
    ids = [d.id for d in out]
    assert len(set(ids)) == 4
    assert ids[0] == "GET-a"                      # primeiro fica intacto
    assert ids[1] == "GET-a-cards"                # (1) tag
    assert ids[2] == "GET-a-cards-s2"             # (2) tag colide de novo → source_id
    assert ids[3] == "GET-a-cards-s2-2"           # (3) contador
    fnames = [d.filename for d in out]
    assert len(set(fnames)) == 4


def test_sha256_text():
    assert sha256_text("abc").startswith("sha256:")
