"""Farmhand tools on the comment threads: list them, read one whole, reply, resolve.

haybale-docs-review_list_comments / haybale-docs-review_get_comment /
haybale-docs-review_reply_to_comment / haybale-docs-review_resolve_comment.

The readers place each thread on its page as the page is now, as the page tab does (S3,
decision 2), from a worker thread, since a page renders block by block. The writers run on
the studio's loop: ``DocsCommentsState`` publishes ``DocsCommentsChanged`` from the call, and
every open tab of the page draws its threads again.
"""

from __future__ import annotations

from typing import Any

from haybale_docs_review.farmhands._common import (
    GET_COMMENT,
    LIST_COMMENTS,
    READ_PAGE,
    REPLY_TO_COMMENT,
    RESOLVE_COMMENT,
    Located,
    Placed,
    comment_not_found,
    comments_unreadable,
    place_threads,
    read_window,
    row,
    whole,
)
from haybale_docs_review.states.docs_comments_state import CommentsUnreadable, DocsCommentsState, Thread
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api import Refusal
from haywire.api.workbench import (
    AccessTier,
    Farmhand,
    FarmhandContext,
    FarmhandError,
    ToolAnnotations,
    farmhand,
    truncation_note,
)

_STATUSES = ("open", "resolved", "all")
_FOUND_WORDS = {
    "quote": "found by its quote",
    "heading": "its text changed, so it sits at its chapter",
    "outdated": "outdated: neither its quote nor its heading is on the page",
    "unplaced": "not placed",
}

_LIST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "page": {
            "type": "string",
            "description": "Only this page's threads: its path in the checkout, e.g. docs/index.md.",
        },
        "status": {
            "type": "string",
            "enum": list(_STATUSES),
            "default": "open",
            "description": "Which threads: open (the default), resolved, or all.",
        },
        "detail": {
            "type": "boolean",
            "default": False,
            "description": f"Each row the whole thread, as {GET_COMMENT} gives it.",
        },
        "limit": {"type": "integer", "minimum": 1, "default": 50, "description": "Rows a page."},
        "offset": {"type": "integer", "minimum": 0, "default": 0, "description": "Rows to skip."},
    },
}


@farmhand(
    label="List comments",
    description="The comment threads on this checkout's docs pages, where each sits on its page now.",
    instructions="List the comment threads the person left on the docs pages of the checkout the "
    "studio runs in. Call it when the person says their comments are in. Each row: id, page, lines "
    "(where the thread sits on the page now, as the person's page tab shows it), found ('quote'; "
    "'heading': its text changed and it sits at its chapter; 'outdated': neither its text nor its "
    "heading is on the page, the lines it had; 'unplaced': its page is gone or the site cannot be "
    "read), status, last_by ('person' or 'agent': who wrote last) and quote (its first line). "
    "page= lists one page's threads; status= 'open' (default), 'resolved' or 'all'; detail=true "
    f"gives each row the whole thread, comments included, as {GET_COMMENT} does; limit=/offset= "
    "page through the rows. Sorted by page, then line. The line numbers are the file's, front "
    f"matter counted, as {READ_PAGE} numbers them.",
    registry_id="list_comments",
    annotations=ToolAnnotations(read_only_hint=True),
    requires=AccessTier.VIEW,
)
class ListCommentsTool(Farmhand):
    input_schema_override = _LIST_SCHEMA

    async def run(
        self,
        ctx: FarmhandContext,
        page: str | None = None,
        status: str = "open",
        detail: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        if status not in _STATUSES:
            raise FarmhandError(
                "invalid_status",
                f"status is {status!r}, not one of {', '.join(_STATUSES)}.",
                ids={"status": str(status)},
                help="Pass status='open', 'resolved' or 'all'.",
            )
        limit, offset = max(limit, 1), max(offset, 0)
        site, comments = ctx.state(DocsSiteState), ctx.state(DocsCommentsState)
        try:
            placed = await ctx.offload(_list, site, comments, page, status)
        except CommentsUnreadable as exc:
            raise comments_unreadable(exc) from exc
        located = sorted(placed.threads, key=lambda found: (found.thread.path, found.start, found.thread.id))
        shown = located[offset : offset + limit]
        result: dict[str, Any] = {
            "summary": _list_summary(located, placed, page, status)
            + truncation_note(len(shown), len(located), offset),
            "threads": [whole(found) if detail else row(found) for found in shown],
        }
        if shown:
            first = shown[0]
            result["help"] = (
                f"Read a thread whole with {GET_COMMENT} id={first.thread.id!r}, its lines with {READ_PAGE} "
                f"page={first.thread.path!r} {read_window(first.start, first.end)}."
            )
        return result


@farmhand(
    label="Get comment",
    description="One comment thread whole: where it sits, its quote, every comment, its status.",
    instructions="Read one comment thread whole: page, kind ('chapter', 'block' or 'selection'), lines "
    f"(where it sits on the page now), found (as {LIST_COMMENTS} gives it), headings (the chapters above "
    "it, the page's title first), quote (the source it points at, cut at 40 lines with quote_lines "
    "then saying how long it is), status, comments (each by 'person' or 'agent', name, at, text) and "
    f"resolved (by, name, at, or null). Take the id from {LIST_COMMENTS}.",
    registry_id="get_comment",
    annotations=ToolAnnotations(read_only_hint=True),
    requires=AccessTier.VIEW,
)
class GetCommentTool(Farmhand):
    async def run(self, ctx: FarmhandContext, id: str) -> dict:
        site, comments = ctx.state(DocsSiteState), ctx.state(DocsCommentsState)
        try:
            placed = await ctx.offload(_get, site, comments, id)
        except CommentsUnreadable as exc:
            raise comments_unreadable(exc) from exc
        if placed is None or not placed.threads:
            raise comment_not_found(id)
        (found,) = placed.threads
        thread = found.thread
        result = whole(found)
        result["summary"] = (
            f"{thread.status.capitalize()} thread {thread.id} on {thread.path}, "
            f"{_lines(found.start, found.end)}, {_FOUND_WORDS[found.found]}: "
            f"{len(thread.comments)} {_plural(len(thread.comments), 'comment')}, "
            f"the last by the {thread.comments[-1].by}.{placed.note()}"
        )
        result["help"] = (
            f"Read its lines with {READ_PAGE} page={thread.path!r} {read_window(found.start, found.end)}; "
            f"answer with {REPLY_TO_COMMENT} id={thread.id!r} text=…, or {RESOLVE_COMMENT} id={thread.id!r}."
        )
        return result


@farmhand(
    label="Reply to comment",
    description="Reply to a comment thread as the agent; every open tab of its page shows it at once.",
    instructions="Reply to a comment thread as the agent: the reply is recorded with by 'agent' and "
    "shows at once in every open studio tab of the page. Say what you changed, or ask what you need "
    f"to know. A resolved thread takes replies too. Take the id from {LIST_COMMENTS}; text= is the "
    f"reply. Resolve a settled thread with {RESOLVE_COMMENT}.",
    registry_id="reply_to_comment",
    annotations=ToolAnnotations(destructive_hint=False, idempotent_hint=False),
    requires=AccessTier.EDIT,
)
class ReplyToCommentTool(Farmhand):
    async def run(self, ctx: FarmhandContext, id: str, text: str) -> dict:
        if not text.strip():
            raise FarmhandError(
                "empty_text",
                "A reply needs text.",
                ids={"id": id},
                help=f"Pass the reply as text= to {REPLY_TO_COMMENT}.",
            )
        comments = ctx.state(DocsCommentsState)
        try:
            thread = comments.reply(id, text, by="agent", name=ctx.principal)
        except CommentsUnreadable as exc:
            raise comments_unreadable(exc) from exc
        except Refusal as exc:
            raise comment_not_found(id) from exc
        return {
            "summary": f"Replied on thread {thread.id} on {thread.path}; every open tab of the page shows it.",
            **_change(thread),
            "help": f"Resolve it with {RESOLVE_COMMENT} id={thread.id!r} once it is settled.",
        }


@farmhand(
    label="Resolve comment",
    description="Resolve a comment thread as the agent; every open tab of its page hides it at once.",
    instructions="Resolve a comment thread as the agent, once what it asks for is done or answered: "
    "it is recorded as resolved by 'agent' and leaves every open studio tab of the page at once, "
    "listed under the tab's resolved threads, where the person can reopen it. Reply first with "
    f"{REPLY_TO_COMMENT} to say what changed. A thread already resolved is left as it is. Take the "
    f"id from {LIST_COMMENTS}.",
    registry_id="resolve_comment",
    annotations=ToolAnnotations(destructive_hint=False, idempotent_hint=True),
    requires=AccessTier.EDIT,
)
class ResolveCommentTool(Farmhand):
    async def run(self, ctx: FarmhandContext, id: str) -> dict:
        comments = ctx.state(DocsCommentsState)
        try:
            thread = comments.thread(id)
            if thread.is_open:
                thread = comments.resolve(id, by="agent", name=ctx.principal)
                summary = (
                    f"Resolved thread {thread.id} on {thread.path}; every open tab of the page hides it."
                )
            else:
                by = f"the {thread.resolved_by}" + (
                    f" ({thread.resolved_name})" if thread.resolved_name else ""
                )
                summary = (
                    f"Thread {thread.id} on {thread.path} was already resolved, by {by} at "
                    f"{thread.resolved_at}; nothing changed."
                )
        except CommentsUnreadable as exc:
            raise comments_unreadable(exc) from exc
        except Refusal as exc:
            raise comment_not_found(id) from exc
        return {
            "summary": summary,
            **_change(thread),
            "help": f"{LIST_COMMENTS} page={thread.path!r} lists the page's open threads left.",
        }


def _list(site: DocsSiteState, comments: DocsCommentsState, page: str | None, status: str) -> Placed:
    threads = [t for t in comments.threads(page) if status == "all" or t.status == status]
    return place_threads(site, comments, threads)


def _get(site: DocsSiteState, comments: DocsCommentsState, thread_id: str) -> Placed | None:
    try:
        thread = comments.thread(thread_id)
    except CommentsUnreadable:
        raise
    except Refusal:
        return None
    return place_threads(site, comments, [thread])


def _list_summary(located: list[Located], placed: Placed, page: str | None, status: str) -> str:
    what = "thread" if status == "all" else f"{status} thread"
    pages = len({found.thread.path for found in located})
    where = f"on {page}" if page is not None else f"on {pages} {_plural(pages, 'page')}"
    counts = [
        f"{sum(1 for found in located if found.found == kind)} {word}"
        for kind, word in (
            ("heading", "moved to their chapter"),
            ("outdated", "outdated"),
            ("unplaced", "unplaced"),
        )
        if any(found.found == kind for found in located)
    ]
    head = f"{len(located)} {_plural(len(located), what)} {where}"
    return head + (f", {', '.join(counts)}." if counts else ".") + placed.note()


def _change(thread: Thread) -> dict[str, Any]:
    return {"id": thread.id, "page": thread.path, "status": thread.status, "comments": len(thread.comments)}


def _lines(start: int, end: int) -> str:
    return f"line {start}" if start == end else f"lines {start}–{end}"


def _plural(count: int, word: str) -> str:
    return word if count == 1 else f"{word}s"
