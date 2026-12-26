"""The agent's Farmhand tools, input to result: what each returns, records and tells the studio.

The tools run against the app's own states, as the studio's Farmhand host runs them, with the
fixture site as the checkout. What they return is S3's decision 1; the lines are placed on the
page as it is now (decision 2); the pages are the page tab's (decision 3).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from haybale_docs_review.docsite.anchors import Anchor
from haybale_docs_review.farmhands.comments import (
    GetCommentTool,
    ListCommentsTool,
    ReplyToCommentTool,
    ResolveCommentTool,
)
from haybale_docs_review.farmhands.pages import ReadPageTool, RevealPageTool
from haybale_docs_review.signals import DocsCommentsChanged, RevealDocsPage
from haybale_docs_review.states.docs_comments_state import DocsCommentsState
from haywire.api.workbench import AccessTier, Farmhand, FarmhandContext, FarmhandError, FarmhandRegistry

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

PAGE = "docs/guide/page.md"
QUOTES = Anchor("block", 10, 12, "> A quote.\n\n> A second quote.", ("The page",))
"""The fixture page's two quotes, one block on lines 10–12."""
SECOND_PART = Anchor("chapter", 18, 36, "## Second part", ("The page", "Second part"))
"""The fixture page's chapter from line 18 to its end, line 36."""
NOTES = Anchor("chapter", 11, 13, "## Notes", ("Fixture home", "Notes"))
"""The fixture home page's first *Notes* chapter, after four lines of front matter."""


@pytest.fixture
def comments(library_system: Any, checkout: Path) -> DocsCommentsState:
    """The app's own comments state, the one the tools reach, on the fixture checkout."""
    return FarmhandContext().state(DocsCommentsState)


def call(tool: type[Farmhand], principal: str | None = None, **arguments: Any) -> dict:
    """Run ``tool`` as the Farmhand host runs it, for a caller with ``principal``."""
    return asyncio.run(tool().run(FarmhandContext(principal=principal), **arguments))


def refused(tool: type[Farmhand], **arguments: Any) -> FarmhandError:
    with pytest.raises(FarmhandError) as caught:
        call(tool, **arguments)
    return caught.value


@contextmanager
def sessions(signal: type, count: int = 2) -> Iterator[list[list[Any]]]:
    """``count`` sessions of the studio, each recording the ``signal``s it receives."""
    from haywire.core.di.context import get_signal_dispatcher
    from haywire.core.signals.peer import SignalPeer

    dispatcher = get_signal_dispatcher()
    seen: list[list[Any]] = [[] for _ in range(count)]
    peers = [SignalPeer(dispatcher) for _ in range(count)]
    for peer, received in zip(peers, seen, strict=True):
        peer.subscribe(signal, received.append)
    try:
        yield seen
    finally:
        for peer in peers:
            dispatcher.unregister(peer)


def add_lines_above(checkout: Path, page: str) -> None:
    file = checkout / page
    file.write_text(
        file.read_text(encoding="utf-8").replace("# The page\n", "# The page\n\nAdded.\n"), "utf-8"
    )


# -- the tools ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("registry_id", "tier"),
    [
        ("list_comments", AccessTier.VIEW),
        ("get_comment", AccessTier.VIEW),
        ("read_page", AccessTier.VIEW),
        ("reveal_page", AccessTier.VIEW),
        ("reply_to_comment", AccessTier.EDIT),
        ("resolve_comment", AccessTier.EDIT),
    ],
)
def test_each_tool_is_registered_named_after_the_library_at_its_tier(
    library_system: Any, registry_id: str, tier: AccessTier
) -> None:
    tool = library_system.injector.get(FarmhandRegistry).get(f"haybale-docs-review:farmhand:{registry_id}")

    assert tool is not None
    assert tool.mcp_name() == f"haybale-docs-review_{registry_id}"
    assert tool.class_identity.requires is tier


# -- list_comments -----------------------------------------------------------


def test_a_pages_open_threads_are_listed_where_they_sit(comments: DocsCommentsState) -> None:
    chapter = comments.start(PAGE, SECOND_PART, "Split it?")
    block = comments.start(PAGE, QUOTES, "Two quotes?")
    comments.resolve(comments.start(PAGE, QUOTES, "Settled").id)
    comments.start("docs/index.md", NOTES, "Two chapters named Notes.")

    result = call(ListCommentsTool, page=PAGE)

    assert result["threads"] == [
        {
            "id": block.id,
            "page": PAGE,
            "lines": [10, 12],
            "found": "quote",
            "status": "open",
            "last_by": "person",
            "quote": "> A quote.…",
        },
        {
            "id": chapter.id,
            "page": PAGE,
            "lines": [18, 36],
            "found": "quote",
            "status": "open",
            "last_by": "person",
            "quote": "## Second part",
        },
    ]
    assert block.id in result["help"]


def test_every_pages_threads_are_listed_by_page_then_line(comments: DocsCommentsState) -> None:
    second = comments.start(PAGE, SECOND_PART, "Split it?")
    home = comments.start("docs/index.md", NOTES, "Two chapters named Notes.")
    first = comments.start(PAGE, QUOTES, "Two quotes?")

    result = call(ListCommentsTool)

    assert [row["id"] for row in result["threads"]] == [first.id, second.id, home.id]


def test_a_thread_moved_by_lines_added_above_reports_its_new_lines_and_keeps_them(
    comments: DocsCommentsState, checkout: Path
) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")
    add_lines_above(checkout, PAGE)

    (row,) = call(ListCommentsTool, page=PAGE)["threads"]

    assert (row["lines"], row["found"]) == ([12, 14], "quote")
    assert DocsCommentsState().thread(thread.id).anchor.start == 12


@pytest.mark.parametrize(
    ("anchor", "lines", "found"),
    [
        (Anchor("block", 20, 22, "| gone |", ("The page", "Second part")), [18, 36], "heading"),
        (Anchor("block", 40, 41, "Gone text", ("Gone heading",)), [40, 41], "outdated"),
    ],
    ids=["text-changed", "heading-gone-too"],
)
def test_a_thread_whose_text_is_gone_sits_at_its_chapter_or_is_outdated(
    comments: DocsCommentsState, anchor: Anchor, lines: list[int], found: str
) -> None:
    comments.start(PAGE, anchor, "?")

    (row,) = call(ListCommentsTool, page=PAGE)["threads"]

    assert (row["lines"], row["found"]) == (lines, found)


def test_a_thread_on_a_page_gone_from_the_checkout_keeps_the_lines_it_had(
    comments: DocsCommentsState,
) -> None:
    thread = comments.start("docs/gone.md", Anchor("block", 3, 4, "Text", ("Gone",)), "Where did it go?")

    result = call(ListCommentsTool)

    assert result["threads"] == [
        {
            "id": thread.id,
            "page": "docs/gone.md",
            "lines": [3, 4],
            "found": "unplaced",
            "status": "open",
            "last_by": "person",
            "quote": "Text",
        }
    ]
    assert "docs/gone.md" in result["summary"]


def test_a_checkout_whose_site_cannot_be_read_lists_its_threads_unplaced(
    comments: DocsCommentsState, checkout: Path
) -> None:
    comments.start(PAGE, QUOTES, "Two quotes?")
    (checkout / "mkdocs.yml").write_text("nav: [unclosed\n", encoding="utf-8")

    (row,) = call(ListCommentsTool)["threads"]

    assert (row["lines"], row["found"]) == ([10, 12], "unplaced")


@pytest.mark.parametrize(
    ("status", "expected"),
    [("open", ["open"]), ("resolved", ["resolved"]), ("all", ["open", "resolved"])],
)
def test_status_chooses_the_open_the_resolved_or_all_threads(
    comments: DocsCommentsState, status: str, expected: list[str]
) -> None:
    comments.start(PAGE, QUOTES, "Two quotes?")
    comments.resolve(comments.start(PAGE, SECOND_PART, "Split it?").id)

    rows = call(ListCommentsTool, status=status)["threads"]

    assert [row["status"] for row in rows] == expected


def test_an_unknown_status_is_refused(comments: DocsCommentsState) -> None:
    assert refused(ListCommentsTool, status="closed").code == "invalid_status"


def test_the_rows_come_a_page_at_a_time(comments: DocsCommentsState) -> None:
    home = comments.start("docs/index.md", NOTES, "?").id
    ids = [comments.start(PAGE, anchor, "?").id for anchor in (QUOTES, SECOND_PART)] + [home]

    first = call(ListCommentsTool, limit=2)
    rest = call(ListCommentsTool, limit=2, offset=2)

    assert [row["id"] for row in first["threads"] + rest["threads"]] == ids
    assert first["summary"] != call(ListCommentsTool)["summary"]


def test_detail_gives_each_row_its_whole_thread(comments: DocsCommentsState) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")
    comments.reply(thread.id, "On purpose.", by="agent")

    (row,) = call(ListCommentsTool, detail=True)["threads"]

    assert (row["kind"], row["headings"], row["quote"]) == ("block", ["The page"], QUOTES.quote)
    assert [(c["by"], c["text"]) for c in row["comments"]] == [
        ("person", "Two quotes?"),
        ("agent", "On purpose."),
    ]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (ListCommentsTool, {}),
        (GetCommentTool, {"id": "5f3a9c1e"}),
        (ReplyToCommentTool, {"id": "5f3a9c1e", "text": "Done."}),
        (ResolveCommentTool, {"id": "5f3a9c1e"}),
    ],
    ids=["list", "get", "reply", "resolve"],
)
def test_an_unreadable_comments_file_is_refused_and_left_as_it_is(
    comments: DocsCommentsState, checkout: Path, tool: type[Farmhand], arguments: dict[str, Any]
) -> None:
    file = checkout / ".haywire" / "docs-review-comments.json"
    file.parent.mkdir(exist_ok=True)
    file.write_text("{not json", encoding="utf-8")

    error = refused(tool, **arguments)

    assert (error.code, error.ids) == ("comments_unreadable", {"file": str(file)})
    assert file.read_text(encoding="utf-8") == "{not json"


# -- get_comment -------------------------------------------------------------


def test_a_thread_is_read_whole(comments: DocsCommentsState) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?", name="owner")
    comments.reply(thread.id, "On purpose.", by="agent")

    result = call(GetCommentTool, id=thread.id)

    read = comments.thread(thread.id)
    assert {key: value for key, value in result.items() if key not in ("summary", "help")} == {
        "id": thread.id,
        "page": PAGE,
        "kind": "block",
        "lines": [10, 12],
        "found": "quote",
        "headings": ["The page"],
        "quote": QUOTES.quote,
        "status": "open",
        "comments": [
            {"by": "person", "name": "owner", "at": read.comments[0].at, "text": "Two quotes?"},
            {"by": "agent", "name": None, "at": read.comments[1].at, "text": "On purpose."},
        ],
        "resolved": None,
    }
    assert "offset=4" in result["help"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (GetCommentTool, {}),
        (ReplyToCommentTool, {"text": "Done."}),
        (ResolveCommentTool, {}),
    ],
    ids=["get", "reply", "resolve"],
)
def test_a_thread_the_file_lacks_is_refused(
    comments: DocsCommentsState, tool: type[Farmhand], arguments: dict[str, Any]
) -> None:
    comments.start(PAGE, QUOTES, "Two quotes?")

    error = refused(tool, id="00000000", **arguments)

    assert (error.code, error.ids) == ("comment_not_found", {"id": "00000000"})


@pytest.mark.parametrize(("length", "cut"), [(40, False), (41, True)])
def test_a_quote_past_forty_lines_is_cut_and_says_its_length(
    comments: DocsCommentsState, length: int, cut: bool
) -> None:
    quote = "\n".join(f"line {n}" for n in range(1, length + 1))
    thread = comments.start(PAGE, Anchor("block", 50, 50 + length, quote, ("Gone",)), "Long")

    result = call(GetCommentTool, id=thread.id)

    assert result["quote"].split("\n") == quote.split("\n")[:40]
    assert result.get("quote_lines") == (length if cut else None)


# -- read_page ---------------------------------------------------------------


def test_the_lines_are_numbered_from_one_with_the_front_matter_as_a_thread_names_them(
    comments: DocsCommentsState, checkout: Path
) -> None:
    result = call(ReadPageTool, page="docs/index.md")

    lines = result["source"].split("\n")
    assert result["total_lines"] == 17
    assert lines[0] == "1\t---"
    assert lines[NOTES.start - 1] == f"{NOTES.start}\t{NOTES.quote}"
    assert "help" not in result


def test_a_window_skips_offset_lines_and_names_the_next(comments: DocsCommentsState) -> None:
    result = call(ReadPageTool, page=PAGE, offset=9, limit=4)

    assert result["source"].split("\n") == [
        "10\t> A quote.",
        "11\t",
        "12\t> A second quote.",
        "13\t",
    ]
    assert (result["total_lines"], "offset=13" in result["help"]) == (36, True)


def test_full_gives_the_rest_of_the_page(comments: DocsCommentsState) -> None:
    result = call(ReadPageTool, page=PAGE, offset=30, limit=2, full=True)

    lines = result["source"].split("\n")
    assert (lines[0], lines[-1], len(lines)) == ("31\t```", "36\t- [ ] open", 6)
    assert "help" not in result


def test_an_offset_past_the_last_line_is_refused(comments: DocsCommentsState) -> None:
    error = refused(ReadPageTool, page=PAGE, offset=36)

    assert (error.code, error.ids["total_lines"]) == ("line_out_of_range", "36")


@pytest.mark.parametrize("tool", [ReadPageTool, RevealPageTool], ids=["read", "reveal"])
@pytest.mark.parametrize(
    "page", ["docs/missing.md", "snippets/example.py", "../outside.md", "/etc/hosts.md"]
)
def test_what_is_no_page_of_the_checkout_is_refused(
    comments: DocsCommentsState, tool: type[Farmhand], page: str
) -> None:
    error = refused(tool, page=page)

    assert (error.code, error.ids) == ("page_not_found", {"page": page})


@pytest.mark.parametrize("tool", [ReadPageTool, RevealPageTool], ids=["read", "reveal"])
def test_a_symlink_is_a_page_only_while_it_leads_inside_the_checkout(
    comments: DocsCommentsState, checkout: Path, tmp_path: Path, tool: type[Farmhand]
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("# Not the checkout's\n", encoding="utf-8")
    (checkout / "docs" / "inside.md").symlink_to(checkout / PAGE)
    (checkout / "docs" / "outside.md").symlink_to(outside)

    call(tool, page="docs/inside.md")
    error = refused(tool, page="docs/outside.md")

    assert error.code == "page_not_found"


# -- reveal_page -------------------------------------------------------------


def test_every_session_is_asked_to_show_the_page_at_the_line(comments: DocsCommentsState) -> None:
    with sessions(RevealDocsPage) as seen:
        call(RevealPageTool, page=PAGE, line=18)

    assert [[(s.binding_id, s.line) for s in received] for received in seen] == [[(PAGE, 18)]] * 2


@pytest.mark.parametrize(("line", "shown"), [(None, True), (1, True), (36, True), (0, False), (37, False)])
def test_a_line_must_be_on_the_page(comments: DocsCommentsState, line: int | None, shown: bool) -> None:
    with sessions(RevealDocsPage, count=1) as seen:
        if shown:
            call(RevealPageTool, page=PAGE, line=line)
        else:
            assert refused(RevealPageTool, page=PAGE, line=line).code == "line_out_of_range"

    assert [s.line for s in seen[0]] == ([line] if shown else [])


# -- reply_to_comment and resolve_comment ------------------------------------


def test_a_reply_is_recorded_as_the_agents_with_its_principal(comments: DocsCommentsState) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")

    result = call(ReplyToCommentTool, principal="claude", id=thread.id, text="  On purpose.  ")

    last = comments.thread(thread.id).comments[-1]
    assert (last.by, last.name, last.text) == ("agent", "claude", "On purpose.")
    assert (result["id"], result["page"], result["status"], result["comments"]) == (
        thread.id,
        PAGE,
        "open",
        2,
    )


def test_a_blank_reply_is_refused_and_nothing_is_written(
    comments: DocsCommentsState, checkout: Path
) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")
    before = (checkout / ".haywire" / "docs-review-comments.json").read_text(encoding="utf-8")

    error = refused(ReplyToCommentTool, id=thread.id, text=" \n ")

    assert error.code == "empty_text"
    assert (checkout / ".haywire" / "docs-review-comments.json").read_text(encoding="utf-8") == before


def test_a_resolve_is_recorded_as_the_agents_with_its_principal(comments: DocsCommentsState) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")

    result = call(ResolveCommentTool, principal="claude", id=thread.id)

    read = comments.thread(thread.id)
    assert (read.status, read.resolved_by, read.resolved_name) == ("resolved", "agent", "claude")
    assert result["status"] == "resolved"


def test_a_thread_already_resolved_stays_as_it_was_resolved(
    comments: DocsCommentsState, checkout: Path
) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")
    comments.resolve(thread.id, name="owner")
    file = checkout / ".haywire" / "docs-review-comments.json"
    before = json.loads(file.read_text(encoding="utf-8"))

    result = call(ResolveCommentTool, id=thread.id)

    assert json.loads(file.read_text(encoding="utf-8")) == before
    assert result["status"] == "resolved"


def test_a_reply_and_a_resolve_tell_every_session_which_page_changed(comments: DocsCommentsState) -> None:
    thread = comments.start(PAGE, QUOTES, "Two quotes?")

    with sessions(DocsCommentsChanged) as seen:
        call(ReplyToCommentTool, id=thread.id, text="Done.")
        call(ResolveCommentTool, id=thread.id)

    assert seen == [[DocsCommentsChanged(path=PAGE)] * 2] * 2
