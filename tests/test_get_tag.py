"""workspace_get_tag reads one version tag (GET /v2/tags/{tagId}, Sigma operation getVersionTag).

Every request goes to an in-process ``httpx.MockTransport``; nothing leaves the process.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import SigmaClient
from sigma_mcp.profiles import ANALYST_TOOLS, FULL_ONLY_TOOLS
from sigma_mcp.server import create_server
from sigma_mcp.tools.workspace import sigma_get_tag

# Field names from the spec's 200 schema for getVersionTag.
TAG = {
    "versionTagId": "tag-1",
    "name": "Production",
    "ownerId": "user-1",
    "createdBy": "user-1",
    "updatedBy": "user-1",
    "createdAt": "2026-12-01T00:00:00Z",
    "updatedAt": "2026-12-02T00:00:00Z",
    "isArchived": False,
    "description": "Live",
    "color": "cyan",
}


@pytest.fixture
def seen() -> Iterator[list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        if req.url.raw_path.endswith(b"/missing"):
            return httpx.Response(404, json={"message": "not found"})
        return httpx.Response(200, json=TAG)

    c = SigmaClient("cid", "csecret", "https://api.sigmacomputing.com", max_retries=0, base_delay=0.0)
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    server._client = c
    yield requests
    server._client = None


async def test_get_tag_sends_get_and_returns_the_tag(seen: list[httpx.Request]) -> None:
    out = json.loads(await sigma_get_tag(tag_id="tag-1"))
    (req,) = seen
    assert req.method == "GET"
    assert req.url.raw_path == b"/v2/tags/tag-1"
    assert req.content == b""
    assert out == TAG


@pytest.mark.parametrize("blank", ["", "  "])
async def test_get_tag_rejects_blank_id(seen: list[httpx.Request], blank: str) -> None:
    with pytest.raises(ToolError, match="tag_id is required"):
        await sigma_get_tag(tag_id=blank)
    assert seen == []


@pytest.mark.parametrize("tag_id", ["a/b", "a?b", "a#b", "../x"])
async def test_get_tag_rejects_ids_outside_one_segment(seen: list[httpx.Request], tag_id: str) -> None:
    with pytest.raises(ToolError) as exc:
        await sigma_get_tag(tag_id=tag_id)
    err = json.loads(str(exc.value))["error"]
    assert err["type"] == "invalid_request"
    assert err["message"].startswith("tag_id must not contain")
    assert seen == []


@pytest.mark.parametrize(
    ("tag_id", "raw_path"),
    [("..", b"/v2/tags/%2E%2E")],
)
async def test_get_tag_encodes_dot_dot(seen: list[httpx.Request], tag_id: str, raw_path: bytes) -> None:
    await sigma_get_tag(tag_id=tag_id)
    (req,) = seen
    assert req.url.raw_path == raw_path


async def test_get_tag_upstream_404_is_a_tool_error(seen: list[httpx.Request]) -> None:
    with pytest.raises(ToolError) as exc:
        await sigma_get_tag(tag_id="missing")
    err = json.loads(str(exc.value))["error"]
    assert err["type"] == "sigma_api_error"
    assert err["status_code"] == 404
    assert err["method"] == "GET"


async def test_get_tag_is_a_listed_read_only_analyst_tool() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    tool = tools["workspace_get_tag"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    assert tool.annotations.open_world_hint is True
    assert tool.annotations.idempotent_hint is None
    assert "workspace_get_tag" in ANALYST_TOOLS
    assert "workspace_get_tag" not in FULL_ONLY_TOOLS
    for profile in ("readonly", "analyst"):
        assert "workspace_get_tag" in {t.name for t in await create_server(profile=profile).list_tools()}
