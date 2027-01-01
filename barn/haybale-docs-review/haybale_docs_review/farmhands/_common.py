"""What the docs review's Farmhand tools share: their names, their errors, and placing threads."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from haybale_docs_review.states.docs_comments_state import CommentsUnreadable, DocsCommentsState, Thread
from haybale_docs_review.states.docs_site_state import DocsSiteState, SiteUnreadable
from haywire.api.workbench import FarmhandError

LIBRARY = "haybale-docs-review"

LIST_COMMENTS = f"{LIBRARY}_list_comments"
GET_COMMENT = f"{LIBRARY}_get_comment"
READ_PAGE = f"{LIBRARY}_read_page"
REVEAL_PAGE = f"{LIBRARY}_reveal_page"
REPLY_TO_COMMENT = f"{LIBRARY}_reply_to_comment"
EDIT_PAGE = f"{LIBRARY}_edit_page"
RESOLVE_COMMENT = f"{LIBRARY}_resolve_comment"

Found = Literal["quote", "heading", "outdated", "unplaced"]
"""How a thread was placed: by its quote; by its heading path, its text changed; neither, so it
keeps the lines it had; or not at all, since its page is gone or the site cannot be read."""

QUOTE_LINES = 40
"""The lines of a quote a whole thread carries; ``read_page`` gives the rest."""

_ROW_QUOTE = 100
"""The characters of a quote a list row carries."""


@dataclass(frozen=True)
class Located:
    """A thread and where it is on its page now.

    Attributes:
        thread: The thread, with the lines it was found at.
        start: Its first line now, or the one it had.
        end: Its last line now, or the one it had.
        found: How it was placed.
    """

    thread: Thread
    start: int
    end: int
    found: Found


@dataclass(frozen=True)
class Placed:
    """Threads placed on their pages, and why a page could not be placed.

    Attributes:
        threads: Each thread asked for that is still in the file, in the order asked.
        site_problem: Why no page could be placed (no ``mkdocs.yml``, or one that cannot be
            read), or ``None``.
        gone: The pages no longer in the checkout.
    """

    threads: list[Located]
    site_problem: str | None
    gone: list[str]

    def note(self) -> str:
        """Say why some threads keep the lines they had, or nothing when all were placed."""
        if self.site_problem is not None:
            return f" No page could be placed ({self.site_problem}): the threads keep the lines they had."
        if self.gone:
            pages = ", ".join(self.gone)
            return f" Not in the checkout: {pages}; their threads keep the lines they had."
        return ""


def place_threads(site: DocsSiteState, comments: DocsCommentsState, threads: Iterable[Thread]) -> Placed:
    """Place each thread on its page as the page is now, as the page tab places it.

    A thread found by its quote at other lines keeps them in the comments file
    (``DocsCommentsState.placements``). Renders each page that is not rendered yet: blocking.

    Raises:
        CommentsUnreadable: The comments file cannot be read.
    """
    wanted = list(threads)
    try:
        site_problem = None if site.site() is not None else "the checkout has no mkdocs.yml"
    except SiteUnreadable as exc:
        site_problem = f"mkdocs.yml cannot be read: {exc}"
    placed: dict[str, Located] = {}
    gone: list[str] = []
    for path in dict.fromkeys(thread.path for thread in wanted):
        on_page = [thread for thread in wanted if thread.path == path]
        page = None
        if site_problem is None:
            try:
                page = site.page(path)
            except SiteUnreadable as exc:
                site_problem = f"mkdocs.yml cannot be read: {exc}"
        if page is None:
            if site_problem is None:
                gone.append(path)
            placed.update(
                (thread.id, Located(thread, thread.anchor.start, thread.anchor.end, "unplaced"))
                for thread in on_page
            )
            continue
        for placement in comments.placements(page):
            found: Found = placement.by or "outdated"
            placed[placement.thread.id] = Located(placement.thread, placement.start, placement.end, found)
    return Placed([placed[t.id] for t in wanted if t.id in placed], site_problem, gone)


def row(located: Located) -> dict[str, Any]:
    """Return a list row: what lets an agent choose a thread."""
    thread = located.thread
    return {
        "id": thread.id,
        "page": thread.path,
        "lines": [located.start, located.end],
        "found": located.found,
        "status": thread.status,
        "last_by": thread.comments[-1].by,
        "quote": _first_line(thread.anchor.quote),
    }


def whole(located: Located) -> dict[str, Any]:
    """Return the whole thread, its quote cut at ``QUOTE_LINES`` lines."""
    thread, anchor = located.thread, located.thread.anchor
    quote = anchor.quote.split("\n")
    resolved = (
        None
        if thread.resolved_at is None
        else {"by": thread.resolved_by, "name": thread.resolved_name, "at": thread.resolved_at}
    )
    data: dict[str, Any] = {
        "id": thread.id,
        "page": thread.path,
        "kind": anchor.kind,
        "lines": [located.start, located.end],
        "found": located.found,
        "headings": list(anchor.headings),
        "quote": "\n".join(quote[:QUOTE_LINES]),
        "status": thread.status,
        "comments": [
            {"by": comment.by, "name": comment.name, "at": comment.at, "text": comment.text}
            for comment in thread.comments
        ],
        "resolved": resolved,
    }
    if len(quote) > QUOTE_LINES:
        data["quote_lines"] = len(quote)
    return data


def read_window(start: int, end: int) -> str:
    """Return ``read_page``'s arguments for a window around lines ``start`` to ``end``."""
    return f"offset={max(start - 6, 0)} limit={end - start + 11}"


def _first_line(quote: str) -> str:
    first = quote.split("\n", 1)[0]
    if len(first) > _ROW_QUOTE:
        return first[: _ROW_QUOTE - 1] + "…"
    return first + "…" if "\n" in quote else first


def comments_unreadable(exc: CommentsUnreadable) -> FarmhandError:
    """The error for a comments file that cannot be read; nothing was written to it."""
    return FarmhandError(
        "comments_unreadable",
        f"The comments file cannot be read, and nothing was written to it: {exc}",
        ids={"file": str(exc.file)},
        help="Ask the person to fix or move the file; the docs review reads it again once it changed.",
    )


def comment_not_found(thread_id: str) -> FarmhandError:
    """The error for a thread id the comments file does not have."""
    return FarmhandError(
        "comment_not_found",
        f"No comment thread {thread_id!r}: it may have been cleared.",
        ids={"id": thread_id},
        help=f"Run {LIST_COMMENTS} status='all' for the threads there are.",
    )


def page_not_found(page: str) -> FarmhandError:
    """The error for a path that names no page of the checkout."""
    return FarmhandError(
        "page_not_found",
        f"{page!r} is not a page of this checkout: a Markdown file, named by its path in the checkout.",
        ids={"page": page},
        help=f"Pass a path such as docs/index.md; {LIST_COMMENTS} names the pages that have threads.",
    )
