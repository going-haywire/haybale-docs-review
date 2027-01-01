"""DocsPageEditor — a page of the docs site, rendered as the site renders it, block by block."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nicegui import ui

from haybale_docs_review.docsite.anchors import (
    Anchor,
    AnchorKind,
    block_anchor,
    chapter_anchor,
    chapter_of,
    selection_anchor,
)
from haybale_docs_review.docsite.blocks import Block, Snippet, directive_lines, splice
from haybale_docs_review.docsite.config import CONFIG_FILE
from haybale_docs_review.docsite.page import Page, RenderedBlock, Stamp, stamp
from haybale_docs_review.editors.page_edit import ask_unsaved
from haybale_docs_review.editors.page_style import CHANGED_CLASS, PAGE_CLASS, PAGE_CSS, WITH_SIDE_CLASS
from haybale_docs_review.editors.page_threads import (
    KEEP_SELECTION,
    SEND_SELECTION,
    Draft,
    ThreadActions,
    draw_composer,
    draw_thread,
)
from haybale_docs_review.signals import DocsCommentsChanged, DocsPageChanged, RevealDocsPage
from haybale_docs_review.states.docs_comments_state import CommentsUnreadable, DocsCommentsState, Placement
from haybale_docs_review.states.docs_site_state import DocsSiteState, PageChangedOnDisk, SiteUnreadable
from haywire.api import Refusal
from haywire.api.workbench import (
    BaseEditor,
    EditorWrapper,
    OpenBehavior,
    RevealSource,
    Save,
    SessionContext,
    Signal,
    SlotName,
    editor,
    hui,
    react_on,
    redraw_on,
    reveal_on,
)

if TYPE_CHECKING:
    from nicegui.element import Element

logger = logging.getLogger(__name__)

LINK_HANDLER = """(e) => {
  const a = e.target.closest('a');
  if (!a) return;
  const href = a.getAttribute('href') || '';
  e.preventDefault();
  if (href.startsWith('#')) {
    const target = a.closest('.hw-docs-page').querySelector('[id="' + CSS.escape(href.slice(1)) + '"]');
    if (target) target.scrollIntoView({behavior: 'smooth'});
  } else if (/^([a-z][a-z0-9+.-]*:|\\/\\/)/i.test(href)) {
    window.open(href, '_blank', 'noopener');
  } else if (href) {
    emit(href);
  }
}"""
"""Keeps every link in the studio: a heading scrolls, a web page opens apart, a page of the site
comes back to the editor, which opens it in its own tab."""


def keep_place_js(tab_id: int) -> str:
    """On a press anywhere in the tab: remember the block under it, or the first in sight, and where it is."""
    return f"""(e) => {{
  const tab = getHtmlElement({tab_id});
  const scroller = tab && tab.querySelector('.q-scrollarea__container');
  if (!scroller) return;
  let row = e.target.closest('.hw-docs-block');
  if (!row) {{
    const top = scroller.getBoundingClientRect().top;
    row = [...tab.querySelectorAll('.hw-docs-block')].find(r => r.getBoundingClientRect().bottom > top);
  }}
  if (!row) return;
  tab.dataset.keptRow = row.id;
  tab.dataset.keptTop = String(row.getBoundingClientRect().top);
  tab.dataset.keptAt = String(Date.now());
}}"""


def put_back_js(tab_id: int) -> str:
    """Scroll the block pressed last back to where it was, if the press was a moment ago."""
    return f"""(() => {{
  const tab = getHtmlElement({tab_id});
  if (!tab || !tab.dataset.keptRow) return;
  const row = document.getElementById(tab.dataset.keptRow);
  const top = Number(tab.dataset.keptTop), fresh = Date.now() - Number(tab.dataset.keptAt) < 3000;
  delete tab.dataset.keptRow;
  const scroller = row && row.closest('.q-scrollarea__container');
  if (!fresh || !scroller) return;
  const settle = () => {{
    const shift = row.getBoundingClientRect().top - top;
    if (Math.abs(shift) >= 1) scroller.scrollTop += shift;
  }};
  settle();
  requestAnimationFrame(settle);
}})()"""


WATCH_S = 1.0
"""How often a shown tab compares its page with the disk (design 20 a)."""


def remember_place_js(tab_id: int, key: str) -> str:
    """On a scroll: remember the block first in sight, by its text, and where it is in the view."""
    return f"""() => {{
  const tab = getHtmlElement({tab_id});
  const scroller = tab && tab.querySelector('.q-scrollarea__container');
  if (!scroller) return;
  const top = scroller.getBoundingClientRect().top;
  const rows = [...tab.querySelectorAll('.hw-docs-block')];
  const index = rows.findIndex(r => r.getBoundingClientRect().bottom > top);
  if (index < 0) return;
  const body = rows[index].querySelector('.hw-docs-body') || rows[index];
  (window.hwDocsPlaces = window.hwDocsPlaces || {{}})[{json.dumps(key)}] = {{
    tab: {tab_id}, index, text: body.textContent, top: rows[index].getBoundingClientRect().top - top,
  }};
}}"""


def put_place_back_js(tab_id: int, key: str) -> str:
    """After the blocks are drawn again: scroll the block remembered, found by its text, back to its place.

    A block whose text changed is found by its index instead. A place remembered in a tab drawn
    before (another element) is not used: that tab's scroll is gone.
    """
    return f"""setTimeout(() => {{
  const place = (window.hwDocsPlaces || {{}})[{json.dumps(key)}];
  const tab = getHtmlElement({tab_id});
  const scroller = tab && tab.querySelector('.q-scrollarea__container');
  if (!place || place.tab !== {tab_id} || !scroller) return;
  const rows = [...tab.querySelectorAll('.hw-docs-block')];
  const text = r => (r.querySelector('.hw-docs-body') || r).textContent;
  const row = rows.find(r => text(r) === place.text) || rows[Math.min(place.index, rows.length - 1)];
  if (!row) return;
  const settle = () => {{
    const shift = row.getBoundingClientRect().top - scroller.getBoundingClientRect().top - place.top;
    if (Math.abs(shift) >= 1) scroller.scrollTop += shift;
  }};
  settle();
  requestAnimationFrame(settle);
}}, 60)"""


@editor(
    label="Docs page",
    icon=hui.icon.library_component,
    default_slot=SlotName.EDIT,
    opens=OpenBehavior.ON_PAYLOAD,
    description=(
        "A page of this checkout's docs site, rendered as the site renders it, block by block,"
        " each block with its source lines and the comment threads on it."
    ),
)
class DocsPageEditor(BaseEditor):
    """A page of the docs site, read as the site shows it.

    Open a page from the **Docs** menu. Each block of the page shows its first source line
    beside it, with its range on hover. A link to another page opens that page in its own
    tab, at the heading it names; a link to the web opens in a new browser tab. A block
    that embeds code from a file (`--8<--`) shows the line that embeds it; click the file
    to open it in the Code Editor.

    **Comments.** Hover a block and click its comment button to comment on the block, on
    the chapter it is in, or on text you selected inside it first. Threads sit beside the
    block they point at; reply to them or resolve them there. A thread whose text and
    heading are gone from the page is listed at the top as outdated. Resolved threads are
    hidden until you show them from the toolbar, which also clears them.

    **Editing.** Hover a block and click its pencil, or double-click the block, to edit its
    lines; several blocks may be open at once. Save (Ctrl+S, or the toolbar's save button)
    writes them all to the file, every other line as it was, and the page shows them
    rendered again; a block's ✕ drops its changes. The toolbar's raw switch shows the whole
    file in one editor, front matter included, and back. A tab with unsaved changes is
    marked, and asks before it closes or switches. A block that embeds a file (`--8<--`) is
    not edited here, and a generated page (one git ignores: a docs build makes it) is
    read-only.

    **Changes.** A bar beside a block marks it while it differs from the last commit. On the
    default branch the toolbar warns that a save lands there. While the tab is shown it
    compares the page with the disk every second: a change made elsewhere (another window,
    the agent, git) shows at once, the block you read staying in place; over unsaved changes
    the tab says *changed on disk* instead, and you reload the page from disk or save yours
    over it.
    """

    def __init__(self, wrapper: EditorWrapper) -> None:
        super().__init__(wrapper)
        self._context: SessionContext | None = None
        self._rows: dict[int, Element] = {}
        self._page: Page | None = None
        self._root: Element | None = None
        self._toolbar: Element | None = None
        self._outdated: Element | None = None
        self._column: Element | None = None
        self._beside = self._side = False
        self._threads: dict[int, Element] = {}
        self._composers: dict[int, Element] = {}
        self._draft: Draft | None = None
        self._actions = ThreadActions(reply=self._reply, resolve=self._resolve, reopen=self._reopen)
        self._show_resolved = False
        # The buffer: the file's text the tab read, and the blocks open for editing, each by
        # its first line, with the text in its editor.
        self._base = ""
        self._open: dict[int, str] = {}
        self._raw = False
        self._raw_text: str | None = None
        self._raw_editor: Element | None = None
        self._directives: set[int] = set()
        self._generated = False
        self._dark = True
        self._bodies: dict[int, Element] = {}
        self._edit_bar: Element | None = None
        self._save_button: Element | None = None
        self._unsaved = False
        self._held: tuple[DocsSiteState, str, str] | None = None
        # The watch (20 a): the page file's stamp last compared, HEAD's, and the stamps of a
        # page that could not be drawn; the text a save is writing, whose echo is no change.
        self._shown = False
        self._timer: ui.timer | None = None
        self._seen: Stamp = None
        self._head: Stamp = None
        self._missing: tuple[Stamp, Stamp] | None = None
        self._writing: str | None = None
        self._conflict = False
        self._banner: Element | None = None
        self._bars: dict[int, Element] = {}

    @property
    def path(self) -> str | None:
        """The path of the page this tab shows, in the checkout, POSIX."""
        return EditorWrapper.split_id(self.wrapper.editor_binding_id)[1]

    @reveal_on(RevealDocsPage)
    @classmethod
    def _on_reveal_docs_page(cls, context: SessionContext, event: RevealDocsPage) -> bool:
        """Claim a page of the checkout; note the line its tab should show.

        Class-level because the editor opens a tab per page: with none open there is no
        instance to answer. ``active_file`` points at the page before the tab appears, so
        the menu marks it.
        """
        site = context.app_data.get(DocsSiteState)
        if site is None or not site.is_page(event.binding_id):
            return False
        if event.line is not None:
            site.ask_line(context.session_id, event.binding_id, event.line)
        context.active_file = site.root / event.binding_id
        return True

    @react_on(RevealDocsPage)
    def _on_reveal_shown(self, context: SessionContext, event: RevealDocsPage) -> None:
        """Scroll an open tab to the line a reveal asks for."""
        if event.binding_id != self.path:
            return
        site = context.app_data.get(DocsSiteState)
        line = site.take_line(context.session_id, event.binding_id) if site is not None else None
        line = line or event.line
        if line is not None:
            self._scroll_to(line)

    @react_on(DocsPageChanged)
    def _on_page_changed(self, context: SessionContext, event: DocsPageChanged) -> None:
        """A page was written in some session: compare this tab's page with the disk now."""
        if event.path == self.path:
            self._check()

    @react_on(DocsCommentsChanged)
    def _on_comments_changed(self, context: SessionContext, event: DocsCommentsChanged) -> None:
        """Draw this page's threads again, not its blocks, so the tab keeps its scroll."""
        if event.path == self.path and self._page is not None:
            self._draw_threads()

    @redraw_on(SessionContext.active_workbench_theme_key)
    def _on_theme(self, context: SessionContext, event: Signal) -> None:
        """Redraw so diagrams take the new theme's colours."""

    def on_focus(self, context: SessionContext) -> None:
        site = context.app_data.get(DocsSiteState)
        path = self.path
        if site is not None and path is not None:
            context.active_file = site.root / path
        self._shown = True
        if self._timer is not None:
            self._timer.activate()
        self._check()

    def on_blur(self, context: SessionContext) -> None:
        self._shown = False
        if self._timer is not None:
            self._timer.deactivate()

    def draw(self, context: SessionContext, container: Element) -> None:
        self._context = context
        self._rows, self._threads, self._composers, self._bodies, self._bars = {}, {}, {}, {}, {}
        self._root = self._toolbar = self._outdated = self._column = self._banner = None
        self._edit_bar = self._save_button = self._raw_editor = None
        self._missing = None
        self._beside = self._side = False
        self._dark = "light" not in (context.active_workbench_theme_key or "dark")
        path = self.path
        site = context.app_data.get(DocsSiteState)
        with container:
            with ui.column().classes("w-full h-full gap-0") as root:
                self._root = root
                root.on("pointerdown", js_handler=keep_place_js(root.id))
                with hui.editor_toolbar():
                    ui.icon(hui.icon.library_component, size="14px").classes("hw-text-dim")
                    hui.fitted_path(Path(path) if path else None, text="No page").classes(
                        "hw-hint font-mono flex-1"
                    )
                    self._edit_bar = ui.row().classes("items-center no-wrap gap-1")
                    self._toolbar = ui.row().classes("items-center no-wrap gap-1")
                if site is None or path is None:
                    hui.empty_state("The docs review is not enabled", icon=hui.icon.library_docs)
                    return
                self._timer = ui.timer(WATCH_S, self._check, active=self._shown)
                try:
                    # Unsaved changes keep the page they were made on: a redraw (a theme, say)
                    # draws them again as they were.
                    page = self._page if self._keeps(path) else site.page(path)
                except SiteUnreadable as exc:
                    self._missing = self._missing_stamps(site, path)
                    hui.error_label(str(exc)).classes("p-2").mark("docs-page-unreadable")
                    return
                if page is None:
                    self._missing = self._missing_stamps(site, path)
                    hui.empty_state(
                        "This page is not in the checkout", icon=hui.icon.library_docs, hint=path
                    ).mark("docs-page-missing")
                    return
                if page is not self._page:
                    self._take(site, page)
                self._generated = site.is_generated(path)
                self._draw_banner()
                if self._raw:
                    self._draw_raw(page)
                else:
                    self._draw_page(site, page)
        self._draw_edit_bar()
        self._draw_threads()
        line = site.take_line(context.session_id, page.path)
        if line is not None:
            self._scroll_to(line)

    def _keeps(self, path: str) -> bool:
        """Whether the tab draws the page it holds rather than the disk's: while it has unsaved changes."""
        return self._page is not None and self._page.path == path and self._dirty()

    def _take(self, site: DocsSiteState, page: Page) -> None:
        """Make ``page`` the one the tab shows and edits; a block stays open only if its lines are the same."""
        sources = {rendered.block.start: rendered.block.source for rendered in page.blocks}
        self._open = {start: text for start, text in self._open.items() if sources.get(start) == text}
        if self._page is not None and self._page.text != page.text:
            self._draft = None  # its anchors were found on the text before
        self._page, self._base = page, page.text
        self._directives = directive_lines(page.text)
        self._seen = page.stamps.get(site.root / page.path)
        self._head = site.head_stamp()
        if self._raw:
            self._raw_text = page.text

    @staticmethod
    def _missing_stamps(site: DocsSiteState, path: str) -> tuple[Stamp, Stamp]:
        return stamp(site.root / CONFIG_FILE), stamp(site.root / path)

    def _draw_page(self, site: DocsSiteState, page: Page) -> None:
        ui.html(f"<style>{PAGE_CSS}</style>", sanitize=False).classes("hidden")
        with (
            ui.scroll_area()
            .classes("flex-1 w-full")
            .props('content-style="width: 100%" content-active-style="width: 100%"') as scroll
        ):
            column = ui.column().classes(f"w-full gap-0 p-3 {PAGE_CLASS}")
            self._column = column
            column.on("click", self._on_link, js_handler=LINK_HANDLER).mark(f"docs-page-{page.path}")
        if self._root is not None:
            scroll.on("scroll", js_handler=remember_place_js(self._root.id, page.path))
        self._fill(site, page)

    def _fill(self, site: DocsSiteState, page: Page) -> None:
        """Draw the page's blocks in its column, anew; the column and its scroll stay."""
        column = self._column
        if column is None:
            return
        column.clear()
        self._rows, self._threads, self._composers, self._bodies, self._bars = {}, {}, {}, {}, {}
        with column:
            self._outdated = ui.column().classes("w-full gap-1 hw-docs-outdated")
            for rendered in page.blocks:
                self._rows[rendered.block.start] = self._draw_block(site, rendered)
        self._draw_marks()

    def _draw_raw(self, page: Page) -> None:
        """The raw mode (6 a): the whole file in one editor; read-only on a generated page."""
        text = self._raw_text if self._raw_text is not None else page.text
        with (
            ui.element("div").classes("hw-cm-isolate w-full").style("flex: 1; min-height: 0; display: flex;")
        ):
            editor = (
                ui.codemirror(
                    text,
                    language="Markdown",
                    theme="vscodeDark" if self._dark else "vscodeLight",
                    line_wrapping=True,
                    on_change=lambda e: self._edit_raw(e.value),
                )
                .style("flex: 1; min-height: 0; width: 100%; height: 100%;")
                .mark("docs-raw")
            )
            if self._generated:
                editor.disable()
        self._raw_editor = editor

    def _draw_block(self, site: DocsSiteState, rendered: RenderedBlock) -> Element:
        block = rendered.block
        editable = self._editable(block)
        row = ui.row().classes("w-full no-wrap gap-0 hw-docs-block").mark(f"docs-block-{block.start}")
        with row:
            with ui.column().classes("hw-docs-gutter items-end gap-0"):
                ui.label(str(block.start)).tooltip(f"Lines {block.start}–{block.end}").mark(
                    f"docs-lines-{block.start}-{block.end}"
                )
                hui.icon_action(hui.icon.message, tooltip="Comment").classes("hw-docs-comment").on(
                    "mousedown", js_handler=KEEP_SELECTION
                ).on(
                    "click", lambda e, b=block: self._open_draft(b, e.args), js_handler=SEND_SELECTION
                ).mark(f"docs-comment-{block.start}")
                if editable:
                    hui.icon_action(
                        hui.icon.edit,
                        tooltip=f"Edit lines {block.start}–{block.end}",
                        on_click=lambda _e=None, s=block.start: self._open_block(s),
                    ).classes("hw-docs-edit").mark(f"docs-edit-{block.start}")
            self._bars[block.start] = (
                ui.element("div").classes("hw-docs-bar").mark(f"docs-changed-{block.start}")
            )
            body = ui.column().classes("flex-1 min-w-0 gap-0 hw-docs-body").mark(f"docs-body-{block.start}")
            if editable:
                body.on("dblclick", lambda _e=None, s=block.start: self._open_block(s))
            self._bodies[block.start] = body
            with body:
                self._draw_body(site, rendered)
            with ui.column().classes("hw-docs-side gap-1"):
                self._threads[block.start] = ui.column().classes("w-full gap-1")
                self._composers[block.start] = ui.column().classes("w-full gap-1")
        return row

    def _draw_body(self, site: DocsSiteState, rendered: RenderedBlock) -> None:
        """A block's body: its editor while it is open, else the block as the site renders it."""
        block = rendered.block
        if block.start in self._open:
            self._draw_block_editor(block)
            return
        if rendered.error is not None:
            hui.error_label(rendered.error).mark("docs-block-error")
        elif block.mermaid is not None:
            ui.mermaid(block.mermaid, config={"theme": "dark" if self._dark else "default"}).classes(
                "w-full"
            )
        else:
            ui.html(rendered.html).classes("hw-doc w-full")
        for snippet, file in zip(block.snippets, rendered.snippet_files, strict=True):
            self._draw_snippet(site, snippet, file)

    # -- editing ---------------------------------------------------------------

    def _site(self) -> DocsSiteState | None:
        return self._context.app_data.get(DocsSiteState) if self._context is not None else None

    def _editable(self, block: Block) -> bool:
        """Whether ``block`` opens for editing: not on a generated page, and holding no ``--8<--`` line (4 a)."""
        if self._generated:
            return False
        return not any(block.start <= line <= block.end for line in self._directives)

    def _draw_edit_bar(self) -> None:
        """The toolbar's editing controls: what the page is, and the save button while there is something to save."""
        bar = self._edit_bar
        if bar is None:
            return
        bar.clear()
        if self._page is None:
            return
        with bar:
            if self._generated:
                hui.tag("Generated: read-only").tooltip(
                    "git ignores this page: a docs build makes it, and would overwrite an edit"
                ).mark("docs-generated")
            site = self._site()
            branch = site.branch() if site is not None and not self._generated else None
            if branch is not None and branch.default:
                with (
                    ui.row()
                    .classes("items-center no-wrap gap-1")
                    .tooltip(f"{branch.name} is the default branch: a save lands on it")
                    .mark("docs-page-branch-warning")
                ):
                    ui.icon(hui.icon.warning, size="14px").style("color: var(--hw-warning)")
                    hui.hint(str(branch.name))
            if self._raw:
                tip = "Show the page"
            else:
                tip = "Show the whole file (read-only)" if self._generated else "Edit the whole file"
            hui.toolbar_button(
                hui.icon.edit_document, is_active=self._raw, tooltip=tip, on_click=self._toggle_raw
            ).mark("docs-raw-toggle")
            self._save_button = hui.icon_action(
                hui.icon.save, tooltip="Save", on_click=self._save, command=Save
            ).mark("docs-save")
            self._save_button.set_visibility(self._unsaved)

    def _draw_block_editor(self, block: Block) -> None:
        with ui.row().classes("w-full no-wrap items-start gap-1 hw-docs-editing"):
            with ui.element("div").classes("hw-cm-isolate flex-1 min-w-0"):
                ui.codemirror(
                    self._open[block.start],
                    language="Markdown",
                    theme="vscodeDark" if self._dark else "vscodeLight",
                    line_wrapping=True,
                    on_change=lambda e, s=block.start: self._edit_block(s, e.value),
                ).classes("hw-docs-cm").style("height: auto").mark(f"docs-editor-{block.start}")
            hui.icon_action(
                hui.icon.close,
                tooltip="Close these lines, dropping their changes",
                on_click=lambda _e=None, s=block.start: self._close_block(s),
            ).mark(f"docs-editor-close-{block.start}")

    def _draw_banner(self) -> None:
        """*Changed on disk*, over unsaved changes, as Component Source says it (20 a)."""
        with (
            ui.row()
            .classes("w-full items-center px-3 gap-2 no-wrap flex-shrink-0")
            .style(
                "min-height: 26px; background: var(--hw-bg-warning, #5a3a00);"
                " border-bottom: 1px solid var(--hw-border);"
            )
            .mark("docs-changed-on-disk") as banner
        ):
            ui.icon(hui.icon.warning, size="14px").classes("hw-text-dim")
            ui.label("Changed on disk: the page changed since this tab read it").classes("text-xs flex-1")
            ui.button("Reload from disk", on_click=self._reload_from_disk).props("flat dense size=sm").mark(
                "docs-reload-from-disk"
            )
            ui.button("Save anyway", on_click=lambda: self._save(anyway=True)).props(
                "flat dense size=sm"
            ).mark("docs-save-anyway")
        banner.set_visibility(self._conflict)
        self._banner = banner

    def _show_conflict(self, conflict: bool) -> None:
        self._conflict = conflict
        if self._banner is not None:
            self._banner.set_visibility(conflict)

    def _draw_marks(self) -> None:
        """Mark each block that differs from the last commit, in place (9.2 a, decision 4)."""
        site, path, page = self._site(), self.path, self._page
        if site is None or path is None or page is None or not self._bars or self._conflict:
            return
        changes = site.changes(path)
        marked = (
            changes.marked([rendered.block for rendered in page.blocks]) if changes is not None else set()
        )
        tip = (
            "New: not in the last commit"
            if changes is not None and changes.new
            else "Changed since the last commit"
        )
        for start, bar in self._bars.items():
            if start in marked:
                bar.classes(add=CHANGED_CLASS).props(f'title="{tip}"')
            else:
                bar.classes(remove=CHANGED_CLASS).props(remove="title")

    # -- the watch (20 a) ---------------------------------------------------------

    def _check(self) -> None:
        """Compare the page with the disk: take a change, or, over unsaved changes, say *changed on disk*."""
        site, path, page = self._site(), self.path, self._page
        if site is None or path is None:
            return
        if page is None:
            if self._missing is not None and self._missing != self._missing_stamps(site, path):
                self.wrapper.redraw()
            return
        head = site.head_stamp()
        if head != self._head:
            self._head = head
            self._draw_marks()
            self._draw_edit_bar()
        if page.is_current():
            return
        if not self._dirty():
            self._reload()
            return
        now = stamp(site.root / path)
        if now == self._seen:
            return  # only mkdocs.yml or an embedded file changed: a save is safe, the redraw follows it
        self._seen = now
        disk = site.read(path)
        if disk != self._writing:
            self._show_conflict(disk != self._base)

    def _reload_from_disk(self) -> None:
        """Drop the tab's changes and take the page as the file now is."""
        self._drop()
        self._reload()

    def _rendered(self, start: int) -> RenderedBlock | None:
        page = self._page
        return next((r for r in page.blocks if r.block.start == start), None) if page is not None else None

    def _open_block(self, start: int) -> None:
        """Show the block's lines in an editor in place of the block (decision 2)."""
        rendered, site = self._rendered(start), self._site()
        if start in self._open or rendered is None or site is None or not self._editable(rendered.block):
            return
        self._open[start] = rendered.block.source
        self._redraw_body(site, rendered)

    def _close_block(self, start: int) -> None:
        """Close an open block, dropping its changes."""
        rendered, site = self._rendered(start), self._site()
        if self._open.pop(start, None) is None or rendered is None or site is None:
            return
        self._redraw_body(site, rendered)
        self._changed()

    def _redraw_body(self, site: DocsSiteState, rendered: RenderedBlock) -> None:
        """Draw one block's body again, in place, so the tab keeps its scroll."""
        body = self._bodies.get(rendered.block.start)
        if body is None:
            return
        body.clear()
        with body:
            self._draw_body(site, rendered)

    async def _toggle_raw(self) -> None:
        """Switch between the page and the raw mode; with unsaved changes, ask first (decision 1)."""
        if self._page is None:
            return
        if self._dirty():
            choice = await ask_unsaved(self._root, "Save changes before switching?", "Save & Switch")
            if choice == "cancel" or (choice == "save" and not self._save()):
                return
            if choice == "discard":
                self._drop()
        self._raw = not self._raw
        self._open.clear()
        self._raw_text = self._base if self._raw else None
        self.wrapper.redraw()

    def _edit_raw(self, text: Any) -> None:
        if isinstance(text, str) and self._raw:
            self._raw_text = text
            self._changed()

    def _edit_block(self, start: int, text: Any) -> None:
        if isinstance(text, str) and start in self._open:
            self._open[start] = text
            self._changed()

    def _dirty(self) -> bool:
        """Whether the buffer differs from the file's text the tab read."""
        page = self._page
        if page is None:
            return False
        if self._raw:
            return self._raw_text is not None and self._raw_text != self._base
        sources = {rendered.block.start: rendered.block.source for rendered in page.blocks}
        return any(text != sources.get(start) for start, text in self._open.items())

    def _buffer(self) -> str:
        """The file as the tab would write it: the raw mode's text, or each open block's lines spliced in."""
        page = self._page
        if self._raw and self._raw_text is not None:
            return self._raw_text
        if page is None:
            return self._base
        edits = {
            (rendered.block.start, rendered.block.end): self._open[rendered.block.start]
            for rendered in page.blocks
            if rendered.block.start in self._open
        }
        return splice(self._base, edits)

    def _changed(self) -> None:
        """Mark the tab, and hold the page in ``DocsSiteState``, while the buffer differs from the file."""
        unsaved = self._dirty()
        if self._save_button is not None:
            self._save_button.set_visibility(unsaved)
        if not unsaved and self._conflict:
            self._show_conflict(False)  # nothing of the tab's left to lose: the watch takes the disk's
        if unsaved == self._unsaved:
            return
        self._unsaved = unsaved
        self.wrapper.set_dirty(unsaved, refresh=True)
        site, path = self._site(), self.path
        if self._held is not None:
            held_site, session_id, held_path = self._held
            held_site.release(session_id, held_path)
            self._held = None
        if unsaved and site is not None and path is not None and self._context is not None:
            site.hold(self._context.session_id, path)
            self._held = (site, self._context.session_id, path)

    @react_on(Save)
    def _on_save(self, context: SessionContext, event: Save) -> None:
        """Save the tab's changes (Ctrl+S)."""
        self._save()

    def _save(self, *, anyway: bool = False) -> bool:
        """Write the buffer to the page in one write, then show the page as the file now is.

        Args:
            anyway: Write over a change on disk (*Save anyway*); else a page changed on disk
                is not written.

        Returns:
            Whether the page holds the buffer now: saved, or nothing to save.
        """
        site, path, page = self._site(), self.path, self._page
        if site is None or path is None or page is None or self._generated:
            return False
        if not self._dirty():
            return True
        if self._conflict and not anyway:
            self._notify("The page changed on disk: reload it from disk, or save anyway.", "warning")
            return False
        text = self._buffer()
        self._writing = text
        try:
            site.write(path, text, over=None if anyway else self._base)
        except PageChangedOnDisk:
            self._show_conflict(True)
            self._notify("The page changed on disk: reload it from disk, or save anyway.", "warning")
            return False
        except (OSError, ValueError) as exc:
            self._notify(f"Save failed: {exc}", "negative")
            return False
        finally:
            self._writing = None
        self._show_conflict(False)
        self._open.clear()
        self._base = text
        self._changed()
        self._reload()
        self._notify(f"Saved {Path(path).name}", "positive")
        return True

    def _reload(self) -> None:
        """Show the page as the file now is, the tab's place kept: its blocks drawn again in place."""
        site, path = self._site(), self.path
        if site is None or path is None:
            return
        try:
            page = site.page(path)
        except SiteUnreadable:
            page = None
        drawn = self._raw_editor if self._raw else self._column
        if page is None or drawn is None:
            self.wrapper.redraw()  # the draw says what is wrong, or draws what was not drawn yet
            return
        if page is not self._page:
            self._take(site, page)
        self._show_conflict(False)
        if self._raw:
            if self._raw_editor is not None:
                self._raw_editor.value = page.text
            return
        self._fill(site, page)
        self._draw_threads()
        if self._draft is not None and self._draft.block in self._composers:
            self._draw_composer()
        else:
            self._draft = None
        if self._root is not None:
            try:
                self._root.client.run_javascript(put_place_back_js(self._root.id, page.path))
            except (RuntimeError, AttributeError):
                # No browser holds the page (a test's simulated page): there is nothing to scroll.
                logger.debug("Docs review: no browser to keep the place in", exc_info=True)

    def _notify(self, message: str, kind: str) -> None:
        """Tell the person, from the tab: a command or a signal may arrive outside any element's context."""
        root = self._root
        if root is None or root.is_deleted:
            return
        with root:
            ui.notify(message, type=kind)

    def _drop(self) -> None:
        """Drop the tab's unsaved changes."""
        self._open.clear()
        if self._raw:
            self._raw_text = self._base
        self._changed()

    async def handle_close_request(self) -> bool:
        """Ask before closing a tab with unsaved changes: save them, drop them, or stay."""
        if not self._dirty():
            return True
        choice = await ask_unsaved(self._root, "Save changes before closing?", "Save & Close")
        if choice == "cancel":
            return False
        if choice == "save":
            return self._save()
        self._drop()
        return True

    def _draw_snippet(self, site: DocsSiteState, snippet: Snippet, file: Path | None) -> None:
        with (
            ui.row()
            .classes("w-full items-center no-wrap gap-1 hw-docs-snippet")
            .mark(f"docs-snippet-{snippet.line}")
        ):
            ui.icon(hui.icon.library_source, size="13px")
            if file is None:
                ui.label(snippet.directive).classes("truncate").tooltip("The embedded file is not found")
                return
            ui.label(snippet.directive).classes("hw-docs-source truncate").tooltip(
                f"Open {file.name} in the Code Editor"
            ).on("click", lambda _e=None, f=file: self._open_source(f)).mark(
                f"docs-snippet-source-{snippet.line}"
            )

    def _open_source(self, file: Path) -> None:
        if self._context is not None:
            self._context.session.publish(RevealSource(binding_id=str(file), label=file.name))

    def _on_link(self, event: Any) -> None:
        href = getattr(event, "args", None)
        if isinstance(href, list):
            href = href[0] if href else None
        path = self.path
        if not isinstance(href, str) or self._context is None or path is None:
            return
        site = self._context.app_data.get(DocsSiteState)
        if site is None:
            return
        try:
            found = site.resolve_link(path, href)
        except SiteUnreadable:
            found = None
        if found is None:
            logger.info("Docs review: the link %r on %s leads to no page of the site", href, path)
            return
        target, line = found
        self._context.session.publish(RevealDocsPage(binding_id=target, label=site.title(target), line=line))

    def _scroll_to(self, line: int) -> None:
        """Scroll the tab to the block that holds ``line``, once the page is in the browser."""
        if self._page is None:
            return
        rendered = self._page.block_at(line)
        row = self._rows.get(rendered.block.start) if rendered is not None else None
        if row is None:
            return
        script = f"setTimeout(() => getHtmlElement({row.id})?.scrollIntoView({{block: 'start'}}), 100)"
        try:
            row.client.run_javascript(script)
        except (RuntimeError, AttributeError):
            # No browser holds the page (a test's simulated page): there is nothing to scroll.
            logger.debug("Docs review: no browser to scroll to line %d", line, exc_info=True)

    # -- comments --------------------------------------------------------------

    def _comments(self) -> DocsCommentsState | None:
        return self._context.app_data.get(DocsCommentsState) if self._context is not None else None

    def _draw_threads(self) -> None:
        """Draw the page's threads beside their blocks, the outdated ones at the top, and the toolbar's controls."""
        page, comments = self._page, self._comments()
        if page is None or self._outdated is None or self._toolbar is None or comments is None:
            return
        for slot in (self._outdated, self._toolbar, *self._threads.values()):
            slot.clear()
        self._beside = False
        try:
            placements = comments.placements(page)
        except CommentsUnreadable as exc:
            with self._outdated:
                hui.error_label(str(exc)).mark("docs-comments-unreadable")
            self._fit_side()
            return
        resolved = sum(1 for placement in placements if not placement.thread.is_open)
        self._draw_toolbar(resolved)
        shown = [p for p in placements if p.thread.is_open or self._show_resolved]
        outdated = [placement for placement in shown if placement.outdated]
        if outdated:
            with self._outdated:
                with ui.row().classes("items-center no-wrap gap-1").mark("docs-outdated"):
                    ui.icon(hui.icon.warning, size="14px").classes("hw-docs-moved")
                    hui.section_label(f"Outdated ({len(outdated)})")
                with ui.column().classes("w-full gap-1").style("max-width: 24rem"):
                    for placement in outdated:
                        draw_thread(placement, self._actions)
        for placement in shown:
            if not placement.outdated:
                self._beside = True
                with self._threads[self._block_of(page, placement)]:
                    draw_thread(placement, self._actions)
        self._fit_side()

    def _fit_side(self) -> None:
        """Give the threads their column beside the blocks only while one sits there or a comment is written.

        The text above the block pressed reflows when the column comes or goes; the block is then
        scrolled back to where it was, so it stays under the pointer.
        """
        side = self._beside or self._draft is not None
        if self._column is None or side == self._side:
            return
        self._side = side
        if side:
            self._column.classes(add=WITH_SIDE_CLASS)
        else:
            self._column.classes(remove=WITH_SIDE_CLASS)
        if self._root is not None:
            try:
                self._root.client.run_javascript(put_back_js(self._root.id))
            except (RuntimeError, AttributeError):
                # No browser holds the page (a test's simulated page): there is nothing to scroll.
                logger.debug("Docs review: no browser to keep the place in", exc_info=True)

    @staticmethod
    def _block_of(page: Page, placement: Placement) -> int:
        """The first line of the block a placed thread sits beside: the one holding its first line."""
        rendered = page.block_at(placement.start) or page.blocks[-1]
        return rendered.block.start

    def _draw_toolbar(self, resolved: int) -> None:
        if self._toolbar is None or not resolved:
            return
        with self._toolbar:
            shown = self._show_resolved
            hui.icon_action(
                hui.icon.shown if shown else hui.icon.hidden,
                tooltip=f"{'Hide' if shown else 'Show'} the {resolved} resolved threads",
                on_click=self._toggle_resolved,
            ).mark("docs-resolved-toggle")
            hui.hint(f"{resolved} resolved")
            hui.icon_action(
                hui.icon.clear, tooltip="Clear the resolved threads", on_click=self._ask_clear
            ).mark("docs-clear-resolved")

    def _toggle_resolved(self) -> None:
        self._show_resolved = not self._show_resolved
        self._draw_threads()

    def _open_draft(self, block: Block, args: Any) -> None:
        """Open the composer on ``block``, on the text selected inside it when there is some."""
        page = self._page
        if page is None or self._comments() is None:
            return
        selected = args[0] if isinstance(args, list) and args else args
        selected = selected if isinstance(selected, str) else ""
        options: dict[AnchorKind, Anchor] = {}
        selection = selection_anchor(page, block, selected)
        if selection is not None:
            options["selection"] = selection
        options["block"] = block_anchor(page, block)
        heading = chapter_of(page, block.start)
        if heading is not None:
            options["chapter"] = chapter_anchor(page, heading)
        before = self._draft
        kind: AnchorKind = "selection" if selection is not None else "block"
        self._draft = Draft(
            block.start,
            options,
            kind,
            before.text if before else "",
            bool(selected.strip()) and not selection,
        )
        if before is not None and before.block != block.start:
            self._composers[before.block].clear()
        self._draw_composer()

    def _draw_composer(self) -> None:
        draft = self._draft
        if draft is None:
            return
        slot = self._composers[draft.block]
        slot.clear()
        with slot:
            draw_composer(draft, choose=self._choose, post=self._post, cancel=self._cancel)
        self._fit_side()

    def _choose(self, kind: AnchorKind) -> None:
        if self._draft is not None:
            self._draft.kind = kind
            self._draw_composer()

    def _cancel(self) -> None:
        if self._draft is not None:
            self._composers[self._draft.block].clear()
            self._draft = None
            self._fit_side()

    def _post(self) -> None:
        draft, page, comments = self._draft, self._page, self._comments()
        if draft is None or page is None or comments is None or self._context is None:
            return
        name = self._context.principal
        if self._act(lambda: comments.start(page.path, draft.anchor, draft.text, name=name)):
            self._cancel()
            self._draw_threads()

    def _reply(self, thread_id: str) -> None:
        comments = self._comments()
        if comments is None or self._context is None:
            return
        text, name = self._actions.replies.get(thread_id, ""), self._context.principal
        if self._act(lambda: comments.reply(thread_id, text, name=name)):
            self._actions.replies.pop(thread_id, None)
            self._draw_threads()

    def _resolve(self, thread_id: str) -> None:
        comments = self._comments()
        if comments is not None and self._context is not None:
            name = self._context.principal
            self._act(lambda: comments.resolve(thread_id, name=name))
            self._draw_threads()

    def _reopen(self, thread_id: str) -> None:
        comments = self._comments()
        if comments is not None:
            self._act(lambda: comments.reopen(thread_id))
            self._draw_threads()

    def _ask_clear(self) -> None:
        if self._root is None or self._page is None:
            return
        with self._root, ui.dialog() as dialog, hui.dialog_card():
            hui.heading("Clear the resolved threads of this page?")
            hui.hint("They are removed from the comments file.")

            def clear() -> None:
                dialog.close()
                comments, page = self._comments(), self._page
                if comments is not None and page is not None:
                    self._act(lambda: comments.clear_resolved(page.path))
                    self._draw_threads()

            hui.dialog_actions(on_confirm=clear, on_cancel=dialog.close, confirm_label="Clear").mark(
                "docs-clear-confirm"
            )
        dialog.open()

    def _act(self, change: Any) -> bool:
        """Run a change of the comments; show why when it is refused, and return whether it ran."""
        try:
            change()
        except Refusal as exc:
            # CommentsUnreadable is a Refusal: the error at the top of the page says the same.
            ui.notify(exc.message, type="warning")
            return False
        return True

    def cleanup(self) -> None:
        if self._held is not None:
            site, session_id, path = self._held
            site.release(session_id, path)
            self._held = None
        self._context = None
        self._rows, self._threads, self._composers, self._bodies = {}, {}, {}, {}
        self._page = self._root = self._toolbar = self._outdated = self._column = None
        self._edit_bar = self._save_button = self._raw_editor = self._banner = None
        self._timer = None
        self._bars = {}
        self._beside = self._side = False
        self._draft = None
        self._open, self._raw_text = {}, None
