"""``update_api_credential`` requires allowlist and credential on every update.

Sigma's ``PATCH /v2/api-credentials/{apiCredentialId}`` requires both fields even for a
rename. Missing fields fail before any request; a valid body is forwarded; secrets in an
echoed result stay masked.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sigma_mcp import server
from sigma_mcp.client import SigmaClient
from sigma_mcp.errors import MASK
from sigma_mcp.tools.admin import sigma_update_api_credential

BASE = "https://api.sigmacomputing.com"

CREDENTIAL = {"authMethod": "bearer", "bearer": {"token": "tok-S3cret-update"}}
VALID_BODY: dict[str, Any] = {
    "name": "Renamed credential",
    "allowlist": ["api.example.com"],
    "credential": CREDENTIAL,
}


@pytest.fixture
def http() -> Iterator[AsyncMock]:
    c = SigmaClient("cid", "csecret", BASE, max_retries=0)
    c._token = "tok"
    c._token_expiry = time.time() + 3600
    mock = AsyncMock()
    c._http = mock
    server._client = c
    yield mock
    server._client = None


async def test_missing_allowlist_is_rejected(http: AsyncMock) -> None:
    body = {"name": "Renamed credential", "credential": CREDENTIAL}
    with pytest.raises(ToolError, match="allowlist"):
        await sigma_update_api_credential("cred-1", body)
    http.request.assert_not_called()


async def test_missing_credential_is_rejected(http: AsyncMock) -> None:
    body = {"name": "Renamed credential", "allowlist": ["api.example.com"]}
    with pytest.raises(ToolError, match="credential"):
        await sigma_update_api_credential("cred-1", body)
    http.request.assert_not_called()


async def test_valid_update_passes_through(http: AsyncMock) -> None:
    http.request.return_value = httpx.Response(200, json={"apiCredentialId": "cred-1", "name": "Renamed credential"})
    out = json.loads(await sigma_update_api_credential("cred-1", VALID_BODY))
    args, kw = http.request.call_args
    assert args[0] == "PATCH"
    assert args[1] == f"{BASE}/v2/api-credentials/cred-1"
    assert kw["json"] == VALID_BODY
    assert out == {"apiCredentialId": "cred-1", "name": "Renamed credential"}


async def test_update_masks_echoed_secret(http: AsyncMock) -> None:
    secret = CREDENTIAL["bearer"]["token"]
    echo = {"apiCredentialId": "cred-1", "credential": CREDENTIAL, "note": f"stored {secret}"}
    http.request.return_value = httpx.Response(200, json=echo)
    text = await sigma_update_api_credential("cred-1", VALID_BODY)
    assert secret not in text
    assert MASK in text
    assert "cred-1" in text
    assert http.request.call_args[1]["json"]["credential"] == CREDENTIAL
