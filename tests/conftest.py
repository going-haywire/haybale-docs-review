"""Fixtures for this repo's own suite."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

import haywire.core.di.context as ambient


@pytest.fixture(scope="session")
def project_root() -> Path:
    """The repo root (the directory holding ``barn/``)."""
    return Path(__file__).parent.parent


@pytest.fixture(scope="session")
def library_system(project_root: Path) -> Iterator[object]:
    """A fully initialised library system with this repo's library loaded."""
    from haywire.core.di.config import set_global_injector, set_library_system
    from haywire.core.di.test_config import create_test_library_system

    service = create_test_library_system(
        workspace_root=str(project_root),
        library_paths=[str(project_root / "barn")],
        load_libraries=True,
        enable_file_watching=False,
    )
    set_library_system(service)
    set_global_injector(service.injector)

    yield service

    set_library_system(None)
    set_global_injector(None)


SITE = Path(__file__).parent / "fixtures" / "site"
"""A small docs site: core's extensions, each kind of menu entry, each block rule."""

CORE = Path(__file__).resolve().parents[2] / "haywire-repo"
"""Core's checkout beside this repository, where CI checks it out too."""


@pytest.fixture
def site_copy(tmp_path: Path) -> Path:
    """A copy of the fixture site that a test may change."""
    target = tmp_path / "site"
    shutil.copytree(SITE, target)
    return target


@pytest.fixture
def checkout(monkeypatch: pytest.MonkeyPatch, site_copy: Path) -> Path:
    """The fixture site's copy as the checkout the studio runs in."""
    # monkeypatch restores the ambient root the session's library system set.
    monkeypatch.setattr(ambient, "_workspace_root", site_copy)
    return site_copy
