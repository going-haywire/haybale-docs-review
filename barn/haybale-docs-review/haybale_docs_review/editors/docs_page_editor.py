"""DocsPageEditor — a page of the docs site, rendered as the site renders it, block by block."""

from __future__ import annotations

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
from haybale_docs_review.docsite.blocks import Block, Snippet
from haybale_docs_review.docsite.page import Page, RenderedBlock
from haybale_docs_review.editors.page_style import PAGE_CLASS, PAGE_CSS, WITH_SIDE_CLASS
from haybale_docs_review.editors.page_threads import (
    KEEP_SELECTION,
    SEND_SELECTION,
    Draft,
    ThreadActions,
    draw_composer,
    draw_thread,
)
from haybale_docs_review.signals import DocsCommentsChanged, RevealDocsPage
from haybale_docs_review.states.docs_comments_state import CommentsUnreadable, DocsCommentsState, Placement
from haybale_docs_review.states.docs_site_state import DocsSiteState, SiteUnreadable
from haywire.api import Refusal
from haywire.api.workbench import (
    BaseEditor,
    EditorWrapper,
    OpenBehavior,
    RevealSource,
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

    def draw(self, context: SessionContext, container: Element) -> None:
        self._context = context
        self._rows, self._threads, self._composers = {}, {}, {}
        self._page = self._root = self._toolbar = self._outdated = self._column = None
        self._beside = self._side = False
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
                    self._toolbar = ui.row().classes("items-center no-wrap gap-1")
                if site is None or path is None:
                    hui.empty_state("The docs review is not enabled", icon=hui.icon.library_docs)
                    return
                try:
                    page = site.page(path)
                except SiteUnreadable as exc:
                    hui.error_label(str(exc)).classes("p-2").mark("docs-page-unreadable")
                    return
                if page is None:
                    hui.empty_state(
                        "This page is not in the checkout", icon=hui.icon.library_docs, hint=path
                    ).mark("docs-page-missing")
                    return
                self._page = page
                self._draw_page(context, site, page)
        self._draw_threads()
        line = site.take_line(context.session_id, page.path)
        if line is not None:
            self._scroll_to(line)

    def _draw_page(self, context: SessionContext, site: DocsSiteState, page: Page) -> None:
        ui.html(f"<style>{PAGE_CSS}</style>", sanitize=False).classes("hidden")
        dark = "light" not in (context.active_workbench_theme_key or "dark")
        with (
            ui.scroll_area()
            .classes("flex-1 w-full")
            .props('content-style="width: 100%" content-active-style="width: 100%"')
        ):
            column = ui.column().classes(f"w-full gap-0 p-3 {PAGE_CLASS}")
            self._column = column
            column.on("click", self._on_link, js_handler=LINK_HANDLER).mark(f"docs-page-{page.path}")
            with column:
                self._outdated = ui.column().classes("w-full gap-1 hw-docs-outdated")
                for rendered in page.blocks:
                    self._rows[rendered.block.start] = self._draw_block(site, rendered, dark)

    def _draw_block(self, site: DocsSiteState, rendered: RenderedBlock, dark: bool) -> Element:
        block = rendered.block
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
            with ui.column().classes("flex-1 min-w-0 gap-0 hw-docs-body"):
                if rendered.error is not None:
                    hui.error_label(rendered.error).mark("docs-block-error")
                elif block.mermaid is not None:
                    ui.mermaid(block.mermaid, config={"theme": "dark" if dark else "default"}).classes(
                        "w-full"
                    )
                else:
                    ui.html(rendered.html).classes("hw-doc w-full")
                for snippet, file in zip(block.snippets, rendered.snippet_files, strict=True):
                    self._draw_snippet(site, snippet, file)
            with ui.column().classes("hw-docs-side gap-1"):
                self._threads[block.start] = ui.column().classes("w-full gap-1")
                self._composers[block.start] = ui.column().classes("w-full gap-1")
        return row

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
        self._context = None
        self._rows, self._threads, self._composers = {}, {}, {}
        self._page = self._root = self._toolbar = self._outdated = self._column = None
        self._beside = self._side = False
        self._draft = None
