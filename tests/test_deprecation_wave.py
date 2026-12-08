"""Sigma's 2026-12-04 deprecations: the swap-sources tools are gone, deploy uses swapConnections, and
get_workbook / get_report take the optional includeContents query flag.

Every request goes to an in-process ``httpx.MockTransport``; nothing leaves the process.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import SigmaClient
from sigma_mcp.profiles import PROFILES
from sigma_mcp.server import create_server
from sigma_mcp.tools import datasets as datasets_tools
from sigma_mcp.tools import elements as elements_tools
from sigma_mcp.tools.workbooks import sigma_deploy_template_to_folder, sigma_get_report, sigma_get_workbook

REMOVED_TOOLS = (
    "elements_swap_workbook_sources",
    "datasets_swap_data_model_sources",
    "elements_swap_workbook_source_mapping",
    "datasets_swap_data_model_source_mapping",
)
REMOVED_CLIENT_METHODS = (
    "swap_workbook_sources",
    "swap_data_model_sources",
    "swap_workbook_source_mapping",
    "swap_data_model_source_mapping",
)
REPLACEMENT_TOOLS = (
    "elements_swap_workbook_connections",
    "elements_swap_workbook_source_elements",
    "datasets_swap_data_model_connections",
    "datasets_swap_data_model_source_elements",
)

# The 200 shape of swapConnections (identical to the removed swapSources response).
SWAP_200 = {"unswappedSources": [], "unswappedConnections": []}
MAPPING = [{"fromId": "c1", "toId": "c2", "swapTables": True}]


@pytest.fixture
def seen() -> Iterator[list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        path = req.url.raw_path
        if path == b"/v2/templates/save_workbook":
            return httpx.Response(200, json={"workbookId": "wb_new"})
        if path.endswith(b"/swapConnections"):
            return httpx.Response(200, json=SWAP_200)
        return httpx.Response(200, json={"workbookId": "wb1", "contents": "x: 1", "documentVersion": 3})

    c = SigmaClient("cid", "csecret", "https://api.sigmacomputing.com", max_retries=0, base_delay=0.0)
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    server._client = c
    yield requests
    server._client = None


@pytest.mark.parametrize("profile", sorted(PROFILES))
async def test_removed_tools_are_absent_from_every_profile(profile: str) -> None:
    listed = {t.name for t in await create_server(profile=profile).list_tools()}
    assert listed.isdisjoint(REMOVED_TOOLS)


async def test_removed_tools_are_absent_from_full_and_replacements_stay() -> None:
    listed = {t.name for t in await create_server(profile="full").list_tools()}
    assert listed.isdisjoint(REMOVED_TOOLS)
    assert set(REPLACEMENT_TOOLS) <= listed
    modeler = {t.name for t in await create_server(profile="modeler").list_tools()}
    assert set(REPLACEMENT_TOOLS[2:]) <= modeler
    embed = {t.name for t in await create_server(profile="embed").list_tools()}
    assert set(REPLACEMENT_TOOLS) <= embed


def test_removed_client_methods_and_tool_functions_are_gone() -> None:
    for name in REMOVED_CLIENT_METHODS:
        assert not hasattr(SigmaClient, name)
    for module in (elements_tools, datasets_tools):
        for name in REMOVED_CLIENT_METHODS:
            assert not hasattr(module, name)
            assert not hasattr(module, f"sigma_{name}")


async def test_deploy_saves_then_swaps_connections_and_never_swap_sources(seen: list[httpx.Request]) -> None:
    out = json.loads(
        await sigma_deploy_template_to_folder(template_id="t1", folder_id="f1", name="N", connection_mapping=MAPPING)
    )
    assert [(r.method, r.url.raw_path) for r in seen] == [
        ("POST", b"/v2/templates/save_workbook"),
        ("POST", b"/v2/workbooks/wb_new/swapConnections"),
    ]
    assert json.loads(seen[1].content) == {"connectionMapping": MAPPING}
    assert not any(b"swapSources" in r.url.raw_path for r in seen)
    assert out == {"workbook": {"workbookId": "wb_new"}, "swap": SWAP_200}


@pytest.mark.parametrize("mapping", [None, []])
async def test_deploy_without_a_mapping_makes_one_request(
    seen: list[httpx.Request], mapping: list[dict[str, Any]] | None
) -> None:
    out = json.loads(
        await sigma_deploy_template_to_folder(template_id="t1", folder_id="f1", name="N", connection_mapping=mapping)
    )
    assert [r.url.raw_path for r in seen] == [b"/v2/templates/save_workbook"]
    assert out == {"workbook": {"workbookId": "wb_new"}}


async def test_deploy_skips_the_swap_when_the_workbook_has_no_id(seen: list[httpx.Request]) -> None:
    client = server._client
    assert client is not None
    client._http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(200, json={"name": "x"}))
    )
    out = json.loads(
        await sigma_deploy_template_to_folder(template_id="t1", folder_id="f1", name="N", connection_mapping=MAPPING)
    )
    assert out == {"workbook": {"name": "x"}}
    assert [r.url.raw_path for r in seen] == [b"/v2/templates/save_workbook"]


@pytest.mark.parametrize(
    ("template_id", "folder_id", "name"),
    [("", "f1", "N"), ("t1", " ", "N"), ("t1", "f1", "")],
)
async def test_deploy_rejects_blank_arguments_without_a_request(
    seen: list[httpx.Request], template_id: str, folder_id: str, name: str
) -> None:
    with pytest.raises(ToolError):
        await sigma_deploy_template_to_folder(
            template_id=template_id, folder_id=folder_id, name=name, connection_mapping=MAPPING
        )
    assert seen == []


@pytest.mark.parametrize(
    ("tool", "arg", "path"),
    [
        (sigma_get_workbook, "workbook_id", b"/v2/workbooks/wb1"),
        (sigma_get_report, "report_id", b"/v2/reports/r1"),
    ],
)
async def test_include_contents_is_sent_only_when_set(
    seen: list[httpx.Request], tool: Any, arg: str, path: bytes
) -> None:
    ident = "wb1" if arg == "workbook_id" else "r1"
    unset = json.loads(await tool(**{arg: ident}))
    on = json.loads(await tool(**{arg: ident, "include_contents": True}))
    off = json.loads(await tool(**{arg: ident, "include_contents": False}))
    assert [r.url.raw_path.split(b"?")[0] for r in seen] == [path, path, path]
    assert [r.url.query for r in seen] == [b"", b"includeContents=true", b"includeContents=false"]
    assert all(r.method == "GET" for r in seen)
    assert unset == on == off == {"workbookId": "wb1", "contents": "x: 1", "documentVersion": 3}


async def test_include_contents_is_an_optional_boolean_in_the_tool_schema() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name in ("workbooks_get_workbook", "workbooks_get_report"):
        prop = tools[name].parameters["properties"]["include_contents"]
        assert {opt["type"] for opt in prop["anyOf"]} == {"boolean", "null"}
        assert prop["default"] is None
        assert "include_contents" not in tools[name].parameters.get("required", [])
