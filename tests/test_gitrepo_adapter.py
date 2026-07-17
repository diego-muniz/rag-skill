from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.gitrepo import GitRepoAdapter


def test_probe_local_repo(make_git_repo):
    repo = make_git_repo()
    r = GitRepoAdapter().probe(Source(id="s1", location=str(repo), adapter="gitrepo"))
    assert r.score == 0.9


def test_probe_nonrepo(tmp_path):
    r = GitRepoAdapter().probe(Source(id="s1", location=str(tmp_path), adapter="gitrepo"))
    assert r.score == 0.0


def test_ingest_specs_and_docs(make_git_repo, tmp_path):
    repo = make_git_repo()
    ws = Workspace(root=tmp_path / ".r")
    src = Source(id="s1", location=str(repo), adapter="gitrepo")
    docs = GitRepoAdapter().ingest(src, ws)
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    mds = [d for d in docs if d.raw_type == "md-file"]
    assert len(ops) == 1 and ops[0].content["operation"]["operationId"] == "putCob"
    assert len(mds) == 1 and mds[0].metadata["title"] == "Pix API Intro"
    assert ops[0].source_url.startswith(str(repo)) and "#" in ops[0].source_url
    assert len(src.options["pin_commit"]) == 40
    assert ops[0].source_url.count("#") == 1          # só a âncora #operation, sem duplo #
    assert ops[0].source_url.endswith("#operation/putCob")


def test_blob_url_for_github_location():
    from rag_skill.adapters.gitrepo import _blob_base

    base = _blob_base("https://github.com/bacen/pix-api", "abc123")
    assert base == "https://github.com/bacen/pix-api/blob/abc123/"
    assert _blob_base("git@github.com:bacen/pix-api.git", "abc123") == \
        "https://github.com/bacen/pix-api/blob/abc123/"
    assert _blob_base("/local/path", "abc123") is None
