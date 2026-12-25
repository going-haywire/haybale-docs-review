"""DocsPageEditor — a page of the docs site, rendered as the site renders it, block by block."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nicegui import ui

from haybale_docs_review.docsite.blocks import Snippet
from haybale_docs_review.docsite.page import Page, RenderedBlock
from haybale_docs_review.editors.page_style import PAGE_CLASS, PAGE_CSS
from haybale_docs_review.signals import RevealDocsPage
from haybale_docs_review.states.docs_site_state import DocsSiteState, SiteUnreadable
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


@editor(
    label="Docs page",
    icon=hui.icon.library_component,
    default_slot=SlotName.EDIT,
    opens=OpenBehavior.ON_PAYLOAD,
    description=(
        "A page of this checkout's docs site, rendered as the site renders it, block by block,"
        " each block with its source lines."
    ),
)
class DocsPageEditor(BaseEditor):
    """A page of the docs site, read as the site shows it.

    Open a page from the **Docs** menu. Each block of the page shows its first source line
    beside it, with its range on hover. A link to another page opens that page in its own
    tab, at the heading it names; a link to the web opens in a new browser tab. A block
    that embeds code from a file (`--8<--`) shows the line that embeds it; click the file
    to open it in the Code Editor.
    """

    def __init__(self, wrapper: EditorWrapper) -> None:
        super().__init__(wrapper)
        self._context: SessionContext | None = None
        self._rows: dict[int, Element] = {}
        self._page: Page | None = None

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
        self._rows = {}
        self._page = None
        path = self.path
        site = context.app_data.get(DocsSiteState)
        with container:
            with ui.column().classes("w-full h-full gap-0"):
                with hui.editor_toolbar():
                    ui.icon(hui.icon.library_component, size="14px").classes("hw-text-dim")
                    hui.fitted_path(Path(path) if path else None, text="No page").classes(
                        "hw-hint font-mono flex-1"
                    )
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
            column = ui.column().classes(f"w-full gap-0 p-3 {PAGE_CLASS}").style("max-width: 60rem")
            column.on("click", self._on_link, js_handler=LINK_HANDLER).mark(f"docs-page-{page.path}")
            with column:
                for rendered in page.blocks:
                    self._rows[rendered.block.start] = self._draw_block(site, rendered, dark)

    def _draw_block(self, site: DocsSiteState, rendered: RenderedBlock, dark: bool) -> Element:
        block = rendered.block
        row = ui.row().classes("w-full no-wrap gap-0 hw-docs-block").mark(f"docs-block-{block.start}")
        with row:
            ui.label(str(block.start)).classes("hw-docs-gutter").tooltip(
                f"Lines {block.start}–{block.end}"
            ).mark(f"docs-lines-{block.start}-{block.end}")
            with ui.column().classes("flex-1 min-w-0 gap-0"):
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

    def cleanup(self) -> None:
        self._context = None
        self._rows = {}
        self._page = None
