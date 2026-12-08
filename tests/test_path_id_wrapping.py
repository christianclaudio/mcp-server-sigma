"""Source scan: every ID a client or tool interpolates into an API path goes through ``_path_id``.

``_path_id(name, value)`` is the one place that refuses a ``/``, ``?`` or ``#`` in an ID. It only
works if every f-string that builds a ``/v2`` (``/v2.1``, ``/v3alpha``) path wraps each value in it,
so this test parses the source and fails on any other interpolation. Nothing here sends a request.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "sigma_mcp"
API_PATH = re.compile(r"/(?:v2|v2\.1|v3alpha)(?:/|$)")
# The two token URLs start with the validated base URL and have no ID in them.
BASE_URL_PATHS = frozenset({"/v2/auth/token"})
SOURCES = sorted(SRC.rglob("*.py"))


def _text(node: ast.JoinedStr) -> str:
    return "".join(p.value for p in node.values if isinstance(p, ast.Constant) and isinstance(p.value, str))


def _is_self_base_url(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "base_url"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _is_wrapped_name(node: ast.expr) -> bool:
    """``_path_id("x", x)``: the name argument is the plain variable that is interpolated."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_path_id"
        and not node.keywords
        and len(node.args) == 2
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[1], ast.Name)
        and node.args[0].value == node.args[1].id
    )


def _is_api_path(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and bool(API_PATH.search(node.value))


def scan(source: str) -> tuple[list[str], int]:
    """Return (violations, number of wrapped interpolations) for one module source."""
    problems: list[str] = []
    wrapped = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.JoinedStr) and API_PATH.search(_text(node)):
            for part in node.values:
                if not isinstance(part, ast.FormattedValue):
                    continue
                if _is_wrapped_name(part.value) and part.conversion == -1 and part.format_spec is None:
                    wrapped += 1
                elif _text(node) in BASE_URL_PATHS and _is_self_base_url(part.value):
                    continue
                else:
                    problems.append(
                        f"line {node.lineno}: {ast.unparse(part.value)} is not a plain _path_id(name, name)"
                    )
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            if _is_api_path(node.left) or _is_api_path(node.right):
                problems.append(f"line {node.lineno}: API path built with an operator")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            if _is_api_path(node.func.value):
                problems.append(f"line {node.lineno}: API path built with str.format")
    return problems, wrapped


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: str(p.relative_to(SRC)))
def test_every_api_path_interpolation_is_wrapped(path: Path) -> None:
    problems, _ = scan(path.read_text(encoding="utf-8"))
    assert problems == [], f"{path.name}: wrap each ID as _path_id('name', name): {problems}"


def test_the_scan_sees_the_client_and_every_tool_module() -> None:
    names = {str(p.relative_to(SRC)) for p in SOURCES}
    assert {"client.py", "server.py"} <= names
    assert {f"tools/{m}.py" for m in ("admin", "common", "datasets", "elements", "workbooks", "workspace")} <= names
    wrapped = {str(p.relative_to(SRC)): scan(p.read_text(encoding="utf-8"))[1] for p in SOURCES}
    assert wrapped["client.py"] >= 297
    assert wrapped["tools/workbooks.py"] >= 2


@pytest.mark.parametrize(
    "good",
    [
        '''f"/v2/tags/{_path_id('tag_id', tag_id)}"''',
        '''f"/v3alpha/dataModels/{_path_id('data_model_id', data_model_id)}:swapSources"''',
        '''f"/v2/a/{_path_id('a', a)}/b/{_path_id('b', b)}"''',
        '''f"{self.base_url}/v2/auth/token"''',
        '''f"/v2/tags"''',
        '''f"https://example.com/docs/{slug}"''',
        '''"/v2/tags"''',
    ],
)
def test_scan_accepts(good: str) -> None:
    assert scan(good)[0] == []


@pytest.mark.parametrize(
    "bad",
    [
        '''f"/v2/tags/{tag_id}"''',
        '''f"/v2.1/members/{member_id}"''',
        '''f"/v3alpha/workbooks/{workbook_id}:swapSources"''',
        '''f"/v2/a/{_path_id('a', a)}/b/{b}"''',
        '''f"/v2/tags/{quote(tag_id)}"''',
        '''f"/v2/tags/{_path_id('other', tag_id)}"''',
        '''f"/v2/tags/{_path_id('tag_id', tag_id.strip())}"''',
        '''f"/v2/tags/{_path_id('tag_id', tag_id)!r}"''',
        '''f"/v2/tags/{_path_id('tag_id', tag_id):>5}"''',
        '''f"/v2/tags/{_path_id(name='tag_id', value=tag_id)}"''',
        '''f"{self.base_url}/v2/tags/{tag_id}"''',
        '''f"{self.base_url}/v2/auth/{token}"''',
        '''f"{other.base_url}/v2/auth/token"''',
        """"/v2/tags/" + tag_id""",
        """"/v2/tags/%s" % tag_id""",
        """"/v2/tags/{}".format(tag_id)""",
    ],
)
def test_scan_rejects(bad: str) -> None:
    assert scan(bad)[0] != []
