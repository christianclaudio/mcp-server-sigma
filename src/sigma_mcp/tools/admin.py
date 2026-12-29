"""Admin domain sub-server for Sigma MCP."""

from __future__ import annotations

import json
from typing import Any

from fastmcp import FastMCP
from pydantic import StrictInt

from sigma_mcp.middleware import AdminDomainGuardMiddleware
from sigma_mcp.tools.common import (
    ANNOTATION_DESTRUCTIVE,
    ANNOTATION_IDEMPOTENT,
    ANNOTATION_READ_ONLY,
    ANNOTATION_WRITE_SAFE,
    API_CREDENTIAL_SECRET_FIELDS,
    _batch_outcome,
    _call_masking_secrets,
    _confirm_required,
    _invalid_request,
    _item_error,
    _members_with_email,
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
from sigma_mcp.webhooks import get_recent_webhooks

admin_server = FastMCP(
    "sigma-admin", instructions="Members, teams, account types, tenants, user attributes, deployments, and connectors."
)
admin_server.add_middleware(AdminDomainGuardMiddleware())


@admin_server.tool(name="list_deployments", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_deployments() -> str:
    """List all deployment policies.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_deployments(), indent=2)


list_deployments = sigma_list_deployments


@admin_server.tool(name="get_deployment", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_deployment(policy_id: str) -> str:
    """Get a deployment policy."""
    return json.dumps(await (await get_client()).get_deployment(policy_id), indent=2)


get_deployment = sigma_get_deployment


@admin_server.tool(name="create_deployment", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_deployment(name: str, body: dict[str, Any]) -> str:
    """Create a deployment policy."""
    body["name"] = name
    return json.dumps(await (await get_client()).create_deployment(body), indent=2)


create_deployment = sigma_create_deployment


@admin_server.tool(name="archive_deployment", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_archive_deployment(policy_id: str, confirm: bool = False) -> str:
    """Delete (archive) a deployment policy. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    result = await (await get_client()).delete_deployment(policy_id)
    return json.dumps({"status": "deleted", "statusCode": result})


archive_deployment = sigma_archive_deployment


@admin_server.tool(name="deactivate_member", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_deactivate_member(member_id: str, confirm: bool = False) -> str:
    """Deactivate a member. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    return json.dumps(await (await get_client()).deactivate_member(member_id), indent=2)


deactivate_member = sigma_deactivate_member


@admin_server.tool(name="list_deployment_documents", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_deployment_documents(policy_id: str) -> str:
    """List documents in a deployment policy.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_deployment_documents(policy_id), indent=2)


list_deployment_documents = sigma_list_deployment_documents


@admin_server.tool(name="add_deployment_documents", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_add_deployment_documents(policy_id: str, inode_ids: list[str]) -> str:
    """Add workbooks/reports to a deployment policy."""
    return json.dumps(await (await get_client()).add_deployment_documents(policy_id, {"inodeIds": inode_ids}), indent=2)


add_deployment_documents = sigma_add_deployment_documents


@admin_server.tool(name="list_tenants", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_tenants() -> str:
    """List all tenant organizations (for multi-tenant deployments).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_tenants(), indent=2)


list_tenants = sigma_list_tenants


@admin_server.tool(name="get_tenant", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_tenant(tenant_id: str) -> str:
    """Get tenant organization details."""
    return json.dumps(await (await get_client()).get_tenant(tenant_id), indent=2)


get_tenant = sigma_get_tenant


@admin_server.tool(name="create_tenant", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_tenant(name: str, body: dict[str, Any] | None = None) -> str:
    """Create a tenant organization."""
    data = body or {}
    data["name"] = name
    return json.dumps(await (await get_client()).create_tenant(data), indent=2)


create_tenant = sigma_create_tenant


@admin_server.tool(name="list_api_connectors", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_api_connectors() -> str:
    """List all API connectors (custom data integrations).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_api_connectors(), indent=2)


list_api_connectors = sigma_list_api_connectors


@admin_server.tool(name="get_api_connector", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_api_connector(connector_id: str) -> str:
    """Get details for an API connector."""
    return json.dumps(await (await get_client()).get_api_connector(connector_id), indent=2)


get_api_connector = sigma_get_api_connector


@admin_server.tool(name="list_members", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_members(limit: int = 200, summary_only: bool = False) -> str:
    """List all members in the organization. Pass summary_only=True for concise token-efficient response.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read. ``limit`` is the page size.
    """
    data = await (await get_client()).list_members(limit)
    if summary_only:
        data = _summarize_list(data, ["memberId", "email", "firstName", "lastName", "memberType"])
    return json.dumps(data, indent=2)


list_members = sigma_list_members


@admin_server.tool(name="get_member", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_member(member_id: str) -> str:
    """Get member details including homeFolderId."""
    return json.dumps(await (await get_client()).get_member(member_id), indent=2)


get_member = sigma_get_member


@admin_server.tool(name="create_member", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_member(email: str, first_name: str, last_name: str, member_type: str = "viewer") -> str:
    """Create a new member. member_type: 'admin', 'creator', 'viewer'."""
    return json.dumps(
        await (await get_client()).create_member(
            {"email": email, "firstName": first_name, "lastName": last_name, "memberType": member_type}
        ),
        indent=2,
    )


create_member = sigma_create_member


@admin_server.tool(name="update_member", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_member(member_id: str, body: dict[str, Any]) -> str:
    """Update member properties (firstName, lastName, memberType, isActive, etc.)."""
    return json.dumps(await (await get_client()).update_member(member_id, body), indent=2)


update_member = sigma_update_member


@admin_server.tool(name="get_current_user", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_current_user() -> str:
    """Get the current authenticated user's details."""
    return json.dumps(await (await get_client()).get_current_user(), indent=2)


get_current_user = sigma_get_current_user


@admin_server.tool(name="list_member_teams", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_member_teams(member_id: str) -> str:
    """List teams a member belongs to.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_member_teams(member_id), indent=2)


list_member_teams = sigma_list_member_teams


@admin_server.tool(name="list_teams", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_teams(limit: int = 200, summary_only: bool = False) -> str:
    """List all teams. Pass summary_only=True for concise token-efficient response.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read. ``limit`` is the page size.
    """
    data = await (await get_client()).list_teams(limit)
    if summary_only:
        data = _summarize_list(data, ["teamId", "name", "description"])
    return json.dumps(data, indent=2)


list_teams = sigma_list_teams


@admin_server.tool(name="get_team", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_team(team_id: str) -> str:
    """Get team details."""
    return json.dumps(await (await get_client()).get_team(team_id), indent=2)


get_team = sigma_get_team


@admin_server.tool(name="create_team", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_team(name: str, description: str = "") -> str:
    """Create a new team."""
    return json.dumps(await (await get_client()).create_team({"name": name, "description": description}), indent=2)


create_team = sigma_create_team


@admin_server.tool(name="delete_team", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_team(team_id: str, confirm: bool = False) -> str:
    """Delete a team. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_team(team_id)
    return json.dumps({"status": code})


delete_team = sigma_delete_team


@admin_server.tool(name="list_team_members", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_team_members(team_id: str) -> str:
    """List members of a team.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_team_members(team_id), indent=2)


list_team_members = sigma_list_team_members


@admin_server.tool(name="update_team_members", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_team_members(team_id: str, add: list[str] | None = None, remove: list[str] | None = None) -> str:
    """Add or remove members from a team. Provide lists of member IDs."""
    body: dict[str, Any] = {}
    if add:
        body["add"] = add
    if remove:
        body["remove"] = remove
    return json.dumps(await (await get_client()).update_team_members(team_id, body), indent=2)


update_team_members = sigma_update_team_members


@admin_server.tool(name="update_team_admins", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_team_admins(
    team_id: str,
    add: list[str] | None = None,
    remove: list[str] | None = None,
) -> str:
    """Update team admins (grant or revoke team admin status by memberId).

    OpenAPI: PATCH /v2/teams/{teamId}/teamAdmins (teams_updateTeamAdmins).
    Spec: https://help.sigmacomputing.com/openapi/sigma-rest-api.json
    Non-destructive write (ANNOTATION_WRITE_SAFE); excluded from readonly profile via readOnlyHint=false.
    """
    body: dict[str, Any] = {}
    if add:
        body["add"] = add
    if remove:
        body["remove"] = remove
    return json.dumps(await (await get_client()).update_team_admins(team_id, body), indent=2)


update_team_admins = sigma_update_team_admins


@admin_server.tool(name="assign_user_attributes_to_team", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_assign_user_attributes_to_team(
    team_id: str,
    assignments: list[dict[str, Any]],
) -> str:
    """Assign user attributes to a team.

    OpenAPI: POST /v2/teams/{teamId}/assignedUserAttributes (teams_assignUserAttributesToTeam).
    Spec: https://help.sigmacomputing.com/openapi/sigma-rest-api.json
    Each assignment requires ``userAttributeId`` and ``value`` with ``type`` and ``val``.
    Non-destructive write (ANNOTATION_WRITE_SAFE); excluded from readonly profile via readOnlyHint=false.
    """
    body: dict[str, Any] = {"assignments": assignments}
    return json.dumps(await (await get_client()).assign_user_attributes_to_team(team_id, body), indent=2)


assign_user_attributes_to_team = sigma_assign_user_attributes_to_team


@admin_server.tool(name="list_user_attributes", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_user_attributes() -> str:
    """List all user attributes (used for row-level security and dynamic parameters).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_user_attributes(), indent=2)


list_user_attributes = sigma_list_user_attributes


@admin_server.tool(name="create_user_attribute", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_user_attribute(
    name: str,
    default_value: str = "",
    description: str = "",
) -> str:
    """Create a user attribute for RLS or dynamic parameters.

    name: Attribute name (e.g. 'Region', 'CustomerID').
    default_value: Default string value assigned when no override exists.
    description: Optional description of the attribute.
    """
    body: dict[str, Any] = {
        "name": name,
        "defaultValue": {"type": "string", "val": default_value},
    }
    if description:
        body["description"] = description
    return json.dumps(await (await get_client()).create_user_attribute(body), indent=2)


create_user_attribute = sigma_create_user_attribute


@admin_server.tool(name="set_user_attribute_for_teams", annotations=ANNOTATION_IDEMPOTENT, tags={"admin", "idempotent"})
@sigma_tool
async def sigma_set_user_attribute_for_teams(
    attribute_id: str,
    assignments: list[dict[str, Any]],
) -> str:
    """Set a user attribute value for specific teams.

    assignments: List of objects, each with 'teamId' (str) and 'value' (str).
    Example: [{"teamId": "abc123", "value": "US"}]
    """
    body = {
        "assignments": [
            {"teamId": a["teamId"], "value": {"type": "string", "val": str(a["value"])}} for a in assignments
        ]
    }
    return json.dumps(await (await get_client()).set_user_attribute_for_teams(attribute_id, body), indent=2)


set_user_attribute_for_teams = sigma_set_user_attribute_for_teams


@admin_server.tool(
    name="set_user_attribute_for_tenants", annotations=ANNOTATION_IDEMPOTENT, tags={"admin", "idempotent"}
)
@sigma_tool
async def sigma_set_user_attribute_for_tenants(
    attribute_id: str,
    assignments: list[dict[str, Any]],
) -> str:
    """Set a user attribute value for specific tenants.

    assignments: List of objects, each with 'tenantOrganizationId' (str) and 'value' (str).
    Example: [{"tenantOrganizationId": "org123", "value": "US"}]
    """
    body = {
        "assignments": [
            {"tenantOrganizationId": a["tenantOrganizationId"], "value": {"type": "string", "val": str(a["value"])}}
            for a in assignments
        ]
    }
    return json.dumps(await (await get_client()).set_user_attribute_for_tenants(attribute_id, body), indent=2)


set_user_attribute_for_tenants = sigma_set_user_attribute_for_tenants


@admin_server.tool(name="get_user_attribute_users", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_user_attribute_users(attribute_id: str) -> str:
    """Get all user assignments for a user attribute.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_user_attribute_user_assignments(attribute_id), indent=2)


get_user_attribute_users = sigma_get_user_attribute_users


@admin_server.tool(name="get_user_attribute_teams", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_user_attribute_teams(attribute_id: str) -> str:
    """Get all team assignments for a user attribute.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_user_attribute_team_assignments(attribute_id), indent=2)


get_user_attribute_teams = sigma_get_user_attribute_teams


@admin_server.tool(name="get_user_attribute_tenants", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_user_attribute_tenants(attribute_id: str) -> str:
    """Get all tenant assignments for a user attribute.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).get_user_attribute_tenant_assignments(attribute_id), indent=2)


get_user_attribute_tenants = sigma_get_user_attribute_tenants


@admin_server.tool(
    name="update_user_attribute_for_users", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_update_user_attribute_for_users(
    attribute_id: str,
    user_ids: list[str],
    confirm: bool = False,
) -> str:
    """Revoke a user attribute assignment for specific users. Requires confirm=True.

    user_ids: List of user IDs whose attribute assignments should be removed.
    Example: ["user-uuid-1", "user-uuid-2"]

    To assign (not revoke), use admin_set_user_attribute_for_users instead.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    body = {"delete": [{"userId": uid} for uid in user_ids]}
    return json.dumps(await (await get_client()).update_user_attribute_for_users(attribute_id, body), indent=2)


update_user_attribute_for_users = sigma_update_user_attribute_for_users


@admin_server.tool(
    name="update_user_attribute_for_teams", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_update_user_attribute_for_teams(
    attribute_id: str,
    team_ids: list[str],
    confirm: bool = False,
) -> str:
    """Revoke a user attribute assignment for specific teams. Requires confirm=True.

    team_ids: List of team IDs whose attribute assignments should be removed.
    Example: ["team-uuid-1", "team-uuid-2"]
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    body = {"delete": [{"teamId": tid} for tid in team_ids]}
    return json.dumps(await (await get_client()).update_user_attribute_for_teams(attribute_id, body), indent=2)


update_user_attribute_for_teams = sigma_update_user_attribute_for_teams


@admin_server.tool(
    name="update_user_attribute_for_tenants", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_update_user_attribute_for_tenants(
    attribute_id: str,
    tenant_org_ids: list[str],
    confirm: bool = False,
) -> str:
    """Revoke a user attribute assignment for specific tenants. Requires confirm=True.

    tenant_org_ids: List of tenant organization IDs whose attribute assignments should be removed.
    Example: ["org-uuid-1", "org-uuid-2"]
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    body = {"delete": [{"tenantOrganizationId": oid} for oid in tenant_org_ids]}
    return json.dumps(await (await get_client()).update_user_attribute_for_tenants(attribute_id, body), indent=2)


update_user_attribute_for_tenants = sigma_update_user_attribute_for_tenants


@admin_server.tool(
    name="delete_user_attribute_for_user", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_delete_user_attribute_for_user(attribute_id: str, user_id: str, confirm: bool = False) -> str:
    """Delete a user attribute assignment for a specific user. DESTRUCTIVE. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_user_attribute_for_user(attribute_id, user_id)
    return json.dumps({"status": code})


delete_user_attribute_for_user = sigma_delete_user_attribute_for_user


@admin_server.tool(
    name="delete_user_attribute_for_team", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_delete_user_attribute_for_team(attribute_id: str, team_id: str, confirm: bool = False) -> str:
    """Delete a user attribute assignment for a specific team. DESTRUCTIVE. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_user_attribute_for_team(attribute_id, team_id)
    return json.dumps({"status": code})


delete_user_attribute_for_team = sigma_delete_user_attribute_for_team


@admin_server.tool(
    name="delete_user_attribute_for_tenant", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_delete_user_attribute_for_tenant(attribute_id: str, tenant_org_id: str, confirm: bool = False) -> str:
    """Delete a user attribute assignment for a specific tenant. DESTRUCTIVE. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_user_attribute_for_tenant(attribute_id, tenant_org_id)
    return json.dumps({"status": code})


delete_user_attribute_for_tenant = sigma_delete_user_attribute_for_tenant


@admin_server.tool(name="list_account_types", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_account_types() -> str:
    """List all account types (license types) in the organization.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_account_types(), indent=2)


list_account_types = sigma_list_account_types


@admin_server.tool(name="list_grants", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_grants(inode_id: str) -> str:
    """List grants for a specific file/workbook/data model by inodeId. Required: inodeId.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_grants({"inodeId": inode_id, "limit": 200}), indent=2)


list_grants = sigma_list_grants


@admin_server.tool(name="create_grant", annotations=ANNOTATION_IDEMPOTENT, tags={"admin", "idempotent"})
@sigma_tool
async def sigma_create_grant(body: dict[str, Any]) -> str:
    """Create or update a grant. Body must include inodeId, granteeId, permission, type."""
    return json.dumps(await (await get_client()).create_or_update_grant(body), indent=2)


create_grant = sigma_create_grant


@admin_server.tool(name="list_translations", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_translations() -> str:
    """List organization translation files.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    return json.dumps(await (await get_client()).list_translations(), indent=2)


list_translations = sigma_list_translations


@admin_server.tool(name="onboard_member", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_onboard_member(
    email: str, first_name: str, last_name: str, member_type: str = "viewer", team_ids: list[str] | None = None
) -> str:
    """Onboard a new member: create account then add to teams."""
    if not email or not email.strip():
        _invalid_request("email is required")
    if not first_name or not first_name.strip():
        _invalid_request("first_name is required")
    if not last_name or not last_name.strip():
        _invalid_request("last_name is required")
    if member_type not in ("viewer", "creator", "admin"):
        _invalid_request(f"member_type must be one of: viewer, creator, admin (got '{member_type}')")
    c = await get_client()
    member = await c.create_member(
        {"email": email, "firstName": first_name, "lastName": last_name, "memberType": member_type}
    )
    member_id = member.get("memberId") if isinstance(member, dict) else None
    teams_added: list[str] = []
    if team_ids and member_id:
        for index, tid in enumerate(team_ids):
            try:
                await c.update_team_members(tid, {"add": [member_id]})
                teams_added.append(tid)
            except Exception as e:
                # Same redaction and message fallback as batch items; no raw exception text.
                teams_added.append(f"{tid}: FAILED ({_item_error(e, index=index)['message']})")
    return json.dumps({"member": member, "teams_added": teams_added}, indent=2)


onboard_member = sigma_onboard_member


@admin_server.tool(name="bulk_assign_team_members", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_bulk_assign_team_members(team_id: str, member_ids: list[str]) -> str:
    """Add multiple members to a team in one call."""
    if not team_id or not team_id.strip():
        _invalid_request("team_id is required")
    if not member_ids:
        _invalid_request("member_ids must be a non-empty list")
    c = await get_client()
    result = await c.update_team_members(team_id, {"add": member_ids})
    return json.dumps(result, indent=2)


bulk_assign_team_members = sigma_bulk_assign_team_members


@admin_server.tool(name="bulk_deactivate_members", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_bulk_deactivate_members(name_pattern: str, dry_run: bool = True, confirm: bool = False) -> str:
    """Deactivate members matching a name pattern (regex on firstName+lastName).

    DESTRUCTIVE: requires both dry_run=False AND confirm=True to execute.
    Default behavior (dry_run=True) reports matches without making changes.
    Uses GET /v2.1/members?includeInactive=true to avoid re-deactivating already-inactive members.

    Safety:
      - Always listed in the full profile, but refused at call time unless
        SIGMA_MCP_ALLOW_BULK_DESTRUCTIVE=1.
      - Catch-all patterns (e.g. '.*', '.+', '.') are rejected.
      - Hard cap: refuses if pattern matches more than 10 active members.
    """
    import re

    if not name_pattern or not name_pattern.strip():
        _invalid_request("name_pattern is required")

    # Reject catch-all patterns that would match every member
    _CATCHALL_PATTERNS = {".*", ".+", "^.*$", "^.+$", "", ".", "^$"}
    if name_pattern.strip() in _CATCHALL_PATTERNS:
        _invalid_request(
            f"Catch-all pattern {name_pattern!r} is rejected for safety. "
            "Use a specific name pattern to target individual members."
        )
    # Also reject any pattern that matches an empty string
    try:
        if re.compile(name_pattern, re.IGNORECASE).search(""):
            _invalid_request(
                f"Pattern {name_pattern!r} matches empty string and is too broad. Use a specific name pattern."
            )
    except re.error:
        pass  # Will be caught below

    c = await get_client()
    # Get all members including inactive to avoid double-deactivation
    all_members = await c.auto_paginate("/v2.1/members", {"includeInactive": "true"})

    # Match pattern against "firstName lastName"
    regex_error: str | None = None
    try:
        pattern = re.compile(name_pattern, re.IGNORECASE)
    except re.error as e:
        regex_error = str(e)
    if regex_error is not None:
        # Raised after the except block so the re.error is not left on __context__.
        _invalid_request(f"Invalid regex pattern: {regex_error}")

    matches = []
    for m in all_members:
        full_name = f"{m.get('firstName', '')} {m.get('lastName', '')}".strip()
        if pattern.search(full_name):
            matches.append(m)

    # Filter out already-inactive
    active_matches = [m for m in matches if not m.get("isInactive", False) and m.get("isActive", True)]

    # Hard cap: refuse if more than 10 active members match
    _MAX_BULK_DEACTIVATE = 10
    if len(active_matches) > _MAX_BULK_DEACTIVATE:
        _invalid_request(
            f"Pattern matches {len(active_matches)} active members, exceeding "
            f"the safety cap of {_MAX_BULK_DEACTIVATE}. Use a narrower pattern.",
            count=len(active_matches),
            first_10=[f"{m.get('firstName', '')} {m.get('lastName', '')}".strip() for m in active_matches[:10]],
        )

    if dry_run or not confirm:
        return json.dumps(
            {
                "dry_run": dry_run,
                "pattern": name_pattern,
                "total_matches": len(matches),
                "already_inactive": len(matches) - len(active_matches),
                "would_deactivate": len(active_matches),
                "members": [
                    {
                        "memberId": m.get("memberId"),
                        "name": f"{m.get('firstName', '')} {m.get('lastName', '')}",
                        "email": m.get("email"),
                    }
                    for m in active_matches
                ],
                "note": "Set dry_run=False AND confirm=True to execute deactivation",
            },
            indent=2,
        )

    # Execute deactivation; each item is attempted on its own (``except Exception`` only).
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, m in enumerate(active_matches):
        mid = m.get("memberId", "")
        name = f"{m.get('firstName', '')} {m.get('lastName', '')}"
        if not mid:  # pragma: no cover
            results.append(
                {"id": mid, "memberId": mid, "name": name, "status": "skipped", "reason": "missing memberId"}
            )
            errors.append(
                {
                    "id": mid,
                    "memberId": mid,
                    "name": name,
                    "status": "failed",
                    "error": _item_error("missing memberId", "invalid_item", index=index),
                }
            )
            continue
        try:
            res = await c.deactivate_member(mid)
            results.append({"id": mid, "memberId": mid, "name": name, "status": "deactivated", "result": res})
        except Exception as e:
            item_err = _item_error(e, index=index)
            # main's entry (redacted message string) stays in results; the error object is in errors.
            results.append({"id": mid, "memberId": mid, "name": name, "status": "failed", "error": item_err["message"]})
            errors.append({"id": mid, "memberId": mid, "name": name, "status": "failed", "error": item_err})

    return _batch_outcome(
        "member deactivations",
        "deactivated",
        results,
        errors,
        context={"pattern": name_pattern},
        extra={
            "deactivated": sum(1 for r in results if r["status"] == "deactivated"),
            "failed": sum(1 for r in results if r["status"] == "failed"),
        },
    )


bulk_deactivate_members = sigma_bulk_deactivate_members


@admin_server.tool(name="change_member_email", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_change_member_email(member_id: str, new_email: str) -> str:
    """Change a member's email address via PATCH /v2/members/{id}."""
    if not member_id or not member_id.strip():
        _invalid_request("member_id is required")
    if not new_email or not new_email.strip():
        _invalid_request("new_email is required")

    c = await get_client()
    result = await c.update_member(member_id, {"email": new_email})
    return json.dumps(result, indent=2)


change_member_email = sigma_change_member_email


@admin_server.tool(name="bulk_remove_team_members", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_bulk_remove_team_members(team_id: str, member_emails: list[str], confirm: bool = False) -> str:
    """Remove multiple members from a team by their email addresses.

    Resolves emails to member IDs, then sends a single PATCH to remove all. Requires confirm=True.
    An email is removed only when exactly one member's email equals it, ignoring case. An email
    that matches no member, or more than one, is listed in ``not_found`` and no one is removed
    for it; the other emails are still removed. If no email resolves, the call fails with
    ``not_found`` and nothing is sent.

    Safety:
      - Always listed in the full profile, but refused at call time unless
        SIGMA_MCP_ALLOW_BULK_DESTRUCTIVE=1.
      - Hard cap: refuses more than 50 member emails per call.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    if not team_id or not team_id.strip():
        _invalid_request("team_id is required")
    if not member_emails:
        _invalid_request("member_emails must be a non-empty list")
    if len(member_emails) > 50:
        _invalid_request(f"Bulk removal cap exceeded ({len(member_emails)} > 50). Process in smaller batches.")

    for email in member_emails:
        _require_email("member_emails", email)

    c = await get_client()
    member_ids: list[str] = []
    not_found: list[str] = []

    for email in member_emails:
        matches = await _members_with_email(c, email)
        # Only one exact match is acted on; no match or several leave that email unresolved.
        if len(matches) == 1:
            member_ids.append(str(matches[0]["memberId"]))
        else:
            not_found.append(email)

    if not member_ids:
        _tool_failure("not_found", "No valid members found", not_found=not_found)

    result = await c.update_team_members(team_id, {"remove": member_ids})
    return json.dumps(
        {
            "team_id": team_id,
            "removed": member_ids,
            "not_found": not_found,
            "api_response": result,
        },
        indent=2,
    )


bulk_remove_team_members = sigma_bulk_remove_team_members


@admin_server.tool(name="list_tenants_paginated", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_tenants_paginated() -> str:
    """List all tenants, following Sigma's cursor pagination to the last page.

    ``GET /v2/tenants`` pages with ``pageSize``/``pageToken`` and answers ``nextPageToken``
    (not ``limit``/``page``/``nextPage``). Returns ``{"total": N, "tenants": [...]}`` with every
    tenant organization.
    """
    c = await get_client()
    all_tenants = await c.auto_paginate_token("/v2/tenants", max_pages=200)
    return json.dumps({"total": len(all_tenants), "tenants": all_tenants}, indent=2)


list_tenants_paginated = sigma_list_tenants_paginated


@admin_server.tool(name="get_tenant_scoped_info", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_tenant_scoped_info(tenant_org_id: str) -> str:
    """Demonstrate tenant token exchange by calling /whoami through a tenant-scoped client.

    Uses RFC 8693 token exchange to obtain a tenant-scoped token, then
    calls the whoami endpoint to verify the scoped identity.
    """
    if not tenant_org_id or not tenant_org_id.strip():
        _invalid_request("tenant_org_id is required")

    c = await get_client()
    tc = await c.for_tenant(tenant_org_id)
    try:
        whoami = await tc.get_current_user()
        return json.dumps(
            {
                "tenant_org_id": tenant_org_id,
                "scoped_identity": whoami,
            },
            indent=2,
        )
    finally:
        await tc.aclose()


get_tenant_scoped_info = sigma_get_tenant_scoped_info


@admin_server.tool(name="api_capabilities", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_api_capabilities() -> str:
    """Describe what the Sigma REST API can and cannot do programmatically."""
    return json.dumps(
        {
            "supported": {
                "data_models_as_code": "Create/update full semantic layers (tables, calculated columns, metrics) from JSON",
                "template_instantiation": "Create workbooks from templates — the primary way to get charts/tables programmatically (or use the Beta /v2/workbooks/spec endpoints for code representation)",
                "save_template_from_workbook": "Capture a workbook's visual design as a reusable template",
                "source_swap": "Repoint a workbook/data model/template at different tables or connections",
                "duplicate_workbook": "Clone an existing workbook",
                "connection_sync": "Force Sigma to re-index a warehouse path so new tables resolve",
                "reports": "Full CRUD, exports, schedules, grants, tags, source swap for reports",
                "deployment_policies": "Manage multi-tenant deployment pipelines with tag-based promotion",
                "lifecycle": "Grants, exports, schedules, materializations, members, teams, tags, workspaces",
            },
            "not_supported": {
                "create_page": "No endpoint exists to add a page to a workbook",
                "create_element": "No endpoint exists to add a chart/table/KPI to a page",
                "workbook_as_code": "Supported by this server via template instantiation; see the Beta /v2/workbooks/spec endpoints for raw layout representation.",
                "set_control_defaults": "Control/parameter default values are UI-only",
            },
            "composite_recipes": {
                "workbooks_deploy_template_to_folder": "Instantiate template + swap sources in one call",
                "elements_materialize_and_wait": "Trigger materialization + poll until done",
                "admin_onboard_member": "Create member + add to teams",
                "admin_bulk_assign_team_members": "Add N members to a team",
                "workbooks_copy_workbook_to_member": "Copy workbook to member's My Documents",
                "workbooks_promote_workbook": "Tag a workbook for version promotion (creates tag if needed)",
                "datasets_sync_all_tables_in_schema": "Sync a full schema path so tables resolve",
            },
            "gotchas": {
                "templateId_on_create_workbook": "POST /v2/workbooks silently ignores templateId. Use POST /v2/templates/save_workbook.",
                "data_model_update_verb": "Use PUT /v2/dataModels/{id}/spec — PATCH and POST both 404.",
                "workbook_deletion": "Use DELETE /v2/files/{inodeId} — there is no delete-workbook endpoint.",
                "sources_endpoint_params": "GET /v2/workbooks/{id}/sources returns 400 if given query params.",
                "regional_base_url": "Ensure you are using your organization's specific regional base URL (e.g. do not use the default aws-api host if your organization is hosted on aws-us-east).",
                "new_schemas": "Call connection sync before referencing newly created warehouse schemas.",
                "swap_source_body": "connectionMapping uses fromId/toId and paths[].fromPath/toPath — not source/target.",
            },
        },
        indent=2,
    )


api_capabilities = sigma_api_capabilities


@admin_server.tool(name="list_all_members", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_all_members() -> str:
    """List ALL members in the organization, automatically following pagination."""
    return json.dumps(await (await get_client()).list_all_members(), indent=2)


list_all_members = sigma_list_all_members


@admin_server.tool(name="list_all_teams", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_all_teams() -> str:
    """List ALL teams in the organization, automatically following pagination."""
    return json.dumps(await (await get_client()).list_all_teams(), indent=2)


list_all_teams = sigma_list_all_teams


@admin_server.tool(name="list_recent_webhooks", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_recent_webhooks(limit: int = 20, event_type: str | None = None) -> str:
    """List recently recorded incoming Sigma webhook events.

    read_only_hint: True
    """
    events = get_recent_webhooks(limit=limit, event_type=event_type)
    return json.dumps({"count": len(events), "events": events}, indent=2)


list_recent_webhooks = sigma_list_recent_webhooks


VALID_ORG_SETTINGS = frozenset(
    {
        "aiChatHistory",
        "auditLogging",
        "bulkCopy",
        "comments",
        "csvUpload",
        "emailBranding",
        "licenseUpgradeRequests",
        "publicEmbeds",
        "sampleConnections",
        "smtp",
        "timezone",
    }
)


@admin_server.tool(name="list_org_workbook_agents", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_org_workbook_agents(page_token: str | None = None, page_size: int | None = None) -> str:
    """List all workbook agents across the organization.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    ``page_token`` resumes from a ``nextPageToken``; ``page_size`` is the page size (spec
    maximum 100, the default).
    """
    c = await get_client()
    result = await c.list_org_workbook_agents(page_token, page_size)
    return json.dumps(result, indent=2)


list_org_workbook_agents = sigma_list_org_workbook_agents


@admin_server.tool(name="get_org_setting", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_org_setting(setting_name: str) -> str:
    """Get organization setting value.

    setting_name: One of aiChatHistory, auditLogging, bulkCopy, comments, csvUpload,
                  emailBranding, licenseUpgradeRequests, publicEmbeds, sampleConnections, smtp, timezone.
    Reading smtp requires Manage email branding.
    """
    if not setting_name or not setting_name.strip():
        _invalid_request("setting_name is required")
    if setting_name not in VALID_ORG_SETTINGS:
        _invalid_request(
            f"Invalid setting_name '{setting_name}'. Must be one of: {', '.join(sorted(VALID_ORG_SETTINGS))}"
        )
    c = await get_client()
    result = await c.get_org_setting(setting_name)
    return json.dumps(result, indent=2)


get_org_setting = sigma_get_org_setting


@admin_server.tool(name="update_org_setting", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_org_setting(setting_name: str, setting_value: dict[str, Any], confirm: bool = False) -> str:
    """Update organization setting value.

    Mutating operation. Requires confirm=True.
    setting_name: One of aiChatHistory, auditLogging, bulkCopy, comments, csvUpload,
                  emailBranding, licenseUpgradeRequests, publicEmbeds, sampleConnections, smtp, timezone.
    setting_value: Dict containing setting fields to update.
    Updating smtp requires Manage email branding. The smtp password is masked in the result.
    """
    if not confirm:
        return _confirm_required("Updating the organization setting")
    if not setting_name or not setting_name.strip():
        _invalid_request("setting_name is required")
    if setting_name not in VALID_ORG_SETTINGS:
        _invalid_request(
            f"Invalid setting_name '{setting_name}'. Must be one of: {', '.join(sorted(VALID_ORG_SETTINGS))}"
        )
    c = await get_client()
    if setting_name == "smtp":
        result = await _call_masking_secrets(
            c.update_org_setting(setting_name, setting_value), frozenset({"password"}), setting_value
        )
    else:
        result = await c.update_org_setting(setting_name, setting_value)
    return json.dumps(result, indent=2)


update_org_setting = sigma_update_org_setting


@admin_server.tool(name="configure_org_ai", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_configure_org_ai(provider_config: dict[str, Any], confirm: bool = False) -> str:
    """Configure the organization AI provider and models.

    Mutating operation. Requires confirm=True.
    provider_config: Provider specification dict (e.g. provider='openAI'/'anthropic'/'gemini'/'snowflake'/'databricks'/'bedrock'/'azureOpenAI').
    """
    if not confirm:
        return _confirm_required("Configuring the organization AI provider")
    if not provider_config:
        _invalid_request("provider_config is required")
    c = await get_client()
    result = await c.configure_org_ai(provider_config)
    return json.dumps(result, indent=2)


configure_org_ai = sigma_configure_org_ai


@admin_server.tool(name="reset_org_email_branding", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_reset_org_email_branding(confirm: bool = False) -> str:
    """Reset the organization email branding settings back to defaults.

    Destructive operation. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    c = await get_client()
    status = await c.reset_org_email_branding()
    return json.dumps({"status": "reset", "statusCode": status}, indent=2)


reset_org_email_branding = sigma_reset_org_email_branding


@admin_server.tool(name="list_allowed_ips", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_allowed_ips(page_token: str | None = None, page_size: int | None = None) -> str:
    """List IP allowlist entries configured for the organization (v3alpha).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    ``page_token`` resumes from a ``nextPageToken``; ``page_size`` is the page size.
    """
    c = await get_client()
    result = await c.list_allowed_ips(page_token, page_size)
    return json.dumps(result, indent=2)


list_allowed_ips = sigma_list_allowed_ips


@admin_server.tool(name="add_allowed_ips", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_add_allowed_ips(entries: list[dict[str, Any]], confirm: bool = False) -> str:
    """Create/add IP allowlist entries for the organization (v3alpha).

    Mutating operation. Requires confirm=True.
    entries: List of dicts, each with 'ip' (IPv4/IPv6 or CIDR), 'scope' ('public-api', 'ui', or 'both'),
             and optional 'description'.
    """
    if not confirm:
        return _confirm_required("Adding IP allowlist entries")
    if not entries:
        _invalid_request("entries list is required and cannot be empty")
    c = await get_client()
    result = await c.batch_create_allowed_ips(entries)
    return json.dumps(result, indent=2)


add_allowed_ips = sigma_add_allowed_ips


@admin_server.tool(name="remove_allowed_ips", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_remove_allowed_ips(entry_ids: list[str], confirm: bool = False) -> str:
    """Delete IP allowlist entries by ID from the organization (v3alpha).

    Destructive operation. Requires confirm=True.
    entry_ids: List of IP allowlist entry ID strings to delete.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    if not entry_ids:
        _invalid_request("entry_ids list is required and cannot be empty")
    c = await get_client()
    result = await c.batch_delete_allowed_ips(entry_ids)
    return json.dumps(result, indent=2)


remove_allowed_ips = sigma_remove_allowed_ips


# Tools for client methods that had none (API coverage audit, 2026-10-20).


@admin_server.tool(name="update_team", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_team(team_id: str, body: dict[str, Any]) -> str:
    """Update a team.

    body may set name, description and visibility.
    """
    _require_ids(team_id=team_id)
    return json.dumps(await (await get_client()).update_team(team_id, body), indent=2)


update_team = sigma_update_team


@admin_server.tool(name="get_user_attribute", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_user_attribute(attribute_id: str) -> str:
    """Get a user attribute's definition."""
    _require_ids(attribute_id=attribute_id)
    return json.dumps(await (await get_client()).get_user_attribute(attribute_id), indent=2)


get_user_attribute = sigma_get_user_attribute


@admin_server.tool(name="update_user_attribute", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_user_attribute(attribute_id: str, body: dict[str, Any]) -> str:
    """Update a user attribute's definition.

    body may set userAttributeName, description and defaultValue.
    """
    _require_ids(attribute_id=attribute_id)
    return json.dumps(await (await get_client()).update_user_attribute(attribute_id, body), indent=2)


update_user_attribute = sigma_update_user_attribute


@admin_server.tool(name="delete_user_attribute", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_user_attribute(attribute_id: str, confirm: bool = False) -> str:
    """Delete a user attribute and every assignment of it. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(attribute_id=attribute_id)
    code = await (await get_client()).delete_user_attribute(attribute_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_user_attribute = sigma_delete_user_attribute


@admin_server.tool(name="set_user_attribute_for_users", annotations=ANNOTATION_IDEMPOTENT, tags={"admin", "idempotent"})
@sigma_tool
async def sigma_set_user_attribute_for_users(attribute_id: str, assignments: list[dict[str, Any]]) -> str:
    """Set a user attribute value for specific users.

    assignments: List of objects, each with 'userId' (str) and 'value' (str).
    Example: [{"userId": "abc123", "value": "US"}]
    """
    _require_ids(attribute_id=attribute_id)
    if not assignments:
        _invalid_request("assignments must list at least one {userId, value}")
    body = {
        "assignments": [
            {"userId": a["userId"], "value": {"type": "string", "val": str(a["value"])}} for a in assignments
        ]
    }
    return json.dumps(await (await get_client()).set_user_attribute_for_users(attribute_id, body), indent=2)


set_user_attribute_for_users = sigma_set_user_attribute_for_users


@admin_server.tool(name="create_account_type", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_account_type(body: dict[str, Any]) -> str:
    """Create an account type.

    body requires name, description and permissions.
    """
    _require_body_fields(body, "name", "description", "permissions")
    return json.dumps(await (await get_client()).create_account_type(body), indent=2)


create_account_type = sigma_create_account_type


@admin_server.tool(name="delete_account_type", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_account_type(account_type_id: str, confirm: bool = False) -> str:
    """Delete an account type. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(account_type_id=account_type_id)
    code = await (await get_client()).delete_account_type(account_type_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_account_type = sigma_delete_account_type


@admin_server.tool(name="get_grant", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_grant(grant_id: str) -> str:
    """Get a grant by ID."""
    _require_ids(grant_id=grant_id)
    return json.dumps(await (await get_client()).get_grant(grant_id), indent=2)


get_grant = sigma_get_grant


@admin_server.tool(name="delete_grant", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_grant(grant_id: str, confirm: bool = False) -> str:
    """Delete a grant by ID. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(grant_id=grant_id)
    code = await (await get_client()).delete_grant(grant_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_grant = sigma_delete_grant


@admin_server.tool(name="update_deployment", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_deployment(policy_id: str, body: dict[str, Any]) -> str:
    """Update a deployment policy.

    body may set name, nameInTenant, sourceSwapPolicies, copyInputTableData and useDependenciesWorkspace.
    """
    _require_ids(policy_id=policy_id)
    return json.dumps(await (await get_client()).update_deployment(policy_id, body), indent=2)


update_deployment = sigma_update_deployment


@admin_server.tool(name="remove_deployment_document", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_remove_deployment_document(policy_id: str, inode_id: str, confirm: bool = False) -> str:
    """Remove a document from a deployment policy. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(policy_id=policy_id, inode_id=inode_id)
    code = await (await get_client()).remove_deployment_document(policy_id, inode_id)
    return json.dumps({"status": "deleted", "statusCode": code})


remove_deployment_document = sigma_remove_deployment_document


@admin_server.tool(name="list_deployable_tenants", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_deployable_tenants() -> str:
    """List the tenant organizations deployments can target.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_deployable_tenants(), indent=2)


list_deployable_tenants = sigma_list_deployable_tenants


@admin_server.tool(name="list_deployment_tenants", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_deployment_tenants(policy_id: str) -> str:
    """List the tenants a deployment policy deploys to.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(policy_id=policy_id)
    return json.dumps(await (await get_client()).list_deployment_tenants(policy_id), indent=2)


list_deployment_tenants = sigma_list_deployment_tenants


@admin_server.tool(name="add_deployment_tenant", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_add_deployment_tenant(policy_id: str, body: dict[str, Any]) -> str:
    """Add a tenant to a deployment policy.

    body requires tenantOrganizationId.
    """
    _require_ids(policy_id=policy_id)
    _require_body_fields(body, "tenantOrganizationId")
    return json.dumps(await (await get_client()).add_deployment_tenant(policy_id, body), indent=2)


add_deployment_tenant = sigma_add_deployment_tenant


@admin_server.tool(name="remove_deployment_tenant", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_remove_deployment_tenant(policy_id: str, tenant_org_id: str, confirm: bool = False) -> str:
    """Remove a tenant from a deployment policy. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(policy_id=policy_id, tenant_org_id=tenant_org_id)
    code = await (await get_client()).remove_deployment_tenant(policy_id, tenant_org_id)
    return json.dumps({"status": "deleted", "statusCode": code})


remove_deployment_tenant = sigma_remove_deployment_tenant


@admin_server.tool(name="update_tenant", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_tenant(tenant_id: str, body: dict[str, Any]) -> str:
    """Update a tenant organization.

    body may set tenantOrganizationName and tenantOrganizationSlug.
    """
    _require_ids(tenant_id=tenant_id)
    return json.dumps(await (await get_client()).update_tenant(tenant_id, body), indent=2)


update_tenant = sigma_update_tenant


@admin_server.tool(name="delete_tenant", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_tenant(tenant_id: str, confirm: bool = False) -> str:
    """Delete a tenant organization. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(tenant_id=tenant_id)
    code = await (await get_client()).delete_tenant(tenant_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_tenant = sigma_delete_tenant


@admin_server.tool(
    name="list_tenant_deployment_capabilities", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"}
)
@sigma_tool
async def sigma_list_tenant_deployment_capabilities(tenant_org_id: str) -> str:
    """List which tenant organizations a tenant can deploy to.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    _require_ids(tenant_org_id=tenant_org_id)
    return json.dumps(await (await get_client()).list_tenant_deployment_capabilities(tenant_org_id), indent=2)


list_tenant_deployment_capabilities = sigma_list_tenant_deployment_capabilities


@admin_server.tool(name="batch_add_tenant_capabilities", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_batch_add_tenant_capabilities(tenant_org_id: str, body: dict[str, Any]) -> str:
    """Let a tenant deploy to more tenant organizations.

    body requires deployToTenantOrganizationIds (list of tenant organization IDs).
    """
    _require_ids(tenant_org_id=tenant_org_id)
    _require_body_fields(body, "deployToTenantOrganizationIds")
    return json.dumps(await (await get_client()).batch_add_tenant_capabilities(tenant_org_id, body), indent=2)


batch_add_tenant_capabilities = sigma_batch_add_tenant_capabilities


@admin_server.tool(
    name="batch_remove_tenant_capabilities", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_batch_remove_tenant_capabilities(
    tenant_org_id: str, body: dict[str, Any], confirm: bool = False
) -> str:
    """Stop a tenant deploying to some tenant organizations. Requires confirm=True.

    body requires deployToTenantOrganizationIds (list of tenant organization IDs).
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(tenant_org_id=tenant_org_id)
    _require_body_fields(body, "deployToTenantOrganizationIds")
    return json.dumps(await (await get_client()).batch_remove_tenant_capabilities(tenant_org_id, body), indent=2)


batch_remove_tenant_capabilities = sigma_batch_remove_tenant_capabilities


@admin_server.tool(name="create_api_connector", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_api_connector(body: dict[str, Any]) -> str:
    """Create an API connector.

    body requires name and params and may set description, config and authId.
    """
    _require_body_fields(body, "name", "params")
    return json.dumps(await (await get_client()).create_api_connector(body), indent=2)


create_api_connector = sigma_create_api_connector


@admin_server.tool(name="update_api_connector", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_api_connector(connector_id: str, body: dict[str, Any]) -> str:
    """Update an API connector.

    body may set name, description, params, config and authId.
    """
    _require_ids(connector_id=connector_id)
    return json.dumps(await (await get_client()).update_api_connector(connector_id, body), indent=2)


update_api_connector = sigma_update_api_connector


@admin_server.tool(name="delete_api_connector", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_api_connector(connector_id: str, confirm: bool = False) -> str:
    """Delete an API connector. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(connector_id=connector_id)
    code = await (await get_client()).delete_api_connector(connector_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_api_connector = sigma_delete_api_connector


@admin_server.tool(name="list_api_credentials", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_api_credentials() -> str:
    """List the API credentials API connectors use (metadata only).

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page and ``nextPageToken`` null, since every page is read.
    """
    return json.dumps(await (await get_client()).list_api_credentials(), indent=2)


list_api_credentials = sigma_list_api_credentials


@admin_server.tool(name="get_api_credential", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_api_credential(credential_id: str) -> str:
    """Get an API credential's metadata."""
    _require_ids(credential_id=credential_id)
    return json.dumps(await (await get_client()).get_api_credential(credential_id), indent=2)


get_api_credential = sigma_get_api_credential


@admin_server.tool(name="create_api_credential", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_api_credential(body: dict[str, Any]) -> str:
    """Create an API credential for API connectors.

    body requires name, allowlist and credential, and may set description. The credential holds a secret: pass
    it only from the user's own input.
    """
    _require_body_fields(body, "name", "allowlist", "credential")
    client = await get_client()
    result = await _call_masking_secrets(
        client.create_api_credential(body), API_CREDENTIAL_SECRET_FIELDS, body.get("credential")
    )
    return json.dumps(result, indent=2)


create_api_credential = sigma_create_api_credential


@admin_server.tool(name="update_api_credential", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_api_credential(credential_id: str, body: dict[str, Any]) -> str:
    """Update an API credential.

    Every update, including a rename, must include the full ``credential`` and a non-empty
    ``allowlist``. The provided authentication details and allowlist replace the stored values.
    ``allowlist`` is hostname glob patterns; a wildcard must replace the subdomain of a specific
    domain, and ``*`` and ``*.com`` are rejected. Optional ``expectedCredentialRevision`` (string
    or null) is the ``credentialRevision`` last retrieved for this credential; if the credential
    has been updated since, the update fails. Omitted ``name`` and ``description`` are left
    unchanged. The credential holds a secret: pass it only from the user's own input.
    """
    _require_ids(credential_id=credential_id)
    _require_body_fields(body, "allowlist", "credential")
    client = await get_client()
    result = await _call_masking_secrets(
        client.update_api_credential(credential_id, body), API_CREDENTIAL_SECRET_FIELDS, body.get("credential")
    )
    return json.dumps(result, indent=2)


update_api_credential = sigma_update_api_credential


@admin_server.tool(name="delete_api_credential", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_api_credential(credential_id: str, confirm: bool = False) -> str:
    """Delete an API credential. Requires confirm=True. API connectors that use it stop authenticating."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(credential_id=credential_id)
    code = await (await get_client()).delete_api_credential(credential_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_api_credential = sigma_delete_api_credential


@admin_server.tool(name="get_translation", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_translation(lng: str) -> str:
    """Get the organization translation file for a language code (e.g. 'fr')."""
    _require_ids(lng=lng)
    return json.dumps(await (await get_client()).get_translation(lng), indent=2)


get_translation = sigma_get_translation


@admin_server.tool(name="get_translation_variant", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_translation_variant(lng: str, variant: str) -> str:
    """Get the organization translation file for a language code and variant."""
    _require_ids(lng=lng, variant=variant)
    return json.dumps(await (await get_client()).get_translation_variant(lng, variant), indent=2)


get_translation_variant = sigma_get_translation_variant


@admin_server.tool(name="create_translation", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_translation(lng: str, body: dict[str, Any]) -> str:
    """Create the organization translation file for a language code.

    body may set translations (key to translated string) and lng_variant.
    """
    _require_ids(lng=lng)
    return json.dumps(await (await get_client()).create_translation(lng, body), indent=2)


create_translation = sigma_create_translation


@admin_server.tool(name="update_translation", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_translation(lng: str, body: dict[str, Any]) -> str:
    """Replace the organization translation file for a language code.

    body requires translations.
    """
    _require_ids(lng=lng)
    _require_body_fields(body, "translations")
    return json.dumps(await (await get_client()).update_translation(lng, body), indent=2)


update_translation = sigma_update_translation


@admin_server.tool(name="update_translation_variant", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_translation_variant(lng: str, variant: str, body: dict[str, Any]) -> str:
    """Replace the organization translation file for a language code and variant.

    body requires translations.
    """
    _require_ids(lng=lng, variant=variant)
    _require_body_fields(body, "translations")
    return json.dumps(await (await get_client()).update_translation_variant(lng, variant, body), indent=2)


update_translation_variant = sigma_update_translation_variant


@admin_server.tool(name="delete_translation", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_translation(lng: str, confirm: bool = False) -> str:
    """Delete the organization translation file for a language code. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(lng=lng)
    code = await (await get_client()).delete_translation(lng)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_translation = sigma_delete_translation


@admin_server.tool(name="delete_translation_variant", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_translation_variant(lng: str, variant: str, confirm: bool = False) -> str:
    """Delete the organization translation file for a language code and variant. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(lng=lng, variant=variant)
    code = await (await get_client()).delete_translation_variant(lng, variant)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_translation_variant = sigma_delete_translation_variant


@admin_server.tool(name="list_member_schedules", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_member_schedules(member_id: str) -> str:
    """List the scheduled exports a member owns.

    Follows Sigma's pagination to the last page and returns the keys of Sigma's page: ``entries``
    from every page, ``total`` when Sigma sends it (Sigma's value), and ``nextPage`` null (``hasMore``
    false where Sigma sends it) since every page is read.
    """
    _require_ids(member_id=member_id)
    return json.dumps(await (await get_client()).list_member_schedules(member_id), indent=2)


list_member_schedules = sigma_list_member_schedules


@admin_server.tool(name="revoke_member_tokens", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_revoke_member_tokens(member_id: str, confirm: bool = False) -> str:
    """Revoke a member's OAuth refresh tokens (OIDC single sign-on and warehouse connections). Requires confirm=True.

    Sigma can no longer issue new access tokens for the member; the current session and already-issued access
    tokens last until their normal expiry.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(member_id=member_id)
    return json.dumps(await (await get_client()).revoke_member_tokens(member_id), indent=2)


revoke_member_tokens = sigma_revoke_member_tokens


def _paged(data: Any) -> str:
    return json.dumps(data, indent=2)


@admin_server.tool(name="list_client_credentials", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_client_credentials(page_token: str | None = None, page_size: int | None = None) -> str:
    """Admin: needs API credentials owned by an Admin account type user. List API client credentials.

    Distinct from the API-connector credentials at /v2/api-credentials. Follows nextPageToken.
    page_token resumes from a nextPageToken; page_size is the page size.
    """
    return _paged(await (await get_client()).list_client_credentials(page_token, page_size))


list_client_credentials = sigma_list_client_credentials


@admin_server.tool(name="create_client_credential", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_client_credential(body: dict[str, Any], confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Create an API client credential.

    body requires ownerId and name, and may set description and scopes. The clientSecret is shown
    once and must be stored immediately. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the API client credential")
    _require_body_fields(body, "ownerId", "name")
    return _paged(await (await get_client()).create_client_credential(body))


create_client_credential = sigma_create_client_credential


@admin_server.tool(name="delete_client_credential", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_client_credential(client_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Delete an API client credential.

    Requires confirm=True. Distinct from deleting an API-connector credential.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(client_id=client_id)
    code = await (await get_client()).delete_client_credential(client_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_client_credential = sigma_delete_client_credential


@admin_server.tool(name="list_json_web_keys", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_json_web_keys(page_token: str | None = None, page_size: int | None = None) -> str:
    """List JSON Web Keys across the organization. Any user can read. Follows nextPageToken."""
    return _paged(await (await get_client()).list_json_web_keys(page_token, page_size))


list_json_web_keys = sigma_list_json_web_keys


@admin_server.tool(name="list_jwk_set_keys", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_jwk_set_keys(jwk_set_id: str) -> str:
    """List JSON Web Keys in one set. Any user can read."""
    _require_ids(jwk_set_id=jwk_set_id)
    return _paged(await (await get_client()).list_jwk_set_keys(jwk_set_id))


list_jwk_set_keys = sigma_list_jwk_set_keys


@admin_server.tool(name="create_jwk_set", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_jwk_set(body: dict[str, Any] | None = None, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Create a JWK set with an active key.

    body may set validForDays. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the JWK set")
    return _paged(await (await get_client()).create_jwk_set(body or {}))


create_jwk_set = sigma_create_jwk_set


@admin_server.tool(name="create_json_web_key", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_json_web_key(jwk_set_id: str, body: dict[str, Any] | None = None, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Create a JSON Web Key in a set.

    body may set validForDays. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the JSON Web Key")
    _require_ids(jwk_set_id=jwk_set_id)
    return _paged(await (await get_client()).create_json_web_key(jwk_set_id, body or {}))


create_json_web_key = sigma_create_json_web_key


@admin_server.tool(name="activate_json_web_key", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_activate_json_web_key(jwk_set_id: str, json_web_key_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Activate a JSON Web Key.

    Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Activating the JSON Web Key")
    _require_ids(jwk_set_id=jwk_set_id, json_web_key_id=json_web_key_id)
    return _paged(await (await get_client()).activate_json_web_key(jwk_set_id, json_web_key_id))


activate_json_web_key = sigma_activate_json_web_key


@admin_server.tool(name="delete_jwk_set", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_jwk_set(jwk_set_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Delete a JWK set. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(jwk_set_id=jwk_set_id)
    code = await (await get_client()).delete_jwk_set(jwk_set_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_jwk_set = sigma_delete_jwk_set


@admin_server.tool(name="delete_json_web_key", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_json_web_key(jwk_set_id: str, json_web_key_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Delete a JSON Web Key. Requires confirm=True."""
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(jwk_set_id=jwk_set_id, json_web_key_id=json_web_key_id)
    code = await (await get_client()).delete_json_web_key(jwk_set_id, json_web_key_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_json_web_key = sigma_delete_json_web_key


@admin_server.tool(name="list_saml_service_providers", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_saml_service_providers(page_token: str | None = None, page_size: int | None = None) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    List SAML service providers. Follows nextPageToken.
    """
    return _paged(await (await get_client()).list_saml_service_providers(page_token, page_size))


list_saml_service_providers = sigma_list_saml_service_providers


@admin_server.tool(name="list_saml_certificates", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_saml_certificates(
    saml_service_provider_id: str, page_token: str | None = None, page_size: int | None = None
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    List certificates for a SAML service provider. Follows nextPageToken.
    """
    _require_ids(saml_service_provider_id=saml_service_provider_id)
    return _paged(await (await get_client()).list_saml_certificates(saml_service_provider_id, page_token, page_size))


list_saml_certificates = sigma_list_saml_certificates


@admin_server.tool(name="get_saml_certificate", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_saml_certificate(saml_service_provider_id: str, certificate_id: str) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Get one SAML service provider certificate.
    """
    _require_ids(saml_service_provider_id=saml_service_provider_id, certificate_id=certificate_id)
    return _paged(await (await get_client()).get_saml_certificate(saml_service_provider_id, certificate_id))


get_saml_certificate = sigma_get_saml_certificate


@admin_server.tool(name="create_saml_certificate", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_saml_certificate(
    saml_service_provider_id: str, body: dict[str, Any], confirm: bool = False
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Create a SAML service provider certificate. body requires purpose and validForDays. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the SAML certificate")
    _require_ids(saml_service_provider_id=saml_service_provider_id)
    _require_body_fields(body, "purpose", "validForDays")
    return _paged(await (await get_client()).create_saml_certificate(saml_service_provider_id, body))


create_saml_certificate = sigma_create_saml_certificate


@admin_server.tool(name="activate_saml_certificate", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_activate_saml_certificate(
    saml_service_provider_id: str, certificate_id: str, confirm: bool = False
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Activate a SAML service provider certificate. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Activating the SAML certificate")
    _require_ids(saml_service_provider_id=saml_service_provider_id, certificate_id=certificate_id)
    return _paged(await (await get_client()).activate_saml_certificate(saml_service_provider_id, certificate_id))


activate_saml_certificate = sigma_activate_saml_certificate


@admin_server.tool(
    name="deactivate_saml_certificate", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_deactivate_saml_certificate(
    saml_service_provider_id: str, certificate_id: str, confirm: bool = False
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Deactivate a SAML service provider certificate. Deactivating a certificate can lock users out of SSO.
    Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(saml_service_provider_id=saml_service_provider_id, certificate_id=certificate_id)
    return _paged(await (await get_client()).deactivate_saml_certificate(saml_service_provider_id, certificate_id))


deactivate_saml_certificate = sigma_deactivate_saml_certificate


@admin_server.tool(name="delete_saml_certificate", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_saml_certificate(
    saml_service_provider_id: str, certificate_id: str, confirm: bool = False
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Remove a SAML service provider certificate. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(saml_service_provider_id=saml_service_provider_id, certificate_id=certificate_id)
    code = await (await get_client()).delete_saml_certificate(saml_service_provider_id, certificate_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_saml_certificate = sigma_delete_saml_certificate


@admin_server.tool(name="list_plugins", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_plugins(page_token: str | None = None, page_size: int | None = None) -> str:
    """Admin: needs API credentials owned by an Admin account type user. List plugins. Follows nextPageToken."""
    return _paged(await (await get_client()).list_plugins(page_token, page_size))


list_plugins = sigma_list_plugins


@admin_server.tool(name="list_custom_functions", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_custom_functions(page_token: str | None = None, page_size: StrictInt | None = None) -> str:
    """Admin: needs API credentials owned by an Admin account type user. List custom functions.

    Each entry has ``customFunctionId`` and ``name``. Follows nextPageToken. ``page_token`` resumes
    from a ``nextPageToken``; ``page_size`` is 1-1000 (default 200). Non-integers, including bool and
    numeric strings, are refused at input validation.
    See https://help.sigmacomputing.com/reference/list-custom-functions.
    """
    if page_size is not None and (isinstance(page_size, bool) or not 1 <= page_size <= 1000):
        _invalid_request("page_size must be an integer from 1 to 1000")
    return _paged(await (await get_client()).list_custom_functions(page_token, page_size))


list_custom_functions = sigma_list_custom_functions


@admin_server.tool(name="get_plugin", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_plugin(plugin_id: str) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Get a plugin."""
    _require_ids(plugin_id=plugin_id)
    return _paged(await (await get_client()).get_plugin(plugin_id))


get_plugin = sigma_get_plugin


@admin_server.tool(name="create_plugin", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_plugin(body: dict[str, Any]) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Requires Admin or Manage plugins.

    Create a plugin. body requires name, and may set description, devUrl and url.
    """
    _require_body_fields(body, "name")
    return _paged(await (await get_client()).create_plugin(body))


create_plugin = sigma_create_plugin


@admin_server.tool(name="update_plugin", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_plugin(plugin_id: str, body: dict[str, Any]) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Requires Admin or Manage plugins.

    Update a plugin. body may set name, description and devUrl.
    """
    _require_ids(plugin_id=plugin_id)
    return _paged(await (await get_client()).update_plugin(plugin_id, body))


update_plugin = sigma_update_plugin


@admin_server.tool(name="delete_plugin", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_plugin(plugin_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Requires Admin or Manage plugins.

    Delete a plugin. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(plugin_id=plugin_id)
    code = await (await get_client()).delete_plugin(plugin_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_plugin = sigma_delete_plugin


@admin_server.tool(name="reset_org_smtp", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_reset_org_smtp(confirm: bool = False) -> str:
    """Resets the SMTP settings to Sigma defaults, including senderName, replyToAddress and globalBccAddresses.

    Requires Manage email branding. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).reset_org_smtp()
    return json.dumps({"status": "reset", "statusCode": code})


reset_org_smtp = sigma_reset_org_smtp


@admin_server.tool(name="list_export_email_templates", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_export_email_templates(page: str | None = None, limit: int | None = None) -> str:
    """Admin: needs API credentials owned by an Admin account type user. List export email templates.

    Follows nextPage. page resumes from a nextPage; limit is the page size.
    """
    return _paged(await (await get_client()).list_export_email_templates(page, limit))


list_export_email_templates = sigma_list_export_email_templates


@admin_server.tool(name="list_storage_integrations", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_storage_integrations() -> str:
    """Admin: needs API credentials owned by an Admin account type user. List storage integrations."""
    return _paged(await (await get_client()).list_storage_integrations())


list_storage_integrations = sigma_list_storage_integrations


@admin_server.tool(name="create_storage_integration", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_storage_integration(body: dict[str, Any], confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Create a storage integration.

    body is one of the s3, gcs or azure shapes. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the storage integration")
    return _paged(await (await get_client()).create_storage_integration(body))


create_storage_integration = sigma_create_storage_integration


@admin_server.tool(name="update_storage_integration", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_storage_integration(
    storage_integration_id: str, body: dict[str, Any], confirm: bool = False
) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Update a storage integration.

    body is one of the s3, gcs or azure shapes. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Updating the storage integration")
    _require_ids(storage_integration_id=storage_integration_id)
    return _paged(await (await get_client()).update_storage_integration(storage_integration_id, body))


update_storage_integration = sigma_update_storage_integration


@admin_server.tool(name="delete_storage_integration", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_storage_integration(storage_integration_id: str, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Delete a storage integration.

    Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(storage_integration_id=storage_integration_id)
    code = await (await get_client()).delete_storage_integration(storage_integration_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_storage_integration = sigma_delete_storage_integration


@admin_server.tool(name="get_audit_log_storage", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_audit_log_storage() -> str:
    """Admin: needs API credentials owned by an Admin account type user. Get the audit logging storage integration."""
    return _paged(await (await get_client()).get_audit_log_storage())


get_audit_log_storage = sigma_get_audit_log_storage


@admin_server.tool(name="create_audit_log_storage", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_create_audit_log_storage(body: dict[str, Any], confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Create the audit logging storage integration.

    body is one of the s3, azure or gcs shapes. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Creating the audit logging storage integration")
    return _paged(await (await get_client()).create_audit_log_storage(body))


create_audit_log_storage = sigma_create_audit_log_storage


@admin_server.tool(name="update_audit_log_storage", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_update_audit_log_storage(body: dict[str, Any], confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Update the audit logging storage integration.

    body requires allowedLocation and updateScheduledExports. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Updating the audit logging storage integration")
    _require_body_fields(body, "allowedLocation", "updateScheduledExports")
    return _paged(await (await get_client()).update_audit_log_storage(body))


update_audit_log_storage = sigma_update_audit_log_storage


@admin_server.tool(name="delete_audit_log_storage", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"})
@sigma_tool
async def sigma_delete_audit_log_storage(delete_scheduled_exports: bool | None = None, confirm: bool = False) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Delete the audit logging storage integration.

    Sigma answers 202. delete_scheduled_exports is the deleteScheduledExports query flag. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    code = await (await get_client()).delete_audit_log_storage(delete_scheduled_exports)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_audit_log_storage = sigma_delete_audit_log_storage


@admin_server.tool(name="list_ai_budget_assignments", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_ai_budget_assignments(
    page_token: str | None = None,
    page_size: int | None = None,
    assignment_type: str | None = None,
    member_id: str | None = None,
    team_id: str | None = None,
    account_type_id: str | None = None,
) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    List AI budget assignments. assignment_type is the type query parameter. Follows nextPageToken.
    """
    result = await (await get_client()).list_ai_budget_assignments(
        page_token, page_size, assignment_type, member_id, team_id, account_type_id
    )
    return _paged(result)


list_ai_budget_assignments = sigma_list_ai_budget_assignments


@admin_server.tool(name="assign_ai_budget", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_assign_ai_budget(body: dict[str, Any], confirm: bool = False) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Assign an AI budget. body requires assignee and monthlyBudgetCents. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Assigning the AI budget")
    _require_body_fields(body, "assignee", "monthlyBudgetCents")
    return _paged(await (await get_client()).assign_ai_budget(body))


assign_ai_budget = sigma_assign_ai_budget


@admin_server.tool(
    name="delete_ai_budget_assignment", annotations=ANNOTATION_DESTRUCTIVE, tags={"admin", "destructive"}
)
@sigma_tool
async def sigma_delete_ai_budget_assignment(assignment_id: str, confirm: bool = False) -> str:
    """Beta: Sigma marks this a beta feature. Admin: needs API credentials owned by an Admin account type user.

    Delete an AI budget assignment. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("This destructive operation")
    _require_ids(assignment_id=assignment_id)
    code = await (await get_client()).delete_ai_budget_assignment(assignment_id)
    return json.dumps({"status": "deleted", "statusCode": code})


delete_ai_budget_assignment = sigma_delete_ai_budget_assignment


@admin_server.tool(name="list_account_type_permissions", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_account_type_permissions(account_type_id: str) -> str:
    """Admin: needs API credentials owned by an Admin account type user. List permissions on an account type."""
    _require_ids(account_type_id=account_type_id)
    return _paged(await (await get_client()).list_account_type_permissions(account_type_id))


list_account_type_permissions = sigma_list_account_type_permissions


@admin_server.tool(
    name="update_account_type_permissions", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"}
)
@sigma_tool
async def sigma_update_account_type_permissions(
    account_type_id: str, body: dict[str, Any], confirm: bool = False
) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Update permissions on an account type.

    body may set add and remove. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Updating the account type permissions")
    _require_ids(account_type_id=account_type_id)
    return _paged(await (await get_client()).update_account_type_permissions(account_type_id, body))


update_account_type_permissions = sigma_update_account_type_permissions


@admin_server.tool(name="list_team_user_attributes", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_team_user_attributes(team_id: str, page: str | None = None, limit: int | None = None) -> str:
    """List user attributes assigned to a team. Follows nextPage."""
    _require_ids(team_id=team_id)
    return _paged(await (await get_client()).list_team_user_attributes(team_id, page, limit))


list_team_user_attributes = sigma_list_team_user_attributes


@admin_server.tool(name="list_tenant_workbooks", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_list_tenant_workbooks(
    tenant_organization_id: str,
    parent_workbook_id: str | None = None,
    deployment_policy_id: str | None = None,
) -> str:
    """Admin: needs API credentials owned by an Admin account type user. Get a workbook deployed in a tenant.

    Filters: parent_workbook_id (parentWorkbookId) and deployment_policy_id (deploymentPolicyId).
    """
    _require_ids(tenant_organization_id=tenant_organization_id)
    result = await (await get_client()).list_tenant_workbooks(
        tenant_organization_id, parent_workbook_id, deployment_policy_id
    )
    return _paged(result)


list_tenant_workbooks = sigma_list_tenant_workbooks


@admin_server.tool(name="get_webhook_schema", annotations=ANNOTATION_READ_ONLY, tags={"admin", "read_only"})
@sigma_tool
async def sigma_get_webhook_schema(workbook_id: str, sequence_id: str) -> str:
    """Beta: Sigma marks this a beta feature. Retrieve the message schema for a webhook."""
    _require_ids(workbook_id=workbook_id, sequence_id=sequence_id)
    return _paged(await (await get_client()).get_webhook_schema(workbook_id, sequence_id))


get_webhook_schema = sigma_get_webhook_schema


@admin_server.tool(name="send_webhook", annotations=ANNOTATION_WRITE_SAFE, tags={"admin", "mutation"})
@sigma_tool
async def sigma_send_webhook(workbook_id: str, sequence_id: str, body: dict[str, Any], confirm: bool = False) -> str:
    """Beta: Sigma marks this a beta feature. Post data to a webhook endpoint.

    body is a JSON object matching the webhook specification configured in Sigma. Requires confirm=True.
    """
    if not confirm:
        return _confirm_required("Sending the webhook")
    _require_ids(workbook_id=workbook_id, sequence_id=sequence_id)
    return _paged(await (await get_client()).send_webhook(workbook_id, sequence_id, body))


send_webhook = sigma_send_webhook
