from rag_skill.convert import extract_title, html_to_markdown, html_to_text

ARTICLE = """<!doctype html><html><head><title>My Page</title></head><body><nav>Skip</nav>
<article><h1>Accounts Guide</h1><p>Accounts are the core resource of the platform and this
paragraph is long enough for extraction to keep it around without any trouble at all.</p>
<table><tr><th>Field</th><th>Type</th></tr><tr><td>id</td><td>uuid</td></tr></table>
</article></body></html>"""


def test_html_to_markdown_extracts_main_content():
    md = html_to_markdown(ARTICLE, url="https://x.com/guide")
    assert "Accounts Guide" in md
    assert "core resource" in md


def test_html_to_markdown_tiny_input_still_returns():
    md = html_to_markdown("<p>hi</p>")
    assert "hi" in md


def test_html_to_text():
    text = html_to_text(ARTICLE)
    assert "core resource" in text and "<" not in text


def test_extract_title():
    assert extract_title(ARTICLE) == "My Page"
    assert extract_title("<h1>Only H1</h1>") == "Only H1"
    assert extract_title("# MD Title\n\nbody") == "MD Title"
    assert extract_title("plain") == ""
