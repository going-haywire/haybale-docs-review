"""A simulated page for the docs editors: they are drawn into it the way the studio's slots draw them.

The session they publish to records what they ask for, as the studio's session would carry it
on; the tab's handle records what the tab tells the studio about itself (its dirty mark).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from nicegui import ui
from nicegui.testing import User

from haybale_docs_review.states.docs_comments_state import DocsCommentsState
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.core.session.handlers import discover_handlers


class Session:
    """Records what the editors publish."""

    def __init__(self) -> None:
        self.published: list[Any] = []

    def publish(self, signal: Any) -> None:
        self.published.append(signal)


class Context:
    """The parts of a session context the docs editors read and write."""

    def __init__(self, state: DocsSiteState, comments: DocsCommentsState | None = None) -> None:
        self.app_data: dict[type, Any] = {
            DocsSiteState: state,
            DocsCommentsState: comments or DocsCommentsState(),
        }
        self.session_id = "session-1"
        self.principal: str | None = None
        self.session = Session()
        self.active_file: Path | None = None
        self.active_workbench_theme_key = "dark"


class Wrapper:
    """A tab's handle, bound as the studio binds it: ``<editor key>::<page>``.

    Attributes:
        dirty: The tab's dirty mark, as the last ``set_dirty`` set it.
    """

    def __init__(self, binding_id: str | None) -> None:
        key = "haybale-docs-review:editor:Editor"
        self.editor_binding_id = f"{key}::{binding_id}" if binding_id else key
        self.redraw: Callable[[], None] = lambda: None
        self.dirty = False

    def set_dirty(self, value: bool, *, refresh: bool = False) -> None:
        self.dirty = value


async def draw(user: User, cls: type, context: Context, binding_id: str | None = None) -> Any:
    """Open one editor of ``cls`` in a simulated page, drawn and redrawn as a slot does."""
    drawn: list[Any] = []

    @ui.page("/")
    def page() -> None:
        wrapper = Wrapper(binding_id)
        editor = cls(wrapper)
        container = ui.column()

        def redraw() -> None:
            container.clear()
            editor.draw(context, container)

        wrapper.redraw = redraw
        editor.draw(context, container)
        drawn.append(editor)

    await user.open("/")
    return drawn[0]


def deliver(editor: Any, context: Context, signal: Any) -> None:
    """Hand ``signal`` to the editor's handlers, as the studio's session bus does."""
    for binding in discover_handlers(type(editor)).get(type(signal), []):
        getattr(editor, binding.method_name)(context, signal)
        if binding.kind == "redraw_on":
            editor.wrapper.redraw()
