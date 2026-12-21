"""Elements domain sub-server for Sigma MCP."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import unquote, urlparse

from fastmcp import FastMCP

from sigma_mcp.client import DOCS_ALLOWED_HOSTS, SSRFSafeAsyncTransport, validate_outbound_url
from sigma_mcp.tools.common import (
    ANNOTATION_DESTRUCTIVE,
    ANNOTATION_READ_ONLY,
    ANNOTATION_WRITE_SAFE,
    _batch_outcome,
    _confirm_required,
    _invalid_request,
    _item_error,
    _require_body_fields,
    _require_ids,
    _tool_failure,
    sigma_tool,
)
from sigma_mcp.tools.common import (
    resolve_client as get_client,
)

elements_server = FastMCP(
    "sigma-elements",
    instructions="Workbook pages, elements, queries, columns, controls, materializations, and documentation.",
)


@elements_server.tool(
    name="list_workbook_page_elements", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"}
)
@sigma_tool
async def sigma_list_workbook_page_elements(workbook_id: str, page_id: str) -> str:
    """List elements on a specific page of a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_page_elements(workbook_id, page_id), indent=2)


list_workbook_page_elements = sigma_list_workbook_page_elements


@elements_server.tool(name="list_workbook_elements", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_workbook_elements(workbook_id: str) -> str:
    """List all elements (tables, charts, controls, etc.) in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_elements(workbook_id), indent=2)


list_workbook_elements = sigma_list_workbook_elements


@elements_server.tool(name="list_workbook_columns", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_workbook_columns(workbook_id: str) -> str:
    """List all columns across all elements in a workbook, including formulas and types.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_columns(workbook_id), indent=2)


list_workbook_columns = sigma_list_workbook_columns


@elements_server.tool(name="list_workbook_queries", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_workbook_queries(workbook_id: str) -> str:
    """List generated SQL queries for all elements in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_queries(workbook_id), indent=2)


list_workbook_queries = sigma_list_workbook_queries


@elements_server.tool(name="list_workbook_controls", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_workbook_controls(workbook_id: str) -> str:
    """List control elements (filters, parameters) in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_controls(workbook_id), indent=2)


list_workbook_controls = sigma_list_workbook_controls


@elements_server.tool(name="list_workbook_sources", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_workbook_sources(workbook_id: str) -> str:
    """List data sources used by a workbook."""
    return json.dumps(await (await get_client()).list_workbook_sources(workbook_id), indent=2)


list_workbook_sources = sigma_list_workbook_sources


@elements_server.tool(
    name="swap_workbook_connections", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_swap_workbook_connections(
    workbook_id: str,
    connection_mapping: list[dict[str, Any]],
    copy_input_table_data: bool | None = None,
) -> str:
    """Swap workbook connections (Beta).

    OpenAPI: POST /v2/workbooks/{workbookId}/swapConnections (workbooks_swapWorkbookConnections).
    Spec: https://help.sigmacomputing.com/openapi/sigma-rest-api.json
    ``connection_mapping`` items require ``fromId`` and ``toId``; optional ``swapTables`` and ``paths``.
    """
    body: dict[str, Any] = {"connectionMapping": connection_mapping}
    if copy_input_table_data is not None:
        body["copyInputTableData"] = copy_input_table_data
    return json.dumps(await (await get_client()).swap_workbook_connections(workbook_id, body), indent=2)


swap_workbook_connections = sigma_swap_workbook_connections


@elements_server.tool(
    name="swap_workbook_source_elements", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_swap_workbook_source_elements(
    workbook_id: str,
    source_mapping: list[dict[str, Any]],
) -> str:
    """Swap workbook source elements (Beta).

    OpenAPI: POST /v2/workbooks/{workbookId}/swapSourceElements (workbooks_swapWorkbookSourceElements).
    Spec: https://help.sigmacomputing.com/openapi/sigma-rest-api.json
    ``source_mapping`` items require ``from`` and ``to``; optional ``metricMapping`` and ``columnMapping``.
    """
    body: dict[str, Any] = {"sourceMapping": source_mapping}
    return json.dumps(await (await get_client()).swap_workbook_source_elements(workbook_id, body), indent=2)


swap_workbook_source_elements = sigma_swap_workbook_source_elements


@elements_server.tool(
    name="swap_template_connections", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_swap_template_connections(
    template_id: str,
    connection_mapping: list[dict[str, Any]],
    copy_input_table_data: bool | None = None,
) -> str:
    """Swap template connections (Beta).

    OpenAPI: POST /v2/templates/{templateId}/swapConnections (swapTemplateConnections).
    ``connection_mapping`` items require ``fromId`` and ``toId``; optional ``swapTables`` and ``paths``
    (``fromPath``/``toPath`` lists). Custom SQL elements and input tables follow the connection mapping.
    ``copy_input_table_data`` copies input table rows onto the new connection. Returns Sigma's
    ``unswappedSources`` and ``unswappedConnections``.
    """
    body: dict[str, Any] = {"connectionMapping": connection_mapping}
    if copy_input_table_data is not None:
        body["copyInputTableData"] = copy_input_table_data
    return json.dumps(await (await get_client()).swap_template_connections(template_id, body), indent=2)


swap_template_connections = sigma_swap_template_connections


@elements_server.tool(
    name="swap_template_source_elements", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_swap_template_source_elements(
    template_id: str,
    source_mapping: list[dict[str, Any]],
) -> str:
    """Swap template source elements (Beta).

    OpenAPI: POST /v2/templates/{templateId}/swapSourceElements (swapTemplateSourceElements).
    ``source_mapping`` items require ``from`` and ``to`` (table, data-model, custom-sql, or the
    deprecated dataset source); optional ``metricMapping`` and ``columnMapping``. Returns Sigma's
    ``unswappedSources`` (the ``from`` of each source that could not be swapped).
    """
    body: dict[str, Any] = {"sourceMapping": source_mapping}
    return json.dumps(await (await get_client()).swap_template_source_elements(template_id, body), indent=2)


swap_template_source_elements = sigma_swap_template_source_elements


@elements_server.tool(name="get_element_query", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_get_element_query(workbook_id: str, element_id: str) -> str:
    """Get the generated SQL query for a specific element in a workbook."""
    return json.dumps(await (await get_client()).get_element_query(workbook_id, element_id), indent=2)


get_element_query = sigma_get_element_query


@elements_server.tool(name="get_element_columns", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_get_element_columns(workbook_id: str, element_id: str) -> str:
    """List columns for a specific element in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_element_columns(workbook_id, element_id), indent=2)


get_element_columns = sigma_get_element_columns


@elements_server.tool(name="materialize_element", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"})
@sigma_tool
async def sigma_materialize_element(workbook_id: str, element_id: str) -> str:
    """Trigger materialization for a workbook. Pass elementId in body if needed."""
    return json.dumps(await (await get_client()).materialize_workbook(workbook_id, {"elementId": element_id}), indent=2)


materialize_element = sigma_materialize_element


@elements_server.tool(name="get_materialization_job", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_get_materialization_job(workbook_id: str, job_id: str) -> str:
    """Check status of a materialization job."""
    return json.dumps(await (await get_client()).get_materialization_job(workbook_id, job_id), indent=2)


get_materialization_job = sigma_get_materialization_job


@elements_server.tool(
    name="list_materialization_schedules", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"}
)
@sigma_tool
async def sigma_list_materialization_schedules(workbook_id: str) -> str:
    """List every materialization schedule for a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_materialization_schedules(workbook_id), indent=2)


list_materialization_schedules = sigma_list_materialization_schedules


@elements_server.tool(name="swap_template_sources", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"})
@sigma_tool
async def sigma_swap_template_sources(
    template_id: str,
    connection_mapping: list[dict[str, Any]] | None = None,
    source_mapping: list[dict[str, Any]] | None = None,
) -> str:
    """Swap data sources on a template. Use connectionMapping for connection-level swaps, sourceMapping for table-level swaps."""
    body: dict[str, Any] = {}
    if connection_mapping:
        body["connectionMapping"] = connection_mapping
    if source_mapping:
        body["sourceMapping"] = source_mapping
    return json.dumps(await (await get_client()).swap_template_sources(template_id, body), indent=2)


swap_template_sources = sigma_swap_template_sources


@elements_server.tool(
    name="list_source_swap_policies", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"}
)
@sigma_tool
async def sigma_list_source_swap_policies() -> str:
    """List all source swap policies (rules for automatic source swapping on deployment).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_source_swap_policies(), indent=2)


list_source_swap_policies = sigma_list_source_swap_policies


@elements_server.tool(name="get_source_swap_policy", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_get_source_swap_policy(policy_id: str) -> str:
    """Get a source swap policy."""
    return json.dumps(await (await get_client()).get_source_swap_policy(policy_id), indent=2)


get_source_swap_policy = sigma_get_source_swap_policy


@elements_server.tool(
    name="create_source_swap_policy", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_create_source_swap_policy(body: dict[str, Any]) -> str:
    """Create a source swap policy for automated deployments."""
    return json.dumps(await (await get_client()).create_source_swap_policy(body), indent=2)


create_source_swap_policy = sigma_create_source_swap_policy


@elements_server.tool(name="materialize_and_wait", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"})
@sigma_tool
async def sigma_materialize_and_wait(workbook_id: str, element_id: str, timeout_seconds: int = 300) -> str:
    """Trigger materialization and poll until complete or timeout."""
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    if not element_id or not element_id.strip():
        _invalid_request("element_id is required")
    from sigma_mcp import server as _srv

    c = await _srv.get_client()
    job = await c.materialize_workbook(workbook_id, {"elementId": element_id})
    job_id = job.get("materializationId") or job.get("jobId") or job.get("id") if isinstance(job, dict) else None
    if not job_id:
        _tool_failure("upstream_response", "Could not extract job ID from the materialization response")

    deadline = _srv.time.time() + timeout_seconds
    status: Any = None
    while _srv.time.time() < deadline:
        status = await c.get_materialization_job(workbook_id, job_id)
        state = (status.get("status", "") if isinstance(status, dict) else "").lower()
        if state in ("completed", "complete", "done"):
            return json.dumps({"status": "completed", "job": status}, indent=2)
        if state in ("failed", "error", "cancelled"):
            return json.dumps({"status": state, "job": status}, indent=2)
        await _srv.asyncio.sleep(5)

    return json.dumps({"status": "timeout", "last_check": status}, indent=2)


materialize_and_wait = sigma_materialize_and_wait


@elements_server.tool(name="list_all_input_tables", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_all_input_tables() -> str:
    """Scan all workbooks to find input-table elements.

    Returns a list of input tables with their workbook, page, and element context.
    Errors on individual workbooks/pages are collected rather than silently swallowed.
    """
    c = await get_client()
    all_workbooks = await c.list_all_workbooks()

    input_tables: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    # main's top-level ``errors``: one entry per failed stage (pages or a page's elements), with the
    # redacted message string; each entry also carries the error object as ``error_detail``.
    stage_errors: list[dict[str, Any]] = []
    sem = asyncio.Semaphore(5)

    async def scan_workbook(index: int, wb: dict[str, Any]) -> None:
        wb_id = wb.get("workbookId", "")
        wb_name = wb.get("name", "")
        async with sem:
            try:
                pages_data = await c.list_workbook_pages(wb_id)
                pages = pages_data.get("entries", []) if isinstance(pages_data, dict) else []
            except Exception as e:
                item_err = {**_item_error(e, index=index), "stage": "pages"}
                errors.append(
                    {
                        "id": wb_id,
                        "workbookId": wb_id,
                        "workbookName": wb_name,
                        "stage": "pages",
                        "status": "failed",
                        "error": item_err,
                    }
                )
                stage_errors.append(
                    {
                        "workbookId": wb_id,
                        "workbookName": wb_name,
                        "stage": "pages",
                        "error": item_err["message"],
                        "error_detail": item_err,
                    }
                )
                return

            wb_tables: list[dict[str, Any]] = []
            page_errors: list[dict[str, Any]] = []
            for page_index, page in enumerate(pages):
                page_id = page.get("pageId", "")
                page_name = page.get("name", "")
                try:
                    elements_data = await c.list_workbook_page_elements(wb_id, page_id)
                    elements = elements_data.get("entries", []) if isinstance(elements_data, dict) else []
                except Exception as e:
                    page_err = _item_error(e, index=page_index)
                    page_errors.append(
                        {
                            "id": page_id,
                            "workbookId": wb_id,
                            "pageId": page_id,
                            "stage": "elements",
                            "status": "failed",
                            "error": page_err,
                        }
                    )
                    stage_errors.append(
                        {
                            "workbookId": wb_id,
                            "pageId": page_id,
                            "stage": "elements",
                            "error": page_err["message"],
                            "error_detail": page_err,
                        }
                    )
                    continue

                for el in elements:
                    if el.get("type") == "input-table":
                        wb_tables.append(
                            {
                                "workbookId": wb_id,
                                "workbookName": wb_name,
                                "pageId": page_id,
                                "pageName": page_name,
                                "elementId": el.get("elementId", ""),
                                "elementName": el.get("name", ""),
                            }
                        )

            if pages and len(page_errors) == len(pages):
                errors.append(
                    {
                        "id": wb_id,
                        "workbookId": wb_id,
                        "workbookName": wb_name,
                        "stage": "elements",
                        "status": "failed",
                        "error": {
                            "type": "batch_failed",
                            "message": f"All {len(pages)} page element fetches failed.",
                            "stage": "elements",
                            "pages": page_errors,
                        },
                    }
                )
                return
            input_tables.extend(wb_tables)
            results.append(
                {
                    "id": wb_id,
                    "workbookId": wb_id,
                    "workbookName": wb_name,
                    "status": "scanned",
                    "result": {"name": wb_name, "input_table_count": len(wb_tables), "page_errors": page_errors},
                }
            )

    await asyncio.gather(*[scan_workbook(i, wb) for i, wb in enumerate(all_workbooks)])

    return _batch_outcome(
        "workbook scans",
        "scanned",
        results,
        errors,
        extra={
            "total_input_tables": len(input_tables),
            "input_tables": input_tables,
            "workbooks_scanned": len(all_workbooks),
            # main's errors list stays; failed workbooks are counted in failed_count.
            "errors": stage_errors,
        },
    )


list_all_input_tables = sigma_list_all_input_tables


@elements_server.tool(name="formula_pitfalls", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_formula_pitfalls() -> str:
    """Return a curated reference of common Sigma formula pitfalls — column reference syntax, type requirements, NULL handling, aggregate vs row-level context, date function argument order, and metrics vs calculated columns. Use this before writing any Sigma formula expression."""
    import importlib.resources

    ref = importlib.resources.files("sigma_mcp").joinpath("reference/formulas.md")
    # Wrapped in JSON to preserve the server-wide contract that every tool
    # returns parseable JSON on both success and failure.
    return json.dumps({"format": "markdown", "content": ref.read_text(encoding="utf-8")}, indent=2)


formula_pitfalls = sigma_formula_pitfalls


@elements_server.tool(name="search_docs", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_search_docs(query: str) -> str:
    """Search Sigma Computing documentation using AI-powered semantic search. Returns relevant doc passages with source URLs. Use this to answer questions about Sigma features, configuration, formulas, administration, embedding, and best practices.

    read_only_hint: True
    """
    import httpx

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "searchDocs", "arguments": {"query": query}},
    }
    url = validate_outbound_url(
        "https://help.sigmacomputing.com/_mcp/server",
        allowed_hosts=DOCS_ALLOWED_HOSTS,
    )
    async with httpx.AsyncClient(
        timeout=30.0,
        follow_redirects=False,
        transport=SSRFSafeAsyncTransport(),
    ) as http:
        resp = await http.post(
            url,
            json=payload,
            headers={"Accept": "application/json, text/event-stream"},
        )
    if resp.status_code != 200:
        _tool_failure("docs_search_failed", f"Docs search returned HTTP {resp.status_code}", status=resp.status_code)
    # Fern MCP returns SSE; parse the data line
    text = resp.text
    for line in text.splitlines():
        if line.startswith("data: "):
            data = json.loads(line[6:])
            result = data.get("result", {})
            content_list = result.get("content", [])
            if content_list:
                return json.dumps({"format": "markdown", "content": content_list[0].get("text", "")}, indent=2)
    _tool_failure("docs_search_empty", "No results found")


search_docs = sigma_search_docs


@elements_server.tool(name="get_doc_page", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_get_doc_page(page_slug: str) -> str:
    """Fetch a specific Sigma documentation page as clean Markdown. Pass the page slug (e.g. 'create-a-workbook') or a section path (e.g. 'docs/create-a-workbook'). Returns the full page content.

    read_only_hint: True
    """
    import httpx

    slug_error: str | None = None
    try:
        url = _doc_page_url(page_slug)
    except ValueError as exc:
        slug_error = str(exc)
    if slug_error is not None:
        _invalid_request(slug_error)
    async with httpx.AsyncClient(
        timeout=30.0,
        follow_redirects=False,
        transport=SSRFSafeAsyncTransport(),
    ) as http:
        resp = await http.get(url)
    if resp.status_code != 200:
        _tool_failure(
            "page_not_found",
            f"Documentation page fetch returned HTTP {resp.status_code}",
            slug=page_slug,
            status=resp.status_code,
        )
    return json.dumps({"format": "markdown", "content": resp.text}, indent=2)


def _doc_page_url(page_slug: str) -> str:
    """Build a docs Markdown URL pinned to help.sigmacomputing.com.

    Absolute URLs are accepted only for that host. Redirects are not followed
    by the caller; this function only returns a validated https URL.
    """
    raw = page_slug.strip()
    if not raw or any(ch.isspace() for ch in raw) or "\\" in raw:
        raise ValueError("Invalid documentation page slug.")
    if "://" in raw or raw.startswith("//"):
        parsed = urlparse(raw if "://" in raw else f"https:{raw}")
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme.lower() != "https" or host != "help.sigmacomputing.com":
            raise ValueError("Documentation fetches are limited to https://help.sigmacomputing.com.")
        raw = parsed.path
    slug = unquote(raw.strip("/"))
    if slug.endswith(".md"):
        slug = slug[:-3]
    if not slug.startswith("docs/"):
        slug = f"docs/{slug}"
    if any(part == ".." for part in slug.split("/")):
        raise ValueError("Invalid documentation page slug.")
    url = "https://help.sigmacomputing.com/" + slug.strip("/") + ".md"
    return validate_outbound_url(url, allowed_hosts=DOCS_ALLOWED_HOSTS)


get_doc_page = sigma_get_doc_page


# Tools for client methods that had none (API coverage audit, 2026-10-20).


@elements_server.tool(name="list_element_lineage", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_list_element_lineage(workbook_id: str, element_id: str) -> str:
    """List the lineage (upstream sources and dependencies) of one workbook element."""
    _require_ids(workbook_id=workbook_id, element_id=element_id)
    return json.dumps(await (await get_client()).list_element_lineage(workbook_id, element_id), indent=2)


list_element_lineage = sigma_list_element_lineage


@elements_server.tool(
    name="update_source_swap_policy", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_update_source_swap_policy(policy_id: str, body: dict[str, Any]) -> str:
    """Update a source swap policy (Beta).

    body may set type, name, fromConnectionId and swaps.
    """
    _require_ids(policy_id=policy_id)
    return json.dumps(await (await get_client()).update_source_swap_policy(policy_id, body), indent=2)


update_source_swap_policy = sigma_update_source_swap_policy


@elements_server.tool(
    name="delete_source_swap_policy", annotations=ANNOTATION_DESTRUCTIVE, tags={"elements", "destructive"}
)
@sigma_tool
async def sigma_delete_source_swap_policy(policy_id: str, confirm: bool = False) -> str:
    """Delete a source swap policy (Beta). Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(policy_id=policy_id)
    code = await (await get_client()).delete_source_swap_policy(policy_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_source_swap_policy = sigma_delete_source_swap_policy


def _paged(data: Any) -> str:
    return json.dumps(data, indent=2)


@elements_server.tool(
    name="create_materialization_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_create_materialization_schedule(workbook_id: str, element_id: str, body: dict[str, Any]) -> str:
    """Beta: Sigma marks this a beta feature. Requires Schedule materializations.

    Create a materialization schedule for a workbook element. body requires schedule.
    """
    _require_ids(workbook_id=workbook_id, element_id=element_id)
    _require_body_fields(body, "schedule")
    return _paged(await (await get_client()).create_materialization_schedule(workbook_id, element_id, body))


create_materialization_schedule = sigma_create_materialization_schedule


@elements_server.tool(
    name="update_materialization_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"elements", "mutation"}
)
@sigma_tool
async def sigma_update_materialization_schedule(workbook_id: str, element_id: str, body: dict[str, Any]) -> str:
    """Beta: Sigma marks this a beta feature. Requires Schedule materializations.

    Update a materialization schedule for a workbook element. body requires schedule.
    """
    _require_ids(workbook_id=workbook_id, element_id=element_id)
    _require_body_fields(body, "schedule")
    return _paged(await (await get_client()).update_materialization_schedule(workbook_id, element_id, body))


update_materialization_schedule = sigma_update_materialization_schedule


@elements_server.tool(
    name="delete_materialization_schedule", annotations=ANNOTATION_DESTRUCTIVE, tags={"elements", "destructive"}
)
@sigma_tool
async def sigma_delete_materialization_schedule(workbook_id: str, element_id: str, confirm: bool = False) -> str:
    """Beta: Sigma marks this a beta feature. Requires Schedule materializations.

    Delete a materialization schedule for a workbook element. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, element_id=element_id)
    code = await (await get_client()).delete_materialization_schedule(workbook_id, element_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_materialization_schedule = sigma_delete_materialization_schedule

_SEARCH_DOCUMENT_TYPES = frozenset({"workbook", "data-model", "data-model-element", "table"})
_DESCRIBE_DOCUMENT_TYPES = frozenset({"data-model", "workbook"})
_DESCRIBE_ELEMENT_TYPES = frozenset({"table", "data-model-element", "workbook-element"})
_QUERY_TYPES = frozenset({"data-model", "workbook"})


def _require_choice(name: str, value: str, allowed: frozenset[str]) -> str:
    """Return *value* when it is one of *allowed*; otherwise fail with ``invalid_request``."""
    if not isinstance(value, str) or value not in allowed:
        _invalid_request(f"{name} must be one of: {', '.join(sorted(allowed))}")
    return value


def _optional_id(name: str, value: str | None) -> str | None:
    """Return *value*, or ``None`` when the caller omitted it."""
    if value is None:
        return None
    _require_ids(**{name: value})
    return value


@elements_server.tool(name="search_documents", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_search_documents(
    query: str,
    page_size: int | None = None,
    document_type: str | list[str] | None = None,
    owner_id: str | None = None,
    connection_id: str | None = None,
) -> str:
    """Search documents (Beta).

    OpenAPI: GET /v2/search (search_documents). Searches workbooks, data models, data model
    elements, and tables by text. Returns at most 20 results, with no pagination. ``query`` is
    required and may be up to 500 characters. ``page_size`` is 1 to 20 (Sigma defaults to 10).
    ``document_type`` is one type or a list of ``workbook``, ``data-model``, ``data-model-element``,
    and ``table``. ``owner_id`` and ``connection_id`` are sent as ``filters[ownerId]`` and
    ``filters[connectionId]``. Use a result ID with ``elements_describe_document`` or
    ``elements_describe_element``.
    """
    if not isinstance(query, str) or not query.strip():
        _invalid_request("query is required")
    if len(query) > 500:
        _invalid_request("query must be at most 500 characters")
    if page_size is not None and (
        not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 20
    ):
        _invalid_request("page_size must be an integer from 1 to 20")
    types: str | list[str] | None = None
    if document_type is not None:
        if isinstance(document_type, str):
            types = _require_choice("document_type", document_type, _SEARCH_DOCUMENT_TYPES)
        elif isinstance(document_type, list) and document_type:
            types = [_require_choice("document_type", item, _SEARCH_DOCUMENT_TYPES) for item in document_type]
        else:
            _invalid_request("document_type must be a document type or a non-empty list of document types")
    owner = _optional_id("owner_id", owner_id)
    connection = _optional_id("connection_id", connection_id)
    result = await (await get_client()).search_documents(
        query=query,
        page_size=page_size,
        document_type=types,
        owner_id=owner,
        connection_id=connection,
    )
    return json.dumps(result, indent=2)


search_documents = sigma_search_documents


@elements_server.tool(name="describe_document", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_describe_document(
    type: str,
    data_model_id: str | None = None,
    workbook_id: str | None = None,
) -> str:
    """List the elements of a workbook or data model (Beta).

    OpenAPI: POST /v2/describe/document (describe_document). Read-only: the POST lists queryable
    elements and a document URL. ``type`` is ``data-model`` (requires ``data_model_id``) or
    ``workbook`` (requires ``workbook_id``). Pass an ``elementId`` from the response to
    ``elements_describe_element`` or use it as the table name in ``elements_query``.
    """
    kind = _require_choice("type", type, _DESCRIBE_DOCUMENT_TYPES)
    body: dict[str, Any] = {"type": kind}
    if kind == "data-model":
        _require_ids(data_model_id=data_model_id or "")
        if workbook_id is not None:
            _invalid_request("workbook_id is only valid when type is workbook")
        body["dataModelId"] = data_model_id
    else:
        _require_ids(workbook_id=workbook_id or "")
        if data_model_id is not None:
            _invalid_request("data_model_id is only valid when type is data-model")
        body["workbookId"] = workbook_id
    return json.dumps(await (await get_client()).describe_document(body), indent=2)


describe_document = sigma_describe_document


@elements_server.tool(name="describe_element", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_describe_element(
    type: str,
    table_id: str | None = None,
    data_model_id: str | None = None,
    workbook_id: str | None = None,
    element_id: str | None = None,
    include_filters_and_controls: bool | None = None,
) -> str:
    """Describe an element or warehouse table (Beta).

    OpenAPI: POST /v2/describe/element (describe_element). Read-only: the POST returns columns
    and metrics. ``type`` is ``table`` (requires ``table_id``), ``data-model-element`` (requires
    ``data_model_id`` and ``element_id``), or ``workbook-element`` (requires ``workbook_id`` and
    ``element_id``). Set ``include_filters_and_controls`` to true on a workbook-element request
    to also get filters and controls for ``elements_query`` overrides.
    """
    kind = _require_choice("type", type, _DESCRIBE_ELEMENT_TYPES)
    body: dict[str, Any] = {"type": kind}
    if kind == "table":
        _require_ids(table_id=table_id or "")
        if data_model_id is not None or workbook_id is not None or element_id is not None:
            _invalid_request("table requests take table_id only")
        if include_filters_and_controls is not None:
            _invalid_request("include_filters_and_controls is only valid when type is workbook-element")
        body["tableId"] = table_id
    elif kind == "data-model-element":
        _require_ids(data_model_id=data_model_id or "", element_id=element_id or "")
        if table_id is not None or workbook_id is not None:
            _invalid_request("data-model-element requests take data_model_id and element_id only")
        if include_filters_and_controls is not None:
            _invalid_request("include_filters_and_controls is only valid when type is workbook-element")
        body["dataModelId"] = data_model_id
        body["elementId"] = element_id
    else:
        _require_ids(workbook_id=workbook_id or "", element_id=element_id or "")
        if table_id is not None or data_model_id is not None:
            _invalid_request("workbook-element requests take workbook_id and element_id only")
        body["workbookId"] = workbook_id
        body["elementId"] = element_id
        if include_filters_and_controls is not None:
            body["includeFiltersAndControls"] = include_filters_and_controls
    return json.dumps(await (await get_client()).describe_element(body), indent=2)


describe_element = sigma_describe_element


@elements_server.tool(name="query", annotations=ANNOTATION_READ_ONLY, tags={"elements", "read_only"})
@sigma_tool
async def sigma_query(
    type: str,
    query: str,
    data_model_id: str | None = None,
    workbook_id: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> str:
    """Query a data model or workbook with SQL (Beta).

    OpenAPI: POST /v2/query (query). Read-only: the POST runs SQL and returns rows; the workbook
    is not changed. Requires the **Query data with the Sigma REST API** permission. ``type`` is
    ``data-model`` (requires ``data_model_id``) or ``workbook`` (requires ``workbook_id``).
    Reference each table by its element ID and each column by its column ID, in double quotes.
    ``overrides`` is accepted only for workbook queries and may list at most 50 filters and 50
    controls. Get IDs from ``elements_describe_document`` and ``elements_describe_element``.
    """
    kind = _require_choice("type", type, _QUERY_TYPES)
    if not isinstance(query, str) or not query.strip():
        _invalid_request("query is required")
    body: dict[str, Any] = {"type": kind, "query": query}
    if kind == "data-model":
        _require_ids(data_model_id=data_model_id or "")
        if workbook_id is not None:
            _invalid_request("workbook_id is only valid when type is workbook")
        if overrides is not None:
            _invalid_request("overrides is only valid when type is workbook")
        body["dataModelId"] = data_model_id
    else:
        _require_ids(workbook_id=workbook_id or "")
        if data_model_id is not None:
            _invalid_request("data_model_id is only valid when type is data-model")
        body["workbookId"] = workbook_id
        if overrides is not None:
            if not isinstance(overrides, dict):
                _invalid_request("overrides must be an object")
            filters = overrides.get("filters")
            controls = overrides.get("controls")
            if filters is not None and (not isinstance(filters, list) or len(filters) > 50):
                _invalid_request("overrides.filters must be a list of at most 50 items")
            if controls is not None and (not isinstance(controls, list) or len(controls) > 50):
                _invalid_request("overrides.controls must be a list of at most 50 items")
            body["overrides"] = overrides
    return json.dumps(await (await get_client()).query(body), indent=2)


query = sigma_query
