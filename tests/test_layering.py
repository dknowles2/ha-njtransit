"""The api/ subpackage must stay free of Home Assistant.

The client is part of this repository and is not published to PyPI. Home
Assistant Core requires API clients to be separate packages. So to submit to
Core, we would have to move `api/` to a package. That is easy only while
nothing in it uses Home Assistant.

If this test fails, move the code that uses Home Assistant out of `api/`. Do
not add an exception.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

API_DIR = Path(__file__).parent.parent / "custom_components" / "njtransit" / "api"

MODULES = sorted(API_DIR.glob("*.py"))


def imported_modules(source: str) -> set[str]:
    """Return the names of all modules that a source file imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def test_api_modules_were_found() -> None:
    """Make sure that the glob does not find zero files with no error."""
    assert MODULES, f"no modules found under {API_DIR}"


@pytest.mark.parametrize("module", MODULES, ids=lambda path: path.name)
def test_api_does_not_import_homeassistant(module: Path) -> None:
    """No module under api/ may import Home Assistant."""
    offenders = {
        name
        for name in imported_modules(module.read_text(encoding="utf-8"))
        if name == "homeassistant" or name.startswith("homeassistant.")
    }
    assert not offenders, f"{module.name} imports {sorted(offenders)}"
