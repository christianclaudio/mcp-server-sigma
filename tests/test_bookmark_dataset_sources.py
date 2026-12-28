"""Offline tests for the Beta workbook bookmark dataset-source tools (#134).

Wire shapes come from Sigma's public OpenAPI spec: POST
/v2/workbooks/{workbookId}/bookmarks/{bookmarkId}/updateDatasetSources
(updateWorkbookSavedViewDatasetSources) and POST
/v2/workbooks/{workbookId}/bookmarks/{bookmarkId}/revertDatasetSources
(revertWorkbookSavedViewDatasetSources). Every request goes to an in-process
httpx.MockTransport; nothing leaves the process.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import InvalidPathIdError, SigmaClient
from sigma_mcp.profiles import FULL_ONLY_TOOLS, PROFILES
from sigma_mcp.server import create_server
from sigma_mcp.tools import workbooks as wb

NEW_TOOLS = {
    "workbooks_update_workbook_bookmark_dataset_sources": (False, False),
    "workbooks_revert_workbook_bookmark_dataset_sources": (False, True),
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
async def mock() -> AsyncIterator[Mock]:
    m = Mock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(m))
    c = SigmaClient(
        "cid",
        "csecret",
        "https://api.sigmacomputing.com",
        max_retries=0,
        base_delay=0.0,
        http_client=http,
    )
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    server._client = c
    try:
        yield m
    finally:
        server._client = None
        await http.aclose()


@pytest.fixture
def client(mock: Mock) -> SigmaClient:
    assert server._client is not None
    return server._client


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


async def test_revert_confirm_defaults_to_false() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    params = tools["workbooks_revert_workbook_bookmark_dataset_sources"].parameters
    assert params["properties"]["confirm"]["default"] is False
    assert "confirm" not in params.get("required", [])


async def test_descriptions_carry_the_beta_and_admin_warnings() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name in NEW_TOOLS:
        desc = tools[name].description or ""
        assert desc.startswith("Beta:")
        assert "Admin:" in desc
    revert = tools["workbooks_revert_workbook_bookmark_dataset_sources"].description or ""
    assert "replaces the current edits" in revert
    assert "changes saved since migration" in revert
    assert "confirm=True" in revert
    assert "Sigma's JSON response" in (tools["workbooks_update_workbook_bookmark_dataset_sources"].description or "")
    assert "Sigma's JSON response" in revert
    assert "confirmation_required" in revert


# ─── Client methods ───────────────────────────────────────────────────────


async def test_client_update_posts_empty_json_body(client: SigmaClient, mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"ok": True})
    out = await client.update_workbook_bookmark_dataset_sources("wb-1", "bm-1")
    assert out == {"ok": True}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/workbooks/wb-1/bookmarks/bm-1/updateDatasetSources")
    assert mock.body() == {}


async def test_client_revert_posts_empty_json_body(client: SigmaClient, mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"ok": True})
    out = await client.revert_workbook_bookmark_dataset_sources("wb-1", "bm-1")
    assert out == {"ok": True}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/workbooks/wb-1/bookmarks/bm-1/revertDatasetSources")
    assert mock.body() == {}


@pytest.mark.parametrize(
    "method_name",
    ["update_workbook_bookmark_dataset_sources", "revert_workbook_bookmark_dataset_sources"],
)
@pytest.mark.parametrize("bad", ["a/b", "a?b", "a#b"])
async def test_client_rejects_path_ids_that_leave_the_segment(
    client: SigmaClient, mock: Mock, method_name: str, bad: str
) -> None:
    method = getattr(client, method_name)
    with pytest.raises(InvalidPathIdError):
        await method(bad, "bm-1")
    with pytest.raises(InvalidPathIdError):
        await method("wb-1", bad)
    assert mock.requests == []


# ─── Tools ────────────────────────────────────────────────────────────────


async def test_update_tool_posts_empty_json_body(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"updated": True})
    out = json.loads(await wb.sigma_update_workbook_bookmark_dataset_sources("wb-1", "bm-1"))
    assert out == {"updated": True}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/workbooks/wb-1/bookmarks/bm-1/updateDatasetSources")
    assert mock.body() == {}


async def test_revert_refuses_without_confirm(mock: Mock) -> None:
    out = json.loads(await wb.sigma_revert_workbook_bookmark_dataset_sources("wb-1", "bm-1"))
    assert out["status"] == "confirmation_required"
    assert out["executed"] is False
    assert mock.requests == []


async def test_revert_executes_with_confirm(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"reverted": True})
    out = json.loads(await wb.revert_workbook_bookmark_dataset_sources("wb-1", "bm-1", confirm=True))
    assert out == {"reverted": True}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/workbooks/wb-1/bookmarks/bm-1/revertDatasetSources")
    assert mock.body() == {}


@pytest.mark.parametrize("blank", ["", "  "])
async def test_update_rejects_blank_ids(mock: Mock, blank: str) -> None:
    with pytest.raises(ToolError) as exc:
        await wb.sigma_update_workbook_bookmark_dataset_sources(blank, "bm-1")
    assert _error(exc)["type"] == "invalid_request"
    with pytest.raises(ToolError) as exc:
        await wb.sigma_update_workbook_bookmark_dataset_sources("wb-1", blank)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


@pytest.mark.parametrize("blank", ["", "  "])
async def test_revert_rejects_blank_ids_when_confirmed(mock: Mock, blank: str) -> None:
    with pytest.raises(ToolError) as exc:
        await wb.sigma_revert_workbook_bookmark_dataset_sources(blank, "bm-1", confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    with pytest.raises(ToolError) as exc:
        await wb.sigma_revert_workbook_bookmark_dataset_sources("wb-1", blank, confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


@pytest.mark.parametrize("bad", ["a/b", "a?b", "a#b"])
async def test_update_rejects_ids_that_leave_the_path_segment(mock: Mock, bad: str) -> None:
    with pytest.raises(ToolError) as exc:
        await wb.sigma_update_workbook_bookmark_dataset_sources(bad, "bm-1")
    assert _error(exc)["type"] == "invalid_request"
    with pytest.raises(ToolError) as exc:
        await wb.sigma_update_workbook_bookmark_dataset_sources("wb-1", bad)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


@pytest.mark.parametrize("bad", ["a/b", "a?b", "a#b"])
async def test_revert_rejects_ids_that_leave_the_path_segment(mock: Mock, bad: str) -> None:
    with pytest.raises(ToolError) as exc:
        await wb.sigma_revert_workbook_bookmark_dataset_sources(bad, "bm-1", confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    with pytest.raises(ToolError) as exc:
        await wb.sigma_revert_workbook_bookmark_dataset_sources("wb-1", bad, confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []
