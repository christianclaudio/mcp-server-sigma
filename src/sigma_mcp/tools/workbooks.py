"""Workbooks domain sub-server for Sigma MCP."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastmcp import FastMCP

from sigma_mcp.client import _path_id
from sigma_mcp.tools.common import (
    ANNOTATION_DESTRUCTIVE,
    ANNOTATION_IDEMPOTENT,
    ANNOTATION_READ_ONLY,
    ANNOTATION_WRITE_SAFE,
    _batch_outcome,
    _confirm_required,
    _invalid_request,
    _item_error,
    _member_id_for_email,
    _require_body_fields,
    _require_email,
    _require_ids,
    _summarize_list,
    _tool_failure,
    sigma_tool,
)
from sigma_mcp.tools.common import (
    resolve_client as get_client,
)

workbooks_server = FastMCP(
    "sigma-workbooks", instructions="Workbooks, templates, reports, embeds, exports, bookmarks, and schedules."
)


@workbooks_server.tool(name="list_workbooks", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbooks(limit: int = 200, summary_only: bool = False) -> str:
    """List all workbooks in the organization. Pass summary_only=True for concise token-efficient response.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read. ``limit`` is the page size.
    """
    data = await (await get_client()).list_workbooks(limit)
    if summary_only:
        data = _summarize_list(data, ["workbookId", "name", "folderId", "ownerId"])
    return json.dumps(data, indent=2)


list_workbooks = sigma_list_workbooks


@workbooks_server.tool(name="get_workbook", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_get_workbook(workbook_id: str, include_contents: bool | None = None) -> str:
    """Get workbook metadata.

    include_contents: Whether to include the workbook's code representation (`contents`, `documentVersion`) in the response. Defaults to `false`.
    """
    return json.dumps(await (await get_client()).get_workbook(workbook_id, include_contents), indent=2)


get_workbook = sigma_get_workbook


@workbooks_server.tool(name="create_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_create_workbook(name: str, folder_id: str, description: str = "") -> str:
    """Create an empty workbook in a folder."""
    return json.dumps(await (await get_client()).create_workbook(name, folder_id, description), indent=2)


create_workbook = sigma_create_workbook


@workbooks_server.tool(name="duplicate_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_duplicate_workbook(
    workbook_id: str,
    name: str,
    destination_folder_id: str = "",
) -> str:
    """Duplicate an existing workbook.

    workbook_id: ID of the workbook to clone.
    name: Name for the new cloned workbook (required by the API).
    destination_folder_id: ID of the destination folder. If omitted, clones into the same folder as the original.
    """
    if not name or not name.strip():
        _invalid_request("name is required by the Sigma copy API")
    if not destination_folder_id or not destination_folder_id.strip():
        # Auto-discover: use the current user's home folder
        client = await get_client()
        me = await client.get_current_user()
        me_dict = me if isinstance(me, dict) else {}
        member = await client.get_member(me_dict.get("userId", ""))
        member_dict = member if isinstance(member, dict) else {}
        destination_folder_id = str(member_dict.get("homeFolderId", ""))
        if not destination_folder_id:
            _invalid_request("Could not determine home folder; provide destination_folder_id explicitly")
    body: dict[str, Any] = {"name": name, "destinationFolderId": destination_folder_id}
    return json.dumps(await (await get_client()).duplicate_workbook(workbook_id, body), indent=2)


duplicate_workbook = sigma_duplicate_workbook


@workbooks_server.tool(name="list_workbook_pages", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbook_pages(workbook_id: str) -> str:
    """List pages in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_pages(workbook_id), indent=2)


list_workbook_pages = sigma_list_workbook_pages


@workbooks_server.tool(name="list_workbook_lineage", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbook_lineage(workbook_id: str) -> str:
    """List data lineage for a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_lineage(workbook_id), indent=2)


list_workbook_lineage = sigma_list_workbook_lineage


@workbooks_server.tool(
    name="get_workbook_version_history", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_get_workbook_version_history(workbook_id: str) -> str:
    """Get version history for a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_workbook_version_history(workbook_id), indent=2)


get_workbook_version_history = sigma_get_workbook_version_history


@workbooks_server.tool(
    name="restore_workbook_version", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_restore_workbook_version(workbook_id: str, version: int) -> str:
    """Restore a workbook to a previous version."""
    return json.dumps(await (await get_client()).restore_workbook_version(workbook_id, version), indent=2)


restore_workbook_version = sigma_restore_workbook_version


@workbooks_server.tool(
    name="convert_workbook_to_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_convert_workbook_to_report(
    workbook_id: str,
    name: str,
    destination_folder_id: str | None = None,
) -> str:
    """Convert a workbook to a report (one-way, creates a new report).

    workbook_id: ID of the workbook to convert.
    name: Name for the new report (required by the API).
    destination_folder_id: Optional folder ID for the report; defaults to My Documents.
    """
    if not name or not name.strip():
        _invalid_request("name is required by the Sigma convertToReport API")
    body: dict[str, Any] = {"name": name}
    if destination_folder_id:
        body["destinationFolderId"] = destination_folder_id
    return json.dumps(await (await get_client()).convert_workbook_to_report(workbook_id, body), indent=2)


convert_workbook_to_report = sigma_convert_workbook_to_report


@workbooks_server.tool(name="list_workbook_grants", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbook_grants(workbook_id: str) -> str:
    """List permission grants on a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_grants(workbook_id), indent=2)


list_workbook_grants = sigma_list_workbook_grants


@workbooks_server.tool(
    name="grant_workbook_access", annotations=ANNOTATION_IDEMPOTENT, tags={"workbooks", "idempotent"}
)
@sigma_tool
async def sigma_grant_workbook_access(workbook_id: str, grant_type: str, grantee_id: str, permission: str) -> str:
    """Grant access to a workbook. grant_type: 'member' or 'team'. permission: 'view', 'explore', 'edit'."""
    grantee_key = "memberId" if grant_type.lower() == "member" else "teamId"
    body = {"grants": [{"grantee": {grantee_key: grantee_id}, "permission": permission}]}
    return json.dumps(await (await get_client()).grant_workbook_access(workbook_id, body), indent=2)


grant_workbook_access = sigma_grant_workbook_access


@workbooks_server.tool(name="list_workbook_embeds", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbook_embeds(workbook_id: str) -> str:
    """List embed configurations for a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_embeds(workbook_id), indent=2)


list_workbook_embeds = sigma_list_workbook_embeds


@workbooks_server.tool(name="create_workbook_embed", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_create_workbook_embed(
    workbook_id: str,
    embed_type: str = "public",
    source_type: str = "workbook",
    source_id: str | None = None,
) -> str:
    """Create an embed for a workbook.

    embed_type: Visibility of the embed. Only 'public' is currently supported.
    source_type: Scope of the embed — 'workbook' (entire workbook), 'page', or 'element'.
    source_id: Required when source_type is 'page' or 'element'.
    """
    if source_type in ("page", "element") and not (source_id and source_id.strip()):
        _invalid_request("source_id is required when source_type is 'page' or 'element'")
    body: dict[str, Any] = {"embedType": embed_type, "sourceType": source_type}
    if source_id:
        body["sourceId"] = source_id
    return json.dumps(await (await get_client()).create_workbook_embed(workbook_id, body), indent=2)


create_workbook_embed = sigma_create_workbook_embed


@workbooks_server.tool(name="export_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_export_workbook(
    workbook_id: str, element_id: str = "", format: str = "pdf", layout: str = "portrait"
) -> str:
    """Export a workbook element. If element_id is empty, exports the first page.

    format: 'pdf', 'png', 'csv', 'xlsx', 'json', 'jsonl'.
    layout: 'portrait' or 'landscape' (only for pdf/png).
    element_id: The specific element to export. If omitted, uses the first page element.
    """
    if not element_id:
        # Auto-discover: get first page's first element
        client = await get_client()
        pages = await client.list_workbook_pages(workbook_id)
        page_entries: list[Any] = (
            pages.get("entries", []) if isinstance(pages, dict) else (pages if isinstance(pages, list) else [])
        )
        if not page_entries:
            _invalid_request("Workbook has no pages to export")
        page_id = str(page_entries[0]["pageId"])
        elems = await client.list_workbook_page_elements(workbook_id, page_id)
        elem_entries: list[Any] = (
            elems.get("entries", []) if isinstance(elems, dict) else (elems if isinstance(elems, list) else [])
        )
        if not elem_entries:
            _invalid_request("First page has no elements to export")
        element_id = str(elem_entries[0]["elementId"])

    if format in ("pdf", "png"):
        fmt_obj: dict[str, Any] = {"type": format, "layout": layout}
    else:
        fmt_obj = {"type": format}

    body: dict[str, Any] = {"elementId": element_id, "format": fmt_obj}
    return json.dumps(await (await get_client()).export_workbook(workbook_id, body), indent=2)


export_workbook = sigma_export_workbook


@workbooks_server.tool(
    name="list_workbook_schedules", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_workbook_schedules(workbook_id: str) -> str:
    """List every scheduled export for a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_schedules(workbook_id), indent=2)


list_workbook_schedules = sigma_list_workbook_schedules


@workbooks_server.tool(name="add_workbook_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_add_workbook_schedule(workbook_id: str, body: dict[str, Any]) -> str:
    """Create a scheduled export for a workbook. See Sigma docs for schedule body schema."""
    return json.dumps(await (await get_client()).add_workbook_schedule(workbook_id, body), indent=2)


add_workbook_schedule = sigma_add_workbook_schedule


@workbooks_server.tool(
    name="delete_workbook_schedule", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_workbook_schedule(workbook_id: str, schedule_id: str, confirm: bool = False) -> str:
    """Delete a scheduled export. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_workbook_schedule(workbook_id, schedule_id)
    return json.dumps({"status": code})


delete_workbook_schedule = sigma_delete_workbook_schedule


@workbooks_server.tool(
    name="list_workbook_bookmarks", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_workbook_bookmarks(workbook_id: str) -> str:
    """List bookmarks (saved filter states) in a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_workbook_bookmarks(workbook_id), indent=2)


list_workbook_bookmarks = sigma_list_workbook_bookmarks


@workbooks_server.tool(name="add_workbook_bookmark", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_add_workbook_bookmark(workbook_id: str, body: dict[str, Any]) -> str:
    """Add a bookmark to a workbook."""
    return json.dumps(await (await get_client()).add_workbook_bookmark(workbook_id, body), indent=2)


add_workbook_bookmark = sigma_add_workbook_bookmark


@workbooks_server.tool(name="get_workbook_tags", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_get_workbook_tags(workbook_id: str) -> str:
    """List tags on a workbook.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_workbook_tags(workbook_id), indent=2)


get_workbook_tags = sigma_get_workbook_tags


@workbooks_server.tool(name="tag_workbook", annotations=ANNOTATION_IDEMPOTENT, tags={"workbooks", "idempotent"})
@sigma_tool
async def sigma_tag_workbook(workbook_id: str, tag_name: str) -> str:
    """Apply a version tag to a workbook by tag NAME (e.g. 'Production'). The Sigma API takes the tag name here, not its ID."""
    return json.dumps(await (await get_client()).tag_workbook(workbook_id, tag_name), indent=2)


tag_workbook = sigma_tag_workbook


@workbooks_server.tool(name="set_workbook_badge", annotations=ANNOTATION_IDEMPOTENT, tags={"workbooks", "idempotent"})
@sigma_tool
async def sigma_set_workbook_badge(
    workbook_id: str, badge: Literal["Deprecated", "Warning", "Endorsed"], badge_note: str | None = None
) -> str:
    """Set or replace the badge on a workbook: Deprecated, Warning or Endorsed, with an optional note.

    Omitting badge_note CLEARS the existing badge note; pass the current note to keep it. Calling with a
    tagged-version ID sets the badge on the original document. The API cannot remove a badge (removal is
    UI-only, Set badge > Delete). Needs the Manage all badges permission; a 403 comes back as a tool error.
    Beta endpoint. Spec operation: setWorkbookBadge.
    """
    _require_ids(workbook_id=workbook_id)
    return json.dumps(await (await get_client()).set_workbook_badge(workbook_id, badge, badge_note), indent=2)


set_workbook_badge = sigma_set_workbook_badge


@workbooks_server.tool(
    name="remove_workbook_tag", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_remove_workbook_tag(workbook_id: str, tag_id: str, confirm: bool = False) -> str:
    """Remove a tag from a workbook. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).remove_workbook_tag(workbook_id, tag_id)
    return json.dumps({"status": code})


remove_workbook_tag = sigma_remove_workbook_tag


@workbooks_server.tool(name="list_templates", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_templates(limit: int = 200) -> str:
    """List all templates in the organization.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read. ``limit`` is the page size.
    """
    return json.dumps(await (await get_client()).list_templates(limit), indent=2)


list_templates = sigma_list_templates


@workbooks_server.tool(name="get_template", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_get_template(template_id: str) -> str:
    """Get template details."""
    return json.dumps(await (await get_client()).get_template(template_id), indent=2)


get_template = sigma_get_template


@workbooks_server.tool(
    name="create_workbook_from_template", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_create_workbook_from_template(template_id: str, folder_id: str, name: str | None = None) -> str:
    """Create a workbook from a template. This brings real visuals — the only programmatic way to get charts/tables."""
    return json.dumps(await (await get_client()).save_workbook_from_template(template_id, folder_id, name), indent=2)


create_workbook_from_template = sigma_create_workbook_from_template


@workbooks_server.tool(
    name="save_template_from_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_save_template_from_workbook(workbook_id: str, folder_id: str, name: str | None = None) -> str:
    """Save a workbook as a reusable template."""
    body: dict[str, Any] = {"folderId": folder_id}
    if name:
        body["name"] = name
    return json.dumps(await (await get_client()).save_template_from_workbook(workbook_id, body), indent=2)


save_template_from_workbook = sigma_save_template_from_workbook


@workbooks_server.tool(name="list_reports", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_reports(limit: int = 200) -> str:
    """List all reports in the organization.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read. ``limit`` is the page size.
    """
    return json.dumps(await (await get_client()).list_reports(limit), indent=2)


list_reports = sigma_list_reports


@workbooks_server.tool(name="get_report", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_get_report(report_id: str, include_contents: bool | None = None) -> str:
    """Get report metadata.

    include_contents: Whether to include the report's code representation (`contents`, `documentVersion`) in the response. Defaults to `false`.
    """
    return json.dumps(await (await get_client()).get_report(report_id, include_contents), indent=2)


get_report = sigma_get_report


@workbooks_server.tool(name="create_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_create_report(body: dict[str, Any]) -> str:
    """Create a report."""
    return json.dumps(await (await get_client()).create_report(body), indent=2)


create_report = sigma_create_report


@workbooks_server.tool(name="duplicate_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_duplicate_report(report_id: str, name: str, destination_folder_id: str) -> str:
    """Duplicate a report.

    report_id: ID of the report to clone.
    name: Name for the new cloned report (required by the API).
    destination_folder_id: ID of the destination folder to clone into (required by the API).
    """
    if not name or not name.strip():
        _invalid_request("name is required by the Sigma copy API")
    if not destination_folder_id or not destination_folder_id.strip():
        _invalid_request("destination_folder_id is required by the Sigma copy API")
    body = {"name": name, "destinationFolderId": destination_folder_id}
    return json.dumps(await (await get_client()).duplicate_report(report_id, body), indent=2)


duplicate_report = sigma_duplicate_report


@workbooks_server.tool(name="list_report_sources", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_sources(report_id: str) -> str:
    """List data sources used by a report."""
    return json.dumps(await (await get_client()).list_report_sources(report_id), indent=2)


list_report_sources = sigma_list_report_sources


@workbooks_server.tool(name="list_report_elements", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_elements(report_id: str) -> str:
    """List elements in a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_report_elements(report_id), indent=2)


list_report_elements = sigma_list_report_elements


@workbooks_server.tool(name="list_report_queries", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_queries(report_id: str) -> str:
    """List SQL queries in a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_report_queries(report_id), indent=2)


list_report_queries = sigma_list_report_queries


@workbooks_server.tool(name="list_report_lineage", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_lineage(report_id: str) -> str:
    """List lineage for a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_report_lineage(report_id), indent=2)


list_report_lineage = sigma_list_report_lineage


@workbooks_server.tool(name="export_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_export_report(report_id: str, format: str = "pdf") -> str:
    """Export a report. format: 'pdf', 'png', 'csv', 'xlsx'."""
    return json.dumps(await (await get_client()).export_report(report_id, {"format": format}), indent=2)


export_report = sigma_export_report


@workbooks_server.tool(name="list_report_schedules", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_schedules(report_id: str) -> str:
    """List scheduled exports for a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_report_schedules(report_id), indent=2)


list_report_schedules = sigma_list_report_schedules


@workbooks_server.tool(name="create_report_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_create_report_schedule(report_id: str, body: dict[str, Any]) -> str:
    """Create a scheduled export for a report."""
    return json.dumps(await (await get_client()).create_report_schedule(report_id, body), indent=2)


create_report_schedule = sigma_create_report_schedule


@workbooks_server.tool(name="list_shared_templates", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_shared_templates() -> str:
    """List templates shared with your organization from other orgs.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_shared_templates(), indent=2)


list_shared_templates = sigma_list_shared_templates


@workbooks_server.tool(name="accept_shared_template", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_accept_shared_template(share_id: str) -> str:
    """Accept a pending template share from another organization."""
    return json.dumps(await (await get_client()).accept_shared_template(share_id), indent=2)


accept_shared_template = sigma_accept_shared_template


@workbooks_server.tool(
    name="copy_workbook_to_member", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_copy_workbook_to_member(workbook_id: str, member_id: str, name: str | None = None) -> str:
    """Copy a workbook into a member's My Documents folder.

    name: Optional name for the copied workbook. Defaults to the original workbook name.
    """
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    if not member_id or not member_id.strip():
        _invalid_request("member_id is required")
    c = await get_client()
    member = await c.get_member(member_id)
    home_folder = member.get("homeFolderId") if isinstance(member, dict) else None
    if not home_folder:
        _tool_failure("not_found", "Member has no homeFolderId", member_id=member_id)
    # Resolve workbook name if not explicitly provided
    copy_name = name
    if not copy_name:
        wb = await c.get_workbook(workbook_id)
        copy_name = wb.get("name", f"Copy of {workbook_id}") if isinstance(wb, dict) else f"Copy of {workbook_id}"
    body: dict[str, Any] = {"name": copy_name, "destinationFolderId": home_folder}
    result = await c.duplicate_workbook(workbook_id, body)
    return json.dumps(result, indent=2)


copy_workbook_to_member = sigma_copy_workbook_to_member


@workbooks_server.tool(
    name="deploy_template_to_folder", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_deploy_template_to_folder(
    template_id: str, folder_id: str, name: str, connection_mapping: list[dict[str, Any]] | None = None
) -> str:
    """Full deployment: instantiate a template into a folder, then optionally swap its connections."""
    if not template_id or not template_id.strip():
        _invalid_request("template_id is required")
    if not folder_id or not folder_id.strip():
        _invalid_request("folder_id is required")
    if not name or not name.strip():
        _invalid_request("name is required")
    c = await get_client()
    wb = await c.save_workbook_from_template(template_id, folder_id, name)
    workbook_id = wb.get("workbookId") if isinstance(wb, dict) else None
    if connection_mapping and workbook_id:
        swap_result = await c.swap_workbook_connections(workbook_id, {"connectionMapping": connection_mapping})
        return json.dumps({"workbook": wb, "swap": swap_result}, indent=2)
    return json.dumps({"workbook": wb}, indent=2)


deploy_template_to_folder = sigma_deploy_template_to_folder


@workbooks_server.tool(name="promote_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_promote_workbook(workbook_id: str, tag_name: str, tag_color: str = "cyan") -> str:
    """Promote a workbook by tagging it (e.g., 'Production'). Creates tag if it doesn't exist.

    tag_color: Color for newly created tags. One of: cyan, grass, violet, plum, amber, bronze.
               Ignored if the tag already exists. Defaults to 'cyan'.
    """
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    if not tag_name or not tag_name.strip():
        _invalid_request("tag_name is required")
    c = await get_client()
    tags = await c.list_tags()
    tag_id: str | None = None
    entries = tags.get("entries", []) if isinstance(tags, dict) else []
    for t in entries:
        if isinstance(t, dict) and t.get("name", "").lower() == tag_name.lower():
            # Sigma returns versionTagId (not tagId or id)
            tag_id = t.get("versionTagId")
            break
    if not tag_id:
        new_tag = await c.create_tag({"name": tag_name, "color": tag_color})
        # Sigma create_tag response also uses versionTagId
        tag_id = new_tag.get("versionTagId") if isinstance(new_tag, dict) else None
    if not tag_id:
        _invalid_request("Could not resolve or create tag")
    # The tag_workbook endpoint takes the tag NAME, not the ID. We still resolve/create
    # the tag first so the caller gets a stable tag_id back in the response.
    result = await c.tag_workbook(workbook_id, tag_name)
    return json.dumps({"tag_id": tag_id, "tag_name": tag_name, "result": result}, indent=2)


promote_workbook = sigma_promote_workbook


@workbooks_server.tool(name="export_and_download", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_export_and_download(
    workbook_id: str,
    format: str = "csv",
    element_id: str | None = None,
    parameters: dict[str, Any] | None = None,
    layout: str = "portrait",
    timeout_seconds: int = 300,
    max_bytes: int = 10_000_000,
) -> str:
    """Export a workbook/element and download the result. Polls until ready.

    format: 'csv', 'pdf', 'xlsx', 'png'. layout: 'portrait' or 'landscape' (pdf only).
    parameters: Sigma control overrides e.g. {'DateRange': 'min:2024-01-01,max:2024-01-31'}.
    max_bytes: maximum allowed response size (default 10 MB). Returns size info without
    content if exceeded.
    Returns base64-encoded file content on success.
    """
    import base64

    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")

    from sigma_mcp import server as _srv

    c = await _srv.get_client()
    export_body: dict[str, Any] = {"format": {"type": format}, "runAsynchronously": True}
    if format == "pdf":
        export_body["format"]["layout"] = layout
    if element_id:
        export_body["elementId"] = element_id
    if parameters:
        export_body["parameters"] = parameters

    result = await c.export_workbook(workbook_id, export_body)
    query_id = result.get("queryId") if isinstance(result, dict) else None
    if not query_id:
        _tool_failure("upstream_response", "No queryId in export response")

    deadline = _srv.time.time() + timeout_seconds
    backoff = 2.0
    while _srv.time.time() < deadline:
        r = await c.download_query_raw(query_id)
        if r.status_code == 200:
            size = len(r.content)
            if size > max_bytes:
                return json.dumps(
                    {
                        "status": "completed",
                        "format": format,
                        "size_bytes": size,
                        "truncated": True,
                        "error": f"Response size {size} bytes exceeds max_bytes={max_bytes}",
                    }
                )
            content_b64 = base64.b64encode(r.content).decode("ascii")
            return json.dumps(
                {
                    "status": "completed",
                    "format": format,
                    "size_bytes": size,
                    "content_base64": content_b64,
                }
            )
        # 204 = not ready
        await _srv.asyncio.sleep(backoff)
        backoff = min(backoff * 1.5, 15.0)

    _tool_failure(
        "timeout",
        f"Export did not finish within timeout_seconds={timeout_seconds}",
        query_id=query_id,
        timeout_seconds=timeout_seconds,
    )


export_and_download = sigma_export_and_download


@workbooks_server.tool(
    name="reassign_workbook_ownership", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_reassign_workbook_ownership(old_owner_email: str, new_owner_email: str, dry_run: bool = True) -> str:
    """Transfer all workbooks from one member to another.

    Resolves members by email, finds all workbooks owned by old owner, then
    PATCHes /v2/files/{id} to reassign. dry_run=True (default) reports what
    would change without making changes. Both arguments must be email addresses (Sigma looks
    members up by email only), and each must match exactly one member's email, ignoring case;
    otherwise the call fails before any change.
    """
    if not old_owner_email or not old_owner_email.strip():
        _invalid_request("old_owner_email is required")
    if not new_owner_email or not new_owner_email.strip():
        _invalid_request("new_owner_email is required")
    _require_email("old_owner_email", old_owner_email)
    _require_email("new_owner_email", new_owner_email)

    c = await get_client()

    # Resolve member IDs: exactly one member per email, compared ignoring case.
    old_member_id = await _member_id_for_email(c, "old_owner_email", old_owner_email)
    new_member_id = await _member_id_for_email(c, "new_owner_email", new_owner_email)

    # Get all workbooks owned by old member
    all_files: list[dict[str, Any]] = []
    params: dict[str, Any] = {"limit": 100, "typeFilters": "workbook"}
    _seen_cursors: set[str] = set()
    _MAX_PAGES = 200
    for _ in range(_MAX_PAGES):
        page_data = await c.get(f"/v2/members/{_path_id('old_member_id', old_member_id)}/files", params)
        if isinstance(page_data, dict):
            entries = page_data.get("entries", [])
            all_files.extend(entries)
            next_page = page_data.get("nextPage")
            if not next_page or next_page in _seen_cursors:
                break
            _seen_cursors.add(next_page)
            params["page"] = next_page
        else:
            break

    # Filter to only workbooks where ownerId matches old member
    owned = [f for f in all_files if f.get("ownerId") == old_member_id]

    if dry_run:
        return json.dumps(
            {
                "dry_run": True,
                "old_owner": {"email": old_owner_email, "memberId": old_member_id},
                "new_owner": {"email": new_owner_email, "memberId": new_member_id},
                "workbooks_to_transfer": len(owned),
                "workbooks": [{"id": f.get("id") or f.get("inodeId"), "name": f.get("name")} for f in owned],
            },
            indent=2,
        )

    # Execute transfers
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, f in enumerate(owned):
        fid = f.get("id") or f.get("inodeId")
        if not isinstance(fid, str):
            results.append({"id": fid, "name": f.get("name"), "status": "failed", "error": "missing file ID"})
            errors.append(
                {
                    "id": fid,
                    "name": f.get("name"),
                    "status": "failed",
                    "error": _item_error("missing file ID", "invalid_item", index=index),
                }
            )
            continue
        try:
            res = await c.update_file(fid, {"ownerId": new_member_id})
            results.append({"id": fid, "name": f.get("name"), "status": "transferred", "result": res})
        except Exception as e:
            item_err = _item_error(e, index=index)
            # main's entry (redacted message string) stays in results; the error object is in errors.
            results.append({"id": fid, "name": f.get("name"), "status": "failed", "error": item_err["message"]})
            errors.append({"id": fid, "name": f.get("name"), "status": "failed", "error": item_err})

    return _batch_outcome(
        "workbook transfers",
        "transferred",
        results,
        errors,
        context={
            "old_owner": {"email": old_owner_email, "memberId": old_member_id},
            "new_owner": {"email": new_owner_email, "memberId": new_member_id},
        },
        extra={
            "transferred": sum(1 for r in results if r["status"] == "transferred"),
            "failed": sum(1 for r in results if r["status"] == "failed"),
        },
    )


reassign_workbook_ownership = sigma_reassign_workbook_ownership


@workbooks_server.tool(
    name="list_workbooks_shared_with_member", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_workbooks_shared_with_member(member_id: str) -> str:
    """List all workbooks accessible to a member with full workbook metadata.

    Cross-references member's file list against the full workbook catalog.
    """
    if not member_id or not member_id.strip():
        _invalid_request("member_id is required")

    c = await get_client()

    # Get member's workbook files (auto-paginate)
    member_files = await c.auto_paginate(
        f"/v2/members/{_path_id('member_id', member_id)}/files", {"typeFilters": "workbook"}
    )
    member_wb_ids = {f.get("workbookId") or f.get("id") for f in member_files}

    # Get all workbooks
    all_workbooks = await c.list_all_workbooks()

    # Cross-reference
    shared = [wb for wb in all_workbooks if wb.get("workbookId") in member_wb_ids]

    return json.dumps(
        {
            "member_id": member_id,
            "total_accessible": len(shared),
            "workbooks": shared,
        },
        indent=2,
    )


list_workbooks_shared_with_member = sigma_list_workbooks_shared_with_member


@workbooks_server.tool(name="list_all_workbooks", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_all_workbooks() -> str:
    """List ALL workbooks in the organization, automatically following pagination."""
    return json.dumps(await (await get_client()).list_all_workbooks(), indent=2)


list_all_workbooks = sigma_list_all_workbooks


@workbooks_server.tool(name="list_all_reports", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_all_reports() -> str:
    """List ALL reports in the organization, automatically following pagination."""
    return json.dumps(await (await get_client()).list_all_reports(), indent=2)


list_all_reports = sigma_list_all_reports


@workbooks_server.tool(
    name="update_workbook_contents", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_update_workbook_contents(
    workbook_id: str,
    contents: dict[str, Any],
    document_version: int,
    confirm: bool = False,
) -> str:
    """Update a workbook from a code representation (JSON document specification).

    Mutating operation. Requires confirm=True and document_version integer to guard
    against concurrent overwrites.
    """
    if not confirm:
        return _confirm_required("Updating workbook contents")
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    if document_version is None or document_version <= 0:
        _invalid_request("document_version must be a positive integer to guard against concurrent overwrites")
    c = await get_client()
    body: dict[str, Any] = {"contents": contents, "documentVersion": document_version}
    result = await c.update_workbook_contents(workbook_id, body)
    return json.dumps(result, indent=2)


update_workbook_contents = sigma_update_workbook_contents


@workbooks_server.tool(name="verify_workbook_spec", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_verify_workbook_spec(
    name: str,
    folder_id: str,
    document: dict[str, Any],
    description: str | None = None,
) -> str:
    """Verify a workbook code representation specification without saving.

    Validates schema structure, syntax, and element layout through a dry run of workbook
    creation (``dryRun: true``). Returns ``{valid, errors, warnings}``. A success that does
    not echo ``dryRun: true`` fails the call (``dry_run_not_honored``) and names any ID that
    came back, since Sigma may then have created a real workbook.
    """
    if not name or not name.strip():
        _invalid_request("name is required")
    if not folder_id or not folder_id.strip():
        _invalid_request("folder_id is required")
    c = await get_client()
    body: dict[str, Any] = {"name": name, "folderId": folder_id, "document": document}
    if description is not None:
        body["description"] = description
    result = await c.verify_workbook_spec(body)
    return json.dumps(result, indent=2)


verify_workbook_spec = sigma_verify_workbook_spec


@workbooks_server.tool(name="update_report_contents", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_update_report_contents(
    report_id: str,
    contents: dict[str, Any],
    document_version: int,
    confirm: bool = False,
) -> str:
    """Update a report from a code representation (JSON document specification).

    Mutating operation. Requires confirm=True and document_version integer to guard
    against concurrent overwrites.
    """
    if not confirm:
        return _confirm_required("Updating report contents")
    if not report_id or not report_id.strip():
        _invalid_request("report_id is required")
    if document_version is None or document_version <= 0:
        _invalid_request("document_version must be a positive integer to guard against concurrent overwrites")
    c = await get_client()
    body: dict[str, Any] = {"contents": contents, "documentVersion": document_version}
    result = await c.update_report_contents(report_id, body)
    return json.dumps(result, indent=2)


update_report_contents = sigma_update_report_contents


@workbooks_server.tool(name="verify_report_spec", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_verify_report_spec(
    name: str,
    folder_id: str,
    document: dict[str, Any],
    description: str | None = None,
) -> str:
    """Verify a report code representation specification without saving.

    Runs report creation as a dry run (``dryRun: true``). Returns ``{valid, errors, warnings}``.
    A success that does not echo ``dryRun: true`` fails the call (``dry_run_not_honored``) and
    names any ID that came back, since Sigma may then have created a real report.
    """
    if not name or not name.strip():
        _invalid_request("name is required")
    if not folder_id or not folder_id.strip():
        _invalid_request("folder_id is required")
    c = await get_client()
    body: dict[str, Any] = {"name": name, "folderId": folder_id, "document": document}
    if description is not None:
        body["description"] = description
    result = await c.verify_report_spec(body)
    return json.dumps(result, indent=2)


verify_report_spec = sigma_verify_report_spec


@workbooks_server.tool(name="download_query_export", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_download_query_export(query_id: str, max_bytes: int = 10_000_000) -> str:
    """Download an exported query result file by queryId.

    Returns the file content (JSON or text/CSV) or base64 binary (PDF, XLSX, PNG),
    or reports 'processing' if the query has not finished executing.
    max_bytes: Maximum allowed payload size in bytes (default 10 MB).
    """
    if not query_id or not query_id.strip():
        _invalid_request("query_id is required")
    if max_bytes <= 0:
        _invalid_request("max_bytes must be a positive integer")
    c = await get_client()
    result = await c.download_query_export(query_id, max_bytes=max_bytes)
    return json.dumps(result, indent=2)


download_query_export = sigma_download_query_export


@workbooks_server.tool(name="list_workbook_agents", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_workbook_agents(workbook_id: str, version_tag_name: str | None = None) -> str:
    """List AI agents defined in a specific workbook (optionally filtering by version tag).

    Returns Sigma's single response. The spec documents no page-token request parameter for
    this endpoint, so a ``nextPageToken`` in the response cannot be followed.
    """
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    c = await get_client()
    result = await c.list_workbook_agents(workbook_id, version_tag_name)
    return json.dumps(result, indent=2)


list_workbook_agents = sigma_list_workbook_agents


@workbooks_server.tool(name="run_workbook_agent", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_run_workbook_agent(
    workbook_id: str,
    agent_id: str,
    messages: list[dict[str, Any]],
    version_tag_name: str | None = None,
    max_turns: int | None = None,
    max_output_tokens: int | None = None,
    response_format: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    confirm: bool = False,
) -> str:
    """Run an in-workbook AI agent with conversation messages.

    Mutating / execution operation. Consumes LLM tokens. Requires confirm=True.
    messages: List of conversation turns (role: 'user', 'assistant', 'system', 'tool' with content).
    version_tag_name: Target published version tag (defaults to latest published version).
    """
    if not confirm:
        return _confirm_required("Running the workbook agent")
    if not workbook_id or not workbook_id.strip():
        _invalid_request("workbook_id is required")
    if not agent_id or not agent_id.strip():
        _invalid_request("agent_id is required")
    if not messages:
        _invalid_request("messages list is required and cannot be empty")
    c = await get_client()
    body: dict[str, Any] = {"messages": messages}
    if version_tag_name:
        body["sigma:versionTagName"] = version_tag_name
    if max_turns is not None:
        body["maxTurns"] = max_turns
    if max_output_tokens is not None:
        body["maxOutputTokens"] = max_output_tokens
    if response_format:
        body["responseFormat"] = response_format
    if metadata:
        body["metadata"] = metadata
    result = await c.run_workbook_agent(workbook_id, agent_id, body)
    return json.dumps(result, indent=2)


run_workbook_agent = sigma_run_workbook_agent


# Tools for client methods that had none (API coverage audit, 2026-10-20).


@workbooks_server.tool(
    name="delete_workbook_grant", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_workbook_grant(workbook_id: str, grant_id: str, confirm: bool = False) -> str:
    """Delete a grant (a user's or team's permission) from a workbook. Requires confirm=True.

    Retrieve grant IDs with workbooks_list_workbook_grants.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, grant_id=grant_id)
    code = await (await get_client()).delete_workbook_grant(workbook_id, grant_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_workbook_grant = sigma_delete_workbook_grant


@workbooks_server.tool(
    name="delete_workbook_embed", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_workbook_embed(workbook_id: str, embed_id: str, confirm: bool = False) -> str:
    """Delete an embed from a workbook. Requires confirm=True.

    Retrieve embed IDs with workbooks_list_workbook_embeds. Embeds that use the embed URL stop working.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, embed_id=embed_id)
    code = await (await get_client()).delete_workbook_embed(workbook_id, embed_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_workbook_embed = sigma_delete_workbook_embed


@workbooks_server.tool(name="send_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_send_workbook(workbook_id: str, body: dict[str, Any]) -> str:
    """Export (send) a workbook once to one or more targets: email, Slack, Google Sheets/Drive, or a webhook.

    body follows Sigma's POST /v2/workbooks/{workbookId}/send: target (list of targets), configV2 (format and
    element or page to export), plus optional parameters, conditions, timeout and sendAsUser.
    """
    _require_ids(workbook_id=workbook_id)
    return json.dumps(await (await get_client()).send_workbook(workbook_id, body), indent=2)


send_workbook = sigma_send_workbook


@workbooks_server.tool(
    name="update_workbook_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_update_workbook_schedule(workbook_id: str, schedule_id: str, body: dict[str, Any]) -> str:
    """Update a workbook's scheduled export.

    body may set target, schedule (cronSpec, timezone), configV2, description and suspensionAction. Retrieve
    schedule IDs with workbooks_list_workbook_schedules.
    """
    _require_ids(workbook_id=workbook_id, schedule_id=schedule_id)
    return json.dumps(await (await get_client()).update_workbook_schedule(workbook_id, schedule_id, body), indent=2)


update_workbook_schedule = sigma_update_workbook_schedule


@workbooks_server.tool(
    name="update_workbook_bookmark", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_update_workbook_bookmark(workbook_id: str, bookmark_id: str, body: dict[str, Any]) -> str:
    """Update a saved view (bookmark) in a workbook.

    body may set name, isShared, isDefault and exploreKey. Retrieve bookmark IDs with
    workbooks_list_workbook_bookmarks.
    """
    _require_ids(workbook_id=workbook_id, bookmark_id=bookmark_id)
    return json.dumps(await (await get_client()).update_workbook_bookmark(workbook_id, bookmark_id, body), indent=2)


update_workbook_bookmark = sigma_update_workbook_bookmark


@workbooks_server.tool(
    name="delete_workbook_bookmark", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_workbook_bookmark(workbook_id: str, bookmark_id: str, confirm: bool = False) -> str:
    """Delete a saved view (bookmark) from a workbook. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, bookmark_id=bookmark_id)
    code = await (await get_client()).delete_workbook_bookmark(workbook_id, bookmark_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_workbook_bookmark = sigma_delete_workbook_bookmark


@workbooks_server.tool(
    name="update_workbook_bookmark_dataset_sources",
    annotations=ANNOTATION_WRITE_SAFE,
    tags={"workbooks", "mutation"},
)
@sigma_tool
async def sigma_update_workbook_bookmark_dataset_sources(workbook_id: str, bookmark_id: str) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Update references to a migrated dataset in a saved view so they use the new data model tables
    created after migration. Migrate each dataset used by the saved view, and update the published
    workbook's dataset references, before calling this. If any dataset still requires migration,
    Sigma fails the request and the saved view keeps its existing edits. Retrieve bookmark IDs with
    workbooks_list_workbook_bookmarks. Spec operation: updateWorkbookSavedViewDatasetSources.
    Returns Sigma's JSON response.
    """
    _require_ids(workbook_id=workbook_id, bookmark_id=bookmark_id)
    return json.dumps(
        await (await get_client()).update_workbook_bookmark_dataset_sources(workbook_id, bookmark_id), indent=2
    )


update_workbook_bookmark_dataset_sources = sigma_update_workbook_bookmark_dataset_sources


@workbooks_server.tool(
    name="revert_workbook_bookmark_dataset_sources",
    annotations=ANNOTATION_DESTRUCTIVE,
    tags={"workbooks", "destructive"},
)
@sigma_tool
async def sigma_revert_workbook_bookmark_dataset_sources(
    workbook_id: str, bookmark_id: str, confirm: bool = False
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Restore the saved view edits from before its dataset migration. This replaces the current edits,
    including changes saved since migration. The restored edits are replayed on the current published
    workbook. Requires confirm=True. Retrieve bookmark IDs with workbooks_list_workbook_bookmarks.
    Spec operation: revertWorkbookSavedViewDatasetSources.
    Returns Sigma's JSON response. Without confirm=True, returns confirmation_required and makes no request.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, bookmark_id=bookmark_id)
    return json.dumps(
        await (await get_client()).revert_workbook_bookmark_dataset_sources(workbook_id, bookmark_id), indent=2
    )


revert_workbook_bookmark_dataset_sources = sigma_revert_workbook_bookmark_dataset_sources


@workbooks_server.tool(
    name="duplicate_tagged_workbook", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_duplicate_tagged_workbook(
    workbook_id: str,
    tag_name: str,
    destination_folder_id: str,
    name: str,
    description: str | None = None,
    copy_bookmarks: Literal["all", "accessible"] | None = None,
) -> str:
    """Duplicate the version of a workbook carrying a version tag into a folder as a new workbook.

    tag_name is the version tag NAME (e.g. 'Production'). copy_bookmarks is "all" (every saved view; admins only)
    or "accessible" (personal saved views and those shared with the caller); leave it unset to
    copy none.
    Returns the new workbook.
    """
    _require_ids(workbook_id=workbook_id, tag_name=tag_name, destination_folder_id=destination_folder_id, name=name)
    body: dict[str, Any] = {"destinationFolderId": destination_folder_id, "name": name}
    if description is not None:
        body["description"] = description
    if copy_bookmarks is not None:
        body["copyBookmarks"] = copy_bookmarks
    return json.dumps(await (await get_client()).duplicate_tagged_workbook(workbook_id, tag_name, body), indent=2)


duplicate_tagged_workbook = sigma_duplicate_tagged_workbook


@workbooks_server.tool(
    name="share_workbook_cross_org", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_share_workbook_cross_org(workbook_id: str, body: dict[str, Any]) -> str:
    """Share a workbook with other Sigma organizations.

    body requires orgSlugs (list of organization slugs) and may set shareDatasets, copyInputTableData,
    sendEmail and emailMessage.
    """
    _require_ids(workbook_id=workbook_id)
    _require_body_fields(body, "orgSlugs")
    return json.dumps(await (await get_client()).share_workbook_cross_org(workbook_id, body), indent=2)


share_workbook_cross_org = sigma_share_workbook_cross_org


@workbooks_server.tool(
    name="duplicate_tagged_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_duplicate_tagged_report(
    report_id: str, tag_name: str, destination_folder_id: str, name: str, description: str | None = None
) -> str:
    """Duplicate the version of a report carrying a version tag into a folder as a new report.

    tag_name is the version tag NAME. Returns the new report.
    """
    _require_ids(report_id=report_id, tag_name=tag_name, destination_folder_id=destination_folder_id, name=name)
    body: dict[str, Any] = {"destinationFolderId": destination_folder_id, "name": name}
    if description is not None:
        body["description"] = description
    return json.dumps(await (await get_client()).duplicate_tagged_report(report_id, tag_name, body), indent=2)


duplicate_tagged_report = sigma_duplicate_tagged_report


@workbooks_server.tool(name="list_report_pages", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_pages(report_id: str) -> str:
    """List the pages of a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).list_report_pages(report_id), indent=2)


list_report_pages = sigma_list_report_pages


@workbooks_server.tool(
    name="list_report_page_elements", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_report_page_elements(report_id: str, page_id: str) -> str:
    """List the elements on one page of a report. Retrieve page IDs with workbooks_list_report_pages.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id, page_id=page_id)
    return json.dumps(await (await get_client()).list_report_page_elements(report_id, page_id), indent=2)


list_report_page_elements = sigma_list_report_page_elements


@workbooks_server.tool(name="list_report_columns", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_columns(report_id: str) -> str:
    """List the columns of every element in a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).list_report_columns(report_id), indent=2)


list_report_columns = sigma_list_report_columns


@workbooks_server.tool(
    name="get_report_element_query", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_get_report_element_query(report_id: str, element_id: str) -> str:
    """Get the SQL query Sigma generates for a report element."""
    _require_ids(report_id=report_id, element_id=element_id)
    return json.dumps(await (await get_client()).get_report_element_query(report_id, element_id), indent=2)


get_report_element_query = sigma_get_report_element_query


@workbooks_server.tool(name="list_report_controls", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_controls(report_id: str) -> str:
    """List the controls (filters and parameters) in a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).list_report_controls(report_id), indent=2)


list_report_controls = sigma_list_report_controls


@workbooks_server.tool(
    name="get_report_version_history", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_get_report_version_history(report_id: str) -> str:
    """Get the version history of a report (published versions, who and when).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).get_report_version_history(report_id), indent=2)


get_report_version_history = sigma_get_report_version_history


@workbooks_server.tool(name="send_report", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_send_report(report_id: str, body: dict[str, Any]) -> str:
    """Export (send) a report once to one or more targets.

    body requires targets, config and attachments, and may set parameters and timeout, per Sigma's POST
    /v2/reports/{reportId}/send.
    """
    _require_ids(report_id=report_id)
    _require_body_fields(body, "targets", "config", "attachments")
    return json.dumps(await (await get_client()).send_report(report_id, body), indent=2)


send_report = sigma_send_report


@workbooks_server.tool(name="update_report_schedule", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_update_report_schedule(report_id: str, schedule_id: str, body: dict[str, Any]) -> str:
    """Update a report's scheduled export.

    body may set target, schedule, configV2, description and suspensionAction. Retrieve schedule IDs with
    workbooks_list_report_schedules.
    """
    _require_ids(report_id=report_id, schedule_id=schedule_id)
    return json.dumps(await (await get_client()).update_report_schedule(report_id, schedule_id, body), indent=2)


update_report_schedule = sigma_update_report_schedule


@workbooks_server.tool(
    name="delete_report_schedule", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_report_schedule(report_id: str, schedule_id: str, confirm: bool = False) -> str:
    """Delete a report's scheduled export. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(report_id=report_id, schedule_id=schedule_id)
    code = await (await get_client()).delete_report_schedule(report_id, schedule_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_report_schedule = sigma_delete_report_schedule


@workbooks_server.tool(name="create_report_grant", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"})
@sigma_tool
async def sigma_create_report_grant(report_id: str, body: dict[str, Any]) -> str:
    """Grant users or teams permission on a report.

    body requires grants: a list of {grantee: {memberId} or {teamId}, permission: 'view' | 'edit'}.
    """
    _require_ids(report_id=report_id)
    _require_body_fields(body, "grants")
    return json.dumps(await (await get_client()).create_report_grant(report_id, body), indent=2)


create_report_grant = sigma_create_report_grant


@workbooks_server.tool(
    name="delete_report_grant", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_report_grant(report_id: str, grant_id: str, confirm: bool = False) -> str:
    """Delete a grant from a report. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(report_id=report_id, grant_id=grant_id)
    code = await (await get_client()).delete_report_grant(report_id, grant_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_report_grant = sigma_delete_report_grant


@workbooks_server.tool(name="list_report_tags", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_list_report_tags(report_id: str) -> str:
    """List the version tags on a report.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).list_report_tags(report_id), indent=2)


list_report_tags = sigma_list_report_tags


@workbooks_server.tool(name="tag_report", annotations=ANNOTATION_IDEMPOTENT, tags={"workbooks", "idempotent"})
@sigma_tool
async def sigma_tag_report(report_id: str, tag_name: str) -> str:
    """Apply a version tag to a report by tag NAME (e.g. 'Production'). The Sigma API takes the tag name here, not its ID."""
    _require_ids(report_id=report_id, tag_name=tag_name)
    return json.dumps(await (await get_client()).tag_report(report_id, tag_name), indent=2)


tag_report = sigma_tag_report


@workbooks_server.tool(name="set_report_badge", annotations=ANNOTATION_IDEMPOTENT, tags={"workbooks", "idempotent"})
@sigma_tool
async def sigma_set_report_badge(
    report_id: str, badge: Literal["Deprecated", "Warning", "Endorsed"], badge_note: str | None = None
) -> str:
    """Set or replace the badge on a report: Deprecated, Warning or Endorsed, with an optional note.

    Omitting badge_note CLEARS the existing badge note; pass the current note to keep it. Calling with a
    tagged-version ID sets the badge on the original document. The API cannot remove a badge (removal is
    UI-only, Set badge > Delete). Needs the Manage all badges permission; a 403 comes back as a tool error.
    Beta endpoint. Spec operation: setReportBadge.
    """
    _require_ids(report_id=report_id)
    return json.dumps(await (await get_client()).set_report_badge(report_id, badge, badge_note), indent=2)


set_report_badge = sigma_set_report_badge


@workbooks_server.tool(name="remove_report_tag", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"})
@sigma_tool
async def sigma_remove_report_tag(report_id: str, tag_id: str, confirm: bool = False) -> str:
    """Remove a version tag from a report. Requires confirm=True. Retrieve tag IDs with workbooks_list_report_tags."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(report_id=report_id, tag_id=tag_id)
    code = await (await get_client()).remove_report_tag(report_id, tag_id)
    return json.dumps({"status": "deleted", "statusCode": code})


remove_report_tag = sigma_remove_report_tag


@workbooks_server.tool(
    name="delete_shared_template", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_shared_template(share_id: str, confirm: bool = False) -> str:
    """Delete a template share. Requires confirm=True. Retrieve share IDs with workbooks_list_shared_templates."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(share_id=share_id)
    code = await (await get_client()).delete_shared_template(share_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_shared_template = sigma_delete_shared_template


def _paged(data: Any) -> str:
    return json.dumps(data, indent=2)


@workbooks_server.tool(name="get_workbook_bookmark", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"})
@sigma_tool
async def sigma_get_workbook_bookmark(workbook_id: str, bookmark_id: str) -> str:
    """Get one saved view (bookmark) in a workbook."""
    _require_ids(workbook_id=workbook_id, bookmark_id=bookmark_id)
    return _paged(await (await get_client()).get_workbook_bookmark(workbook_id, bookmark_id))


get_workbook_bookmark = sigma_get_workbook_bookmark


@workbooks_server.tool(
    name="list_tagged_workbook_bookmarks", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_tagged_workbook_bookmarks(
    workbook_id: str, tag_name: str, page: str | None = None, limit: int | None = None
) -> str:
    """List saved views on a tagged workbook. Follows nextPage."""
    _require_ids(workbook_id=workbook_id, tag_name=tag_name)
    return _paged(await (await get_client()).list_tagged_workbook_bookmarks(workbook_id, tag_name, page, limit))


list_tagged_workbook_bookmarks = sigma_list_tagged_workbook_bookmarks


@workbooks_server.tool(
    name="get_tagged_workbook_bookmark", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_get_tagged_workbook_bookmark(workbook_id: str, tag_name: str, bookmark_id: str) -> str:
    """Get one saved view on a tagged workbook."""
    _require_ids(workbook_id=workbook_id, tag_name=tag_name, bookmark_id=bookmark_id)
    return _paged(await (await get_client()).get_tagged_workbook_bookmark(workbook_id, tag_name, bookmark_id))


get_tagged_workbook_bookmark = sigma_get_tagged_workbook_bookmark


@workbooks_server.tool(
    name="add_tagged_workbook_bookmark", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_add_tagged_workbook_bookmark(workbook_id: str, tag_name: str, body: dict[str, Any]) -> str:
    """Add a saved view to a tagged workbook.

    body requires workbookVersion, name, isShared and exploreKey.
    """
    _require_ids(workbook_id=workbook_id, tag_name=tag_name)
    _require_body_fields(body, "workbookVersion", "name", "isShared", "exploreKey")
    return _paged(await (await get_client()).add_tagged_workbook_bookmark(workbook_id, tag_name, body))


add_tagged_workbook_bookmark = sigma_add_tagged_workbook_bookmark


@workbooks_server.tool(
    name="update_tagged_workbook_bookmark", annotations=ANNOTATION_WRITE_SAFE, tags={"workbooks", "mutation"}
)
@sigma_tool
async def sigma_update_tagged_workbook_bookmark(
    workbook_id: str, tag_name: str, bookmark_id: str, body: dict[str, Any]
) -> str:
    """Update a saved view on a tagged workbook. body may set exploreKey, isDefault, isShared and name."""
    _require_ids(workbook_id=workbook_id, tag_name=tag_name, bookmark_id=bookmark_id)
    return _paged(await (await get_client()).update_tagged_workbook_bookmark(workbook_id, tag_name, bookmark_id, body))


update_tagged_workbook_bookmark = sigma_update_tagged_workbook_bookmark


@workbooks_server.tool(
    name="delete_tagged_workbook_bookmark", annotations=ANNOTATION_DESTRUCTIVE, tags={"workbooks", "destructive"}
)
@sigma_tool
async def sigma_delete_tagged_workbook_bookmark(
    workbook_id: str, tag_name: str, bookmark_id: str, confirm: bool = False
) -> str:
    """Delete a saved view from a tagged workbook. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(workbook_id=workbook_id, tag_name=tag_name, bookmark_id=bookmark_id)
    code = await (await get_client()).delete_tagged_workbook_bookmark(workbook_id, tag_name, bookmark_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_tagged_workbook_bookmark = sigma_delete_tagged_workbook_bookmark


@workbooks_server.tool(
    name="get_report_element_columns", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_get_report_element_columns(
    report_id: str,
    element_id: str,
    page_token: str | None = None,
    page_size: int | None = None,
    tag_name: str | None = None,
) -> str:
    """List columns for one report element. Follows nextPageToken. tag_name selects a tagged version."""
    _require_ids(report_id=report_id, element_id=element_id)
    result = await (await get_client()).get_report_element_columns(
        report_id, element_id, page_token, page_size, tag_name
    )
    return _paged(result)


get_report_element_columns = sigma_get_report_element_columns


@workbooks_server.tool(
    name="list_report_element_lineage", annotations=ANNOTATION_READ_ONLY, tags={"workbooks", "read_only"}
)
@sigma_tool
async def sigma_list_report_element_lineage(report_id: str, element_id: str) -> str:
    """List the lineage of one report element."""
    _require_ids(report_id=report_id, element_id=element_id)
    return _paged(await (await get_client()).list_report_element_lineage(report_id, element_id))


list_report_element_lineage = sigma_list_report_element_lineage
