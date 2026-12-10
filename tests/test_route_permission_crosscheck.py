"""B-1 (2026-12-09): the permission matrix and the dispatchers agree, derived from the code.

``test_auth_security`` checks a hand-maintained sample of paths. This module derives the routes
from the source instead (AST, no import side effects):

- every route the dispatchers handle has an explicit permission rule (default-deny never locks
  out a real route);
- every exact-path permission rule corresponds to a dispatched route (no dead rule that could
  silently grant access to a future route with that name).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from johanna.backend.auth import permissions

BACKEND = Path(__file__).resolve().parents[1] / "src" / "johanna" / "backend"
WORKSPACE_PREFIX = "/api/workspace"
METHODS = ("GET", "POST", "PUT", "DELETE")


def _module_strings(tree: ast.Module) -> dict[str, str]:
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        out[target.id] = node.value.value
    return out


def _value(node: ast.AST, names: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    return None


def _dispatched() -> tuple[set[str], set[str], set[tuple[str, str]]]:
    """(exact paths compared against ``path``, prefixes passed to ``path.startswith``,
    (method, path) pairs from route tables such as the workspace API's)."""
    exact, prefixes, table = set(), set(), set()
    for source in BACKEND.rglob("*.py"):
        if source.name == "permissions.py":
            continue  # the matrix itself is what is being checked
        tree = ast.parse(source.read_text(encoding="utf-8"))
        names = _module_strings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name):
                if node.left.id != "path":
                    continue
                for comparator in node.comparators:
                    items = comparator.elts if isinstance(comparator, ast.Tuple) else [comparator]
                    for item in items:
                        value = _value(item, names)
                        if value and value.startswith("/"):
                            exact.add(value)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "startswith"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "path"
            ):
                for arg in node.args:
                    items = arg.elts if isinstance(arg, ast.Tuple) else [arg]
                    for item in items:
                        value = _value(item, names)
                        if value and value.startswith("/"):
                            prefixes.add(value)
            elif isinstance(node, ast.Tuple) and len(node.elts) >= 3:
                method, path = (_value(e, names) for e in node.elts[:2])
                if method in METHODS and path and path.startswith("/"):
                    table.add((method, path))
    return exact, prefixes, table


def test_extraction_finds_the_known_dispatchers() -> None:
    exact, prefixes, table = _dispatched()
    assert {"/health", "/api/dashboard", "/auth/login", "/api/admin/users"} <= exact
    assert "/assets/" in prefixes and "/api/trades" in exact
    assert ("POST", "/control/scan") in table and ("GET", "/news") in table


def test_every_workspace_route_has_an_explicit_rule() -> None:
    _, _, table = _dispatched()
    unclassified = [
        (method, WORKSPACE_PREFIX + path)
        for method, path in sorted(table)
        if permissions.required_level(method, WORKSPACE_PREFIX + path) == permissions.DENY
    ]
    assert unclassified == []


def test_every_dispatched_exact_path_has_a_rule_for_some_method() -> None:
    exact, _, _ = _dispatched()
    unclassified = [
        path
        for path in sorted(exact)
        if path != WORKSPACE_PREFIX
        and all(permissions.required_level(m, path) == permissions.DENY for m in METHODS)
    ]
    assert unclassified == []


def test_no_exact_rule_is_dead() -> None:
    exact, prefixes, table = _dispatched()
    workspace = {WORKSPACE_PREFIX + path for _, path in table}
    dead = []
    for _method, rule, _level in permissions._RULES:
        if isinstance(rule, re.Pattern):
            continue  # parameterised rules are covered by test_auth_security's samples
        dispatched = (
            rule in exact
            or rule in workspace
            or any(rule.startswith(prefix) for prefix in prefixes)
        )
        if not dispatched:
            dead.append(rule)
    assert dead == []
