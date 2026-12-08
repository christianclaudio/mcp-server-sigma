"""``_path_id`` rejects an ID that would not stay within one URL path segment.

Every request goes to an in-process ``httpx.MockTransport``; nothing leaves the process. Each refusal
test asserts that no request was sent at all, so there was no token request either.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import InvalidPathIdError, SigmaClient, _path_id
from sigma_mcp.tools import admin, datasets, elements, workbooks, workspace

BASE = "https://api.sigmacomputing.com"
BAD_IDS = ["a/b", "a?b", "a#b", "../x"]
Call = Callable[[SigmaClient, str], Awaitable[Any]]


def message(name: str) -> str:
    return f"{name} must not contain '/', '?' or '#'; it must stay within one path segment"


@dataclass
class Net:
    seen: list[httpx.Request] = field(default_factory=list)
    routes: dict[tuple[str, str], Any] = field(default_factory=dict)

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.seen.append(req)
        out = self.routes.get((req.method, req.url.path), {})
        return httpx.Response(200, json=out(req) if callable(out) else out)

    def make_client(self) -> SigmaClient:
        c = SigmaClient("cid", "csecret", BASE, max_retries=0, base_delay=0.0)
        c._token = "tok"
        c._token_expiry = time.time() + 3600
        c._http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return c

    @property
    def paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.seen]


@pytest.fixture
def net() -> Iterator[Net]:
    n = Net()
    server._client = n.make_client()
    yield n
    server._client = None


@pytest.fixture
def client(net: Net) -> SigmaClient:
    assert server._client is not None
    return server._client


# One representative per way a path is built: each verb, a :verb suffix, an ID in either position,
# paged helpers, direct _request calls, a multipart upload, a tag_name site and a variant site.
CALLS: dict[str, Call] = {
    "get": lambda c, v: c.get_workbook(v),
    "get_tag": lambda c, v: c.get_tag(v),
    "post": lambda c, v: c.duplicate_workbook(v),
    "put": lambda c, v: c.update_workbook_contents(v, {}),
    "patch": lambda c, v: c.update_team(v, {}),
    "delete": lambda c, v: c.delete_connection(v),
    "colon_suffix": lambda c, v: c.materialize_data_model(v),
    "colon_suffix_second_id": lambda c, v: c.activate_json_web_key("set1", v),
    "second_id": lambda c, v: c.delete_connection_grant("c1", v),
    "first_of_two_ids": lambda c, v: c.delete_connection_grant(v, "g1"),
    "paged": lambda c, v: c.list_workbook_pages(v),
    "paged_token": lambda c, v: c.list_columns_for_table(v),
    "request_get": lambda c, v: c.list_workbook_sources(v),
    "request_stream": lambda c, v: c.download_query_raw(v),
    "multipart": lambda c, v: c.add_dbt_metadata(v, b"tar"),
    "tag_name_copy": lambda c, v: c.duplicate_tagged_workbook("wb1", v),
    "tag_name_bookmark": lambda c, v: c.get_tagged_workbook_bookmark("wb1", v, "b1"),
    "variant_get": lambda c, v: c.get_translation_variant("en", v),
    "variant_put": lambda c, v: c.update_translation_variant("en", v, {}),
    "lng": lambda c, v: c.get_translation(v),
    "webhook_sequence": lambda c, v: c.send_webhook("wb1", v, {}),
}


@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize("call", list(CALLS))
async def test_client_refuses_the_id_before_any_request(net: Net, client: SigmaClient, call: str, bad: str) -> None:
    with pytest.raises(InvalidPathIdError, match=re.escape("must not contain '/', '?' or '#'")):
        await CALLS[call](client, bad)
    assert net.seen == []


@pytest.mark.parametrize(
    ("call", "bad", "raw_path"),
    [
        ("get", "..", b"/v2/workbooks/%2E%2E"),
        ("colon_suffix", "..", b"/v2/dataModels/%2E%2E:materialize"),
        ("second_id", "..", b"/v2/connections/c1/grants/%2E%2E"),
        ("tag_name_bookmark", "..", b"/v2/workbooks/wb1/tags/%2E%2E/bookmarks/b1"),
        ("variant_get", "..", b"/v2/translations/organization/en/%2E%2E"),
        ("get", "a%2Fb", b"/v2/workbooks/a%252Fb"),
        ("get", "wb-1_x.y", b"/v2/workbooks/wb-1_x.y"),
    ],
)
async def test_other_ids_are_sent_as_before(
    net: Net, client: SigmaClient, call: str, bad: str, raw_path: bytes
) -> None:
    await CALLS[call](client, bad)
    (req,) = net.seen
    assert req.url.raw_path == raw_path


def test_path_id_returns_the_value_raw() -> None:
    for value in ["abc", "..", "a%2Fb", "a:b", "a b", "x" * 300, "é"]:
        assert _path_id("x", value) == value
    assert _path_id("x", 5) == "5"  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["tag_id", "tag_name", "variant", "lng", "member_id", "old_member_id", "workbook_id"])
@pytest.mark.parametrize("bad", ["a/b", "a?b", "a#b", "/", "?", "#", "../x", "x/", "?x"])
def test_path_id_message_names_the_parameter(name: str, bad: str) -> None:
    with pytest.raises(InvalidPathIdError) as exc:
        _path_id(name, bad)
    assert str(exc.value) == message(name)
    assert isinstance(exc.value, ValueError)


# ─── Tool layer ───────────────────────────────────────────────────────────────

TOOLS: dict[str, tuple[str, Callable[[str], Awaitable[Any]]]] = {
    "get_member": ("member_id", lambda v: admin.sigma_get_member(member_id=v)),
    "get_tag": ("tag_id", lambda v: workspace.sigma_get_tag(tag_id=v)),
    "update_tag": ("tag_id", lambda v: workspace.sigma_update_tag(tag_id=v, body={"name": "n"})),
    "get_workbook": ("workbook_id", lambda v: workbooks.sigma_get_workbook(workbook_id=v)),
    "tag_name": (
        "tag_name",
        lambda v: workbooks.sigma_duplicate_tagged_workbook(
            workbook_id="wb1", tag_name=v, destination_folder_id="f1", name="n"
        ),
    ),
    "variant": ("variant", lambda v: admin.sigma_get_translation_variant(lng="en", variant=v)),
    "delete_connection": ("connection_id", lambda v: datasets.sigma_delete_connection(connection_id=v, confirm=True)),
    "members_files_builder": (
        "member_id",
        lambda v: workbooks.sigma_list_workbooks_shared_with_member(member_id=v),
    ),
}


@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize("tool", list(TOOLS))
async def test_tool_reports_invalid_request(net: Net, tool: str, bad: str) -> None:
    name, run = TOOLS[tool]
    with pytest.raises(ToolError) as exc:
        await run(bad)
    assert json.loads(str(exc.value)) == {"error": {"type": "invalid_request", "message": message(name)}}
    assert net.seen == []


async def test_reassign_ownership_refuses_a_member_id_from_the_lookup(net: Net) -> None:
    ids = {"old@x.com": "a/b", "new@x.com": "m2"}
    net.routes[("GET", "/v2.1/members")] = lambda req: {
        "entries": [{"memberId": ids[req.url.params["email"]], "email": req.url.params["email"]}]
    }
    with pytest.raises(ToolError) as exc:
        await workbooks.sigma_reassign_workbook_ownership("old@x.com", "new@x.com")
    assert json.loads(str(exc.value)) == {"error": {"type": "invalid_request", "message": message("old_member_id")}}
    assert net.paths == ["GET /v2.1/members", "GET /v2.1/members"]  # both lookups, no /files request


# ─── Batch catch sites: the per-item error is invalid_request, not internal ──


def types_in(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            found.add(node["type"])
        for v in node.values():
            found |= types_in(v)
    elif isinstance(node, list):
        for v in node:
            found |= types_in(v)
    return found


async def outcome(call: Awaitable[str]) -> dict[str, Any]:
    """The tool result, or the payload of the ToolError when every item failed."""
    try:
        return json.loads(await call)  # type: ignore[no-any-return]
    except ToolError as exc:
        return json.loads(str(exc))["error"]  # type: ignore[no-any-return]


# admin.sigma_bulk_deactivate_members, per-member except
async def test_batch_deactivate_members_item_error(net: Net) -> None:
    net.routes[("GET", "/v2.1/members")] = {
        "entries": [{"memberId": "a/b", "firstName": "Zed", "lastName": "Zed", "isActive": True}]
    }
    out = await outcome(admin.sigma_bulk_deactivate_members("Zed", dry_run=False, confirm=True))
    assert types_in(out) >= {"invalid_request"}
    assert "internal" not in types_in(out)
    assert message("member_id") in json.dumps(out)
    assert net.paths == ["GET /v2.1/members"]


# admin.sigma_onboard_member, per-team except
async def test_onboard_member_team_failure_text(net: Net) -> None:
    net.routes[("POST", "/v2/members")] = {"memberId": "m1"}
    out = json.loads(await admin.sigma_onboard_member("a@b.com", "A", "B", team_ids=["t/1"]))
    assert out["teams_added"] == [f"t/1: FAILED ({message('team_id')})"]
    assert net.paths == ["POST /v2/members"]


# elements.sigma_list_all_input_tables, scan_workbook pages-fetch except
async def test_scan_input_tables_workbook_stage(net: Net) -> None:
    net.routes[("GET", "/v2/workbooks")] = {"entries": [{"workbookId": "w/1", "name": "W"}]}
    out = await outcome(elements.sigma_list_all_input_tables())
    assert "invalid_request" in types_in(out)
    assert "internal" not in types_in(out)
    assert message("workbook_id") in json.dumps(out)
    assert net.paths == ["GET /v2/workbooks"]


# elements.sigma_list_all_input_tables, scan_workbook per-page except
async def test_scan_input_tables_page_stage(net: Net) -> None:
    net.routes[("GET", "/v2/workbooks")] = {"entries": [{"workbookId": "w1", "name": "W"}]}
    net.routes[("GET", "/v2/workbooks/w1/pages")] = {"entries": [{"pageId": "p/1", "name": "P"}]}
    out = await outcome(elements.sigma_list_all_input_tables())
    assert "invalid_request" in types_in(out)
    assert "internal" not in types_in(out)
    assert message("page_id") in json.dumps(out)
    assert net.paths == ["GET /v2/workbooks", "GET /v2/workbooks/w1/pages"]


# workbooks.sigma_reassign_workbook_ownership, per-file except
async def test_reassign_ownership_item_error(net: Net) -> None:
    ids = {"old@x.com": "m1", "new@x.com": "m2"}
    net.routes[("GET", "/v2.1/members")] = lambda req: {
        "entries": [{"memberId": ids[req.url.params["email"]], "email": req.url.params["email"]}]
    }
    net.routes[("GET", "/v2/members/m1/files")] = {"entries": [{"id": "f/1", "ownerId": "m1", "name": "W"}]}
    out = await outcome(workbooks.sigma_reassign_workbook_ownership("old@x.com", "new@x.com", dry_run=False))
    assert "invalid_request" in types_in(out)
    assert "internal" not in types_in(out)
    assert message("inode_id") in json.dumps(out)
    assert "PATCH /v2/files/f/1" not in net.paths


# datasets.sigma_bulk_sync_tenant_connections, sync_tenant per-connection except
async def test_bulk_sync_connection_item_error(net: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    net.routes[("GET", "/v2/tenants")] = {"entries": [{"orgId": "o1", "name": "T"}]}
    net.routes[("GET", "/v2/connections")] = {"entries": [{"connectionId": "c/1"}]}
    assert server._client is not None
    tenant = net.make_client()

    async def for_tenant(org_id: str) -> SigmaClient:
        return tenant

    monkeypatch.setattr(server._client, "for_tenant", for_tenant)
    out = await outcome(datasets.sigma_bulk_sync_tenant_connections(dry_run=False))
    assert "invalid_request" in types_in(out)
    assert "internal" not in types_in(out)
    assert message("connection_id") in json.dumps(out)
    assert net.paths == ["GET /v2/tenants", "GET /v2/connections"]


# datasets.sigma_bulk_sync_tenant_connections, sync_tenant per-tenant except
async def test_bulk_sync_tenant_item_error(net: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    net.routes[("GET", "/v2/tenants")] = {"entries": [{"orgId": "o1", "name": "T"}]}
    assert server._client is not None

    async def for_tenant(org_id: str) -> SigmaClient:
        raise InvalidPathIdError(message("tenant_org_id"))

    monkeypatch.setattr(server._client, "for_tenant", for_tenant)
    out = await outcome(datasets.sigma_bulk_sync_tenant_connections(dry_run=False))
    assert types_in(out) >= {"invalid_request"}
    assert "internal" not in types_in(out)
