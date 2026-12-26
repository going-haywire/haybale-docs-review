"""DocsSiteState — the docs site of the checkout the studio runs in."""

from __future__ import annotations

import posixpath
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import markdown

from haybale_docs_review.docsite.config import CONFIG_FILE, SiteConfig, SiteUnreadable, read_config
from haybale_docs_review.docsite.nav import NavEntry, NavPage, NavSection, page_title, read_nav
from haybale_docs_review.docsite.page import Page, Stamp, render_page, stamp
from haywire.api import get_workspace_root
from haywire.api.workbench import AppState, state

__all__ = ["DocsSiteState", "Site", "SiteUnreadable"]


@dataclass(frozen=True)
class Site:
    """The site as ``mkdocs.yml`` describes it.

    Attributes:
        config: What the docs review reads from ``mkdocs.yml``.
        nav: The menu.
    """

    config: SiteConfig
    nav: tuple[NavEntry, ...]

    def title(self, path: str) -> str | None:
        """Return the menu's title for the page at ``path``, or ``None`` when it is not in the menu."""
        return _title_in(self.nav, path)


@state(
    label="Docs site",
    description="The docs site of the checkout the studio runs in: its menu and its pages, for the docs review",
)
class DocsSiteState(AppState):
    """The docs site of the checkout the studio runs in, as the docs review shows it.

    Reads the checkout's `mkdocs.yml` when it is first asked, and again once the file
    changed. A page is read and rendered when a tab first shows it, and again once the page,
    `mkdocs.yml` or a file its snippets embed changed. Every session reads the same site.

    A page tab reads it on the studio's loop and a Farmhand tool from a worker thread, so
    reading the site and rendering a page happen one at a time: the one renderer is reset
    for each block.
    """

    def __init__(self) -> None:
        super().__init__()
        self._site: Site | None = None
        self._site_read: tuple[Path, Stamp] | None = None
        self._renderer: markdown.Markdown | None = None
        self._pages: dict[str, Page] = {}
        self._lines: dict[tuple[str, str], int] = {}
        self._lock = threading.RLock()

    def on_disable(self) -> None:
        with self._lock:
            self._site, self._site_read, self._renderer = None, None, None
            self._pages.clear()
            self._lines.clear()

    @property
    def root(self) -> Path:
        """The checkout the studio runs in."""
        return get_workspace_root()

    def site(self) -> Site | None:
        """Return the checkout's site, or ``None`` when it has no ``mkdocs.yml``.

        Raises:
            SiteUnreadable: ``mkdocs.yml`` cannot be read, or names an extension that does
                not load.
        """
        with self._lock:
            file = self.root / CONFIG_FILE
            now = stamp(file)
            if now is None:
                self._site, self._renderer, self._site_read = None, None, None
                self._pages.clear()
                return None
            if self._site is None or self._site_read != (file, now):
                config = read_config(file)
                renderer = config.renderer()
                self._site, self._renderer = Site(config, read_nav(config)), renderer
                self._site_read = (file, now)
                self._pages.clear()
            return self._site

    def is_page(self, path: str) -> bool:
        """Return whether ``path`` names a Markdown file of the checkout (POSIX, relative).

        A symlink counts only when the file it leads to is inside the checkout too.
        """
        if not path.endswith(".md") or path.startswith("/") or ".." in Path(path).parts:
            return False
        root = self.root
        file = root / path
        return file.is_file() and file.resolve().is_relative_to(root.resolve())

    def page(self, path: str) -> Page | None:
        """Return the page at ``path`` in the checkout, rendered, or ``None`` when there is none.

        A page is rendered again once a file it was made from changed.

        Raises:
            SiteUnreadable: as :meth:`site`.
        """
        with self._lock:
            site = self.site()
            if site is None or self._renderer is None or not self.is_page(path):
                return None
            cached = self._pages.get(path)
            if cached is not None and cached.is_current():
                return cached
            try:
                page = render_page(
                    self.root, path, self._renderer, site.config.snippet_bases(), self.root / CONFIG_FILE
                )
            except OSError:
                self._pages.pop(path, None)
                return None
            self._pages[path] = page
            return page

    def title(self, path: str) -> str:
        """Return the title of the page at ``path``: the menu's, else its own."""
        site = self._site
        found = site.title(path) if site is not None else None
        return found or page_title(self.root / path)

    def resolve_link(self, page: str, href: str) -> tuple[str, int | None] | None:
        """Return the page and line a link on ``page`` leads to, or ``None`` when it leads off the site.

        Args:
            page: The path of the page the link is on.
            href: The link as the page writes it (``../guides/ports.md#ports``, ``#rules``).

        Returns:
            The target page's path and the line of the heading its ``#anchor`` names
            (``None`` for no anchor, or one the page does not have).
        """
        target, _, anchor = unquote(href).partition("#")
        if target:
            joined = posixpath.normpath(posixpath.join(posixpath.dirname(page), target))
            if target.endswith("/") or not posixpath.splitext(joined)[1]:
                joined = posixpath.join(joined, "index.md")
            if not self.is_page(joined):
                return None
        else:
            joined = page
        if not anchor:
            return joined, None
        rendered = self.page(joined)
        return joined, rendered.headings.get(anchor) if rendered is not None else None

    def ask_line(self, session_id: str, path: str, line: int) -> None:
        """Note that ``session_id``'s tab of ``path`` should show ``line`` when it next draws."""
        self._lines[(session_id, path)] = line

    def take_line(self, session_id: str, path: str) -> int | None:
        """Return and forget the line :meth:`ask_line` noted for this session's tab of ``path``."""
        return self._lines.pop((session_id, path), None)


def _title_in(entries: tuple[NavEntry, ...], path: str) -> str | None:
    for entry in entries:
        if isinstance(entry, NavPage) and entry.path == path:
            return entry.title
        if isinstance(entry, NavSection):
            found = _title_in(entry.children, path)
            if found is not None:
                return found
    return None
