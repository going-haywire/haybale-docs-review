"""What the page tab's editing draws apart from the page: the question over unsaved changes."""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING, Literal

from nicegui import ui

from haywire.api.workbench import hui

if TYPE_CHECKING:
    from nicegui.element import Element

Choice = Literal["save", "discard", "cancel"]
"""What the person chose over unsaved changes."""


async def ask_unsaved(parent: Element | None, heading: str, save_label: str) -> Choice:
    """Ask what to do with the tab's unsaved changes, as the Code Editor asks on closing.

    Args:
        parent: The element the dialog is drawn in, the tab's; ``None`` for the current context.
        heading: The question (``Save changes before closing?``).
        save_label: The label of the button that saves first (``Save & Close``).

    Returns:
        ``save``, ``discard`` or ``cancel``; a dialog dismissed any other way cancels.
    """
    with (
        parent if parent is not None else nullcontext(),
        ui.dialog() as dialog,
        hui.dialog_card("w-[420px]"),
    ):
        hui.heading(heading)
        ui.label("This page has unsaved changes.").classes("text-sm hw-text-muted")
        with hui.action_row().classes("mt-2"):
            ui.button("Cancel", on_click=lambda: dialog.submit("cancel")).props("flat dense").mark(
                "docs-unsaved-cancel"
            )
            ui.button("Discard", on_click=lambda: dialog.submit("discard")).props("flat dense").style(
                "color: var(--hw-danger);"
            ).mark("docs-unsaved-discard")
            ui.button(save_label, on_click=lambda: dialog.submit("save")).props("flat dense").style(
                "color: var(--hw-positive);"
            ).mark("docs-unsaved-save")
    choice = await dialog
    dialog.delete()
    return choice if choice in ("save", "discard") else "cancel"
