"""admin_list_custom_functions: GET /v2/customFunctions (issue #108).

Docs: https://help.sigmacomputing.com/reference/list-custom-functions
"""

from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from sigma_mcp.client import SigmaClient
from sigma_mcp.profiles import PROFILES
from sigma_mcp.server import create_server
from sigma_mcp.tools import admin

_ENTRY_1 = {"customFunctionId": "cf-1", "name": "Margin"}
_ENTRY_2 = {"customFunctionId": "cf-2", "name": "FiscalWeek"}


def _client() -> SigmaClient:
    c = SigmaClient("id", "secret", "https://api.sigmacomputing.com", max_retries=0, base_delay=0.001)
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    return c


def _pages(*pages: Any) -> tuple[AsyncMock, list[tuple[str, dict[str, Any]]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    remaining = list(pages)

    async def fake_get(path: str, params: dict[str, Any] | None = None) -> Any:
        calls.append((path, dict(params or {})))
        return remaining.pop(0)

    return AsyncMock(side_effect=fake_get), calls


async def test_follows_next_page_token_with_default_page_size() -> None:
    c = _client()
    get, calls = _pages({"entries": [_ENTRY_1], "nextPageToken": "t2"}, {"entries": [_ENTRY_2]})
    with patch.object(c, "get", get), patch.object(admin, "get_client", AsyncMock(return_value=c)):
        out = json.loads(await admin.sigma_list_custom_functions())
    assert out["entries"] == [_ENTRY_1, _ENTRY_2]
    assert out["nextPageToken"] is None
    assert calls == [
        ("/v2/customFunctions", {"pageSize": 200}),
        ("/v2/customFunctions", {"pageSize": 200, "pageToken": "t2"}),
    ]


@pytest.mark.parametrize("size", [1, 1000])
async def test_page_token_and_bounds_pass_through(size: int) -> None:
    c = _client()
    get, calls = _pages({"entries": [_ENTRY_1]})
    with patch.object(c, "get", get), patch.object(admin, "get_client", AsyncMock(return_value=c)):
        out = json.loads(await admin.list_custom_functions(page_token="p1", page_size=size))
    assert out["entries"] == [_ENTRY_1]
    assert calls == [("/v2/customFunctions", {"pageSize": size, "pageToken": "p1"})]


@pytest.mark.parametrize("size", [0, -1, 1001, True, False])
async def test_out_of_range_or_bool_page_size_is_refused_before_any_request(size: Any) -> None:
    get_client = AsyncMock()
    with patch.object(admin, "get_client", get_client):
        with pytest.raises(ToolError, match="page_size must be an integer from 1 to 1000"):
            await admin.sigma_list_custom_functions(page_size=size)
    get_client.assert_not_awaited()


async def test_listed_read_only_in_full_and_platform_admin_only() -> None:
    full = {t.name: t for t in await create_server(profile="full").list_tools()}
    tool = full["admin_list_custom_functions"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    assert set(tool.parameters["properties"]) == {"page_token", "page_size"}
    holders = {name for name, p in PROFILES.items() if p.tools is not None and "admin_list_custom_functions" in p.tools}
    assert holders == {"platform_admin"}
    readonly = {t.name for t in await create_server(profile="readonly").list_tools()}
    assert "admin_list_custom_functions" in readonly


# ─── Over MCP: wire-level validation (CodeRabbit on #109) ─────────────────────


@pytest.mark.parametrize("size", [True, "5", 0, 1001])
async def test_wire_bad_page_size_is_an_error_with_no_request(size: Any) -> None:
    c = _client()
    get, calls = _pages({"entries": [_ENTRY_1]})
    get_client = AsyncMock(return_value=c)
    with patch.object(c, "get", get), patch.object(admin, "get_client", get_client):
        async with Client(create_server(profile="full")) as mcp:
            result = await mcp.call_tool("admin_list_custom_functions", {"page_size": size}, raise_on_error=False)
    assert result.is_error
    assert calls == []
    get_client.assert_not_awaited()


@pytest.mark.parametrize(("args", "sent"), [({"page_size": 1}, 1), ({"page_size": 1000}, 1000), ({}, 200)])
async def test_wire_valid_or_omitted_page_size_succeeds(args: dict[str, Any], sent: int) -> None:
    c = _client()
    get, calls = _pages({"entries": [_ENTRY_1]})
    with patch.object(c, "get", get), patch.object(admin, "get_client", AsyncMock(return_value=c)):
        async with Client(create_server(profile="full")) as mcp:
            result = await mcp.call_tool("admin_list_custom_functions", args, raise_on_error=False)
    assert not result.is_error
    assert json.loads(result.content[0].text)["entries"] == [_ENTRY_1]
    assert calls == [("/v2/customFunctions", {"pageSize": sent})]


async def test_wire_page_size_schema_is_still_plain_optional_integer() -> None:
    async with Client(create_server(profile="full")) as mcp:
        tools = {t.name: t for t in await mcp.list_tools()}
    schema = tools["admin_list_custom_functions"].input_schema["properties"]["page_size"]
    assert schema == {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None}
