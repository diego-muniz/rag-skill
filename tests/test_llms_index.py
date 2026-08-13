from rag_skill.adapters.base import Source
from rag_skill.adapters.llmstxt import LlmsTxtAdapter
from rag_skill.webindex import looks_like_llms_txt, parse_llms_index, same_site


class FakeSession:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.requested: list[str] = []

    def get(self, url):
        from rag_skill.net import FetchResult

        self.requested.append(url)
        body = self.pages.get(url)
        return FetchResult(url=url, status=200 if body is not None else 404,
                           headers={}, text=body or "")

    def prefetch(self, urls, max_concurrency=4):
        pass


def test_dash_star_and_bare_bullets_all_parse():
    text = (
        "# Docs\n\n## Guides\n"
        "- [Dash entry](https://x.dev/a): first\n"
        "* [Star entry](https://x.dev/b): second\n"
        "[Bare entry](https://x.dev/c): third\n"
    )
    urls = [e.url for e in parse_llms_index(text, "https://x.dev").entries]
    assert urls == ["https://x.dev/a", "https://x.dev/b", "https://x.dev/c"]


def test_nested_headings_build_section_label():
    text = "## Use GitLab\n\n### Tutorials\n[Find your way](https://x.dev/t)\n"
    entry = parse_llms_index(text, "https://x.dev").entries[0]
    assert entry.section == "Use GitLab / Tutorials"


def test_spec_links_are_separated_from_pages():
    text = "- [Guide](https://x.dev/a)\n- [Spec](https://x.dev/openapi.json)\n"
    index = parse_llms_index(text, "https://x.dev")
    assert [e.url for e in index.entries] == ["https://x.dev/a"]
    assert index.specs == ["https://x.dev/openapi.json"]


def test_nested_llms_txt_is_not_a_content_page():
    text = "- [Cache](https://x.dev/cache/llms.txt): CDN\n- [Guide](https://x.dev/g)\n"
    index = parse_llms_index(text, "https://x.dev")
    assert [e.url for e in index.nested] == ["https://x.dev/cache/llms.txt"]
    assert [e.url for e in index.entries] == ["https://x.dev/g"]


def test_adapter_expands_nested_indexes():
    session = FakeSession({
        "https://x.dev/llms.txt": "# Root\n- [Cache](https://x.dev/cache/llms.txt): CDN\n",
        "https://x.dev/cache/llms.txt": "# Cache\n- [Purge](https://x.dev/cache/purge)\n"
                                        "- [Spec](https://x.dev/cache/openapi.json)\n",
    })
    entries, specs = LlmsTxtAdapter(session).collect(
        Source(id="s1", location="https://x.dev/", adapter="llmstxt"))
    assert [e.url for e in entries] == ["https://x.dev/cache/purge"]
    assert specs == ["https://x.dev/cache/openapi.json"]


def test_adapter_does_not_follow_offsite_indexes():
    session = FakeSession({
        "https://x.dev/llms.txt": "- [Other](https://evil.example/llms.txt)\n",
        "https://evil.example/llms.txt": "- [Bad](https://evil.example/p)\n",
    })
    entries, _ = LlmsTxtAdapter(session).collect(
        Source(id="s1", location="https://x.dev/", adapter="llmstxt"))
    assert entries == []
    assert "https://evil.example/llms.txt" not in session.requested


def test_spa_catch_all_html_is_rejected():
    session = FakeSession({"https://x.dev/llms.txt": "<!doctype html><html><body>app</body></html>"})
    result = LlmsTxtAdapter(session).probe(
        Source(id="s1", location="https://x.dev/", adapter="llmstxt"))
    assert result.score == 0.0


def test_looks_like_llms_txt():
    assert looks_like_llms_txt("# Docs\n- [A](https://x.dev/a)\n")
    assert not looks_like_llms_txt("<!DOCTYPE html><html></html>")


def test_same_site_matches_parent_domain():
    assert same_site("https://docs.x.dev/a", "https://x.dev/b")
    assert not same_site("https://x.dev/a", "https://evil.example/b")


def test_scope_narrows_a_deep_seed_to_its_own_section():
    from rag_skill.adapters.llmstxt import scope_to_seed
    from rag_skill.webindex import LlmsEntry

    entries = [LlmsEntry(title=str(i), url=f"https://x.dev/docs/messaging/api/p{i}")
               for i in range(6)]
    entries += [LlmsEntry(title="ad", url=f"https://x.dev/marketing/p{i}") for i in range(50)]

    scoped = scope_to_seed(entries, "https://x.dev/docs/messaging/api")

    assert len(scoped) == 6


def test_scope_keeps_but_reorders_for_a_shallow_seed():
    # docs.stripe.com/api names the whole API; dropping every guide would be wrong,
    # but the reference pages should still survive a --max-pages cut.
    from rag_skill.adapters.llmstxt import scope_to_seed
    from rag_skill.webindex import LlmsEntry

    guides = [LlmsEntry(title=str(i), url=f"https://x.dev/guides/g{i}") for i in range(20)]
    refs = [LlmsEntry(title=f"r{i}", url=f"https://x.dev/api/r{i}") for i in range(6)]

    ordered = scope_to_seed(guides + refs, "https://x.dev/api")

    assert len(ordered) == 26
    assert [e.url for e in ordered[:6]] == [e.url for e in refs]


def test_scope_keeps_everything_when_the_section_is_too_small():
    from rag_skill.adapters.llmstxt import scope_to_seed
    from rag_skill.webindex import LlmsEntry

    entries = [LlmsEntry(title="a", url="https://x.dev/docs/rare/only")]
    entries += [LlmsEntry(title=str(i), url=f"https://x.dev/other/p{i}") for i in range(20)]

    assert len(scope_to_seed(entries, "https://x.dev/docs/rare")) == 21
