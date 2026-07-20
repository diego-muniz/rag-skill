import json

from rag_skill.adapters.base import Workspace
from rag_skill.readme_ref import readme_page_rawdocs, split_readme_openapi

EMBEDDED_SPEC = {
    "openapi": "3.0.0", "info": {"title": "Asaas", "version": "v3"},
    "servers": [{"url": "https://api.asaas.com/v3"}],
    "paths": {"/payments": {"post": {
        "operationId": "criar-nova-cobranca", "summary": "Criar nova cobrança",
        "tags": ["Cobranças"],
        "requestBody": {"required": True, "content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/PaymentSaveRequest"}}}},
        "responses": {
            "200": {"description": "OK", "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Payment"}}}},
            "400": {"description": "Erro", "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorResponse"}}}}}}}},
    "components": {"schemas": {
        "PaymentSaveRequest": {"type": "object", "required": ["customer", "value"],
            "properties": {"customer": {"type": "string"},
                           "billingType": {"type": "string", "enum": ["BOLETO", "PIX"]},
                           "value": {"type": "number"}}},
        "Payment": {"type": "object", "properties": {"id": {"type": "string"}}},
        "ErrorResponse": {"type": "object", "properties": {
            "errors": {"type": "array", "items": {"type": "object",
                       "properties": {"code": {"type": "string"}, "description": {"type": "string"}}}}}}}},
}

PROSE = """# Criar nova cobrança

Endpoint responsável por criar uma nova cobrança no Asaas.

## Regra sobre a forma de pagamento

O campo billingType define BOLETO, PIX ou CREDIT_CARD.
"""

PAGE_MD = PROSE + "\n# OpenAPI definition\n\n```json\n" + json.dumps(EMBEDDED_SPEC) + "\n```\n"


def test_split_readme_openapi():
    prose, spec = split_readme_openapi(PAGE_MD)
    assert "Regra sobre a forma de pagamento" in prose
    assert "OpenAPI definition" not in prose
    assert spec["paths"]["/payments"]["post"]["operationId"] == "criar-nova-cobranca"


def test_split_returns_none_for_plain_prose():
    prose, spec = split_readme_openapi("# Só um guia\n\nSem OpenAPI aqui.\n")
    assert spec is None and "guia" in prose


def test_readme_page_rawdocs_structured(tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    docs = readme_page_rawdocs(PAGE_MD, "https://docs.asaas.com/reference/criar-nova-cobranca",
                               "s1", ws)
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(ops) == 1
    op = ops[0]
    assert op.content["method"] == "POST" and op.content["path"] == "/payments"
    # request body schema resolvido (payload completo)
    body = op.content["operation"]["requestBody"]["content"]["application/json"]["schema"]
    assert "billingType" in body["properties"] and "BOLETO" in body["properties"]["billingType"]["enum"]
    # erros (400 -> ErrorResponse) presentes
    assert "400" in op.content["operation"]["responses"]
    # regras de negócio (prosa) mescladas na descrição
    assert "Regra sobre a forma de pagamento" in op.content["operation"]["description"]
    # sourceUrl aponta para a página do ReadMe
    assert op.source_url.endswith("#operation/criar-nova-cobranca")
    # source_id é o ORIGINAL (não o sub-id por página) — senão vira 1 módulo por página
    assert all(d.source_id == "s1" for d in docs)


def test_readme_page_rawdocs_none_for_guide(tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    assert readme_page_rawdocs("# Guia\n\nProsa sem spec.\n", "https://x/g", "s1", ws) is None
