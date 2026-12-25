"""The site's menu: ``nav:`` as sections, pages and links, read as mkdocs reads it.

A page is named by its path in the checkout (``docs/use/install-and-run.md``), the docs
review's name for a page everywhere: ``nav:`` writes it relative to ``docs_dir``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from haybale_docs_review.docsite.config import SiteConfig

logger = logging.getLogger(__name__)

FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_FRONT_MATTER_TITLE = re.compile(r"(?m)^title:\s*(.+?)\s*$")
_HEADING = re.compile(r"(?m)^# (.+?)\s*$")
_ATTR_LIST = re.compile(r"\s*\{[^}]*\}$")
_WEB = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)


@dataclass(frozen=True)
class NavPage:
    """A page of the menu.

    Attributes:
        title: The menu's title for it: ``nav:``'s, else the page's own.
        path: The page's path in the checkout, POSIX.
        exists: Whether its file is in the checkout (a generated page may not be yet).
    """

    title: str
    path: str
    exists: bool


@dataclass(frozen=True)
class NavLink:
    """A link to the web in the menu."""

    title: str
    url: str


@dataclass(frozen=True)
class NavSection:
    """A section of the menu and what it holds, in order."""

    title: str
    children: tuple[NavEntry, ...]


NavEntry = NavPage | NavLink | NavSection


def read_nav(config: SiteConfig) -> tuple[NavEntry, ...]:
    """Return the menu of ``config``'s site.

    With no ``nav:`` mkdocs lists every page; here they come as one list, sorted by path.
    An entry of a shape mkdocs does not read is left out, with a warning in the log.
    """
    if config.nav is None:
        return tuple(
            _page(config, file.relative_to(config.docs_dir).as_posix(), None)
            for file in sorted(config.docs_dir.rglob("*.md"))
        )
    return _entries(config, config.nav)


def page_path(config: SiteConfig, docs_relative: str) -> str:
    """Return the checkout path of the page ``nav:`` names as ``docs_relative``."""
    file = (config.docs_dir / docs_relative).resolve()
    try:
        return file.relative_to(config.root.resolve()).as_posix()
    except ValueError:
        return file.as_posix()


def page_title(file: Path) -> str:
    """Return a page's own title, as mkdocs finds it.

    The front matter's ``title``, else the first ``# `` heading, else the file name with
    its ``-`` and ``_`` as spaces.
    """
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    front = FRONT_MATTER.match(text)
    if front is not None:
        found = _FRONT_MATTER_TITLE.search(front.group(1))
        if found is not None:
            return found.group(1).strip("'\"")
        text = text[front.end() :]
    heading = _HEADING.search(text)
    if heading is not None:
        return _ATTR_LIST.sub("", heading.group(1)).replace("`", "")
    return re.sub(r"[-_]+", " ", file.stem).strip().capitalize()


def _entries(config: SiteConfig, items: list[Any]) -> tuple[NavEntry, ...]:
    found: list[NavEntry] = []
    for item in items:
        entry = _entry(config, item)
        if entry is not None:
            found.append(entry)
    return tuple(found)


def _entry(config: SiteConfig, item: Any) -> NavEntry | None:
    if isinstance(item, str):
        return _link_or_page(config, item, None)
    if isinstance(item, Mapping) and len(item) == 1:
        ((title, value),) = item.items()
        if isinstance(value, str):
            return _link_or_page(config, value, str(title))
        if isinstance(value, list):
            return NavSection(str(title), _entries(config, value))
    logger.warning("Docs review: a nav entry of an unknown shape is left out of the menu: %r", item)
    return None


def _link_or_page(config: SiteConfig, target: str, title: str | None) -> NavEntry:
    if _WEB.match(target):
        return NavLink(title or target, target)
    return _page(config, target, title)


def _page(config: SiteConfig, docs_relative: str, title: str | None) -> NavPage:
    file = config.docs_dir / docs_relative
    exists = file.is_file()
    if title is None:
        title = page_title(file) if exists else Path(docs_relative).stem
    return NavPage(title, page_path(config, docs_relative), exists)
