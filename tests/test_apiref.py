from rag_skill.apiref import (
    extract_operations,
    looks_like_reference_url,
    page_metadata,
    primary_operation,
)


def test_heading_operation_wins():
    md = "# Create a payment\n\n## POST /v2/payments\n\nCreates a payment.\n"
    op = primary_operation(md, url="https://x.dev/reference/create-payment")
    assert (op.method, op.path, op.evidence) == ("POST", "/v2/payments", "heading")


def test_method_and_path_on_separate_lines():
    # Square/Fern render the verb and the route as adjacent blocks.
    md = "Creates a payment using the provided source.\n\nPOST\n\n/v2/payments\n\nDetails.\n"
    op = primary_operation(md, url="https://x.dev/reference/create-payment")
    assert (op.method, op.path) == ("POST", "/v2/payments")


def test_inline_method_path_line():
    md = "Send a transactional email.\n\n`POST /v3/smtp/email`\n\nReturns a message id.\n"
    op = primary_operation(md, url="https://x.dev/reference/sendtransacemail")
    assert (op.method, op.path) == ("POST", "/v3/smtp/email")


def test_table_cell_method_path():
    md = "| Endpoint | Description |\n|---|---|\n| `POST /v3/events` | Track an event |\n"
    ops = extract_operations(md)
    assert ("POST", "/v3/events") in {o.key() for o in ops}


def test_curl_without_explicit_method_is_get():
    md = "```curl\ncurl https://api.stripe.com/v1/charges/ch_1 \\\n  -u sk_test:\n```\n"
    op = primary_operation(md, url="https://docs.stripe.com/api/charges/retrieve")
    assert (op.method, op.path, op.server) == ("GET", "/v1/charges/ch_1",
                                               "https://api.stripe.com")


def test_curl_with_data_flag_is_post():
    md = "```curl\ncurl https://api.stripe.com/v1/charges \\\n  -d amount=1099\n```\n"
    op = primary_operation(md, url="https://docs.stripe.com/api/charges/create")
    assert (op.method, op.path) == ("POST", "/v1/charges")


def test_explicit_curl_method_beats_body_heuristic():
    md = "```\ncurl -X DELETE https://api.x.dev/v1/things/42 -d ''\n```\n"
    op = primary_operation(md, url="https://x.dev/reference/delete-thing")
    assert (op.method, op.path) == ("DELETE", "/v1/things/42")


def test_prose_page_with_many_unrelated_paths_is_not_an_endpoint():
    md = (
        "# Getting started\n\nFirst call `curl https://api.x.dev/v1/tokens -d k=1`, then\n"
        "```\ncurl https://api.x.dev/v1/accounts\n```\nand finally\n"
        "```\ncurl https://api.x.dev/v1/widgets\n```\n"
    )
    assert primary_operation(md, url="https://x.dev/docs/getting-started") is None


def test_doc_urls_and_assets_are_not_paths():
    md = "See [guide](/docs/intro.md)\n\nGET /docs/intro.md\n\nGET /assets/app.js\n"
    assert extract_operations(md) == []


def test_stray_verb_in_prose_is_ignored():
    md = "You can GET the resource or POST to it. Read more about REST semantics.\n"
    assert primary_operation(md, url="https://x.dev/docs/rest") is None


def test_title_disambiguates_competing_curl_samples():
    md = (
        "# Retrieve a customer\n"
        "```\ncurl https://api.x.dev/v1/customers/cus_1\n```\n"
        "```\ncurl https://api.x.dev/v1/charges\n```\n"
    )
    op = primary_operation(md, url="https://x.dev/api/customers/retrieve",
                           title="Retrieve a customer")
    assert op.path == "/v1/customers/cus_1"


def test_page_metadata_shape():
    md = "## GET /v1/things\n\nList things.\n"
    meta = page_metadata(md, "https://x.dev/reference/list-things", "List things")
    assert meta["operation"]["method"] == "GET"
    assert meta["operation"]["path"] == "/v1/things"
    assert page_metadata("Just prose about things.", "https://x.dev/docs/a") == {}


def test_looks_like_reference_url():
    assert looks_like_reference_url("https://x.dev/api-reference/payments")
    assert looks_like_reference_url("https://x.dev/reference/create")
    assert not looks_like_reference_url("https://x.dev/blog/hello")


def test_guide_that_merely_calls_the_api_is_not_an_endpoint():
    """A concept guide showing one cURL sample documents the concept, not the route."""
    md = (
        "# Search results\n\nSearch result content blocks let the model cite your "
        "own content.\n\n```bash\ncurl https://api.anthropic.com/v1/messages \\\n"
        "  -d '{\"model\":\"claude\"}'\n```\n\nUse them in RAG applications.\n"
    )
    url = "https://platform.claude.com/docs/en/build-with-claude/search-results.md"
    assert primary_operation(md, url=url, title="Search results") is None


def test_same_sample_on_a_reference_page_is_an_endpoint():
    md = "# Create a Message\n\n```bash\ncurl https://api.anthropic.com/v1/messages -d '{}'\n```\n"
    op = primary_operation(md, url="https://docs.anthropic.com/en/api/messages",
                           title="Create a Message")
    assert (op.method, op.path) == ("POST", "/v1/messages")


def test_heading_evidence_counts_outside_the_reference_section():
    md = "# Tutorial\n\n## POST /v1/things\n\nCall it like this.\n"
    op = primary_operation(md, url="https://x.dev/docs/tutorial", title="Tutorial")
    assert (op.method, op.path) == ("POST", "/v1/things")


def test_method_badge_run_into_the_path_heading():
    """Converters glue the method badge to the heading: `POST## /chat/completions`."""
    md = "Chat Completions\n\nPOST## /chat/completions\n\nCreates a completion.\n"
    op = primary_operation(md, url="https://api-docs.x.dev/api/create-chat-completion",
                           title="Chat Completions API")
    assert (op.method, op.path) == ("POST", "/chat/completions")


def test_fenced_http_request_line():
    """Microsoft Graph declares the operation only as a fenced HTTP request line."""
    md = ("## HTTP request\n\nTo get all the messages:\n\n"
          "```\nGET /me/messages\nGET /users/{id}/messages\n```\n")
    op = primary_operation(md, url="https://learn.microsoft.com/en-us/graph/api/user-list-messages",
                           title="List messages")
    assert (op.method, op.path, op.evidence) == ("GET", "/me/messages", "request-line")


def test_request_line_with_http_version():
    md = "```http\nPOST /v1/things HTTP/1.1\nHost: api.x.dev\n```\n"
    op = primary_operation(md, url="https://x.dev/reference/create-thing")
    assert (op.method, op.path) == ("POST", "/v1/things")


def test_fenced_sample_code_is_still_not_a_request_line():
    md = ("```python\nresponse = client.get('/v1/things')\nprint(response)\n```\n"
          "```bash\necho GET /v1/things is how you would call it\n```\n")
    assert primary_operation(md, url="https://x.dev/docs/tutorial") is None


def test_method_followed_by_a_full_url():
    """Vercel renders the verb, then the absolute URL in backticks."""
    md = "# Create a new deployment\n\nPOST\n\n`https://api.vercel.com/v13/deployments`Creates a…\n"
    op = primary_operation(md, url="https://vercel.com/docs/rest-api/reference/endpoints/deployments/create-a-new-deployment",
                           title="Create a new deployment")
    assert (op.method, op.path) == ("POST", "/v13/deployments")
    assert op.server == "https://api.vercel.com"


def test_page_that_opens_by_stating_the_operation():
    """Efí's page begins with the declaration and lives outside /reference/."""
    md = ("**POST /v1/conta-simplificada**\n\n`gn.registration.write`**Requisição**\n\n"
          "- Cliente final pessoa física\n")
    op = primary_operation(md, url="https://dev.efipay.com.br/docs/api-abertura-de-contas/cadastro-simplificado",
                           title="Cadastro Simplificado")
    assert (op.method, op.path, op.evidence) == ("POST", "/v1/conta-simplificada", "lead")


def test_a_declaration_far_down_a_non_reference_page_is_still_ignored():
    md = ("# Migration guide\n\n" + ("Background prose. " * 40) +
          "\n\nPOST /v1/things\n\nmore prose\n")
    assert primary_operation(md, url="https://x.dev/blog/migration", title="Migration guide") is None


def test_api_prefixed_path_segments_count_as_reference():
    assert looks_like_reference_url("https://dev.efipay.com.br/docs/api-pix/endpoints")
    assert looks_like_reference_url("https://x.dev/docs/api-abertura-de-contas/cadastro")
    assert not looks_like_reference_url("https://x.dev/blog/apiary-vs-swagger")


def test_page_documenting_many_operations_splits_into_sections():
    """Stark Bank puts 143 operations on one page: heading, declaration, body."""
    from rag_skill.apiref import page_documents, split_operations

    md = (
        "# API Reference\n\n"
        "### Create a Workspace\n\n`POST /v2/workspace`\n\nCreate a brand new Workspace.\n\n"
        "### List Workspaces\n\n`GET /v2/workspace`\n\nReceive a list of Workspaces.\n\n"
        "### Get a Workspace\n\n`GET /v2/workspace/:id`\n\nReceive a single Workspace.\n"
    )

    sections = split_operations(md)

    assert [(op.method, op.path) for op, _, _ in sections] == [
        ("POST", "/v2/workspace"), ("GET", "/v2/workspace"), ("GET", "/v2/workspace/:id")]
    assert sections[0][1] == "Create a Workspace"
    assert "brand new Workspace" in sections[0][2]
    assert "List Workspaces" not in sections[0][2]

    docs = page_documents(md, "https://docs.starkbank.com/api.md", "API Reference")
    assert len(docs) == 3
    assert docs[0][1]["operation"]["path"] == "/v2/workspace"
    assert docs[0][1]["title"] == "Create a Workspace"


def test_a_single_endpoint_page_is_not_split():
    from rag_skill.apiref import page_documents

    md = ("# Create a Message\n\n## POST /v1/messages\n\nSend a message.\n\n"
          "## Parameters\n\nmodel, messages\n\n## Response\n\nA message object.\n")
    docs = page_documents(md, "https://x.dev/api/messages", "Create a Message")
    assert len(docs) == 1
    assert docs[0][1]["operation"]["path"] == "/v1/messages"


def test_a_tutorial_with_several_samples_is_not_split():
    md = (
        "# Getting started\n\n"
        "## Step one\n\nRun this:\n\n```\ncurl https://api.x.dev/v1/tokens -d k=1\n```\n\n"
        "## Step two\n\nThen:\n\n```\ncurl https://api.x.dev/v1/accounts\n```\n"
    )
    from rag_skill.apiref import page_documents, split_operations

    assert split_operations(md) == []
    assert len(page_documents(md, "https://x.dev/docs/getting-started", "Getting started")) == 1


def test_curl_with_headers_before_the_url_and_line_continuations():
    """Buildkite writes the flags first, across backslash-continued lines."""
    md = (
        "# Pipelines\n\n## List pipelines\n\n```bash\n"
        'curl -H "Authorization: Bearer $TOKEN" \\\n'
        '  -X GET "https://api.buildkite.com/v2/organizations/acme/pipelines"\n```\n'
    )
    op = primary_operation(md, url="https://buildkite.com/docs/apis/rest-api/pipelines",
                           title="List pipelines")
    assert (op.method, op.path) == ("GET", "/v2/organizations/acme/pipelines")
    assert op.server == "https://api.buildkite.com"


def test_curl_body_flag_after_continuation_still_implies_post():
    md = ("```\ncurl -H 'Content-Type: application/json' \\\n"
          "  https://api.x.dev/v1/things \\\n  -d '{\"a\":1}'\n```\n")
    op = primary_operation(md, url="https://x.dev/reference/create-thing")
    assert (op.method, op.path) == ("POST", "/v1/things")


def test_two_separate_curl_blocks_are_two_commands():
    from rag_skill.apiref import extract_operations

    md = ("```\ncurl https://api.x.dev/v1/a\n```\n\n```\ncurl -X DELETE https://api.x.dev/v1/b\n```\n")
    keys = {o.key() for o in extract_operations(md)}
    assert ("GET", "/v1/a") in keys and ("DELETE", "/v1/b") in keys


def test_plural_and_compound_reference_segments():
    assert looks_like_reference_url("https://buildkite.com/docs/apis/rest-api/pipelines")
    assert looks_like_reference_url("https://x.dev/docs/rest/things")
    assert looks_like_reference_url("https://x.dev/operations/create")
    assert not looks_like_reference_url("https://x.dev/blog/apiary-vs-swagger")


def test_sections_split_on_explicit_curl_methods():
    from rag_skill.apiref import split_operations

    md = (
        "# Pipelines\n\n"
        "## List pipelines\n\n```\ncurl -X GET https://api.x.dev/v2/pipelines\n```\n\n"
        "## Create a pipeline\n\n```\ncurl -X POST https://api.x.dev/v2/pipelines\n```\n"
    )
    assert [(op.method, op.path) for op, _, _ in split_operations(md)] == [
        ("GET", "/v2/pipelines"), ("POST", "/v2/pipelines")]


def test_malformed_urls_in_prose_do_not_crash():
    """urlparse raises 'Invalid IPv6 URL' on a stray bracket; a GitLab build died on it."""
    from rag_skill.apiref import extract_operations, page_documents, split_operations

    md = ("# Projects\n\nPOST\n\nhttps://[GITLAB_HOST/api/v4/projects\n\n"
          "```\ncurl https://[HOST]:8080/api/v4/projects\n```\n")
    assert extract_operations(md) is not None
    assert split_operations(md) == []
    assert len(page_documents(md, "https://docs.gitlab.com/ee/api/", "Projects")) == 1


def test_duplicate_slashes_collapse_to_one_route():
    """Rapyd's samples write both /v1/payments and /v1//payments for the same route."""
    from rag_skill.apiref import extract_operations

    md = ("# List Payments\n\n```\ncurl https://api.rapyd.net/v1/payments\n```\n\n"
          "```\ncurl https://api.rapyd.net/v1//payments\n```\n")
    assert {o.path for o in extract_operations(md)} == {"/v1/payments"}


def test_title_naming_the_route_rescues_a_page_outside_the_reference_tree():
    md = ("# List Payments\n\n```\ncurl https://api.rapyd.net/v1/payments\n```\n\n"
          "```\ncurl https://api.rapyd.net/v1/checkout\n```\n")
    op = primary_operation(md, url="https://docs.rapyd.net/en/list-payments.html",
                           title="List Payments")
    assert (op.method, op.path) == ("GET", "/v1/payments")


def test_a_title_that_names_nothing_still_rejects():
    md = ("# Search results\n\n```\ncurl https://api.anthropic.com/v1/messages -d '{}'\n```\n")
    url = "https://platform.claude.com/docs/en/build-with-claude/search-results.md"
    assert primary_operation(md, url=url, title="Search results") is None


def test_install_scripts_piped_to_a_shell_are_not_endpoints():
    from rag_skill.apiref import extract_operations

    md = ("```\ncurl -fsSL https://get.tauri.app/cli.sh | sh\n```\n\n"
          "```\ncurl https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh | /bin/bash\n```\n")
    assert extract_operations(md) == []


def test_markdown_emphasis_does_not_leak_into_a_path():
    from rag_skill.apiref import extract_operations

    md = "```\ncurl https://get.example.com/cli.sh**\n```\n"
    assert all(not o.path.endswith("*") for o in extract_operations(md))
