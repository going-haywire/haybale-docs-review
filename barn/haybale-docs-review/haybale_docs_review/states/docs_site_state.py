"""DocsSiteState — the docs site of the checkout the studio runs in."""

from __future__ import annotations

import os
import posixpath
import stat as stat_mode
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import markdown

from haybale_docs_review.docsite import changes as git
from haybale_docs_review.docsite.changes import Branch, Changes, Repo
from haybale_docs_review.docsite.config import CONFIG_FILE, SiteConfig, SiteUnreadable, read_config
from haybale_docs_review.docsite.nav import NavEntry, NavPage, NavSection, page_title, read_nav
from haybale_docs_review.docsite.page import Page, Stamp, render_page, stamp
from haybale_docs_review.signals import DocsPageChanged
from haywire.api import Refusal, get_workspace_root
from haywire.api.workbench import AppState, state

__all__ = ["DocsSiteState", "PageChangedOnDisk", "Site", "SiteUnreadable"]

_NEW_FILE_MODE = 0o644
"""The mode of a page a *Save anyway* writes where the file is gone."""


class PageChangedOnDisk(Refusal):
    """A write was refused: the page is no longer the text the writer read; nothing was written.

    Attributes:
        path: The page, its path in the checkout.
    """

    def __init__(self, path: str) -> None:
        super().__init__(f"{path} changed on disk since it was read; nothing was written.")
        self.path = path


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

    Every write to a page goes through :meth:`write` (design 18.1 a), which publishes
    `DocsPageChanged`; a tab with unsaved changes to a page holds it (:meth:`hold`), so the
    agent's edit tool knows not to write under them. What git says of a page (the lines
    changed since the last commit, whether it is generated, the branch) is asked once and
    kept until the page or `HEAD` moves.
    """

    def __init__(self) -> None:
        super().__init__()
        self._site: Site | None = None
        self._site_read: tuple[Path, Stamp] | None = None
        self._renderer: markdown.Markdown | None = None
        self._pages: dict[str, Page] = {}
        self._lines: dict[tuple[str, str], int] = {}
        self._held: set[tuple[str, str]] = set()
        self._repo: tuple[Path, Repo | None] | None = None
        self._changes: dict[str, tuple[Stamp, Stamp, Changes | None]] = {}
        self._generated: dict[str, tuple[Stamp, bool]] = {}
        self._branch: tuple[Stamp, Branch | None] | None = None
        self._lock = threading.RLock()

    def on_disable(self) -> None:
        with self._lock:
            self._site, self._site_read, self._renderer = None, None, None
            self._pages.clear()
            self._lines.clear()
            self._held.clear()
            self._forget_git()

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
                self._forget_git()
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

    # -- writing ---------------------------------------------------------------

    def read(self, path: str) -> str | None:
        """Return the text of the page at ``path`` as it is on disk now, or ``None`` when there is none.

        Line endings read as ``\\n``, as :meth:`page` reads them.
        """
        if not self.is_page(path):
            return None
        try:
            return (self.root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def write(self, path: str, text: str, *, over: str | None) -> None:
        """Write ``text`` to the page at ``path`` whole, then tell every session.

        Writes a file beside the page, then moves it into place, so a reader never sees half
        of it. A symlink's file is written and the link kept; the file keeps its mode, and its
        line endings: a file that had ``\\r\\n`` gets them again.

        Args:
            path: The page, its path in the checkout, POSIX.
            text: The whole file, lines ended by ``\\n``.
            over: The text the writer read, as :meth:`read` gives it: when the page is no
                longer that text, nothing is written. ``None`` writes whatever is there
                (*Save anyway*).

        Raises:
            PageChangedOnDisk: The page is no longer ``over``.
            ValueError: ``path`` names no Markdown file inside the checkout.
            OSError: The file cannot be written.
        """
        root = self.root.resolve()
        if not path.endswith(".md") or path.startswith("/") or ".." in Path(path).parts:
            raise ValueError(f"{path!r} is not a page of the checkout")
        target = (self.root / path).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"{path!r} leads out of the checkout")
        with self._lock:
            try:
                raw = target.read_bytes()
            except FileNotFoundError:
                raw = None
            if over is not None and (raw is None or _text(raw) != over):
                raise PageChangedOnDisk(path)
            if raw is not None and b"\r\n" in raw:
                text = text.replace("\n", "\r\n")
            mode = stat_mode.S_IMODE(target.stat().st_mode) if raw is not None else _NEW_FILE_MODE
            handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
            try:
                with os.fdopen(handle, "w", encoding="utf-8", newline="") as out:
                    out.write(text)
                os.chmod(temporary, mode)
                os.replace(temporary, target)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
            self._pages.pop(path, None)
            self._changes.pop(path, None)
        # Only a container-built state has a dispatcher; one built alone (a test) stays silent.
        if hasattr(self, "_dispatcher"):
            self._signal_emit(DocsPageChanged(path=path))

    def hold(self, session_id: str, path: str) -> None:
        """Note that ``session_id``'s tab of ``path`` has unsaved changes."""
        with self._lock:
            self._held.add((session_id, path))

    def release(self, session_id: str, path: str) -> None:
        """Note that ``session_id``'s tab of ``path`` has no unsaved changes, or is gone."""
        with self._lock:
            self._held.discard((session_id, path))

    def unsaved(self, path: str) -> bool:
        """Return whether a tab in any session has unsaved changes to ``path``."""
        with self._lock:
            return any(held == path for _, held in self._held)

    # -- git -------------------------------------------------------------------

    def head_stamp(self) -> Stamp:
        """Return the stamp of the file git appends to when ``HEAD`` moves; ``None`` without git."""
        repo = self._find_repo()
        return stamp(repo.head_log) if repo is not None else None

    def changes(self, path: str) -> Changes | None:
        """Return how the page at ``path`` differs from the last commit.

        ``None`` when git cannot tell (no git, no repository) and for a generated page,
        which has no commit to differ from.
        """
        repo = self._find_repo()
        if repo is None or not self.is_page(path):
            return None
        with self._lock:
            key = (stamp(self.root / path), stamp(repo.head_log))
            cached = self._changes.get(path)
            if cached is not None and cached[:2] == key:
                return cached[2]
            found = None if self.is_generated(path) else git.changes(repo, path)
            self._changes[path] = (*key, found)
            return found

    def is_generated(self, path: str) -> bool:
        """Return whether the page at ``path`` is generated: one git ignores (S4, decision 3)."""
        repo = self._find_repo()
        if repo is None:
            return False
        with self._lock:
            head = stamp(repo.head_log)
            cached = self._generated.get(path)
            if cached is not None and cached[0] == head:
                return cached[1]
            found = git.is_ignored(repo, path)
            self._generated[path] = (head, found)
            return found

    def branch(self) -> Branch | None:
        """Return the branch the checkout has out, or ``None`` when git cannot tell."""
        repo = self._find_repo()
        if repo is None:
            return None
        with self._lock:
            head = stamp(repo.head_log)
            if self._branch is None or self._branch[0] != head:
                self._branch = (head, git.branch(repo))
            return self._branch[1]

    def _find_repo(self) -> Repo | None:
        root = self.root
        with self._lock:
            if self._repo is None or self._repo[0] != root:
                self._forget_git()
                self._repo = (root, git.find_repo(root))
            return self._repo[1]

    def _forget_git(self) -> None:
        self._repo, self._branch = None, None
        self._changes.clear()
        self._generated.clear()


def _text(raw: bytes) -> str | None:
    """The file's bytes as :meth:`DocsSiteState.read` gives them, line endings as ``\\n``."""
    try:
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return None


def _title_in(entries: tuple[NavEntry, ...], path: str) -> str | None:
    for entry in entries:
        if isinstance(entry, NavPage) and entry.path == path:
            return entry.title
        if isinstance(entry, NavSection):
            found = _title_in(entry.children, path)
            if found is not None:
                return found
    return None
