"""Offline tests for the Beta search, describe, and SQL query tools.

Wire shapes come from Sigma's public OpenAPI spec: GET /v2/search, POST /v2/describe/document,
POST /v2/describe/element, and POST /v2/query. Every request goes to an in-process
httpx.MockTransport; nothing leaves the process.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import SigmaClient
from sigma_mcp.profiles import FULL_ONLY_TOOLS, PROFILES
from sigma_mcp.server import create_server
from sigma_mcp.tools import elements as el

NEW_TOOLS = {
    "elements_search_documents": (True, False),
    "elements_describe_document": (True, False),
    "elements_describe_element": (True, False),
    "elements_query": (True, False),
}

Handler = Callable[[httpx.Request], httpx.Response]


class Mock:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler: Handler = lambda req: httpx.Response(200, json={})

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        return self.handler(req)

    def body(self, index: int = -1) -> Any:
        return json.loads(self.requests[index].content)


@pytest.fixture
def mock() -> Iterator[Mock]:
    m = Mock()
    c = SigmaClient("cid", "csecret", "https://api.sigmacomputing.com", max_retries=0, base_delay=0.0)
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(m))
    server._client = c
    yield m
    server._client = None


def _error(exc: pytest.ExceptionInfo[ToolError]) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(str(exc.value))["error"]
    return payload


# ─── Catalog placement ────────────────────────────────────────────────────


async def test_new_tools_carry_the_scoped_annotations() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name, (read_only, destructive) in NEW_TOOLS.items():
        ann = tools[name].annotations
        assert ann is not None
        assert ann.read_only_hint is read_only, name
        assert ann.destructive_hint is destructive, name
        assert ann.idempotent_hint is None, name
        assert ann.open_world_hint is True, name


async def test_new_tools_are_full_only_and_never_in_a_job_profile() -> None:
    assert set(NEW_TOOLS) <= FULL_ONLY_TOOLS
    for profile in PROFILES.values():
        if profile.tools is not None:
            assert profile.tools.isdisjoint(NEW_TOOLS), profile.name


async def test_readonly_profile_lists_the_new_read_tools() -> None:
    names = {t.name for t in await create_server(profile="readonly").list_tools()}
    assert set(NEW_TOOLS) <= names


async def test_descriptions_carry_the_beta_warning() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name in NEW_TOOLS:
        desc = tools[name].description or ""
        assert "(Beta)" in desc, name


# ─── GET /v2/search ───────────────────────────────────────────────────────


async def test_search_documents_sends_only_query_by_default(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"results": [{"type": "workbook", "workbookId": "wb1"}]})
    out = json.loads(await el.sigma_search_documents("sales"))
    assert out["results"][0]["workbookId"] == "wb1"
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("GET", "/v2/search")
    assert dict(req.url.params) == {"query": "sales"}


async def test_search_documents_sends_optional_filters_and_repeated_types(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"results": []})
    await el.search_documents(
        "orders",
        page_size=5,
        document_type=["workbook", "table"],
        owner_id="user-1",
        connection_id="conn-1",
    )
    params = mock.requests[0].url.params
    assert params.get("query") == "orders"
    assert params.get("pageSize") == "5"
    assert params.get_list("documentType") == ["workbook", "table"]
    assert params.get("filters[ownerId]") == "user-1"
    assert params.get("filters[connectionId]") == "conn-1"


async def test_search_documents_accepts_a_single_document_type(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"results": []})
    await el.sigma_search_documents("x", document_type="data-model")
    assert mock.requests[0].url.params.get("documentType") == "data-model"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": " "},
        {"query": 1},
        {"query": "x" * 501},
        {"query": "ok", "page_size": 0},
        {"query": "ok", "page_size": 21},
        {"query": "ok", "page_size": True},
        {"query": "ok", "document_type": "dashboard"},
        {"query": "ok", "document_type": []},
        {"query": "ok", "document_type": ["workbook", "nope"]},
        {"query": "ok", "document_type": 1},
        {"query": "ok", "document_type": [1]},
        {"query": "ok", "owner_id": " "},
        {"query": "ok", "connection_id": ""},
    ],
)
async def test_search_documents_rejects_invalid_arguments(mock: Mock, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ToolError) as exc:
        await el.sigma_search_documents(**kwargs)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


async def test_client_search_documents_omits_unset_params(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"results": []})
    client = server._client
    assert client is not None
    await client.search_documents()
    assert mock.requests[0].url.query == b""


# ─── POST /v2/describe/document ───────────────────────────────────────────


async def test_describe_document_lists_workbook_elements(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(
        200, json={"documentUrl": "https://app.sigmacomputing.com/wb", "elements": [{"elementId": "e1", "name": "T"}]}
    )
    out = json.loads(await el.sigma_describe_document("workbook", workbook_id="wb1"))
    assert out["elements"][0]["elementId"] == "e1"
    assert (mock.requests[0].method, mock.requests[0].url.path) == ("POST", "/v2/describe/document")
    assert mock.body() == {"type": "workbook", "workbookId": "wb1"}


async def test_describe_document_lists_data_model_elements(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"documentUrl": "u", "elements": []})
    await el.describe_document("data-model", data_model_id="dm1")
    assert mock.body() == {"type": "data-model", "dataModelId": "dm1"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"type": 1},
        {"type": "table"},
        {"type": "workbook"},
        {"type": "data-model"},
        {"type": "workbook", "workbook_id": "wb1", "data_model_id": "dm1"},
        {"type": "data-model", "data_model_id": "dm1", "workbook_id": "wb1"},
        {"type": "workbook", "workbook_id": " "},
    ],
)
async def test_describe_document_rejects_invalid_arguments(mock: Mock, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ToolError) as exc:
        await el.sigma_describe_document(**kwargs)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


# ─── POST /v2/describe/element ────────────────────────────────────────────


async def test_describe_element_describes_a_table(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"documentUrl": "u", "columns": []})
    out = json.loads(await el.sigma_describe_element("table", table_id="tbl1"))
    assert out["columns"] == []
    assert (mock.requests[0].method, mock.requests[0].url.path) == ("POST", "/v2/describe/element")
    assert mock.body() == {"type": "table", "tableId": "tbl1"}


async def test_describe_element_describes_a_data_model_element(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"documentUrl": "u", "columns": []})
    await el.describe_element("data-model-element", data_model_id="dm1", element_id="e1")
    assert mock.body() == {"type": "data-model-element", "dataModelId": "dm1", "elementId": "e1"}


async def test_describe_element_can_include_workbook_filters_and_controls(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(
        200, json={"documentUrl": "u", "columns": [], "filters": [], "controls": []}
    )
    await el.sigma_describe_element(
        "workbook-element",
        workbook_id="wb1",
        element_id="e1",
        include_filters_and_controls=True,
    )
    assert mock.body() == {
        "type": "workbook-element",
        "workbookId": "wb1",
        "elementId": "e1",
        "includeFiltersAndControls": True,
    }


async def test_describe_element_omits_include_flag_when_unset(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"documentUrl": "u", "columns": []})
    await el.sigma_describe_element("workbook-element", workbook_id="wb1", element_id="e1")
    assert mock.body() == {"type": "workbook-element", "workbookId": "wb1", "elementId": "e1"}


async def test_describe_element_sends_false_include_flag(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"documentUrl": "u", "columns": []})
    await el.sigma_describe_element(
        "workbook-element",
        workbook_id="wb1",
        element_id="e1",
        include_filters_and_controls=False,
    )
    assert mock.body()["includeFiltersAndControls"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"type": "workbook"},
        {"type": "table"},
        {"type": "table", "table_id": "tbl1", "element_id": "e1"},
        {"type": "table", "table_id": "tbl1", "include_filters_and_controls": True},
        {"type": "data-model-element", "data_model_id": "dm1"},
        {"type": "data-model-element", "data_model_id": "dm1", "element_id": "e1", "table_id": "tbl1"},
        {
            "type": "data-model-element",
            "data_model_id": "dm1",
            "element_id": "e1",
            "include_filters_and_controls": False,
        },
        {"type": "workbook-element", "workbook_id": "wb1"},
        {"type": "workbook-element", "workbook_id": "wb1", "element_id": "e1", "data_model_id": "dm1"},
    ],
)
async def test_describe_element_rejects_invalid_arguments(mock: Mock, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ToolError) as exc:
        await el.sigma_describe_element(**kwargs)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


# ─── POST /v2/query ───────────────────────────────────────────────────────


async def test_query_runs_sql_against_a_data_model(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"rows": [{"Region": "West"}]})
    sql = 'SELECT "col1" AS "Region" FROM "datamodel"."elem1"'
    out = json.loads(await el.sigma_query("data-model", sql, data_model_id="dm1"))
    assert out["rows"][0]["Region"] == "West"
    assert (mock.requests[0].method, mock.requests[0].url.path) == ("POST", "/v2/query")
    assert mock.body() == {"type": "data-model", "query": sql, "dataModelId": "dm1"}


async def test_query_runs_sql_against_a_workbook_with_overrides(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"rows": []})
    overrides = {
        "filters": [{"elementId": "e1", "filterId": "f1", "disabled": True}],
        "controls": [{"controlId": "c1", "disabled": True}],
    }
    sql = 'SELECT "col1" FROM "workbook"."e1"'
    await el.query("workbook", sql, workbook_id="wb1", overrides=overrides)
    assert mock.body() == {"type": "workbook", "query": sql, "workbookId": "wb1", "overrides": overrides}


async def test_query_omits_overrides_when_unset(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"rows": []})
    await el.sigma_query("workbook", "SELECT 1", workbook_id="wb1")
    assert mock.body() == {"type": "workbook", "query": "SELECT 1", "workbookId": "wb1"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"type": "table", "query": "SELECT 1"},
        {"type": "data-model", "query": "SELECT 1"},
        {"type": "workbook", "query": "SELECT 1"},
        {"type": "data-model", "query": " ", "data_model_id": "dm1"},
        {"type": "data-model", "query": 1, "data_model_id": "dm1"},
        {"type": "workbook", "query": "SELECT 1", "workbook_id": "wb1", "data_model_id": "dm1"},
        {"type": "data-model", "query": "SELECT 1", "data_model_id": "dm1", "workbook_id": "wb1"},
        {"type": "data-model", "query": "SELECT 1", "data_model_id": "dm1", "overrides": {}},
        {"type": "workbook", "query": "SELECT 1", "workbook_id": "wb1", "overrides": {"filters": "nope"}},
        {"type": "workbook", "query": "SELECT 1", "workbook_id": "wb1", "overrides": {"filters": [{}] * 51}},
        {"type": "workbook", "query": "SELECT 1", "workbook_id": "wb1", "overrides": {"controls": "nope"}},
        {"type": "workbook", "query": "SELECT 1", "workbook_id": "wb1", "overrides": {"controls": [{}] * 51}},
    ],
)
async def test_query_rejects_invalid_arguments(mock: Mock, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ToolError) as exc:
        await el.sigma_query(**kwargs)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


async def test_query_rejects_non_object_overrides(mock: Mock) -> None:
    with pytest.raises(ToolError) as exc:
        await el.sigma_query("workbook", "SELECT 1", workbook_id="wb1", overrides=["not", "an", "object"])  # type: ignore[arg-type]
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


async def test_hybrid_aliases_match_sigma_prefixed_tools() -> None:
    assert el.search_documents is el.sigma_search_documents
    assert el.describe_document is el.sigma_describe_document
    assert el.describe_element is el.sigma_describe_element
    assert el.query is el.sigma_query
