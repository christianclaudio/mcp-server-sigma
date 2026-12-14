"""Offline tests for the #120 drift coverage tools.

Wire shapes come from Sigma's public spec 2.0.0+20261211.366a4da: listDatasets, getDataset,
updateMigratedDatasetReferences, listDataModelAiContext, createOrReplaceDataModelAiContext,
deleteDataModelAiContext, swapTemplateConnections and swapTemplateSourceElements. Every request goes
to an in-process httpx.MockTransport; nothing leaves the process.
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
from sigma_mcp.tools import datasets as ds
from sigma_mcp.tools import elements as el

NEW_TOOLS = {
    "datasets_list_datasets": (True, False),
    "datasets_get_dataset": (True, False),
    "datasets_update_dataset_references": (False, False),
    "datasets_get_data_model_ai_context": (True, False),
    "datasets_update_data_model_ai_context": (False, True),
    "datasets_delete_data_model_ai_context": (False, True),
    "elements_swap_template_connections": (False, False),
    "elements_swap_template_source_elements": (False, False),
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


async def test_confirm_defaults_to_false_on_the_gated_tools() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name in (
        "datasets_update_dataset_references",
        "datasets_update_data_model_ai_context",
        "datasets_delete_data_model_ai_context",
    ):
        assert tools[name].parameters["properties"]["confirm"]["default"] is False
        assert "confirm" not in tools[name].parameters.get("required", [])


async def test_descriptions_carry_the_deprecation_and_beta_warnings() -> None:
    tools = {t.name: t for t in await create_server(profile="full").list_tools()}
    for name in ("datasets_list_datasets", "datasets_get_dataset"):
        desc = tools[name].description or ""
        assert desc.startswith("Deprecated:")
        assert "datasets_migrate_dataset" in desc
    for name in (
        "datasets_get_data_model_ai_context",
        "datasets_update_data_model_ai_context",
        "datasets_delete_data_model_ai_context",
    ):
        assert (tools[name].description or "").startswith("Private beta:")
    assert "Can view" in (tools["datasets_get_data_model_ai_context"].description or "")
    for name in ("datasets_update_data_model_ai_context", "datasets_delete_data_model_ai_context"):
        desc = " ".join((tools[name].description or "").split())
        assert "Can edit" in desc
        assert "discards any" in desc and "unpublished draft changes" in desc
        assert "only a concurrency check" in desc
    for name in ("datasets_update_data_model_ai_context", "datasets_delete_data_model_ai_context"):
        assert "At most 100 entries per call" in (tools[name].description or "")
    put_desc = " ".join((tools["datasets_update_data_model_ai_context"].description or "").split())
    assert "at most 10,000 characters" in put_desc and "at most 2,000 characters" in put_desc
    assert "nothing is published" in (tools["datasets_delete_data_model_ai_context"].description or "")
    assert "shouldUpdateReferences" in (tools["datasets_update_dataset_references"].description or "")


# ─── Deprecated dataset reads ─────────────────────────────────────────────

DATASET = {
    "datasetId": "ds1",
    "name": "Orders",
    "owner": "m1",
    "path": "My Documents",
    "referenceCount": 2,
    "migrationStatus": "migrated",
    "migrationToDataModel": {"dataModelId": "dm1", "dataModelUrl": "u", "migratedAt": "t", "migratedBy": "m1"},
}


async def test_list_datasets_follows_every_page(mock: Mock) -> None:
    pages = iter(
        [
            {"entries": [DATASET], "nextPage": "p2", "total": 2},
            {"entries": [{**DATASET, "datasetId": "ds2"}], "nextPage": None, "total": 2},
        ]
    )
    mock.handler = lambda req: httpx.Response(200, json=next(pages))
    out = json.loads(await ds.sigma_list_datasets())
    assert [e["datasetId"] for e in out["entries"]] == ["ds1", "ds2"]
    assert out["nextPage"] is None and out["total"] == 2
    assert [r.method for r in mock.requests] == ["GET", "GET"]
    assert mock.requests[0].url.path == "/v2/datasets"
    assert dict(mock.requests[0].url.params) == {"limit": "200"}
    assert dict(mock.requests[1].url.params) == {"limit": "200", "page": "p2"}


async def test_list_datasets_sends_owner_and_permission_filters(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"entries": [], "nextPage": None})
    await ds.list_datasets(limit=1000, owner_id="m1", skip_permission_check=True)
    assert dict(mock.requests[0].url.params) == {"ownerId": "m1", "skipPermissionCheck": "true", "limit": "1000"}


@pytest.mark.parametrize("limit", [0, 1001])
async def test_list_datasets_rejects_a_page_size_outside_sigmas_range(mock: Mock, limit: int) -> None:
    with pytest.raises(ToolError) as exc:
        await ds.sigma_list_datasets(limit=limit)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


async def test_get_dataset_reads_one_dataset(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json=DATASET)
    out = json.loads(await ds.get_dataset("ds1"))
    assert out["migrationToDataModel"]["dataModelId"] == "dm1"
    assert (mock.requests[0].method, mock.requests[0].url.path) == ("GET", "/v2/datasets/ds1")


async def test_get_dataset_rejects_a_blank_id(mock: Mock) -> None:
    with pytest.raises(ToolError) as exc:
        await ds.sigma_get_dataset(" ")
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


# ─── updateReferences ─────────────────────────────────────────────────────


async def test_update_references_refuses_without_confirm(mock: Mock) -> None:
    out = json.loads(await ds.sigma_update_dataset_references("ds1"))
    assert out["status"] == "confirmation_required" and out["executed"] is False
    assert mock.requests == []


async def test_update_references_queues_every_type_when_none_given(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(202, json={})
    out = json.loads(await ds.update_dataset_references("ds1", confirm=True))
    assert out == {"status": "queued", "datasetId": "ds1", "referenceTypes": None}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/datasets/ds1/updateReferences")
    assert mock.body() == {}


async def test_update_references_sends_the_selected_types(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(202, json={})
    out = json.loads(await ds.sigma_update_dataset_references("ds1", reference_types=["workbook"], confirm=True))
    assert out["referenceTypes"] == ["workbook"]
    assert mock.body() == {"referenceTypes": ["workbook"]}


async def test_update_references_rejects_an_empty_type_list(mock: Mock) -> None:
    with pytest.raises(ToolError) as exc:
        await ds.sigma_update_dataset_references("ds1", reference_types=[], confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


async def test_update_references_rejects_a_blank_id(mock: Mock) -> None:
    with pytest.raises(ToolError):
        await ds.sigma_update_dataset_references("", confirm=True)
    assert mock.requests == []


async def test_update_references_maps_an_upstream_error(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(404, json={"message": "no such dataset"})
    with pytest.raises(ToolError) as exc:
        await ds.sigma_update_dataset_references("ds1", confirm=True)
    err = _error(exc)
    assert err["type"] == "sigma_api_error" and err["status_code"] == 404


# ─── AI context ───────────────────────────────────────────────────────────

MODEL_ENTRY = {"type": "model", "context": {"instructions": "Revenue is net of refunds."}}
COLUMN_ENTRY = {"type": "column", "elementId": "e1", "columnId": "c1", "context": {"synonyms": ["sales"]}}


async def test_get_ai_context_follows_every_token_page(mock: Mock) -> None:
    pages = iter(
        [
            {"dataModelId": "dm1", "documentVersion": 7, "entries": [MODEL_ENTRY], "nextPageToken": "t2"},
            {"dataModelId": "dm1", "documentVersion": 7, "entries": [COLUMN_ENTRY]},
        ]
    )
    mock.handler = lambda req: httpx.Response(200, json=next(pages))
    out = json.loads(await ds.get_data_model_ai_context("dm1"))
    assert out["dataModelId"] == "dm1" and out["documentVersion"] == 7
    assert out["entries"] == [MODEL_ENTRY, COLUMN_ENTRY]
    assert out["nextPageToken"] is None
    assert [r.url.path for r in mock.requests] == ["/v2/dataModels/dm1/aiContext"] * 2
    assert dict(mock.requests[0].url.params) == {"pageSize": "200"}
    assert dict(mock.requests[1].url.params) == {"pageSize": "200", "pageToken": "t2"}


async def test_get_ai_context_maps_a_permission_error(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(403, json={"message": "Can view required"})
    with pytest.raises(ToolError) as exc:
        await ds.sigma_get_data_model_ai_context("dm1")
    err = _error(exc)
    assert err["type"] == "sigma_api_error" and err["status_code"] == 403


async def test_get_ai_context_rejects_a_blank_id(mock: Mock) -> None:
    with pytest.raises(ToolError):
        await ds.sigma_get_data_model_ai_context("")
    assert mock.requests == []


@pytest.mark.parametrize("tool", [ds.sigma_update_data_model_ai_context, ds.sigma_delete_data_model_ai_context])
async def test_ai_context_writes_refuse_without_confirm(mock: Mock, tool: Any) -> None:
    out = json.loads(await tool("dm1", [MODEL_ENTRY]))
    assert out["status"] == "confirmation_required" and out["executed"] is False
    assert mock.requests == []


@pytest.mark.parametrize("tool", [ds.sigma_update_data_model_ai_context, ds.sigma_delete_data_model_ai_context])
async def test_ai_context_writes_reject_an_empty_entry_list(mock: Mock, tool: Any) -> None:
    with pytest.raises(ToolError) as exc:
        await tool("dm1", [], confirm=True)
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []


@pytest.mark.parametrize("tool", [ds.sigma_update_data_model_ai_context, ds.sigma_delete_data_model_ai_context])
async def test_ai_context_writes_reject_a_blank_id(mock: Mock, tool: Any) -> None:
    with pytest.raises(ToolError):
        await tool(" ", [MODEL_ENTRY], confirm=True)
    assert mock.requests == []


async def test_update_ai_context_caps_a_call_at_100_entries(mock: Mock) -> None:
    entries = [{"type": "element", "elementId": f"e{i}", "context": {"instructions": "x"}} for i in range(101)]
    with pytest.raises(ToolError) as exc:
        await ds.sigma_update_data_model_ai_context("dm1", entries, confirm=True)
    err = _error(exc)
    assert err["type"] == "invalid_request" and "at most 100" in err["message"]
    assert mock.requests == []


async def test_update_ai_context_sends_100_entries(mock: Mock) -> None:
    entries = [{"type": "element", "elementId": f"e{i}", "context": {"instructions": "x"}} for i in range(100)]
    mock.handler = lambda req: httpx.Response(200, json={"dataModelId": "dm1", "documentVersion": 9, "entries": []})
    await ds.sigma_update_data_model_ai_context("dm1", entries, confirm=True)
    assert len(mock.body()["entries"]) == 100


async def test_update_ai_context_reports_the_published_version(mock: Mock) -> None:
    returned = [MODEL_ENTRY, COLUMN_ENTRY]
    mock.handler = lambda req: httpx.Response(
        200, json={"dataModelId": "dm1", "documentVersion": 8, "entries": returned}
    )
    out = json.loads(await ds.update_data_model_ai_context("dm1", [MODEL_ENTRY, COLUMN_ENTRY], confirm=True))
    assert out == {
        "status": "published",
        "dataModelId": "dm1",
        "publishedVersion": 8,
        "entryCount": 2,
        "entries": returned,
    }
    assert "draftsDiscarded" not in out
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("PUT", "/v2/dataModels/dm1/aiContext")
    assert mock.body() == {"entries": [MODEL_ENTRY, COLUMN_ENTRY]}


async def test_update_ai_context_passes_document_version_through(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"dataModelId": "dm1", "documentVersion": 8, "entries": []})
    await ds.sigma_update_data_model_ai_context("dm1", [MODEL_ENTRY], document_version=7, confirm=True)
    assert mock.body() == {"entries": [MODEL_ENTRY], "documentVersion": 7}


async def test_update_ai_context_tolerates_an_unexpected_body(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json=["not", "an", "object"])
    out = json.loads(await ds.sigma_update_data_model_ai_context("dm1", [MODEL_ENTRY], confirm=True))
    assert out == {
        "status": "published",
        "dataModelId": "dm1",
        "publishedVersion": None,
        "entryCount": 0,
        "entries": [],
    }


async def test_update_ai_context_maps_a_version_conflict(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(409, json={"message": "document version changed"})
    with pytest.raises(ToolError) as exc:
        await ds.sigma_update_data_model_ai_context("dm1", [MODEL_ENTRY], document_version=3, confirm=True)
    err = _error(exc)
    assert err["type"] == "sigma_api_error" and err["status_code"] == 409


async def test_delete_ai_context_reports_what_it_removed(mock: Mock) -> None:
    removed = {"type": "column", "elementId": "e1", "columnId": "c1", "context": {"synonyms": ["sales"]}}
    empty = {"type": "metric", "elementId": "e1", "metricId": "m1"}
    mock.handler = lambda req: httpx.Response(
        200, json={"dataModelId": "dm1", "documentVersion": 12, "entries": [removed, empty, "junk"]}
    )
    asked = [
        {"type": "column", "elementId": "e1", "columnId": "c1"},
        {"type": "metric", "elementId": "e1", "metricId": "m1"},
    ]
    out = json.loads(await ds.delete_data_model_ai_context("dm1", asked, confirm=True))
    assert out == {
        "status": "published",
        "dataModelId": "dm1",
        "documentVersion": 12,
        "removedCount": 1,
        "removed": [removed],
        "withoutContext": [empty],
    }
    assert "draftsDiscarded" not in out
    req = mock.requests[0]
    assert (req.method, req.url.raw_path) == ("POST", b"/v2/dataModels/dm1/aiContext:delete")
    assert mock.body() == {"entries": asked}


async def test_delete_ai_context_with_nothing_to_remove_reports_unchanged(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(
        200, json={"dataModelId": "dm1", "documentVersion": 5, "entries": [{"type": "model"}]}
    )
    out = json.loads(
        await ds.sigma_delete_data_model_ai_context("dm1", [{"type": "model"}], document_version=5, confirm=True)
    )
    assert out["status"] == "unchanged"
    assert out["removedCount"] == 0 and out["removed"] == []
    assert out["withoutContext"] == [{"type": "model"}]
    assert mock.body() == {"entries": [{"type": "model"}], "documentVersion": 5}


async def test_delete_ai_context_caps_a_call_at_100_entries(mock: Mock) -> None:
    entries = [{"type": "element", "elementId": f"e{i}"} for i in range(101)]
    with pytest.raises(ToolError) as exc:
        await ds.sigma_delete_data_model_ai_context("dm1", entries, confirm=True)
    err = _error(exc)
    assert err["type"] == "invalid_request" and "at most 100" in err["message"]
    assert mock.requests == []


async def test_delete_ai_context_sends_100_entries(mock: Mock) -> None:
    entries = [{"type": "element", "elementId": f"e{i}"} for i in range(100)]
    mock.handler = lambda req: httpx.Response(200, json={"dataModelId": "dm1", "documentVersion": 2, "entries": None})
    out = json.loads(await ds.sigma_delete_data_model_ai_context("dm1", entries, confirm=True))
    assert len(mock.body()["entries"]) == 100
    assert out["status"] == "unchanged" and out["withoutContext"] == []


async def test_delete_ai_context_maps_an_upstream_error(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(400, json={"message": "invalid entry"})
    with pytest.raises(ToolError) as exc:
        await ds.sigma_delete_data_model_ai_context("dm1", [{"type": "model"}], confirm=True)
    err = _error(exc)
    assert err["type"] == "sigma_api_error" and err["status_code"] == 400


# ─── /v2/templates swaps ──────────────────────────────────────────────────

MAPPING = [{"fromId": "c1", "toId": "c2", "swapTables": True}]


async def test_swap_template_connections_posts_the_documented_body(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"unswappedSources": [], "unswappedConnections": ["c9"]})
    out = json.loads(await el.swap_template_connections("t1", MAPPING, copy_input_table_data=True))
    assert out == {"unswappedSources": [], "unswappedConnections": ["c9"]}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/templates/t1/swapConnections")
    assert mock.body() == {"connectionMapping": MAPPING, "copyInputTableData": True}


async def test_swap_template_connections_omits_copy_flag_when_unset(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(200, json={"unswappedSources": [], "unswappedConnections": []})
    await el.sigma_swap_template_connections("t1", MAPPING)
    assert mock.body() == {"connectionMapping": MAPPING}


async def test_swap_template_source_elements_posts_the_documented_body(mock: Mock) -> None:
    mapping = [
        {
            "from": {"type": "dataset", "datasetId": "ds1"},
            "to": {"type": "data-model", "dataModelId": "dm1", "elementId": "e1"},
        }
    ]
    mock.handler = lambda req: httpx.Response(200, json={"unswappedSources": []})
    out = json.loads(await el.swap_template_source_elements("t1", mapping))
    assert out == {"unswappedSources": []}
    req = mock.requests[0]
    assert (req.method, req.url.path) == ("POST", "/v2/templates/t1/swapSourceElements")
    assert mock.body() == {"sourceMapping": mapping}


async def test_swap_template_maps_an_upstream_error(mock: Mock) -> None:
    mock.handler = lambda req: httpx.Response(404, json={"message": "no template"})
    with pytest.raises(ToolError) as exc:
        await el.sigma_swap_template_source_elements("t1", [{"from": {}, "to": {}}])
    assert _error(exc)["status_code"] == 404


@pytest.mark.parametrize(
    "call",
    [
        lambda: el.sigma_swap_template_connections("a/b", MAPPING),
        lambda: el.sigma_swap_template_source_elements("a?b", []),
        lambda: ds.sigma_get_dataset("a#b"),
    ],
)
async def test_path_ids_with_separators_are_refused(mock: Mock, call: Callable[[], Any]) -> None:
    with pytest.raises(ToolError) as exc:
        await call()
    assert _error(exc)["type"] == "invalid_request"
    assert mock.requests == []
