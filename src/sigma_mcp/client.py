"""Sigma Computing REST API client (async).

Covers the Sigma REST operations the methods below call. Handles OAuth token lifecycle
and provides typed methods organized by resource domain.

Gotchas discovered through production use:
- POST /v2/workbooks with templateId is SILENTLY IGNORED. Use POST /v2/templates/save_workbook.
- Data model update is PUT /v2/dataModels/{id}/spec (not PATCH).
- Workbook deletion is DELETE /v2/files/{inodeId} (no delete-workbook endpoint).
- GET /v2/workbooks/{id}/sources rejects query params (400 on ?limit=).
- New schemas need POST /v2/connections/{id}/sync before API can resolve paths.
- The base URL must be region-specific (e.g. api.us-a.aws.sigmacomputing.com).
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import datetime
import email.utils
import ipaddress
import json
import os
import random
import re
import socket
import ssl
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from urllib.parse import quote, urlparse

import httpcore
import httpx
from httpx import Response
from pydantic import BaseModel

from sigma_mcp import __version__
from sigma_mcp.config import settings

from .errors import SigmaAPIError

# An upstream error body kept as text is capped here, not at the 500 characters a tool result
# shows: SigmaAPIError.to_dict masks secrets first and cuts after, so a cut never splits one.
_ERROR_TEXT_CAP = 65_536

# JSON type alias for return annotations
JSONValue = dict[str, Any] | list[Any] | str | int | float | bool | None


# Request records for POST /v2/gitIntegration/tagRepository (tagGitRepository). Field names are the
# wire keys; every field is required and only the two version-tag IDs are nullable, per the spec.
class GitSourcePathMapping(BaseModel):
    """One ``sourceMappingConfig[].paths[]`` item: the source path to swap from and the path to swap to."""

    fromPath: list[str]
    toPath: list[str]


class GitSourceMapping(BaseModel):
    """One ``sourceMappingConfig[]`` item: swap sources from one connection to another when tagging."""

    fromConnectionId: str
    toConnectionId: str
    paths: list[GitSourcePathMapping]


class DataModelSourceTaggedVersion(BaseModel):
    """One ``dataModelSourceTaggedVersions[]`` item: which tagged version of a data model to use as the source."""

    dataModelId: str
    fromVersionTagId: str | None
    toVersionTagId: str | None


# Regional base URLs
REGIONS = {
    "aws-us-west": "https://aws-api.sigmacomputing.com",
    "aws-us-east": "https://api.us-a.aws.sigmacomputing.com",
    "aws-ca": "https://api.ca.aws.sigmacomputing.com",
    "aws-eu": "https://api.eu.aws.sigmacomputing.com",
    "aws-uk": "https://api.uk.aws.sigmacomputing.com",
    "aws-au": "https://api.au.aws.sigmacomputing.com",
    "azure-us": "https://api.us.azure.sigmacomputing.com",
    "azure-eu": "https://api.eu.azure.sigmacomputing.com",
    "azure-ca": "https://api.ca.azure.sigmacomputing.com",
    "azure-uk": "https://api.uk.azure.sigmacomputing.com",
    "azure-au": "https://api.au.azure.sigmacomputing.com",
    "gcp": "https://api.sigmacomputing.com",
}


# Hostnames that are never valid outbound targets, including cloud metadata names
# that do not end in a blocked suffix.
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")

# Well-known cloud metadata addresses. Link-local and non-global checks cover
# these too; the explicit set stays rejected if address-flag semantics change.
_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.169.254"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)

# Documentation fetches are pinned to Sigma's public docs host.
DOCS_ALLOWED_HOSTS = frozenset({"help.sigmacomputing.com"})


def _badge_body(badge: str, badge_note: str | None) -> dict[str, Any]:
    """Body for the three badge PUTs: ``badge``, plus ``badgeNote`` only when given (omitting it clears the note)."""
    body: dict[str, Any] = {"badge": badge}
    if badge_note is not None:
        body["badgeNote"] = badge_note
    return body


def _region_api_hosts() -> set[str]:
    """Hostnames of the official Sigma regional API base URLs."""
    hosts: set[str] = set()
    for region_url in REGIONS.values():
        host = urlparse(region_url).hostname
        if host:
            hosts.add(host.lower())
    return hosts


def _resolve_allowed_hosts(allowed_hosts_str: str | None) -> set[str]:
    """Resolve the API host allowlist.

    An explicit string wins, then ``SIGMA_ALLOWED_HOSTS``, then settings.
    Unset or empty values select the official regional API hosts so the
    allowlist cannot be turned off by leaving the variable blank.
    """
    if allowed_hosts_str is not None:
        raw = allowed_hosts_str
    elif "SIGMA_ALLOWED_HOSTS" in os.environ:
        raw = os.environ["SIGMA_ALLOWED_HOSTS"]
    else:
        raw = settings.ALLOWED_HOSTS
    allowed = {part.strip().lower() for part in raw.split(",") if part.strip()}
    if not allowed:
        return _region_api_hosts()
    return allowed


def _normalize_host(hostname: str) -> str:
    return hostname.strip().lower().rstrip(".")


def _coerce_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Unwrap IPv4-mapped IPv6 so mapped loopback and metadata are classified as IPv4."""
    mapped = getattr(ip, "ipv4_mapped", None)
    if isinstance(mapped, ipaddress.IPv4Address):
        return mapped
    return ip


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True for private, loopback, link-local, metadata, or non-global addresses."""
    ip = _coerce_ip(ip)
    if ip in _METADATA_IPS:
        return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def _ip_from_hostname(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse an IP literal, including decimal and hex forms that bypass ``ip_address`` strings."""
    text = hostname
    base = 10
    if text[:2].lower() == "0x":
        text = text[2:]
        base = 16
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass
    if base == 10 and not text.isdigit():
        return None
    try:
        return ipaddress.ip_address(int(text, base))
    except ValueError:
        return None


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
    check_dns: bool = False,
) -> str:
    """Reject non-HTTPS and private, loopback, link-local, or metadata destinations.

    When ``allowed_hosts`` is provided, the hostname must be in that set.
    When it is omitted, only the destination safety checks apply (used for
    maintainer spec fetches). API base URLs go through ``_validate_base_url``,
    which always supplies the regional allowlist.
    """
    if not url or any(ch.isspace() for ch in url):
        raise ValueError("Invalid outbound URL.")
    parsed = urlparse(url)
    if parsed.username or parsed.password:
        raise ValueError("Credentials in outbound URL are not permitted.")
    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS is permitted for outbound URL.")
    hostname = _normalize_host(parsed.hostname or "")
    if not hostname:
        raise ValueError("Invalid outbound URL: missing hostname.")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(_BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"Blocked internal/loopback hostname in outbound URL: {hostname}")

    ip = _ip_from_hostname(hostname)
    if ip is not None and _is_disallowed_ip(ip):
        raise ValueError(f"Blocked private/reserved IP address in outbound URL: {hostname}")

    if allowed_hosts is not None:
        allowed = {_normalize_host(host) for host in allowed_hosts if host.strip()}
        if hostname not in allowed:
            raise ValueError(f"Hostname '{hostname}' is not in allowed hosts allowlist.")

    if check_dns and ip is None:
        _validate_hostname_dns(hostname)
    return url.rstrip("/")


def _validate_base_url(
    url: str,
    allowed_hosts_str: str | None = None,
    check_dns: bool = False,
) -> str:
    """Validate a Sigma API base URL against SSRF checks and the host allowlist."""
    if not url:
        url = settings.BASE_URL
    return validate_outbound_url(
        url,
        allowed_hosts=_resolve_allowed_hosts(allowed_hosts_str),
        check_dns=check_dns,
    )


def _validate_hostname_dns(hostname: str) -> tuple[str, ...]:
    """Validate resolved DNS IP addresses to defend against private IP binding and DNS rebinding.

    Every address the name resolves to must be public. Returns the checked addresses once
    each, in resolver order (the address itself for an IP literal); the transport connects
    only to one of them, so the name is never resolved a second time.
    """
    parsed_ip = _ip_from_hostname(hostname)
    if parsed_ip is not None:
        if _is_disallowed_ip(parsed_ip):
            raise ValueError(f"Blocked private/reserved IP address: {hostname}")
        return (str(_coerce_ip(parsed_ip)),)

    try:
        resolved_addrs = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname in base URL: {hostname}") from exc

    checked: list[str] = []
    for _, _, _, _, sockaddr in resolved_addrs:
        resolved_ip = ipaddress.ip_address(sockaddr[0])
        if _is_disallowed_ip(resolved_ip):
            msg = f"Blocked hostname '{hostname}' resolving to private/reserved IP: {sockaddr[0]}"
            raise ValueError(msg)
        address = str(_coerce_ip(resolved_ip))
        if address not in checked:
            checked.append(address)
    if not checked:
        raise ValueError(f"No IP addresses resolved for hostname: {hostname}")
    return tuple(checked)


_DNS_SEMAPHORE = asyncio.Semaphore(10)
_DEFAULT_DNS_TIMEOUT_SECONDS = 5.0


def _ssrf_blocked_error(request: httpx.Request, hostname: str, exc: ValueError) -> SigmaAPIError:
    return SigmaAPIError(
        400,
        request.url.path,
        request.method,
        detail=f"SSRF validation blocked request to {hostname}: {exc}",
    )


def _https_required_error(request: httpx.Request, hostname: str) -> SigmaAPIError:
    return SigmaAPIError(
        400,
        request.url.path,
        request.method,
        detail=f"Only HTTPS is permitted for outbound requests to {hostname}.",
    )


# ---- Connect to the checked IP --------------------------------------------------------
# The transport checks the host once per request and hands httpcore the addresses that
# passed; the network backend dials one of them, so httpcore never resolves the name
# again. The URL keeps the hostname, so the Host header, SNI and certificate
# verification all use the original name, and httpcore pools connections per hostname.

_PINNED_IPS: contextvars.ContextVar[dict[str, tuple[str, ...]] | None] = contextvars.ContextVar(
    "sigma_pinned_ips", default=None
)


class _PinRefusedError(ValueError):
    """The pinned network backend refused to dial (no checked address, or a Unix socket)."""


class _PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Dial only an address that passed ``_validate_hostname_dns`` for the requested host.

    The connect timeout httpcore passes in is one deadline for the whole call, shared by
    every checked address, not a fresh timeout per address: each attempt gets only the
    time left, and no further address is tried once it has run out.
    """

    def __init__(
        self,
        inner: httpcore.AsyncNetworkBackend | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inner = inner or httpcore.AnyIOBackend()
        self._clock = clock

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        pins = _PINNED_IPS.get() or {}
        ips = pins.get(host.lower())
        if not ips:
            raise _PinRefusedError(f"no checked address for {host}")
        deadline = None if timeout is None else self._clock() + timeout
        last: Exception | None = None
        for ip in ips:
            attempt_timeout = timeout
            if deadline is not None:
                remaining = deadline - self._clock()
                if last is not None and remaining <= 0:
                    break
                # The first address is always tried; later ones only while time is left.
                attempt_timeout = max(remaining, 0.0)
            try:
                return await self._inner.connect_tcp(
                    ip,
                    port,
                    timeout=attempt_timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout, OSError) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise _PinRefusedError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class SSRFSafeAsyncTransport(httpx.AsyncHTTPTransport):
    """Async transport that connects only to an address checked for the request's host.

    The hostname is resolved once per request, in a worker thread, and every address is
    checked. The connection pool is built with a network backend that dials only those
    addresses, in resolver order, trying the next one if a connect fails, so a second DNS
    answer cannot send the request somewhere unchecked. A host with no checked address is
    refused, and so are Unix sockets. httpx ignores env proxies whenever a transport is
    passed (``allow_env_proxies = trust_env and transport is None``), so connections always
    go direct through the pin; egress-proxy deployments need a proxy-aware transport, which
    isn't provided.
    """

    def __init__(
        self,
        verify: ssl.SSLContext | str | bool = True,
        cert: Any = None,
        trust_env: bool = True,
        http1: bool = True,
        http2: bool = False,
        limits: httpx.Limits | None = None,
        retries: int = 0,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
        *,
        dns_timeout: float = _DEFAULT_DNS_TIMEOUT_SECONDS,
    ) -> None:
        limits = limits or httpx.Limits(max_connections=100, max_keepalive_connections=20)
        ssl_context = httpx.create_ssl_context(verify=verify, cert=cert, trust_env=trust_env)
        super().__init__(verify=ssl_context, limits=limits)
        # httpcore documents ``network_backend`` as a public AsyncConnectionPool argument
        # (https://www.encode.io/httpcore/network-backends/). httpx.AsyncHTTPTransport does
        # not take one, so the pool it serves requests through is rebuilt here with the
        # same settings plus the pinned backend.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            http1=http1,
            http2=http2,
            retries=retries,
            local_address=local_address,
            socket_options=socket_options,
            network_backend=_PinnedNetworkBackend(),
        )
        self.dns_timeout = dns_timeout

    async def _checked_addresses(self, request: httpx.Request, hostname: str) -> tuple[str, ...]:
        """Run the public-address check off the event loop, bounded by ``dns_timeout``."""
        loop = asyncio.get_running_loop()
        await _DNS_SEMAPHORE.acquire()
        fut = loop.run_in_executor(None, _validate_hostname_dns, hostname)
        fut.add_done_callback(lambda _: _DNS_SEMAPHORE.release())
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=self.dns_timeout)
        except TimeoutError as exc:
            raise SigmaAPIError(
                400,
                request.url.path,
                request.method,
                detail=f"DNS resolution timed out after {self.dns_timeout}s for host {hostname}",
            ) from exc
        except ValueError as exc:
            raise _ssrf_blocked_error(request, hostname, exc) from exc

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Check the destination off the event loop, then connect only to a checked address."""
        # httpcore dials, and TLS checks, the ASCII (IDNA) form of the host, so the check
        # resolves that same name and the pin is keyed by it.
        hostname = request.url.raw_host.decode("ascii")
        if not hostname:
            return await super().handle_async_request(request)
        if request.url.scheme.lower() != "https":
            raise _https_required_error(request, hostname)
        ips = await self._checked_addresses(request, hostname)
        token = _PINNED_IPS.set({hostname.lower(): ips})
        try:
            return await super().handle_async_request(request)
        except _PinRefusedError as exc:
            raise _ssrf_blocked_error(request, hostname, exc) from exc
        finally:
            _PINNED_IPS.reset(token)


def extract_dict(container: Any, key: str | None = None) -> dict[str, Any]:
    """Defensively extract a dictionary, guarding against polymorphic null values."""
    if key is not None:
        target = container.get(key) if isinstance(container, dict) else None
    else:
        target = container
    return target if isinstance(target, dict) else {}


def extract_list(container: Any, key: str | None = None) -> list[Any]:
    """Defensively extract a list, guarding against polymorphic null values."""
    if key is not None:
        target = container.get(key) if isinstance(container, dict) else None
    else:
        target = container
    return target if isinstance(target, list) else []


safe_dict = extract_dict
safe_list = extract_list


def validate_candidate(candidate: Any, required_fields: list[str]) -> bool:
    """Enforce candidate completeness validation before breaking iteration loops."""
    if not isinstance(candidate, dict):
        return False
    return all(candidate.get(f) is not None and candidate.get(f) != "" for f in required_fields)


def is_terminal_status(detail: Any, state: str | None = None) -> bool:
    """Apply boundary-aware status checks over naive substring matching."""
    if state and state.strip().lower() in ("pre", "in", "running", "pending", "queued", "starting"):
        return False
    det = detail.strip().lower() if isinstance(detail, str) else ""
    return det in (
        "final",
        "f",
        "completed",
        "success",
        "failed",
        "error",
        "canceled",
        "postponed",
        "done",
    ) or det.startswith(("final/", "final -", "final:", "completed/", "failed:"))


def normalize_refs_and_prune(data: Any, prune_keys: set[str] | None = None) -> Any:
    """Normalize $ref URI graphs to {id} structures and prune redundant media/link payloads."""
    keys_to_prune = prune_keys or {"logos", "links", "headshot", "broadcasts", "guid", "uid"}
    if isinstance(data, dict):
        if "$ref" in data and isinstance(data["$ref"], str):
            ref_str = data["$ref"].rstrip("/")
            ref_id = ref_str.split("/")[-1]
            return {"id": ref_id}
        return {k: normalize_refs_and_prune(v, keys_to_prune) for k, v in data.items() if k not in keys_to_prune}
    if isinstance(data, list):
        return [normalize_refs_and_prune(item, keys_to_prune) for item in data]
    return data


def safe_int_or_zero(val: Any) -> int | None:
    """Preserve integer 0 against falsy coercion and safely coerce numeric strings."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str) and val.isdecimal():
        return int(val)
    return None


# A failed dry run (``dryRun: true`` on POST /v2/workbooks or /v2/reports) answers 400 with
# ``{dryRun, valid: false, errors, warnings}``, per the spec's "Failed dry run" response.
_DRY_RUN_FAILED_STATUSES = frozenset({400})


def _dry_run_body(body: dict[str, Any]) -> dict[str, Any]:
    """Map the deprecated ``spec/verify`` body onto the create endpoint's dry-run body."""
    out = {k: v for k, v in body.items() if k != "document"}
    if "document" in body:
        out["contents"] = body["document"]
    out["dryRun"] = True
    return out


_CREATED_ID_KEYS = ("workbookId", "reportId", "workbookUrlId", "reportUrlId", "name", "path", "url")


def _dry_run_result(r: Response, path: str) -> JSONValue:
    """Translate a dry-run response into the ``{valid, errors, warnings}`` verify result."""
    try:
        data = r.json() if r.content else None
    except ValueError:
        data = None
    if r.status_code == 400:
        if isinstance(data, dict) and data.get("valid") is False:
            return {"valid": False, "errors": data.get("errors", []), "warnings": data.get("warnings", [])}
        raise SigmaAPIError(
            status_code=400,
            path=path,
            method="POST",
            detail=data if data is not None else (r.text[:_ERROR_TEXT_CAP] or None),
            request_id=r.headers.get("x-request-id"),
        )
    # The spec's 200 is a oneOf: the dry-run result (``dryRun: true``) or a real created
    # document. ``dryRun`` is Beta; a server that ignores it creates the document, so anything
    # but ``dryRun: true`` is refused, naming any ID that came back so it can be deleted.
    if not (isinstance(data, dict) and data.get("dryRun") is True):
        created = {k: data[k] for k in _CREATED_ID_KEYS if k in data} if isinstance(data, dict) else {}
        raise SigmaAPIError(
            status_code=r.status_code,
            path=path,
            method="POST",
            detail={
                "type": "dry_run_not_honored",
                "message": (
                    "Sigma answered without dryRun: true, so the spec was not verified and a real "
                    "document may have been created. Delete any ID listed here."
                ),
                **created,
            },
            request_id=r.headers.get("x-request-id"),
        )
    warnings = data.get("warnings", [])
    return {"valid": True, "errors": [], "warnings": warnings}


# Once every page is read, the keys that point at a further page say there is none.
_LAST_PAGE_KEYS: dict[str, Any] = {"nextPage": None, "nextPageToken": None, "hasMore": False}


def _all_pages(first: JSONValue, entries: list[dict[str, Any]], cursor_key: str, left: str | None = None) -> JSONValue:
    """Sigma's first page with ``entries`` replaced by every page's entries.

    Every other key the first page carried is kept (``total`` with Sigma's value; it is never
    computed), the paging style's *cursor_key* is set to null, and ``nextPage``,
    ``nextPageToken`` and ``hasMore`` read null or false wherever Sigma sent them. If the page
    cap ran out with a cursor *left* to read, *cursor_key* carries it and ``hasMore`` is true,
    so a caller can resume. A first page that is not an object (the legacy bare array, or no
    body) is returned as Sigma sent it.
    """
    if not isinstance(first, dict):
        return first
    out: dict[str, Any] = {**first, "entries": entries, cursor_key: None}
    for key, value in _LAST_PAGE_KEYS.items():
        if key in out:
            out[key] = value
    if left is not None:
        out[cursor_key] = left
        out["hasMore"] = True
    return out


def _drop_none(params: dict[str, Any]) -> dict[str, Any]:
    """Query parameters with ``None`` left out, so an unset filter is not sent."""
    return {key: value for key, value in params.items() if value is not None}


# Characters that would end or split the path segment an ID is interpolated into.
_PATH_ID_FORBIDDEN = "/?#"


class InvalidPathIdError(ValueError):
    """An ID that goes into a URL path contains a slash, a question mark or a hash sign."""


def _path_id(name: str, value: str) -> str:
    """Return the ID *value* unchanged, or raise when it would not stay within one path segment.

    IDs are passed raw (``_request`` percent-encodes each segment itself, so never pre-quote them).
    ``_request`` splits the path on a slash before it encodes, so a slash inside an ID would add
    path segments; a question mark or hash sign is refused too, so an ID is never read as a query
    or fragment delimiter. ``..`` is not refused: ``_request`` encodes it as ``%2E%2E``. The check
    runs while the f-string is built, before ``_request`` is entered, so nothing is sent.
    """
    text = str(value)
    if any(ch in text for ch in _PATH_ID_FORBIDDEN):
        raise InvalidPathIdError(f"{name} must not contain '/', '?' or '#'; it must stay within one path segment")
    return text


def _format_seconds(seconds: float) -> str:
    """Render a wait in seconds compactly for an error message: ``120``, ``0.5``, ``1e+308``, ``inf``."""
    return f"{seconds:g}"


MAX_RETRY_AFTER_SECONDS = 120.0
"""Default longest ``Retry-After`` wait, in seconds, that is honored in full.

A delta-seconds value or an HTTP-date at or under this limit is waited out exactly.
A larger value, or a header that cannot be parsed, fails the call at once.
``SIGMA_MAX_RETRY_AFTER`` can raise or lower the limit for a process.
"""

# 429 is retried only for these methods. Every other method fails on the first 429.
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SigmaClient:
    extract_dict = staticmethod(extract_dict)
    extract_list = staticmethod(extract_list)
    safe_dict = staticmethod(extract_dict)
    safe_list = staticmethod(extract_list)

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        base_url: str,
        *,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_retry_delay: float = 60.0,
        max_retry_after: float = MAX_RETRY_AFTER_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ):
        """Create a client for one Sigma org.

        Retries HTTP 429 on GET, HEAD, and OPTIONS (up to *max_retries*). Any other method fails
        on the first 429. With a ``Retry-After`` header (delta-seconds or an HTTP-date), the client
        waits exactly the time the server asks for, with no jitter, as long as it is at most
        *max_retry_after* seconds (default 120); a longer wait, or a header that cannot be parsed,
        raises ``SigmaAPIError`` at once, without sleeping or retrying. Without the header it backs
        off ``base_delay * 2**attempt`` seconds with 0.5-1.5x jitter, capped at *max_retry_delay*
        seconds (default 60). *max_retry_delay* does not apply to a ``Retry-After`` wait.
        """
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = _validate_base_url(base_url, check_dns=False)
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_retry_delay = max_retry_delay
        self.max_retry_after = max_retry_after
        self._token: str | None = None
        self._token_expiry: float = 0
        # When http_client is supplied the caller owns its lifecycle; this is how
        # tenant-scoped clients share the parent's connection pool without
        # creating (and leaking) a second one.
        self._owns_http = http_client is None
        if http_client is not None:
            self._http = http_client
        else:
            transport = SSRFSafeAsyncTransport(
                verify=True,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            )
            self._http = httpx.AsyncClient(timeout=60.0, transport=transport)
        self._tenant_cache: dict[str, tuple[str, float]] = {}
        # Tenant-scoped clients record their org and parent for token refresh.
        self._tenant_org_id: str | None = None
        self._parent: SigmaClient | None = None

    async def aclose(self) -> None:
        """Close the HTTP transport, if this client owns it.

        A client built by ``for_tenant`` borrows the parent's transport, so
        calling this on one is a no-op rather than closing the parent's pool.
        """
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> SigmaClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # ─── Multi-tenant token exchange (RFC 8693) ────────────────────────────

    async def for_tenant(self, tenant_org_id: str) -> SigmaClient:
        """Create a tenant-scoped client via RFC 8693 token exchange.

        Signs a self-signed HS256 JWT with {tenant: org_id}, kid=client_id,
        key=client_secret. Exchanges it for a tenant-scoped access token.
        Caches tokens per tenant with TTL refresh 60s before expiry.
        """
        import jwt as pyjwt

        allowed_tenants_env = os.environ.get("SIGMA_ALLOWED_TENANTS", "").strip()
        strict_mode = os.environ.get("SIGMA_STRICT_TENANT_ALLOWLIST", "").strip() in ("1", "true", "yes")

        if allowed_tenants_env:
            allowed_set = {t.strip() for t in allowed_tenants_env.split(",") if t.strip()}
            if tenant_org_id not in allowed_set:
                raise SigmaAPIError(
                    status_code=403,
                    path="/v2/auth/token",
                    method="POST",
                    detail=f"Tenant '{tenant_org_id}' is not in SIGMA_ALLOWED_TENANTS allowlist",
                )
        elif strict_mode:
            raise SigmaAPIError(
                status_code=403,
                path="/v2/auth/token",
                method="POST",
                detail=(
                    f"Tenant '{tenant_org_id}' denied: SIGMA_STRICT_TENANT_ALLOWLIST is active and no allowlist"
                    " configured"
                ),
            )

        now = time.time()

        # Check cache — evict if expired (expiry already has 60s buffer applied)
        if tenant_org_id in self._tenant_cache:
            cached_token, expiry = self._tenant_cache[tenant_org_id]
            if now < expiry:
                # expiry already has buffer; pass remaining seconds raw (no 2nd buffer)
                return self._build_tenant_client(cached_token, expiry - now, tenant_org_id, apply_buffer=False)
            del self._tenant_cache[tenant_org_id]

        # Get parent org token first
        parent_token = await self._get_token()

        # Build self-signed JWT
        now_ts = int(time.time())
        subject_jwt = pyjwt.encode(
            {
                "tenant": tenant_org_id,
                "ver": "1.1",
                "aud": "sigmacomputing",
                "iat": now_ts,
                "exp": now_ts + 300,
                "jti": str(uuid.uuid4()),
            },
            self.client_secret,
            algorithm="HS256",
            headers={"kid": self.client_id},
        )

        # Token exchange
        r = await self._http.post(
            f"{self.base_url}/v2/auth/token",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": subject_jwt,
                "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                "actor_token": parent_token,
                "actor_token_type": "urn:ietf:params:oauth:token-type:access_token",
            },
        )
        if r.status_code >= 400:
            raise SigmaAPIError(
                status_code=r.status_code,
                path="/v2/auth/token",
                method="POST",
                detail=r.text[:_ERROR_TEXT_CAP],
                request_id=r.headers.get("x-request-id"),
            )
        data = r.json()
        tenant_token = data["access_token"]
        expires_in: float = data.get("expires_in", 3600)
        # Cache with 60s buffer
        self._tenant_cache[tenant_org_id] = (tenant_token, now + expires_in - 60)

        return self._build_tenant_client(tenant_token, expires_in, tenant_org_id)

    def _build_tenant_client(
        self, token: str, expires_in: float, tenant_org_id: str, *, apply_buffer: bool = True
    ) -> SigmaClient:
        """Create a client pre-loaded with a tenant-scoped token.

        Reuses the parent client's HTTP transport. Closing the parent client
        invalidates derived tenant clients.

        When *apply_buffer* is False the caller guarantees the buffer has already
        been applied (e.g. cache-hit path where expiry is pre-buffered).
        """
        tc = SigmaClient(
            self.client_id,
            self.client_secret,
            self.base_url,
            max_retries=self.max_retries,
            base_delay=self.base_delay,
            max_retry_delay=self.max_retry_delay,
            max_retry_after=self.max_retry_after,
            http_client=self._http,
        )
        tc._token = token
        tc._token_expiry = time.time() + expires_in - (60 if apply_buffer else 0)
        tc._tenant_org_id = tenant_org_id
        tc._parent = self
        return tc

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry:
            return self._token
        # Tenant-scoped clients must re-exchange via the parent, never fall back
        # to a client_credentials grant (which would mint a parent-org token).
        if self._tenant_org_id is not None and self._parent is not None:
            refreshed = await self._parent.for_tenant(self._tenant_org_id)
            self._token = refreshed._token
            self._token_expiry = refreshed._token_expiry
            return self._token  # type: ignore[return-value]
        r = await self._http.post(
            f"{self.base_url}/v2/auth/token",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )
        r.raise_for_status()
        data = r.json()
        token: str = data["access_token"]
        self._token = token
        self._token_expiry = time.time() + data.get("expires_in", 3600) - 60
        return token

    async def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {await self._get_token()}",
            "Content-Type": "application/json",
            "User-Agent": f"mcp-server-sigma/{__version__}",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_data: JSONValue = None,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
        allow_statuses: frozenset[int] | None = None,
        max_bytes: int | None = None,
    ) -> Response:
        """Execute an HTTP request, retrying 429 responses up to ``max_retries`` times.

        Only GET, HEAD, and OPTIONS are retried. A 429 on any other method raises
        ``SigmaAPIError`` (429) on the first response, with no sleep. A 429 with a
        ``Retry-After`` (delta-seconds or an HTTP-date) waits exactly that long, with no jitter,
        up to ``max_retry_after`` seconds. A longer requested wait, or a header that cannot be
        parsed, raises ``SigmaAPIError`` (429) right away, with no sleep and no further attempt.
        A 429 without the header backs off ``base_delay * 2**attempt`` with jitter, capped at
        ``max_retry_delay``. 5xx responses are not retried.

        *files* — send a ``multipart/form-data`` body instead of JSON: each entry maps a form
        field name to ``(filename, content, content_type)``. The JSON ``Content-Type`` header is
        dropped on this path so httpx sets ``multipart/form-data`` with its boundary. Pass
        either *json_data* or *files*, not both.

        *allow_statuses* — additional non-error status codes (beyond 2xx) that
        should be returned without raising.  For example ``frozenset({204})``
        lets callers treat 204 as success.
        *max_bytes* — when provided, stream the response in chunks and abort early
        once the cumulative payload exceeds ``max_bytes``, guarding against memory
        exhaustion from oversized responses.
        """

        def _encode_segment(seg: str) -> str:
            if seg in ("", "v2", "v2.1", "v3alpha"):
                return seg
            resource, sep, custom_method = seg.partition(":")
            encoded = quote(resource, safe="").replace("..", "%2E%2E")
            return f"{encoded}{sep}{custom_method}" if sep else encoded

        safe_segments = [_encode_segment(seg) for seg in path.split("/")]
        safe_path = "/".join(safe_segments)
        url = f"{self.base_url}{safe_path}"
        if files is not None and json_data is not None:
            raise ValueError("Pass json_data or files, not both")
        body: dict[str, Any] = {"files": dict(files)} if files is not None else {"json": json_data}
        for attempt in range(self.max_retries + 1):
            req: httpx.Request | None = None
            headers = await self._headers()
            if files is not None:
                headers.pop("Content-Type", None)
            if max_bytes is not None:
                req = httpx.Request(method, url, headers=headers, params=params, **body)
                r = await self._http.send(req, stream=True)
            else:
                r = await self._http.request(method, url, headers=headers, params=params, timeout=60.0, **body)
            if r.status_code != 429:
                if r.status_code >= 400 and not (allow_statuses and r.status_code in allow_statuses):
                    detail = None
                    try:
                        if max_bytes is not None:
                            err_chunks: list[bytes] = []
                            err_total = 0
                            err_cap = min(max_bytes, 65_536)
                            async for chunk in r.aiter_bytes():
                                err_chunks.append(chunk)
                                err_total += len(chunk)
                                if err_total >= err_cap:
                                    break
                            err_content = b"".join(err_chunks)[:err_cap]
                            try:
                                detail = json.loads(err_content.decode("utf-8"))
                            except Exception:
                                detail = err_content.decode("utf-8", errors="replace") if err_content else None
                        else:
                            detail = r.json()
                    except Exception:
                        if max_bytes is None:
                            detail = r.text[:_ERROR_TEXT_CAP] if r.text else None
                    finally:
                        if max_bytes is not None:
                            await r.aclose()
                    request_id = r.headers.get("x-request-id")
                    raise SigmaAPIError(
                        status_code=r.status_code,
                        path=path,
                        method=method,
                        detail=detail,
                        request_id=request_id,
                    )
                if max_bytes is not None:
                    chunks: list[bytes] = []
                    total = 0
                    try:
                        async for chunk in r.aiter_bytes():
                            chunks.append(chunk)
                            total += len(chunk)
                            if total > max_bytes:
                                break
                    finally:
                        await r.aclose()
                    return Response(
                        status_code=r.status_code,
                        headers=r.headers,
                        content=b"".join(chunks),
                        request=req,
                    )
                return r
            if max_bytes is not None:
                await r.aclose()
            header = r.headers.get("Retry-After")
            parsed_delay = self._parse_retry_after(header)
            if header is not None and (parsed_delay is None or parsed_delay > self.max_retry_after):
                ceiling = _format_seconds(self.max_retry_after)
                if parsed_delay is None:
                    detail = (
                        "Rate limit exceeded: Retry-After cannot be parsed, which is not a wait "
                        f"at or under the {ceiling}s max_retry_after ceiling; not retrying"
                    )
                else:
                    detail = (
                        "Rate limit exceeded: the server asked to retry after "
                        f"{_format_seconds(parsed_delay)}s, which is above the "
                        f"{ceiling}s max_retry_after ceiling; not retrying"
                    )
                raise SigmaAPIError(
                    status_code=429,
                    path=path,
                    method=method,
                    detail=detail,
                    request_id=r.headers.get("x-request-id"),
                )
            if method.upper() not in _IDEMPOTENT_METHODS:
                raise SigmaAPIError(
                    status_code=429,
                    path=path,
                    method=method,
                    detail=f"Rate limit exceeded; {method.upper()} is not retried",
                    request_id=r.headers.get("x-request-id"),
                )
            if attempt == self.max_retries:
                raise SigmaAPIError(
                    status_code=429,
                    path=path,
                    method=method,
                    detail="Rate limit exceeded after max retries",
                    request_id=r.headers.get("x-request-id"),
                )
            if parsed_delay is not None:
                # The server named the wait: honor it exactly (no jitter, no max_retry_delay cap).
                delay = parsed_delay
            else:
                delay = min(self.base_delay * (2**attempt) * random.uniform(0.5, 1.5), self.max_retry_delay)
            await asyncio.sleep(delay)
        # unreachable, satisfies type checker
        raise SigmaAPIError(status_code=429, path=path, method=method, detail="Rate limit exceeded")  # pragma: no cover

    @staticmethod
    def _parse_retry_after(header_val: str | None) -> float | None:
        """Return the ``Retry-After`` wait in seconds, or None when there is no usable value.

        RFC 9110 delta-seconds (a non-negative integer) or an HTTP-date. A date in the past is a
        0-second wait. A fraction, a negative number, or an unreadable value is None; when the
        header is present the caller fails at once instead of backing off.
        """
        if header_val is None:
            return None
        value = header_val.strip()
        if not value:
            return None
        if re.fullmatch(r"[0-9]+", value):
            return float(value)
        try:
            dt = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.UTC)
        now = datetime.datetime.now(datetime.UTC)
        return max(0.0, (dt - now).total_seconds())

    @staticmethod
    def _parse_json_body(r: Response) -> JSONValue:
        """Parse JSON from a response, returning None for 204 or empty bodies."""
        if r.status_code == 204 or not r.content:
            return None
        return r.json()  # type: ignore[no-any-return]

    async def get(self, path: str, params: dict[str, Any] | None = None) -> JSONValue:
        r = await self._request("GET", path, params=params)
        return self._parse_json_body(r)

    async def post(self, path: str, json_data: JSONValue = None) -> JSONValue:
        r = await self._request("POST", path, json_data=json_data)
        return self._parse_json_body(r)

    async def put(self, path: str, json_data: JSONValue = None) -> JSONValue:
        r = await self._request("PUT", path, json_data=json_data)
        return self._parse_json_body(r)

    async def patch(self, path: str, json_data: JSONValue = None) -> JSONValue:
        r = await self._request("PATCH", path, json_data=json_data)
        return self._parse_json_body(r)

    async def delete(self, path: str) -> int:
        r = await self._request("DELETE", path)
        return r.status_code

    async def _page_through(
        self,
        path: str,
        params: dict[str, Any] | None,
        size: tuple[str, int],
        cursor: tuple[str, str],
        max_pages: int,
    ) -> tuple[JSONValue, list[dict[str, Any]], str | None]:
        """GET *path* page by page.

        Returns the first page as Sigma sent it, every entry, and the cursor still to read when
        *max_pages* ran out (else ``None``). *size* is the page-size parameter and its default;
        *cursor* is the response key that names the next page and the request parameter that
        asks for it. A cursor the caller passed in counts as read, so a page that echoes it back
        ends the loop instead of being read twice. ``"entries": null`` is an empty page.
        """
        all_entries: list[dict[str, Any]] = []
        p: dict[str, Any] = dict(params or {})
        p.setdefault(*size)
        next_key, request_key = cursor
        seen: set[str] = {p[request_key]} if p.get(request_key) else set()
        first: JSONValue = None
        for page_count in range(max_pages):
            data = await self.get(path, p)
            if page_count == 0:
                first = data
            if not isinstance(data, dict):
                # A bare JSON array is the legacy unpaginated shape: keep it, there is no next page.
                if isinstance(data, list):
                    all_entries.extend(e for e in data if isinstance(e, dict))
                return first, all_entries, None
            all_entries.extend(data.get("entries") or [])
            next_value = data.get(next_key)
            if not next_value or next_value in seen:
                return first, all_entries, None
            seen.add(next_value)
            p[request_key] = next_value
        return first, all_entries, p.get(request_key)

    async def auto_paginate(
        self, path: str, params: dict[str, Any] | None = None, limit: int = 200, max_pages: int = 1000
    ) -> list[dict[str, Any]]:
        """Follow nextPage tokens to retrieve all entries from a paginated endpoint."""
        return (await self._page_through(path, params, ("limit", limit), ("nextPage", "page"), max_pages))[1]

    async def auto_paginate_token(
        self, path: str, params: dict[str, Any] | None = None, page_size: int = 200, max_pages: int = 1000
    ) -> list[dict[str, Any]]:
        """Follow ``nextPageToken`` to retrieve all entries from a token-paginated endpoint.

        Some Sigma lists page with ``pageSize``/``pageToken`` and answer ``nextPageToken``
        (50 per page by default) instead of ``limit``/``page``/``nextPage``.
        """
        cursor = ("nextPageToken", "pageToken")
        return (await self._page_through(path, params, ("pageSize", page_size), cursor, max_pages))[1]

    async def paged_list(
        self, path: str, params: dict[str, Any] | None = None, limit: int = 200, max_pages: int = 1000
    ) -> JSONValue:
        """Every page of a ``limit``/``page`` list, in the shape of Sigma's own page.

        Returns the first page's keys with ``entries`` holding every page's entries, ``total``
        as Sigma sent it (never computed), ``nextPage`` null and ``hasMore`` false (when Sigma
        sends it), since every page has been read. If *max_pages* runs out first, ``nextPage``
        is the next cursor and ``hasMore`` is true.
        """
        first, entries, left = await self._page_through(path, params, ("limit", limit), ("nextPage", "page"), max_pages)
        return _all_pages(first, entries, "nextPage", left)

    async def paged_list_token(
        self, path: str, params: dict[str, Any] | None = None, page_size: int = 200, max_pages: int = 1000
    ) -> JSONValue:
        """Every page of a ``pageSize``/``pageToken`` list, in the shape of Sigma's own page.

        Returns the first page's keys with ``entries`` holding every page's entries and
        ``nextPageToken`` null, since every page has been read. If *max_pages* runs out first,
        ``nextPageToken`` is the next cursor and ``hasMore`` is true.
        """
        cursor = ("nextPageToken", "pageToken")
        first, entries, left = await self._page_through(path, params, ("pageSize", page_size), cursor, max_pages)
        return _all_pages(first, entries, "nextPageToken", left)

    # ─── Connections ───────────────────────────────────────────────────────
    async def list_connections(self) -> JSONValue:
        return await self.paged_list("/v2/connections")

    async def get_connection(self, connection_id: str) -> JSONValue:
        return await self.get(f"/v2/connections/{_path_id('connection_id', connection_id)}")

    async def create_connection(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/connections", body)

    async def replace_connection(
        self, connection_id: str, name: str, details: dict[str, Any], **fields: Any
    ) -> JSONValue:
        """Replace a connection with ``PUT /v2/connections/{connectionId}``.

        ``name`` and ``details`` are required. Further spec fields (description, poolSizes,
        timeoutSecs, useFriendlyNames, restore) are forwarded through ``fields``.
        """
        body: dict[str, Any] = {"name": name, "details": details, **fields}
        return await self.put(f"/v2/connections/{_path_id('connection_id', connection_id)}", body)

    async def delete_connection(self, connection_id: str) -> int:
        return await self.delete(f"/v2/connections/{_path_id('connection_id', connection_id)}")

    async def test_connection(self, connection_id: str) -> JSONValue:
        return await self.get(f"/v2/connections/{_path_id('connection_id', connection_id)}/test")

    async def sync_connection(self, connection_id: str, path: list[str] | None = None) -> JSONValue:
        return await self.post(f"/v2/connections/{_path_id('connection_id', connection_id)}/sync", {"path": path or []})

    async def list_connection_paths(self) -> JSONValue:
        """List all connection paths (global, not per-connection)."""
        return await self.paged_list("/v2/connections/paths")

    async def list_columns_for_table(self, table_id: str) -> JSONValue:
        """Get columns for a table by tableId."""
        return await self.paged_list_token(f"/v2/connections/tables/{_path_id('table_id', table_id)}/columns")

    async def lookup_connection_path(self, connection_id: str, path: list[str]) -> JSONValue:
        return await self.post(f"/v2/connection/{_path_id('connection_id', connection_id)}/lookup", {"path": path})

    # ─── Connection Grants ─────────────────────────────────────────────────
    async def list_connection_grants(self, connection_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/connections/{_path_id('connection_id', connection_id)}/grants")

    async def add_connection_grant(self, connection_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/connections/{_path_id('connection_id', connection_id)}/grants", body)

    async def delete_connection_grant(self, connection_id: str, grant_id: str) -> int:
        return await self.delete(
            f"/v2/connections/{_path_id('connection_id', connection_id)}/grants/{_path_id('grant_id', grant_id)}"
        )

    async def list_connection_path_grants(self, connection_path_id: str) -> JSONValue:
        return await self.paged_list(
            f"/v2/connections/paths/{_path_id('connection_path_id', connection_path_id)}/grants"
        )

    async def add_connection_path_grant(self, connection_path_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/connections/paths/{_path_id('connection_path_id', connection_path_id)}/grants", body
        )

    async def delete_connection_path_grant(self, connection_path_id: str, grant_id: str) -> int:
        return await self.delete(
            f"/v2/connections/paths/{_path_id('connection_path_id', connection_path_id)}/grants/"
            f"{_path_id('grant_id', grant_id)}"
        )

    # ─── Workbooks ─────────────────────────────────────────────────────────
    async def list_workbooks(self, limit: int = 200) -> JSONValue:
        return await self.paged_list("/v2/workbooks", limit=limit)

    async def get_workbook(self, workbook_id: str, include_contents: bool | None = None) -> JSONValue:
        """GET /v2/workbooks/{workbookId}. ``includeContents`` is sent only when set."""
        params = _drop_none({"includeContents": include_contents})
        return await self.get(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}", params=params or None)

    async def create_workbook(self, name: str, folder_id: str, description: str = "") -> JSONValue:
        return await self.post("/v2/workbooks", {"name": name, "folderId": folder_id, "description": description})

    async def duplicate_workbook(self, workbook_id: str, body: dict[str, Any] | None = None) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/copy", body or {})

    async def update_workbook_contents(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.put(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/contents", body)

    async def verify_workbook_spec(self, body: dict[str, Any]) -> JSONValue:
        """Validate a workbook code representation without creating it.

        ``POST /v2/workbooks/spec/verify`` is deprecated; the spec's replacement is
        ``POST /v2/workbooks`` with ``contents`` and ``dryRun: true``. *body* keeps the old
        ``{name, folderId, document[, description]}`` shape and the result keeps the old
        ``{valid, errors}`` shape (plus the dry run's ``warnings``).
        """
        r = await self._request(
            "POST", "/v2/workbooks", json_data=_dry_run_body(body), allow_statuses=_DRY_RUN_FAILED_STATUSES
        )
        return _dry_run_result(r, "/v2/workbooks")

    async def delete_file(self, inode_id: str) -> int:
        return await self.delete(f"/v2/files/{_path_id('inode_id', inode_id)}")

    async def list_workbook_pages(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/pages")

    async def list_workbook_elements(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements")

    async def list_workbook_columns(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/columns")

    async def list_workbook_queries(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/queries")

    async def list_workbook_controls(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/controls")

    async def list_workbook_sources(self, workbook_id: str) -> JSONValue:
        r = await self._request("GET", f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/sources")
        return self._parse_json_body(r)

    async def swap_workbook_connections(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/workbooks/{workbookId}/swapConnections (workbooks_swapWorkbookConnections)."""
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/swapConnections", body)

    async def swap_workbook_source_elements(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/workbooks/{workbookId}/swapSourceElements (workbooks_swapWorkbookSourceElements)."""
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/swapSourceElements", body)

    async def get_workbook_version_history(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/version-history")

    async def restore_workbook_version(self, workbook_id: str, version: int) -> JSONValue:
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/restoreVersion", {"version": version}
        )

    async def list_workbook_lineage(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/lineage")

    # ─── Workbook Grants ───────────────────────────────────────────────────
    async def list_workbook_grants(self, workbook_id: str) -> JSONValue:
        return await self.paged_list("/v2/grants", {"inodeId": workbook_id})

    async def grant_workbook_access(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/grants", body)

    async def delete_workbook_grant(self, workbook_id: str, grant_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/grants/{_path_id('grant_id', grant_id)}"
        )

    # ─── Workbook Embeds ───────────────────────────────────────────────────
    async def list_workbook_embeds(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/embeds")

    async def create_workbook_embed(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/embeds", body)

    async def delete_workbook_embed(self, workbook_id: str, embed_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/embeds/{_path_id('embed_id', embed_id)}"
        )

    # ─── Workbook Exports ──────────────────────────────────────────────────
    async def export_workbook(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/export", body)

    async def send_workbook(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/send", body)

    # ─── Workbook Schedules ────────────────────────────────────────────────
    async def list_workbook_schedules(self, workbook_id: str) -> JSONValue:
        """Every scheduled export for a workbook, following ``nextPage``.

        Sigma returns only paginated responses (``limit``/``page``, 50 per page by default)
        since 2026-06-02, so a single GET would silently stop at the first page.
        The path is ``/v2.1``; the query parameters are the same as ``/v2``.
        """
        return await self.paged_list(f"/v2.1/workbooks/{_path_id('workbook_id', workbook_id)}/schedules")

    async def add_workbook_schedule(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/schedules", body)

    async def update_workbook_schedule(self, workbook_id: str, schedule_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/schedules/{_path_id('schedule_id', schedule_id)}",
            body,
        )

    async def delete_workbook_schedule(self, workbook_id: str, schedule_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/schedules/{_path_id('schedule_id', schedule_id)}"
        )

    # ─── Workbook Materializations ─────────────────────────────────────────
    async def materialize_workbook(self, workbook_id: str, body: dict[str, Any] | None = None) -> JSONValue:
        """Create a materialization job for a workbook."""
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/materializations", body or {})

    async def get_materialization_job(self, workbook_id: str, materialization_id: str) -> JSONValue:
        return await self.get(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/materializations/"
            f"{_path_id('materialization_id', materialization_id)}"
        )

    async def list_materialization_schedules(self, workbook_id: str) -> JSONValue:
        """Every materialization schedule for a workbook, following ``nextPage``.

        Paginated-only since 2026-06-02 (``limit``/``page``), like ``list_workbook_schedules``.
        The path is ``/v2.1``; the query parameters are the same as ``/v2``.
        """
        return await self.paged_list(
            f"/v2.1/workbooks/{_path_id('workbook_id', workbook_id)}/materialization-schedules"
        )

    # ─── Workbook Bookmarks ────────────────────────────────────────────────
    async def list_workbook_bookmarks(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks")

    async def add_workbook_bookmark(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks", body)

    async def update_workbook_bookmark(self, workbook_id: str, bookmark_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks/{_path_id('bookmark_id', bookmark_id)}",
            body,
        )

    async def delete_workbook_bookmark(self, workbook_id: str, bookmark_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks/{_path_id('bookmark_id', bookmark_id)}"
        )

    async def update_workbook_bookmark_dataset_sources(self, workbook_id: str, bookmark_id: str) -> JSONValue:
        """POST /v2/workbooks/{workbookId}/bookmarks/{bookmarkId}/updateDatasetSources (Beta).

        Empty JSON body. Updates migrated dataset references in a saved view to the data model
        tables created after migration.
        """
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks/"
            f"{_path_id('bookmark_id', bookmark_id)}/updateDatasetSources",
            {},
        )

    async def revert_workbook_bookmark_dataset_sources(self, workbook_id: str, bookmark_id: str) -> JSONValue:
        """POST /v2/workbooks/{workbookId}/bookmarks/{bookmarkId}/revertDatasetSources (Beta).

        Empty JSON body. Restores saved-view edits from before the dataset migration, replacing
        current edits including changes saved since migration.
        """
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks/"
            f"{_path_id('bookmark_id', bookmark_id)}/revertDatasetSources",
            {},
        )

    # ─── Workbook Tags ─────────────────────────────────────────────────────
    async def get_workbook_tags(self, workbook_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags")

    async def tag_workbook(self, workbook_id: str, tag_name: str) -> JSONValue:
        """Apply a version tag to a workbook.

        POST /v2/workbooks/tag takes the tag NAME (not its ID) under the key
        "tag" — per the published spec, required fields are workbookId + tag.
        """
        return await self.post("/v2/workbooks/tag", {"workbookId": workbook_id, "tag": tag_name})

    async def remove_workbook_tag(self, workbook_id: str, tag_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/{_path_id('tag_id', tag_id)}"
        )

    async def set_workbook_badge(self, workbook_id: str, badge: str, badge_note: str | None = None) -> JSONValue:
        """Set or replace a workbook badge (setWorkbookBadge). Omitting ``badgeNote`` clears the note."""
        return await self.put(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/badge", _badge_body(badge, badge_note)
        )

    # ─── Templates ─────────────────────────────────────────────────────────
    async def list_templates(self, limit: int = 200) -> JSONValue:
        return await self.paged_list("/v2/templates", limit=limit)

    async def get_template(self, template_id: str) -> JSONValue:
        return await self.get(f"/v2/templates/{_path_id('template_id', template_id)}")

    async def save_workbook_from_template(self, template_id: str, folder_id: str, name: str | None = None) -> JSONValue:
        body: dict[str, Any] = {"templateId": template_id, "folderId": folder_id}
        if name:
            body["name"] = name
        return await self.post("/v2/templates/save_workbook", body)

    async def save_template_from_workbook(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/saveTemplate", body)

    async def swap_template_sources(self, template_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/templates/{_path_id('template_id', template_id)}/swapSources", body)

    async def swap_template_connections(self, template_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/templates/{templateId}/swapConnections (swapTemplateConnections)."""
        return await self.post(f"/v2/templates/{_path_id('template_id', template_id)}/swapConnections", body)

    async def swap_template_source_elements(self, template_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/templates/{templateId}/swapSourceElements (swapTemplateSourceElements)."""
        return await self.post(f"/v2/templates/{_path_id('template_id', template_id)}/swapSourceElements", body)

    # ─── Data Models ───────────────────────────────────────────────────────
    async def list_data_models(self, limit: int = 200) -> JSONValue:
        return await self.paged_list("/v2/dataModels", limit=limit)

    async def get_data_model(self, data_model_id: str) -> JSONValue:
        return await self.get(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}")

    async def get_data_model_spec(self, data_model_id: str) -> JSONValue:
        return await self.get(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/spec")

    async def create_data_model_spec(self, spec: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/dataModels/spec", spec)

    async def update_data_model_spec(self, data_model_id: str, spec: dict[str, Any]) -> JSONValue:
        return await self.put(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/spec", spec)

    async def list_data_model_elements(self, data_model_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements")

    async def list_data_model_columns(self, data_model_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/columns")

    async def list_data_model_sources(self, data_model_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/sources")

    async def swap_data_model_connections(self, data_model_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/dataModels/{dataModelId}/swapConnections (dataModels_swapDataModelConnections)."""
        return await self.post(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/swapConnections", body)

    async def swap_data_model_source_elements(self, data_model_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/dataModels/{dataModelId}/swapSourceElements (dataModels_swapDataModelSourceElements)."""
        return await self.post(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/swapSourceElements", body)

    async def list_data_model_ai_context(self, data_model_id: str, page_size: int = 200) -> JSONValue:
        """GET /v2/dataModels/{dataModelId}/aiContext (listDataModelAiContext), every page."""
        return await self.paged_list_token(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/aiContext", page_size=page_size
        )

    async def update_data_model_ai_context(self, data_model_id: str, body: dict[str, Any]) -> JSONValue:
        """PUT /v2/dataModels/{dataModelId}/aiContext (createOrReplaceDataModelAiContext)."""
        return await self.put(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/aiContext", body)

    async def delete_data_model_ai_context(self, data_model_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/dataModels/{dataModelId}/aiContext:delete (deleteDataModelAiContext)."""
        return await self.post(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/aiContext:delete", body)

    async def materialize_data_model(self, data_model_id: str, body: dict[str, Any] | None = None) -> JSONValue:
        """Trigger materialization for a data model."""
        return await self.post(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}:materialize", body or {})

    async def get_data_model_materialization(self, data_model_id: str, materialization_id: str) -> JSONValue:
        return await self.get(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/materializations/"
            f"{_path_id('materialization_id', materialization_id)}"
        )

    async def list_data_model_materialization_schedules(self, data_model_id: str) -> JSONValue:
        return await self.paged_list_token(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/materializationSchedules"
        )

    async def list_data_model_lineage(self, data_model_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/lineage")

    async def tag_data_model(self, data_model_id: str, tag_name: str) -> JSONValue:
        """Apply a version tag to a data model.

        POST /v2/dataModels/tag takes the tag NAME under the key "tag".
        """
        return await self.post("/v2/dataModels/tag", {"dataModelId": data_model_id, "tag": tag_name})

    async def set_data_model_badge(self, data_model_id: str, badge: str, badge_note: str | None = None) -> JSONValue:
        """Set or replace a data model badge (setDataModelBadge). Omitting ``badgeNote`` clears the note."""
        return await self.put(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/badge", _badge_body(badge, badge_note)
        )

    async def tag_git_repository(
        self,
        repository_path: str,
        ref: str,
        tag_name: str,
        source_mapping_config: list[GitSourceMapping] | None = None,
        data_model_source_tagged_versions: list[DataModelSourceTaggedVersion] | None = None,
        is_default: bool | None = None,
    ) -> JSONValue:
        """Tag the data models linked to a Git repository (tagGitRepository). Needs the Admin account type.

        POST /v2/gitIntegration/tagRepository requires ``repositoryPath`` (owner/repo), ``ref`` (a
        commit SHA or Git tag) and ``tagName``. The optional keys are sent only when set.
        """
        body: dict[str, Any] = {"repositoryPath": repository_path, "ref": ref, "tagName": tag_name}
        if source_mapping_config is not None:
            body["sourceMappingConfig"] = [item.model_dump() for item in source_mapping_config]
        if data_model_source_tagged_versions is not None:
            body["dataModelSourceTaggedVersions"] = [item.model_dump() for item in data_model_source_tagged_versions]
        if is_default is not None:
            body["isDefault"] = is_default
        return await self.post("/v2/gitIntegration/tagRepository", body)

    async def list_data_model_tags(self, data_model_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/tags")

    # ─── Members ───────────────────────────────────────────────────────────
    async def list_members(self, limit: int = 200) -> JSONValue:
        """Every member, from ``GET /v2.1/members`` (same query parameters as ``/v2``)."""
        return await self.paged_list("/v2.1/members", limit=limit)

    async def get_member(self, member_id: str) -> JSONValue:
        return await self.get(f"/v2/members/{_path_id('member_id', member_id)}")

    async def create_member(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/members", body)

    async def update_member(self, member_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/members/{_path_id('member_id', member_id)}", body)

    async def deactivate_member(self, member_id: str) -> int:
        """Deactivate a member (Sigma's soft-delete semantic via DELETE /v2/members/{memberId})."""
        return await self.delete(f"/v2/members/{_path_id('member_id', member_id)}")

    async def get_current_user(self) -> JSONValue:
        return await self.get("/v2/whoami")

    async def list_member_files(self, member_id: str, limit: int = 200) -> JSONValue:
        return await self.paged_list(f"/v2/members/{_path_id('member_id', member_id)}/files", limit=limit)

    async def list_recent_files(self, member_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/members/{_path_id('member_id', member_id)}/files/recents")

    # ─── Teams ─────────────────────────────────────────────────────────────
    async def list_teams(self, limit: int = 200) -> JSONValue:
        """Every team, from ``GET /v2.1/teams`` (same query parameters as ``/v2``)."""
        return await self.paged_list("/v2.1/teams", limit=limit)

    async def get_team(self, team_id: str) -> JSONValue:
        return await self.get(f"/v2/teams/{_path_id('team_id', team_id)}")

    async def create_team(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/teams", body)

    async def update_team(self, team_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/teams/{_path_id('team_id', team_id)}", body)

    async def delete_team(self, team_id: str) -> int:
        return await self.delete(f"/v2/teams/{_path_id('team_id', team_id)}")

    async def list_team_members(self, team_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/teams/{_path_id('team_id', team_id)}/members")

    async def update_team_members(self, team_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/teams/{_path_id('team_id', team_id)}/members", body)

    async def update_team_admins(self, team_id: str, body: dict[str, Any]) -> JSONValue:
        """PATCH /v2/teams/{teamId}/teamAdmins (teams_updateTeamAdmins)."""
        return await self.patch(f"/v2/teams/{_path_id('team_id', team_id)}/teamAdmins", body)

    async def assign_user_attributes_to_team(self, team_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/teams/{teamId}/assignedUserAttributes (teams_assignUserAttributesToTeam)."""
        return await self.post(f"/v2/teams/{_path_id('team_id', team_id)}/assignedUserAttributes", body)

    # ─── Files / Folders ───────────────────────────────────────────────────
    async def list_files(self, params: dict[str, Any] | None = None) -> JSONValue:
        return await self.paged_list("/v2/files", params)

    async def get_file(self, inode_id: str) -> JSONValue:
        return await self.get(f"/v2/files/{_path_id('inode_id', inode_id)}")

    async def create_file(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/files", body)

    async def update_file(self, inode_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/files/{_path_id('inode_id', inode_id)}", body)

    # ─── Tags ──────────────────────────────────────────────────────────────
    async def list_tags(self, page: str | None = None, limit: int | None = None) -> JSONValue:
        """Every tag from ``page`` (or the first page) to the last; ``limit`` is the page size."""
        params: dict[str, Any] = {"page": page} if page else {}
        return await self.paged_list("/v2/tags", params, limit=limit or 200)

    async def get_tag(self, tag_id: str) -> JSONValue:
        """One version tag by ID (``GET /v2/tags/{tagId}``)."""
        return await self.get(f"/v2/tags/{_path_id('tag_id', tag_id)}")

    async def create_tag(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/tags", body)

    async def update_tag(self, tag_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/tags/{_path_id('tag_id', tag_id)}", body)

    async def delete_tag(self, tag_id: str) -> int:
        return await self.delete(f"/v2/tags/{_path_id('tag_id', tag_id)}")

    async def list_workbooks_for_tag(self, tag_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/tags/{_path_id('tag_id', tag_id)}/workbooks")

    # ─── User Attributes ───────────────────────────────────────────────────
    async def list_user_attributes(self) -> JSONValue:
        return await self.paged_list("/v2/user-attributes")

    async def get_user_attribute(self, attr_id: str) -> JSONValue:
        return await self.get(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}")

    async def create_user_attribute(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/user-attributes", body)

    async def update_user_attribute(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}", body)

    async def delete_user_attribute(self, attr_id: str) -> int:
        return await self.delete(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}")

    async def set_user_attribute_for_users(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/users", body)

    async def set_user_attribute_for_teams(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/teams", body)

    async def set_user_attribute_for_tenants(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/tenants", body)

    async def get_user_attribute_user_assignments(self, attr_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/users")

    async def get_user_attribute_team_assignments(self, attr_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/teams")

    async def get_user_attribute_tenant_assignments(self, attr_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/tenants")

    async def update_user_attribute_for_users(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/users", body)

    async def update_user_attribute_for_teams(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/teams", body)

    async def update_user_attribute_for_tenants(self, attr_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/tenants", body)

    async def delete_user_attribute_for_user(self, attr_id: str, user_id: str) -> int:
        return await self.delete(
            f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/users/{_path_id('user_id', user_id)}"
        )

    async def delete_user_attribute_for_team(self, attr_id: str, team_id: str) -> int:
        return await self.delete(
            f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/teams/{_path_id('team_id', team_id)}"
        )

    async def delete_user_attribute_for_tenant(self, attr_id: str, tenant_org_id: str) -> int:
        return await self.delete(
            f"/v2/user-attributes/{_path_id('attr_id', attr_id)}/tenants/{_path_id('tenant_org_id', tenant_org_id)}"
        )

    # ─── Account Types ─────────────────────────────────────────────────────
    async def list_account_types(self) -> JSONValue:
        return await self.paged_list_token("/v2/accountTypes")

    async def create_account_type(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/accountTypes", body)

    async def delete_account_type(self, account_type_id: str) -> int:
        return await self.delete(f"/v2/accountTypes/{_path_id('account_type_id', account_type_id)}")

    # ─── Workspaces ────────────────────────────────────────────────────────
    async def list_workspaces(self, limit: int = 200, page: str | None = None) -> JSONValue:
        """Every workspace from ``page`` (or the first page) to the last; ``limit`` is the page size.

        The path is ``GET /v2.1/workspaces``; the query parameters are the same as ``/v2``.
        """
        params: dict[str, Any] = {"page": page} if page else {}
        return await self.paged_list("/v2.1/workspaces", params, limit=limit)

    async def get_workspace(self, workspace_id: str) -> JSONValue:
        return await self.get(f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}")

    async def create_workspace(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/workspaces", body)

    async def update_workspace(self, workspace_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}", body)

    async def delete_workspace(self, workspace_id: str) -> int:
        return await self.delete(f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}")

    async def list_workspace_grants(
        self, workspace_id: str, page: str | None = None, limit: int | None = None
    ) -> JSONValue:
        """Every grant from ``page`` (or the first page) to the last; ``limit`` is the page size."""
        params: dict[str, Any] = {"page": page} if page else {}
        return await self.paged_list(
            f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}/grants", params, limit=limit or 200
        )

    async def grant_workspace_access(self, workspace_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}/grants", body)

    async def delete_workspace_grant(self, workspace_id: str, grant_id: str) -> int:
        return await self.delete(
            f"/v2/workspaces/{_path_id('workspace_id', workspace_id)}/grants/{_path_id('grant_id', grant_id)}"
        )

    # ─── Favorites ─────────────────────────────────────────────────────────
    async def favorite(self, member_id: str, inode_id: str) -> JSONValue:
        """Add a file to a member's favorites."""
        return await self.post("/v2/favorites", {"memberId": member_id, "inodeId": inode_id})

    async def unfavorite(self, member_id: str, inode_id: str) -> int:
        """Remove a file from a member's favorites."""
        return await self.delete(
            f"/v2/favorites/member/{_path_id('member_id', member_id)}/file/{_path_id('inode_id', inode_id)}"
        )

    async def list_favorites_for_member(self, member_id: str) -> JSONValue:
        """List a member's favorited files."""
        return await self.paged_list(f"/v2/favorites/member/{_path_id('member_id', member_id)}")

    # ─── Grants (generic) ─────────────────────────────────────────────────
    async def create_or_update_grant(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/grants", body)

    async def get_grant(self, grant_id: str) -> JSONValue:
        return await self.get(f"/v2/grants/{_path_id('grant_id', grant_id)}")

    async def delete_grant(self, grant_id: str) -> int:
        return await self.delete(f"/v2/grants/{_path_id('grant_id', grant_id)}")

    async def list_grants(self, params: dict[str, Any] | None = None) -> JSONValue:
        return await self.paged_list("/v2/grants", params)

    # ─── Reports ──────────────────────────────────────────────────────────
    async def list_reports(self, limit: int = 200) -> JSONValue:
        return await self.paged_list("/v2/reports", limit=limit)

    async def get_report(self, report_id: str, include_contents: bool | None = None) -> JSONValue:
        """GET /v2/reports/{reportId}. ``includeContents`` is sent only when set."""
        params = _drop_none({"includeContents": include_contents})
        return await self.get(f"/v2/reports/{_path_id('report_id', report_id)}", params=params or None)

    async def create_report(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/reports", body)

    async def duplicate_report(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/copy", body)

    async def update_report_contents(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.put(f"/v2/reports/{_path_id('report_id', report_id)}/contents", body)

    async def verify_report_spec(self, body: dict[str, Any]) -> JSONValue:
        """Validate a report code representation without creating it.

        ``POST /v2/reports/spec/verify`` is deprecated; the spec's replacement is
        ``POST /v2/reports`` with ``contents`` and ``dryRun: true``. Same body and result
        shapes as :meth:`verify_workbook_spec`.
        """
        r = await self._request(
            "POST", "/v2/reports", json_data=_dry_run_body(body), allow_statuses=_DRY_RUN_FAILED_STATUSES
        )
        return _dry_run_result(r, "/v2/reports")

    async def duplicate_tagged_report(
        self, report_id: str, tag_name: str, body: dict[str, Any] | None = None
    ) -> JSONValue:
        return await self.post(
            f"/v2/reports/{_path_id('report_id', report_id)}/tag/{_path_id('tag_name', tag_name)}/copy", body or {}
        )

    async def list_report_sources(self, report_id: str) -> JSONValue:
        return await self.get(f"/v2/reports/{_path_id('report_id', report_id)}/sources")

    async def swap_report_sources(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/swapSources", body)

    async def list_report_pages(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/pages")

    async def list_report_page_elements(self, report_id: str, page_id: str) -> JSONValue:
        return await self.paged_list_token(
            f"/v2/reports/{_path_id('report_id', report_id)}/pages/{_path_id('page_id', page_id)}/elements"
        )

    async def list_report_elements(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/elements")

    async def list_report_columns(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/columns")

    async def get_report_element_query(self, report_id: str, element_id: str) -> JSONValue:
        return await self.get(
            f"/v2/reports/{_path_id('report_id', report_id)}/elements/{_path_id('element_id', element_id)}/query"
        )

    async def list_report_queries(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/queries")

    async def list_report_controls(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/controls")

    async def list_report_lineage(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/lineage")

    async def get_report_version_history(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/version-history")

    async def export_report(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/export", body)

    async def send_report(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/send", body)

    async def list_report_schedules(self, report_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/reports/{_path_id('report_id', report_id)}/schedules")

    async def create_report_schedule(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/schedules", body)

    async def update_report_schedule(self, report_id: str, schedule_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(
            f"/v2/reports/{_path_id('report_id', report_id)}/schedules/{_path_id('schedule_id', schedule_id)}", body
        )

    async def delete_report_schedule(self, report_id: str, schedule_id: str) -> int:
        return await self.delete(
            f"/v2/reports/{_path_id('report_id', report_id)}/schedules/{_path_id('schedule_id', schedule_id)}"
        )

    async def create_report_grant(self, report_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/reports/{_path_id('report_id', report_id)}/grants", body)

    async def delete_report_grant(self, report_id: str, grant_id: str) -> int:
        return await self.delete(
            f"/v2/reports/{_path_id('report_id', report_id)}/grants/{_path_id('grant_id', grant_id)}"
        )

    async def list_report_tags(self, report_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/reports/{_path_id('report_id', report_id)}/tags")

    async def tag_report(self, report_id: str, tag_name: str) -> JSONValue:
        """Apply a version tag to a report.

        NOTE: reports differ from workbooks and data models — the spec requires
        the key "tagName" here, not "tag".
        """
        return await self.post("/v2/reports/tag", {"reportId": report_id, "tagName": tag_name})

    async def remove_report_tag(self, report_id: str, tag_id: str) -> int:
        return await self.delete(f"/v2/reports/{_path_id('report_id', report_id)}/tags/{_path_id('tag_id', tag_id)}")

    async def set_report_badge(self, report_id: str, badge: str, badge_note: str | None = None) -> JSONValue:
        """Set or replace a report badge (setReportBadge). Omitting ``badgeNote`` clears the note."""
        return await self.put(f"/v2/reports/{_path_id('report_id', report_id)}/badge", _badge_body(badge, badge_note))

    async def convert_workbook_to_report(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/convertToReport", body)

    # ─── Deployment Policies ──────────────────────────────────────────────
    async def list_deployments(self) -> JSONValue:
        return await self.paged_list_token("/v2/deploymentPolicies")

    async def get_deployment(self, policy_id: str) -> JSONValue:
        return await self.get(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}")

    async def create_deployment(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/deploymentPolicies", body)

    async def update_deployment(self, policy_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}", body)

    async def delete_deployment(self, policy_id: str) -> int:
        """Delete (archive) a deployment policy."""
        return await self.delete(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}")

    async def list_deployment_documents(self, policy_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/files")

    async def add_deployment_documents(self, policy_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/files", body)

    async def remove_deployment_document(self, policy_id: str, inode_id: str) -> int:
        return await self.delete(
            f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/files/{_path_id('inode_id', inode_id)}"
        )

    async def list_deployable_tenants(self) -> JSONValue:
        return await self.paged_list_token("/v2/deploymentPolicies/tenants")

    async def list_deployment_tenants(self, policy_id: str) -> JSONValue:
        return await self.paged_list_token(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/tenants")

    async def add_deployment_tenant(self, policy_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/tenants", body)

    async def remove_deployment_tenant(self, policy_id: str, tenant_org_id: str) -> int:
        return await self.delete(
            f"/v2/deploymentPolicies/{_path_id('policy_id', policy_id)}/tenants/"
            f"{_path_id('tenant_org_id', tenant_org_id)}"
        )

    # ─── Tenants ──────────────────────────────────────────────────────────
    async def list_tenants(self) -> JSONValue:
        return await self.paged_list_token("/v2/tenants")

    async def get_tenant(self, tenant_id: str) -> JSONValue:
        return await self.get(f"/v2/tenants/{_path_id('tenant_id', tenant_id)}")

    async def create_tenant(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/tenants", body)

    async def update_tenant(self, tenant_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/tenants/{_path_id('tenant_id', tenant_id)}", body)

    async def delete_tenant(self, tenant_id: str) -> int:
        return await self.delete(f"/v2/tenants/{_path_id('tenant_id', tenant_id)}")

    async def list_tenant_deployment_capabilities(self, tenant_org_id: str) -> JSONValue:
        return await self.paged_list_token(
            f"/v2/tenants/{_path_id('tenant_org_id', tenant_org_id)}/capabilities/deployments"
        )

    async def batch_add_tenant_capabilities(self, tenant_org_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/tenants/{_path_id('tenant_org_id', tenant_org_id)}/capabilities/deployments:batchAdd", body
        )

    async def batch_remove_tenant_capabilities(self, tenant_org_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/tenants/{_path_id('tenant_org_id', tenant_org_id)}/capabilities/deployments:batchRemove", body
        )

    # ─── API Connectors ───────────────────────────────────────────────────
    async def list_api_connectors(self) -> JSONValue:
        return await self.paged_list_token("/v2/api-connectors")

    async def get_api_connector(self, connector_id: str) -> JSONValue:
        return await self.get(f"/v2/api-connectors/{_path_id('connector_id', connector_id)}")

    async def create_api_connector(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/api-connectors", body)

    async def update_api_connector(self, connector_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/api-connectors/{_path_id('connector_id', connector_id)}", body)

    async def delete_api_connector(self, connector_id: str) -> int:
        return await self.delete(f"/v2/api-connectors/{_path_id('connector_id', connector_id)}")

    # ─── API Credentials ──────────────────────────────────────────────────
    async def list_api_credentials(self) -> JSONValue:
        return await self.paged_list_token("/v2/api-credentials")

    async def get_api_credential(self, credential_id: str) -> JSONValue:
        return await self.get(f"/v2/api-credentials/{_path_id('credential_id', credential_id)}")

    async def create_api_credential(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/api-credentials", body)

    async def update_api_credential(self, credential_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/api-credentials/{_path_id('credential_id', credential_id)}", body)

    async def delete_api_credential(self, credential_id: str) -> int:
        return await self.delete(f"/v2/api-credentials/{_path_id('credential_id', credential_id)}")

    # ─── Source Swap Policies ─────────────────────────────────────────────
    async def list_source_swap_policies(self) -> JSONValue:
        return await self.paged_list("/v2/sourceSwapPolicies")

    async def get_source_swap_policy(self, policy_id: str) -> JSONValue:
        return await self.get(f"/v2/sourceSwapPolicies/{_path_id('policy_id', policy_id)}")

    async def create_source_swap_policy(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/sourceSwapPolicies", body)

    async def update_source_swap_policy(self, policy_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/sourceSwapPolicies/{_path_id('policy_id', policy_id)}", body)

    async def delete_source_swap_policy(self, policy_id: str) -> int:
        return await self.delete(f"/v2/sourceSwapPolicies/{_path_id('policy_id', policy_id)}")

    # ─── Shared Templates ─────────────────────────────────────────────────
    async def list_shared_templates(self) -> JSONValue:
        return await self.paged_list("/v2/shared_templates/shared_with_you")

    async def accept_shared_template(self, share_id: str) -> JSONValue:
        """Accept a shared template. The shareId goes in the body."""
        return await self.post("/v2/shared_templates/accept", {"shareId": share_id})

    async def delete_shared_template(self, share_id: str) -> int:
        return await self.delete(f"/v2/shared_templates/{_path_id('share_id', share_id)}")

    # ─── Translations ─────────────────────────────────────────────────────
    async def list_translations(self) -> JSONValue:
        return await self.paged_list("/v2/translations/organization")

    async def get_translation(self, lng: str) -> JSONValue:
        return await self.get(f"/v2/translations/organization/{_path_id('lng', lng)}")

    async def get_translation_variant(self, lng: str, variant: str) -> JSONValue:
        return await self.get(f"/v2/translations/organization/{_path_id('lng', lng)}/{_path_id('variant', variant)}")

    async def create_translation(self, lng: str, body: dict[str, Any]) -> JSONValue:
        payload = {**body, "lng": lng}
        return await self.post("/v2/translations/organization", payload)

    async def update_translation(self, lng: str, body: dict[str, Any]) -> JSONValue:
        return await self.put(f"/v2/translations/organization/{_path_id('lng', lng)}", body)

    async def update_translation_variant(self, lng: str, variant: str, body: dict[str, Any]) -> JSONValue:
        return await self.put(
            f"/v2/translations/organization/{_path_id('lng', lng)}/{_path_id('variant', variant)}", body
        )

    async def delete_translation(self, lng: str) -> int:
        return await self.delete(f"/v2/translations/organization/{_path_id('lng', lng)}")

    async def delete_translation_variant(self, lng: str, variant: str) -> int:
        return await self.delete(f"/v2/translations/organization/{_path_id('lng', lng)}/{_path_id('variant', variant)}")

    # ─── Member extended ──────────────────────────────────────────────────
    async def list_member_teams(self, member_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/members/{_path_id('member_id', member_id)}/teams")

    async def list_member_schedules(self, member_id: str) -> JSONValue:
        return await self.paged_list(f"/v2/members/{_path_id('member_id', member_id)}/schedules")

    async def revoke_member_tokens(self, member_id: str) -> JSONValue:
        return await self.post(f"/v2/members/{_path_id('member_id', member_id)}/revoke")

    # ─── Connection extended ──────────────────────────────────────────────
    async def add_dbt_metadata(
        self, connection_id: str, artifacts: bytes, filename: str = "target.tar.gz"
    ) -> JSONValue:
        """Upload dbt run artifacts: *artifacts* is a tar.gz of the dbt project's ``target`` directory.

        Sigma takes ``multipart/form-data`` with the file in the required ``artifacts`` field and
        answers 201 (https://help.sigmacomputing.com/reference/post-connection-dbt-artifacts).
        """
        r = await self._request(
            "POST",
            f"/v2/connections/{_path_id('connection_id', connection_id)}/dbtArtifacts",
            files={"artifacts": (filename, artifacts, "application/gzip")},
        )
        return self._parse_json_body(r)

    # ─── Workbook extended ────────────────────────────────────────────────
    async def share_workbook_cross_org(self, workbook_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/shareCrossOrg", body)

    async def duplicate_tagged_workbook(
        self, workbook_id: str, tag_name: str, body: dict[str, Any] | None = None
    ) -> JSONValue:
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tag/{_path_id('tag_name', tag_name)}/copy",
            body or {},
        )

    async def list_workbook_page_elements(self, workbook_id: str, page_id: str) -> JSONValue:
        return await self.paged_list(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/pages/{_path_id('page_id', page_id)}/elements"
        )

    async def get_element_query(self, workbook_id: str, element_id: str) -> JSONValue:
        return await self.get(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements/{_path_id('element_id', element_id)}/query"
        )

    async def get_element_columns(self, workbook_id: str, element_id: str) -> JSONValue:
        return await self.paged_list(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements/"
            f"{_path_id('element_id', element_id)}/columns"
        )

    async def list_element_lineage(self, workbook_id: str, element_id: str) -> JSONValue:
        return await self.get(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/lineage/elements/"
            f"{_path_id('element_id', element_id)}"
        )

    # ─── Query/Download (A3: routed through _request for retry/rate-limit) ─
    async def download_query(self, query_id: str) -> bytes:
        r = await self.download_query_raw(query_id)
        return r.content

    # ─── Paginated list helpers (return complete result sets) ──────────────
    async def list_all_workbooks(self) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2/workbooks")

    async def list_all_members(self) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2.1/members")

    async def list_all_teams(self) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2.1/teams")

    async def list_all_files(self, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2/files", params)

    async def list_all_reports(self) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2/reports")

    async def list_all_data_models(self) -> list[dict[str, Any]]:
        return await self.auto_paginate("/v2/dataModels")

    # ─── Query/Download (raw response for polling) ────────────────────────
    async def download_query_raw(self, query_id: str, *, max_bytes: int | None = None) -> Response:
        """GET /v2/query/{queryId}/download returning the raw Response (for 204 vs 200 checking)."""
        return await self._request(
            "GET",
            f"/v2/query/{_path_id('query_id', query_id)}/download",
            allow_statuses=frozenset({204}),
            max_bytes=max_bytes,
        )

    async def download_query_export(self, query_id: str, max_bytes: int = 10_000_000) -> dict[str, Any]:
        """Download an exported query file or report export status with payload size bounding."""
        r = await self.download_query_raw(query_id, max_bytes=max_bytes)
        if r.status_code == 204:
            return {
                "status": "processing",
                "queryId": query_id,
                "message": "The export is still processing. Retry the request once it completes.",
            }

        content_type = r.headers.get("content-type", "")
        content = r.content
        total_size = len(content)
        content_len_hdr = r.headers.get("content-length")
        if content_len_hdr and content_len_hdr.isdigit():
            reported_len = int(content_len_hdr)
            if reported_len > total_size:
                total_size = reported_len

        if total_size > max_bytes:
            return {
                "status": "ready",
                "contentType": content_type,
                "sizeBytes": total_size,
                "error": f"Export size exceeds maximum allowed bytes ({total_size} > {max_bytes}).",
            }

        if "application/json" in content_type:
            try:
                data = json.loads(content.decode("utf-8"))
                return {"status": "ready", "contentType": content_type, "data": data}
            except Exception:
                pass
        if "text/" in content_type or "csv" in content_type:
            return {
                "status": "ready",
                "contentType": content_type,
                "content": content.decode("utf-8", errors="replace"),
            }
        return {
            "status": "ready",
            "contentType": content_type,
            "sizeBytes": total_size,
            "dataBase64": base64.b64encode(content).decode("ascii"),
        }

    # ─── Workbook Agents ──────────────────────────────────────────────────
    async def list_workbook_agents(self, workbook_id: str, version_tag_name: str | None = None) -> JSONValue:
        """One GET. The response may carry ``nextPageToken``, but the spec documents no
        ``pageToken``/``pageSize`` request parameter for ``/v2/workbooks/{id}/agents``, so it
        cannot be paged per the spec; the token is returned as Sigma sent it.
        """
        params: dict[str, Any] = {}
        if version_tag_name:
            params["versionTagName"] = version_tag_name
        return await self.get(f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/agents", params=params or None)

    async def run_workbook_agent(self, workbook_id: str, agent_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/agents/{_path_id('agent_id', agent_id)}", body
        )

    async def list_org_workbook_agents(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        """Every agent from ``page_token`` (or the first page) to the last.

        ``page_size`` is the page size; the spec caps ``/v2/workbookAgents`` at 100 per page.
        """
        params: dict[str, Any] = {"pageToken": page_token} if page_token else {}
        return await self.paged_list_token("/v2/workbookAgents", params, page_size=page_size or 100)

    # ─── Organization Settings & AI Configuration ──────────────────────────
    async def configure_org_ai(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/organizations/settings/aiConfigs", body)

    async def get_org_setting(self, setting_name: str) -> JSONValue:
        return await self.get(f"/v2/organizations/settings/{_path_id('setting_name', setting_name)}")

    async def update_org_setting(self, setting_name: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/organizations/settings/{_path_id('setting_name', setting_name)}", body)

    async def reset_org_email_branding(self) -> int:
        return await self.delete("/v2/organizations/settings/emailBranding")

    # ─── IP Allowlist (v3alpha) ────────────────────────────────────────────
    async def list_allowed_ips(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        """Every allowlist entry from ``page_token`` (or the first page) to the last; ``page_size`` is the page size."""
        params: dict[str, Any] = {"pageToken": page_token} if page_token else {}
        return await self.paged_list_token("/v3alpha/allowedIps", params, page_size=page_size or 200)

    async def batch_create_allowed_ips(self, entries: list[dict[str, Any]]) -> JSONValue:
        return await self.post("/v3alpha/allowedIps:batchCreate", {"entries": entries})

    async def batch_delete_allowed_ips(self, entry_ids: list[str]) -> JSONValue:
        return await self.post("/v3alpha/allowedIps:batchDelete", {"ipAllowlistEntryIds": entry_ids})

    # ─── Member search ────────────────────────────────────────────────────
    async def search_members(self, search: str, limit: int = 120) -> JSONValue:
        """Members filtered by email address (``GET /v2.1/members?email=``), every page.

        Sigma removed the ``search`` (name) filter from the members list (release notes of
        2026-03-20); the spec lists only ``email``. ``/v2.1/members`` takes the same query
        parameters as ``/v2/members``. A value without ``@`` is refused before any request.
        Sigma's filter is not documented as exact, so callers that act on a member compare
        each result's ``email`` themselves.
        """
        if "@" not in search:
            raise ValueError("search_members takes an email address; Sigma's member list filters only by email")
        return await self.paged_list("/v2.1/members", {"email": search}, limit=limit)

    # ─── Coverage gaps (credentials, keys, SAML, org config, warehouse, models) ─
    async def list_client_credentials(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        """Every API client credential (``GET /v2/credentials``), following ``nextPageToken``."""
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token("/v2/credentials", params, page_size=page_size or 200)

    async def create_client_credential(self, body: dict[str, Any]) -> JSONValue:
        """Create an API client credential. Sigma returns ``clientSecret`` once."""
        return await self.post("/v2/credentials", body)

    async def delete_client_credential(self, client_id: str) -> int:
        return await self.delete(f"/v2/credentials/{_path_id('client_id', client_id)}")

    async def list_json_web_keys(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token("/v2/jsonWebKeys", params, page_size=page_size or 200)

    async def list_jwk_set_keys(self, jwk_set_id: str) -> JSONValue:
        return await self.get(f"/v2/jwkSets/{_path_id('jwk_set_id', jwk_set_id)}/jsonWebKeys")

    async def create_jwk_set(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/jwkSets", body)

    async def create_json_web_key(self, jwk_set_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/jwkSets/{_path_id('jwk_set_id', jwk_set_id)}/jsonWebKeys", body)

    async def activate_json_web_key(self, jwk_set_id: str, json_web_key_id: str) -> JSONValue:
        return await self.post(
            f"/v2/jwkSets/{_path_id('jwk_set_id', jwk_set_id)}/jsonWebKeys/"
            f"{_path_id('json_web_key_id', json_web_key_id)}:activate",
            {},
        )

    async def delete_jwk_set(self, jwk_set_id: str) -> int:
        return await self.delete(f"/v2/jwkSets/{_path_id('jwk_set_id', jwk_set_id)}")

    async def delete_json_web_key(self, jwk_set_id: str, json_web_key_id: str) -> int:
        return await self.delete(
            f"/v2/jwkSets/{_path_id('jwk_set_id', jwk_set_id)}/jsonWebKeys/"
            f"{_path_id('json_web_key_id', json_web_key_id)}"
        )

    async def list_saml_service_providers(
        self, page_token: str | None = None, page_size: int | None = None
    ) -> JSONValue:
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token("/v2/saml/service-providers", params, page_size=page_size or 200)

    async def list_saml_certificates(
        self, saml_service_provider_id: str, page_token: str | None = None, page_size: int | None = None
    ) -> JSONValue:
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates",
            params,
            page_size=page_size or 200,
        )

    async def get_saml_certificate(self, saml_service_provider_id: str, certificate_id: str) -> JSONValue:
        return await self.get(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates/"
            f"{_path_id('certificate_id', certificate_id)}"
        )

    async def create_saml_certificate(self, saml_service_provider_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates",
            body,
        )

    async def activate_saml_certificate(self, saml_service_provider_id: str, certificate_id: str) -> JSONValue:
        return await self.post(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates/"
            f"{_path_id('certificate_id', certificate_id)}/activate",
            {},
        )

    async def deactivate_saml_certificate(self, saml_service_provider_id: str, certificate_id: str) -> JSONValue:
        return await self.post(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates/"
            f"{_path_id('certificate_id', certificate_id)}/deactivate",
            {},
        )

    async def delete_saml_certificate(self, saml_service_provider_id: str, certificate_id: str) -> int:
        return await self.delete(
            f"/v2/saml/service-providers/{_path_id('saml_service_provider_id', saml_service_provider_id)}/certificates/"
            f"{_path_id('certificate_id', certificate_id)}"
        )

    async def list_plugins(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token("/v2/plugins", params, page_size=page_size or 200)

    async def list_custom_functions(self, page_token: str | None = None, page_size: int | None = None) -> JSONValue:
        """Every custom function (``GET /v2/customFunctions``), following ``nextPageToken``."""
        params = _drop_none({"pageToken": page_token})
        return await self.paged_list_token("/v2/customFunctions", params, page_size=page_size or 200)

    async def get_plugin(self, plugin_id: str) -> JSONValue:
        return await self.get(f"/v2/plugins/{_path_id('plugin_id', plugin_id)}")

    async def create_plugin(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/plugins", body)

    async def update_plugin(self, plugin_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/plugins/{_path_id('plugin_id', plugin_id)}", body)

    async def delete_plugin(self, plugin_id: str) -> int:
        return await self.delete(f"/v2/plugins/{_path_id('plugin_id', plugin_id)}")

    async def reset_org_smtp(self) -> int:
        return await self.delete("/v2/organizations/settings/smtp")

    async def list_export_email_templates(self, page: str | None = None, limit: int | None = None) -> JSONValue:
        params = _drop_none({"page": page})
        return await self.paged_list("/v2/organizations/settings/exportEmailTemplates", params, limit=limit or 200)

    async def list_storage_integrations(self) -> JSONValue:
        return await self.get("/v2/organizations/settings/storageIntegrations")

    async def create_storage_integration(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/organizations/settings/storageIntegrations", body)

    async def update_storage_integration(self, storage_integration_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(
            f"/v2/organizations/settings/storageIntegrations/"
            f"{_path_id('storage_integration_id', storage_integration_id)}",
            body,
        )

    async def delete_storage_integration(self, storage_integration_id: str) -> int:
        return await self.delete(
            f"/v2/organizations/settings/storageIntegrations/"
            f"{_path_id('storage_integration_id', storage_integration_id)}"
        )

    async def get_audit_log_storage(self) -> JSONValue:
        return await self.get("/v2/organizations/settings/storageIntegration/auditLogging")

    async def create_audit_log_storage(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/organizations/settings/storageIntegration/auditLogging", body)

    async def update_audit_log_storage(self, body: dict[str, Any]) -> JSONValue:
        return await self.patch("/v2/organizations/settings/storageIntegration/auditLogging", body)

    async def delete_audit_log_storage(self, delete_scheduled_exports: bool | None = None) -> int:
        """Delete audit-log storage. Sigma answers 202. ``deleteScheduledExports`` is a query flag."""
        params = _drop_none({"deleteScheduledExports": delete_scheduled_exports})
        r = await self._request(
            "DELETE",
            "/v2/organizations/settings/storageIntegration/auditLogging",
            params=params or None,
        )
        return r.status_code

    async def list_ai_budget_assignments(
        self,
        page_token: str | None = None,
        page_size: int | None = None,
        assignment_type: str | None = None,
        member_id: str | None = None,
        team_id: str | None = None,
        account_type_id: str | None = None,
    ) -> JSONValue:
        params = _drop_none(
            {
                "pageToken": page_token,
                "type": assignment_type,
                "memberId": member_id,
                "teamId": team_id,
                "accountTypeId": account_type_id,
            }
        )
        return await self.paged_list_token(
            "/v2/organizations/settings/aiBudgets/assignments", params, page_size=page_size or 200
        )

    async def assign_ai_budget(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/organizations/settings/aiBudgets/assignments", body)

    async def delete_ai_budget_assignment(self, assignment_id: str) -> int:
        return await self.delete(
            f"/v2/organizations/settings/aiBudgets/assignments/{_path_id('assignment_id', assignment_id)}"
        )

    async def list_account_type_permissions(self, account_type_id: str) -> JSONValue:
        return await self.get(f"/v2/accountTypes/{_path_id('account_type_id', account_type_id)}/permissions")

    async def update_account_type_permissions(self, account_type_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v2/accountTypes/{_path_id('account_type_id', account_type_id)}/permissions", body)

    async def list_team_user_attributes(
        self, team_id: str, page: str | None = None, limit: int | None = None
    ) -> JSONValue:
        params = _drop_none({"page": page})
        return await self.paged_list(
            f"/v2/teams/{_path_id('team_id', team_id)}/user-attributes", params, limit=limit or 200
        )

    async def list_tenant_workbooks(
        self,
        tenant_organization_id: str,
        parent_workbook_id: str | None = None,
        deployment_policy_id: str | None = None,
    ) -> JSONValue:
        params = _drop_none({"parentWorkbookId": parent_workbook_id, "deploymentPolicyId": deployment_policy_id})
        return await self.get(
            f"/v2/tenants/{_path_id('tenant_organization_id', tenant_organization_id)}/workbooks", params or None
        )

    async def get_webhook_schema(self, workbook_id: str, sequence_id: str) -> JSONValue:
        return await self.get(
            f"/v2/webhooks/{_path_id('workbook_id', workbook_id)}/{_path_id('sequence_id', sequence_id)}/schema"
        )

    async def send_webhook(self, workbook_id: str, sequence_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(
            f"/v2/webhooks/{_path_id('workbook_id', workbook_id)}/{_path_id('sequence_id', sequence_id)}", body
        )

    async def get_connection_path(self, inode_id: str) -> JSONValue:
        return await self.get(f"/v2/connections/paths/{_path_id('inode_id', inode_id)}")

    async def get_warehouse_connection(self, connection_id: str) -> JSONValue:
        """``GET /v3alpha/connections/{connectionId}`` (connection to a cloud data warehouse)."""
        return await self.get(f"/v3alpha/connections/{_path_id('connection_id', connection_id)}")

    async def create_warehouse_connection(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v3alpha/connections", body)

    async def update_warehouse_connection(self, connection_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.patch(f"/v3alpha/connections/{_path_id('connection_id', connection_id)}", body)

    async def list_column_security_rules(
        self, data_model_id: str, element_id: str, page: str | None = None, limit: int | None = None
    ) -> JSONValue:
        params = _drop_none({"page": page})
        return await self.paged_list(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/columnSecurityRules",
            params,
            limit=limit or 200,
        )

    async def create_column_security_rules(
        self, data_model_id: str, element_id: str, rules: list[dict[str, Any]]
    ) -> JSONValue:
        return await self.post(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/columnSecurityRules",
            rules,
        )

    async def update_column_security_rule(
        self, data_model_id: str, element_id: str, column_security_rule_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.put(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/columnSecurityRules/"
            f"{_path_id('column_security_rule_id', column_security_rule_id)}",
            body,
        )

    async def delete_column_security_rule(
        self, data_model_id: str, element_id: str, column_security_rule_id: str
    ) -> int:
        return await self.delete(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/columnSecurityRules/"
            f"{_path_id('column_security_rule_id', column_security_rule_id)}"
        )

    async def create_data_model_materialization_schedule(
        self, data_model_id: str, element_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.post(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules",
            body,
        )

    async def update_data_model_materialization_schedule(
        self, data_model_id: str, element_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.patch(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules",
            body,
        )

    async def delete_data_model_materialization_schedule(self, data_model_id: str, element_id: str) -> int:
        return await self.delete(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules"
        )

    async def get_data_model_element_query(
        self, data_model_id: str, element_id: str, tag_name: str | None = None
    ) -> JSONValue:
        params = _drop_none({"tagName": tag_name})
        return await self.get(
            f"/v2/dataModels/{_path_id('data_model_id', data_model_id)}/elements/"
            f"{_path_id('element_id', element_id)}/query",
            params or None,
        )

    async def migrate_dataset(self, dataset_id: str, body: dict[str, Any]) -> JSONValue:
        return await self.post(f"/v2/datasets/{_path_id('dataset_id', dataset_id)}/migrate", body)

    async def list_datasets(
        self, limit: int = 200, owner_id: str | None = None, skip_permission_check: bool | None = None
    ) -> JSONValue:
        """GET /v2/datasets (listDatasets, deprecated upstream), every page."""
        params = _drop_none({"ownerId": owner_id, "skipPermissionCheck": skip_permission_check})
        return await self.paged_list("/v2/datasets", params or None, limit=limit)

    async def get_dataset(self, dataset_id: str) -> JSONValue:
        """GET /v2/datasets/{datasetId} (getDataset, deprecated upstream)."""
        return await self.get(f"/v2/datasets/{_path_id('dataset_id', dataset_id)}")

    async def update_dataset_references(self, dataset_id: str, body: dict[str, Any]) -> JSONValue:
        """POST /v2/datasets/{datasetId}/updateReferences (updateMigratedDatasetReferences); answers 202."""
        return await self.post(f"/v2/datasets/{_path_id('dataset_id', dataset_id)}/updateReferences", body)

    async def create_materialization_schedule(
        self, workbook_id: str, element_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules",
            body,
        )

    async def update_materialization_schedule(
        self, workbook_id: str, element_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.patch(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules",
            body,
        )

    async def delete_materialization_schedule(self, workbook_id: str, element_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/elements/"
            f"{_path_id('element_id', element_id)}/materializationSchedules"
        )

    async def get_workbook_bookmark(self, workbook_id: str, bookmark_id: str) -> JSONValue:
        return await self.get(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/bookmarks/{_path_id('bookmark_id', bookmark_id)}"
        )

    async def list_tagged_workbook_bookmarks(
        self, workbook_id: str, tag_name: str, page: str | None = None, limit: int | None = None
    ) -> JSONValue:
        params = _drop_none({"page": page})
        return await self.paged_list(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/{_path_id('tag_name', tag_name)}/bookmarks",
            params,
            limit=limit or 200,
        )

    async def get_tagged_workbook_bookmark(self, workbook_id: str, tag_name: str, bookmark_id: str) -> JSONValue:
        return await self.get(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/"
            f"{_path_id('tag_name', tag_name)}/bookmarks/"
            f"{_path_id('bookmark_id', bookmark_id)}"
        )

    async def add_tagged_workbook_bookmark(self, workbook_id: str, tag_name: str, body: dict[str, Any]) -> JSONValue:
        # The spec path keeps the trailing slash.
        return await self.post(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/{_path_id('tag_name', tag_name)}/bookmarks/",
            body,
        )

    async def update_tagged_workbook_bookmark(
        self, workbook_id: str, tag_name: str, bookmark_id: str, body: dict[str, Any]
    ) -> JSONValue:
        return await self.patch(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/"
            f"{_path_id('tag_name', tag_name)}/bookmarks/"
            f"{_path_id('bookmark_id', bookmark_id)}",
            body,
        )

    async def delete_tagged_workbook_bookmark(self, workbook_id: str, tag_name: str, bookmark_id: str) -> int:
        return await self.delete(
            f"/v2/workbooks/{_path_id('workbook_id', workbook_id)}/tags/"
            f"{_path_id('tag_name', tag_name)}/bookmarks/"
            f"{_path_id('bookmark_id', bookmark_id)}"
        )

    async def get_report_element_columns(
        self,
        report_id: str,
        element_id: str,
        page_token: str | None = None,
        page_size: int | None = None,
        tag_name: str | None = None,
    ) -> JSONValue:
        params = _drop_none({"pageToken": page_token, "tagName": tag_name})
        return await self.paged_list_token(
            f"/v2/reports/{_path_id('report_id', report_id)}/elements/{_path_id('element_id', element_id)}/columns",
            params,
            page_size=page_size or 200,
        )

    async def list_report_element_lineage(self, report_id: str, element_id: str) -> JSONValue:
        return await self.get(
            f"/v2/reports/{_path_id('report_id', report_id)}/lineage/elements/{_path_id('element_id', element_id)}"
        )

    async def list_member_favorite_files(
        self, member_id: str, page: str | None = None, limit: int | None = None
    ) -> JSONValue:
        params = _drop_none({"page": page})
        return await self.paged_list(
            f"/v2/members/{_path_id('member_id', member_id)}/files/favorites", params, limit=limit or 200
        )

    async def create_shortcut(self, body: dict[str, Any]) -> JSONValue:
        return await self.post("/v2/shortcuts", body)

    # ─── Search, describe, and SQL query (Beta) ────────────────────────────
    async def search_documents(
        self,
        query: str | None = None,
        page_size: int | None = None,
        document_type: str | list[str] | None = None,
        owner_id: str | None = None,
        connection_id: str | None = None,
    ) -> JSONValue:
        """GET /v2/search (search_documents, Beta). Unset filters are omitted.

        ``filters`` is sent in the spec's bracket notation: ``filters[ownerId]`` and
        ``filters[connectionId]``. A list ``document_type`` is sent as a repeated
        ``documentType`` query parameter.
        """
        params = _drop_none(
            {
                "query": query,
                "pageSize": page_size,
                "documentType": document_type,
                "filters[ownerId]": owner_id,
                "filters[connectionId]": connection_id,
            }
        )
        return await self.get("/v2/search", params=params or None)

    async def describe_document(self, body: dict[str, Any]) -> JSONValue:
        """POST /v2/describe/document (describe_document, Beta). Read-only."""
        return await self.post("/v2/describe/document", body)

    async def describe_element(self, body: dict[str, Any]) -> JSONValue:
        """POST /v2/describe/element (describe_element, Beta). Read-only."""
        return await self.post("/v2/describe/element", body)

    async def query(self, body: dict[str, Any]) -> JSONValue:
        """POST /v2/query (query, Beta). Runs SQL; the workbook or data model is not changed."""
        return await self.post("/v2/query", body)
