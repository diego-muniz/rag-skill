

def test_links_with_anchors_are_followed():
    """Kubernetes addresses every API resource by anchor; excluding hrefs that
    contain '#' left link discovery with a single page."""
    from rag_skill.adapters.base import Source
    from rag_skill.adapters.crawl import CrawlAdapter

    pages = {
        "https://x.dev/docs/index": (
            '<a href="/docs/pods/pod-v1/#Pod">Pod</a>'
            '<a href="/docs/pods/pod-v1/#PodSpec">PodSpec</a>'
            '<a href="/docs/jobs/job-v1/#Job">Job</a>'),
        "https://x.dev/docs/pods/pod-v1": "<p>Pod resource</p>",
        "https://x.dev/docs/jobs/job-v1": "<p>Job resource</p>",
    }

    class S:
        def get(self, url, **kw):
            from rag_skill.net import FetchResult

            body = pages.get(url)
            return FetchResult(url=url, status=200 if body is not None else 404,
                               headers={}, text=body or "")

        def prefetch(self, urls, max_concurrency=4):
            pass

    urls = CrawlAdapter(S())._bfs_urls("https://x.dev/docs/index", "/docs/",
                                       max_depth=2, max_pages=10)

    assert set(urls) == set(pages)
