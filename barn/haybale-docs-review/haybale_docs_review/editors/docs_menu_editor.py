"""DocsMenuEditor — the docs site's menu, ``nav:``, as the page picker."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from nicegui import ui

from haybale_docs_review.docsite.nav import NavEntry, NavLink, NavPage, NavSection
from haybale_docs_review.docsite.page import Stamp
from haybale_docs_review.signals import RevealDocsPage
from haybale_docs_review.states.docs_site_state import DocsSiteState, SiteUnreadable
from haywire.api.workbench import (
    BaseEditor,
    EditorWrapper,
    SessionContext,
    Signal,
    SlotName,
    editor,
    hui,
    react_on,
)

if TYPE_CHECKING:
    from nicegui.element import Element

_INDENT_PX = 12

BRANCH_WATCH_S = 2.0
"""How often the menu looks whether ``HEAD`` moved, so the branch it names stays the checkout's."""


@editor(
    label="Docs",
    icon=hui.icon.library_docs,
    default_slot=SlotName.ACTION,
    description="The menu of this checkout's docs site: pick a page to read it.",
    order=30,
)
class DocsMenuEditor(BaseEditor):
    """The menu of this checkout's docs site, as its `mkdocs.yml` lays it out.

    Click a page to open it in its own tab; the page shown is marked. Click a section to
    fold or unfold it. A link to the web opens in a new browser tab. A page the checkout
    does not have yet (a generated page, before a docs build) is dimmed. Marking and folding
    change the rows in place, so the menu keeps its scroll position.

    Under the site's name: the checkout's folder and the branch it has out, where a save
    lands; on the default branch, a warning that it does.
    """

    def __init__(self, wrapper: EditorWrapper) -> None:
        super().__init__(wrapper)
        self._context: SessionContext | None = None
        self._folded: set[str] = set()
        self._pages: dict[str, tuple[Element, Element]] = {}
        self._marked: str | None = None
        self._branch_slot: Element | None = None
        self._head: Stamp = None

    @react_on(SessionContext.active_file)
    def _on_active_file(self, context: SessionContext, event: Signal) -> None:
        """Mark the page now shown, in place: a redraw would scroll the menu back to its top."""
        site_state = context.app_data.get(DocsSiteState)
        if site_state is not None:
            self._mark(self._shown(context, site_state.root))

    def draw(self, context: SessionContext, container: Element) -> None:
        self._context = context
        self._pages, self._marked, self._branch_slot = {}, None, None
        site_state = context.app_data.get(DocsSiteState)
        with container:
            with ui.column().classes("w-full h-full gap-0"):
                if site_state is None:
                    with hui.slot_header("Docs", icon=hui.icon.library_docs):
                        pass
                    hui.empty_state("The docs review is not enabled", icon=hui.icon.library_docs)
                    return
                try:
                    site = site_state.site()
                except SiteUnreadable as exc:
                    with hui.slot_header("Docs", icon=hui.icon.library_docs):
                        pass
                    hui.error_label(str(exc)).classes("p-2").mark("docs-menu-unreadable")
                    return
                with hui.slot_header(site.config.name if site else "Docs", icon=hui.icon.library_docs):
                    pass
                if site is None:
                    hui.empty_state(
                        "This checkout has no mkdocs.yml",
                        icon=hui.icon.library_docs,
                        hint=str(site_state.root),
                    ).mark("docs-menu-no-site")
                    return
                self._branch_slot = ui.column().classes("w-full gap-0 px-2 pb-1")
                self._draw_branch(site_state)
                ui.timer(BRANCH_WATCH_S, self._check_branch)
                shown = self._shown(context, site_state.root)
                with ui.scroll_area().classes("flex-1 w-full"):
                    with ui.column().classes("w-full gap-0 p-1").mark("docs-menu"):
                        self._draw_entries(site.nav, "", 0)
                self._mark(shown)

    def _draw_branch(self, site_state: DocsSiteState) -> None:
        """The checkout and its branch (13 a), and the warning on the default branch."""
        slot = self._branch_slot
        if slot is None:
            return
        slot.clear()
        self._head = site_state.head_stamp()
        branch = site_state.branch()
        if branch is None:
            return
        root = site_state.root
        with slot:
            with ui.row().classes("w-full items-center no-wrap gap-1").mark("docs-branch"):
                ui.icon(hui.icon.folder, size="13px").classes("hw-text-dim")
                hui.hint(f"{root.name} · {branch.name or 'detached HEAD'}").classes("truncate").tooltip(
                    str(root)
                )
            if branch.default:
                hui.warning_label(f"{branch.name} is the default branch: a save lands on it").mark(
                    "docs-branch-warning"
                )

    def _check_branch(self) -> None:
        site_state = self._context.app_data.get(DocsSiteState) if self._context is not None else None
        if site_state is not None and site_state.head_stamp() != self._head:
            self._draw_branch(site_state)

    @staticmethod
    def _shown(context: SessionContext, root: Path) -> str | None:
        """The checkout path of the file the session shows, if it is in the checkout."""
        active = context.active_file
        if active is None:
            return None
        try:
            return Path(active).resolve().relative_to(root.resolve()).as_posix()
        except (TypeError, ValueError):
            return None

    def _draw_entries(self, entries: tuple[NavEntry, ...], prefix: str, depth: int) -> None:
        for index, entry in enumerate(entries):
            key = f"{prefix}{index}"
            if isinstance(entry, NavSection):
                self._draw_section(entry, key, depth)
            elif isinstance(entry, NavPage):
                self._draw_page(entry, depth)
            else:
                self._draw_link(entry, depth)

    def _row(self, depth: int) -> ui.row:
        return (
            ui.row()
            .classes("w-full items-center no-wrap gap-1 py-0.5 rounded")
            .style(f"padding-left: {4 + depth * _INDENT_PX}px; padding-right: 4px")
        )

    def _draw_section(self, section: NavSection, key: str, depth: int) -> None:
        folded = key in self._folded
        row = self._row(depth).classes("cursor-pointer hw-list-item-hover").mark(f"docs-section-{key}")
        with row:
            icon = ui.icon(hui.icon.fold_closed if folded else hui.icon.fold_open, size="16px").classes(
                "hw-text-dim"
            )
            hui.subject(section.title).classes("truncate")
        children = ui.column().classes("w-full gap-0")
        children.set_visibility(not folded)
        with children:
            self._draw_entries(section.children, f"{key}.", depth + 1)
        row.on("click", lambda _e=None, k=key, i=icon, c=children: self._toggle(k, i, c))

    def _draw_page(self, page: NavPage, depth: int) -> None:
        row = self._row(depth + 1).mark(f"docs-page-{page.path}")
        with row:
            label = hui.hint(page.title).classes("truncate")
        if not page.exists:
            row.classes("hw-text-dim").tooltip(f"{page.path} is not in this checkout")
            label.classes("hw-text-dim")
            return
        row.classes("cursor-pointer hw-list-item-hover")
        row.on("click", lambda _e=None, p=page: self._open(p))
        self._pages[page.path] = (row, label)

    def _mark(self, shown: str | None) -> None:
        """Mark the row of the page shown, and unmark the one marked before."""
        if shown == self._marked:
            return
        if self._marked in self._pages:
            row, label = self._pages[self._marked]
            row.classes(remove="hw-list-item-active")
            label.style(remove="font-weight: 600")
        if shown in self._pages:
            row, label = self._pages[shown]
            row.classes("hw-list-item-active")
            label.style("font-weight: 600")
        self._marked = shown

    def _draw_link(self, link: NavLink, depth: int) -> None:
        row = self._row(depth + 1).classes("cursor-pointer hw-list-item-hover").mark(f"docs-link-{link.url}")
        row.on("click", lambda _e=None, url=link.url: ui.navigate.to(url, new_tab=True))
        with row:
            hui.hint(link.title).classes("truncate")
            ui.icon(hui.icon.open_external, size="12px").classes("hw-text-dim")

    def _toggle(self, key: str, icon: ui.icon, children: Element) -> None:
        """Fold or unfold a section in place: a redraw would scroll the menu back to its top."""
        self._folded ^= {key}
        folded = key in self._folded
        icon.set_name(hui.icon.fold_closed if folded else hui.icon.fold_open)
        children.set_visibility(not folded)

    def _open(self, page: NavPage) -> None:
        if self._context is not None:
            self._context.session.publish(RevealDocsPage(binding_id=page.path, label=page.title))

    def cleanup(self) -> None:
        self._context = None
        self._pages, self._marked = {}, None
        self._branch_slot = None
