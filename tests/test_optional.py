"""The optionality contract (design 1 c): nothing needs the docs review, which registers as usual.

After core's ``tests/marketplace/test_optional_marketplace.py``. Nothing imports the library
or depends on it, so the studio runs without it; it depends on ``haybale-studio``, whose
Code Editor answers its snippet links; it adds itself only through its registries.
"""

from __future__ import annotations

import ast
import re
import tomllib
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

import pytest

from conftest import CORE
from haywire.api.workbench import EditorRegistry, StateRegistry

LIBRARY = Path(__file__).resolve().parents[1] / "barn" / "haybale-docs-review"
OWN = {"haybale-docs-review", "haybale-docs-review-dev"}
"""The library and this repository's development project, which lists it."""

_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _normalised(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _core_packages() -> list[Path]:
    if not CORE.is_dir():
        pytest.skip("core's checkout is not beside this repository")
    return sorted(
        p
        for folder in (CORE / "packages", CORE / "barn")
        for p in folder.iterdir()
        if (p / "pyproject.toml").is_file()
    )


def _imports_docs_review(path: Path) -> bool:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import) and any(
            a.name.split(".")[0] == "haybale_docs_review" for a in node.names
        ):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "haybale_docs_review":
            return True
    return False


@pytest.mark.unit
def test_no_package_of_core_imports_the_docs_review() -> None:
    packages = _core_packages()
    assert packages

    offenders = [
        str(py.relative_to(CORE))
        for package in packages
        for py in package.rglob("*.py")
        if "__pycache__" not in py.parts and _imports_docs_review(py)
    ]

    assert offenders == []


@pytest.mark.unit
def test_no_installed_distribution_depends_on_the_docs_review() -> None:
    dependents = []
    for dist in distributions():
        name = _normalised(dist.metadata["Name"] or "")
        if name in OWN:
            continue
        for requirement in dist.requires or []:
            match = _NAME.match(requirement)
            if match and _normalised(match.group(1)) == "haybale-docs-review":
                dependents.append(name)

    assert dependents == []


@pytest.mark.unit
def test_the_docs_review_depends_on_the_studio() -> None:
    project = tomllib.loads((LIBRARY / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert any(_normalised(_NAME.match(dep).group(1)) == "haybale-studio" for dep in project["dependencies"])  # type: ignore[union-attr]


@pytest.mark.integration
def test_its_library_fills_the_state_and_editor_registries(library_system: Any) -> None:
    injector = library_system.injector

    assert injector.get(StateRegistry).has("haybale-docs-review:state:DocsSiteState")
    assert injector.get(EditorRegistry).has("haybale-docs-review:editor:DocsMenuEditor")
    assert injector.get(EditorRegistry).has("haybale-docs-review:editor:DocsPageEditor")
