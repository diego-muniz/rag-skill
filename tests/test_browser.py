from rag_skill.browser import RenderedPage, browser_available, is_probably_spa


def test_browser_available_is_bool():
    assert browser_available() in (True, False)


def test_is_probably_spa():
    shell = "<html><body><div id='root'></div><script src='app.js'></script></body></html>"
    assert is_probably_spa(shell)
    full = "<html><body><article><p>" + "Real documentation content here. " * 30 + \
           "</p></article></body></html>"
    assert not is_probably_spa(full)


def test_rendered_page_model():
    rp = RenderedPage(url="https://x", html="<p>hi</p>", xhr_json=[{"a": 1}])
    assert rp.xhr_json[0]["a"] == 1
    assert rp.final_url == ""


def test_fake_renderer(fake_renderer):
    r = fake_renderer({"https://x/a": RenderedPage(url="https://x/a", html="<h1>A</h1>")})
    page = r.render("https://x/a")
    assert page.html == "<h1>A</h1>"
    assert r.render("https://unknown").html == ""
    assert r.calls == ["https://x/a", "https://unknown"]
