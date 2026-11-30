"""The uncovered-endpoint gate, settings expansion, and fallback skip."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest
from scripts import check_openapi_drift as drift

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "scripts" / "drift_uncovered_baseline.txt"

_CLIENT = """
class SigmaClient:
    async def get_org_setting(self, setting_name):
        return await self.get(f"/v2/organizations/settings/{setting_name}")

    async def update_org_setting(self, setting_name, body):
        return await self.patch(f"/v2/organizations/settings/{setting_name}", body)

    async def other(self):
        return await self.get("/v2/covered")
"""


def _spec() -> dict[str, dict[str, dict[str, dict[str, object]]]]:
    from sigma_mcp.tools.admin import VALID_ORG_SETTINGS

    paths: dict[str, dict[str, dict[str, object]]] = {
        "/v2/organizations/settings/notARealSetting": {"get": {}},
        "/v2/covered": {"get": {}},
    }
    for name in VALID_ORG_SETTINGS:
        paths[f"/v2/organizations/settings/{name}"] = {"get": {}, "patch": {}}
    return {"paths": paths}


_SPEC = _spec()


def _write_client(tmp_path: Path) -> Path:
    path = tmp_path / "client.py"
    path.write_text(_CLIENT, encoding="utf-8")
    allow = tmp_path / "allow.txt"
    allow.write_text(
        "GET /v2/organizations/settings/{}  # template\nPATCH /v2/organizations/settings/{}  # template\n",
        encoding="utf-8",
    )
    return path


def test_committed_baseline_tags_are_valid() -> None:
    entries = drift.load_uncovered_baseline(BASELINE)
    assert entries is not None
    assert len(entries) == 24
    tags = [tag for _method, _path, tag, reason in entries]
    assert set(tags) <= {"deprecated", "excluded"}
    assert tags.count("deprecated") == 18
    assert tags.count("excluded") == 6
    assert "gap" not in tags
    assert all(reason for _m, _p, _t, reason in entries)


def test_settings_expansion_covers_smtp() -> None:
    from sigma_mcp.tools.admin import VALID_ORG_SETTINGS

    assert "smtp" in VALID_ORG_SETTINGS
    calls = {(c.method, c.normalized_path) for c in drift.extract_client_calls(drift.CLIENT_PATH)}
    expanded = drift.expand_org_settings(calls)
    assert ("GET", "/v2/organizations/settings/smtp") in expanded
    assert ("PATCH", "/v2/organizations/settings/smtp") in expanded
    assert ("GET", "/v2/organizations/settings/notARealSetting") not in expanded


def test_flag_fails_until_the_op_is_baselined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _write_client(tmp_path)
    baseline = tmp_path / "base.txt"
    baseline.write_text("", encoding="utf-8")
    monkeypatch.setattr(drift, "fetch_spec", lambda urls: (_SPEC, False))
    argv = [
        "--fail-on-new-uncovered",
        "--uncovered-baseline",
        str(baseline),
        "--client-path",
        str(client),
        "--allowlist",
        str(tmp_path / "allow.txt"),
    ]
    assert drift.main(argv) == 1
    failed = capsys.readouterr().out
    assert "❌ New uncovered endpoints: 1" in failed
    assert "GET /v2/organizations/settings/notARealSetting" in failed
    assert "GET /v2/organizations/settings/smtp" not in failed.split("❌ New uncovered")[-1]

    baseline.write_text(
        "GET /v2/organizations/settings/notARealSetting  # gap: waiting on a tool\n",
        encoding="utf-8",
    )
    assert drift.main(argv) == 0
    passed = capsys.readouterr().out
    assert "❌ New uncovered endpoints" not in passed


def test_without_the_flag_uncovered_stays_informational(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _write_client(tmp_path)
    monkeypatch.setattr(drift, "fetch_spec", lambda urls: (_SPEC, False))
    code = drift.main(["--client-path", str(client), "--allowlist", str(tmp_path / "allow.txt")])
    assert code == 0
    out = capsys.readouterr().out
    assert "uncovered" in out
    assert "❌ New uncovered endpoints" not in out
    assert "❌ Drift detected" not in out


def test_bad_baseline_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _write_client(tmp_path)
    monkeypatch.setattr(drift, "fetch_spec", lambda urls: (_SPEC, False))
    baseline = tmp_path / "base.txt"
    argv = [
        "--fail-on-new-uncovered",
        "--uncovered-baseline",
        str(baseline),
        "--client-path",
        str(client),
        "--allowlist",
        str(tmp_path / "allow.txt"),
    ]
    baseline.write_text("GET /v2/covered  # nope: not a real tag\n", encoding="utf-8")
    assert drift.main(argv) == 2
    baseline.write_text("GET /v2/covered  # gap:\n", encoding="utf-8")
    assert drift.main(argv) == 2
    baseline.write_text("GET /v2/covered  # gap: one\nGET /v2/covered  # gap: two\n", encoding="utf-8")
    assert drift.main(argv) == 2


def test_fallback_skips_both_checks_and_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_fetch(url: str) -> httpx.Response:
        if urlparse(url).hostname == "assets.sigmacomputing.com":
            raise RuntimeError("primary down")
        return httpx.Response(200, json={"paths": {"/only-in-fallback": {"put": {}}}})

    monkeypatch.setattr(drift, "_fetch_url", fake_fetch)
    spec, used_fallback = drift.fetch_spec(drift.SPEC_URLS)
    assert used_fallback is True
    assert "/only-in-fallback" in spec["paths"]
    assert drift.main(["--fail-on-new-uncovered"]) == 2
    out = capsys.readouterr().out
    assert drift._FALLBACK_WARNING in out
    assert "❌ Drift detected" not in out
    assert "❌ New uncovered endpoints" not in out


# ─── Summary lines: one per failure kind (issue #108) ─────────────────────────

_WRONG_CLIENT = (
    _CLIENT
    + """
    async def wrong(self):
        return await self.get("/v2/notInSpec")
"""
)

_DEP_CLIENT = (
    _CLIENT
    + """
    async def dep(self):
        return await self.get("/v2/covered", {"search": "x"})
"""
)


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    client_src: str,
    spec: dict[str, dict[str, dict[str, object]]],
    extra: list[str],
) -> tuple[int, str]:
    client = _write_client(tmp_path)
    client.write_text(client_src, encoding="utf-8")
    baseline = tmp_path / "base.txt"
    baseline.write_text("", encoding="utf-8")
    monkeypatch.setattr(drift, "fetch_spec", lambda urls: (spec, False))
    argv = ["--client-path", str(client), "--allowlist", str(tmp_path / "allow.txt"), *extra]
    argv += ["--uncovered-baseline", str(baseline)]
    code = drift.main(argv)
    return code, capsys.readouterr().out


def _spec_without_extra() -> dict[str, dict[str, dict[str, object]]]:
    paths = dict(_SPEC["paths"])
    paths.pop("/v2/organizations/settings/notARealSetting")
    return {"paths": paths}


def test_new_uncovered_only_has_no_wrong_path_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, monkeypatch, capsys, client_src=_CLIENT, spec=_SPEC, extra=["--fail-on-new-uncovered"])
    assert code == 1
    assert "❌ New uncovered endpoints: 1" in out
    assert "❌ Drift detected" not in out
    assert "endpoint(s) in CLIENT but NOT in spec" not in out
    assert "wrong-path" not in out.split("❌ New uncovered")[-1]


def test_wrong_path_only_reports_header_and_drift_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(
        tmp_path,
        monkeypatch,
        capsys,
        client_src=_WRONG_CLIENT,
        spec=_spec_without_extra(),
        extra=["--fail-on-new-uncovered"],
    )
    assert code == 1
    assert "1 endpoint(s) in CLIENT but NOT in spec" in out
    assert "❌ Drift detected: 1 wrong-path endpoint(s)." in out
    assert "❌ New uncovered endpoints" not in out
    assert "❌ Deprecated parameters" not in out


def test_wrong_path_and_new_uncovered_report_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(
        tmp_path, monkeypatch, capsys, client_src=_WRONG_CLIENT, spec=_SPEC, extra=["--fail-on-new-uncovered"]
    )
    assert code == 1
    assert "endpoint(s) in CLIENT but NOT in spec" in out
    assert "❌ Drift detected: 1 wrong-path endpoint(s)." in out
    assert "❌ New uncovered endpoints: 1" in out


def test_clean_scan_exits_0_with_no_failure_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(
        tmp_path,
        monkeypatch,
        capsys,
        client_src=_CLIENT,
        spec=_spec_without_extra(),
        extra=["--fail-on-new-uncovered", "--strict"],
    )
    assert code == 0
    assert "✅ No wrong-path drift detected." in out
    assert "❌" not in out
    assert "CLIENT but NOT in spec" not in out


def test_strict_deprecated_param_only_has_its_own_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = _spec_without_extra()
    spec["paths"]["/v2/covered"] = {"get": {"parameters": [{"name": "search", "deprecated": True}]}}
    code, out = _run(tmp_path, monkeypatch, capsys, client_src=_DEP_CLIENT, spec=spec, extra=["--strict"])
    assert code == 1
    assert "❌ Deprecated parameters: 1" in out
    assert "❌ Drift detected" not in out
    assert "CLIENT but NOT in spec" not in out


def test_custom_functions_is_covered_by_the_real_client(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Offline scan of the real client and baseline: GET /v2/customFunctions is covered, nothing new or stale."""
    calls = drift.extract_client_calls(drift.CLIENT_PATH)
    client_endpoints = drift.expand_org_settings({(c.method, c.normalized_path) for c in calls})
    assert ("GET", "/v2/customFunctions") in client_endpoints
    entries = drift.load_uncovered_baseline(BASELINE)
    assert entries is not None
    baselined = {(method, path) for method, path, _tag, _reason in entries}
    assert ("GET", "/v2/customFunctions") not in baselined
    allow = drift.load_allowlist(drift.ALLOWLIST_PATH)
    paths: dict[str, dict[str, dict[str, object]]] = {}
    for method, path in (client_endpoints - allow) | baselined:
        spec_path = path.replace("{}", "{id}")
        paths.setdefault(spec_path, {})[method.lower()] = {}
    monkeypatch.setattr(drift, "fetch_spec", lambda urls: ({"paths": paths}, False))
    assert drift.main(["--fail-on-new-uncovered"]) == 0
    out = capsys.readouterr().out
    assert "CLIENT but NOT in spec" not in out
    assert "new uncovered" not in out
    assert "Baseline entry is now covered" not in out
    assert "❌" not in out
