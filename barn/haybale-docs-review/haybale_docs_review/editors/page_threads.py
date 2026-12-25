"""The comment threads of a page tab: a thread beside its block, and the composer of a new one.

Plain drawing functions; ``DocsPageEditor`` keeps the drafts and calls the comments state.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from nicegui import ui

from haybale_docs_review.docsite.anchors import Anchor, AnchorKind
from haybale_docs_review.states.docs_comments_state import Placement
from haywire.api.workbench import hui

KIND_LABELS: dict[AnchorKind, str] = {"selection": "Selection", "block": "Block", "chapter": "Chapter"}

SELECTED_JS = """(row) => {
  const body = row && row.querySelector('.hw-docs-body');
  const selection = window.getSelection();
  if (!body || !selection || !selection.rangeCount || selection.isCollapsed) return '';
  const inside = body.contains(selection.anchorNode) && body.contains(selection.focusNode);
  return inside ? selection.toString() : '';
}"""
"""The text selected inside a block's rendered body, or nothing when the selection is elsewhere."""

KEEP_SELECTION = f"""(e) => {{
  const button = e.target.closest('.hw-docs-comment');
  if (button) button.dataset.selection = ({SELECTED_JS})(button.closest('.hw-docs-block'));
}}"""
"""On a press of the comment button: keep the selection before the click can move it."""

SEND_SELECTION = f"""(e) => {{
  const button = e.target.closest('.hw-docs-comment');
  const kept = button ? button.dataset.selection : undefined;
  if (button) delete button.dataset.selection;
  emit(kept !== undefined ? kept : ({SELECTED_JS})(e.target.closest('.hw-docs-block')));
}}"""
"""On the click: send the selection kept at the press, or the one there is now (a key press)."""


@dataclass
class Draft:
    """A comment being written in a block's composer.

    Attributes:
        block: The first line of the block it was opened on.
        options: What it can anchor to, by kind, in the order offered.
        kind: The kind chosen.
        text: What is written so far.
        selection_lost: Text was selected, but its source is not found (markup inside it).
    """

    block: int
    options: dict[AnchorKind, Anchor]
    kind: AnchorKind
    text: str = ""
    selection_lost: bool = False

    @property
    def anchor(self) -> Anchor:
        """The anchor of the kind chosen."""
        return self.options[self.kind]


@dataclass
class ThreadActions:
    """What a thread card's controls call, each with the thread's id.

    Attributes:
        replies: The reply being written in each thread, by id; kept across redraws.
        reply: Post the reply written for the thread.
        resolve: Resolve the thread.
        reopen: Open the resolved thread again.
    """

    replies: dict[str, str] = field(default_factory=dict)
    reply: Callable[[str], None] = lambda _thread_id: None
    resolve: Callable[[str], None] = lambda _thread_id: None
    reopen: Callable[[str], None] = lambda _thread_id: None


def lines(start: int, end: int) -> str:
    """``line 12`` or ``lines 12–14``."""
    return f"line {start}" if start == end else f"lines {start}–{end}"


def describe(anchor: Anchor, start: int, end: int) -> str:
    """Say what an anchor points at, at the lines given."""
    if anchor.kind == "chapter":
        title = anchor.headings[-1] if anchor.headings else anchor.quote.lstrip("# ")
        return f"Chapter {title}, {lines(start, end)}"
    return f"{KIND_LABELS[anchor.kind]}, {lines(start, end)}"


def when(at: str) -> str:
    """A comment's time in the studio's local time, to the minute; as stored if it does not parse."""
    try:
        return datetime.fromisoformat(at).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return at


def draw_thread(placement: Placement, actions: ThreadActions) -> None:
    """Draw a thread: what it points at, its comments, a reply field and resolve or reopen."""
    thread = placement.thread
    card = ui.column().classes("w-full gap-1 hw-docs-thread").mark(f"docs-thread-{thread.id}")
    if not thread.is_open:
        card.classes("hw-docs-thread-resolved")
    with card:
        with ui.row().classes("w-full items-center no-wrap gap-1"):
            ui.icon(hui.icon.message, size="13px").classes("hw-text-dim")
            hui.hint(describe(thread.anchor, placement.start, placement.end)).classes("flex-1 truncate")
            if thread.is_open:
                hui.icon_action(
                    hui.icon.ok, tooltip="Resolve", on_click=lambda _e=None: actions.resolve(thread.id)
                ).mark(f"docs-resolve-{thread.id}")
            else:
                hui.icon_action(
                    hui.icon.undo, tooltip="Reopen", on_click=lambda _e=None: actions.reopen(thread.id)
                ).mark(f"docs-reopen-{thread.id}")
        if placement.outdated:
            hui.hint("Its text and its heading are gone from the page.").classes("hw-docs-moved")
        elif placement.by == "heading":
            hui.hint("Its text changed; shown at its chapter.").classes("hw-docs-moved").mark(
                f"docs-moved-{thread.id}"
            )
        if thread.anchor.kind == "selection" or placement.by != "quote":
            ui.label(thread.anchor.quote).classes("hw-docs-quote")
        for comment in thread.comments:
            with ui.column().classes("w-full gap-0"):
                with ui.row().classes("items-baseline no-wrap gap-1"):
                    hui.subject(comment.name or comment.by.capitalize())
                    hui.hint(when(comment.at)).tooltip(comment.at)
                ui.label(comment.text).classes("hw-docs-comment-text")
        reply = (
            ui.textarea(placeholder="Reply…", value=actions.replies.get(thread.id, ""))
            .props("dense autogrow rows=1")
            .classes("w-full")
            .mark(f"docs-reply-{thread.id}")
        )
        reply.on_value_change(lambda e: actions.replies.__setitem__(thread.id, e.value or ""))
        with hui.action_row():
            ui.button("Reply", on_click=lambda _e=None: actions.reply(thread.id)).props("flat dense").mark(
                f"docs-reply-post-{thread.id}"
            )


def draw_composer(
    draft: Draft,
    *,
    choose: Callable[[AnchorKind], None],
    post: Callable[[], None],
    cancel: Callable[[], None],
) -> None:
    """Draw the composer of a new comment: what it anchors to, a text area, *Comment* and *Cancel*."""
    with ui.column().classes("w-full gap-1 hw-docs-thread hw-docs-composer").mark("docs-draft"):
        with ui.row().classes("w-full items-center gap-2"):
            for kind in draft.options:
                chosen = kind == draft.kind
                with (
                    ui.row()
                    .classes("items-center no-wrap gap-0.5 cursor-pointer hw-list-item-hover rounded")
                    .on("click", lambda _e=None, k=kind: choose(k))
                    .mark(f"docs-draft-kind-{kind}")
                ):
                    ui.icon(hui.icon.radio_checked if chosen else hui.icon.radio_unchecked, size="13px")
                    hui.hint(KIND_LABELS[kind])
        anchor = draft.anchor
        hui.hint(describe(anchor, anchor.start, anchor.end))
        if anchor.kind == "selection":
            ui.label(anchor.quote).classes("hw-docs-quote")
        if draft.selection_lost:
            hui.hint("The selected text is not in the page's source as it is (markup inside it).").mark(
                "docs-draft-selection-lost"
            )
        text = (
            ui.textarea(placeholder="Comment…", value=draft.text)
            .props("dense autogrow autofocus")
            .classes("w-full")
            .mark("docs-draft-text")
        )
        text.on_value_change(lambda e: setattr(draft, "text", e.value or ""))
        with hui.action_row():
            ui.button("Cancel", on_click=lambda _e=None: cancel()).props("flat dense").mark(
                "docs-draft-cancel"
            )
            hui.confirm_button("Comment", on_click=lambda _e=None: post()).mark("docs-draft-post")
