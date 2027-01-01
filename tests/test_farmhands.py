"""The agent's Farmhand tools, input to result: what each returns, records and tells the studio.

The tools run against the app's own states, as the studio's Farmhand host runs them, with the
fixture site as the checkout. What they return is S3's decision 1; the lines are placed on the
page as it is now (decision 2); the pages are the page tab's (decision 3).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from collections.abc import Iterator
from typing import Any

import pytest

from conftest import GENERATED, sessions
from haybale_docs_review.docsite.anchors import Anchor
from haybale_docs_review.farmhands.comments import (
    GetCommentTool,
    ListCommentsTool,
    ReplyToCommentTool,
    ResolveCommentTool,
)
from haybale_docs_review.farmhands.pages import EditPageTool, ReadPageTool, RevealPageTool
from haybale_docs_review.signals import DocsCommentsChanged, DocsPageChanged, RevealDocsPage
from haybale_docs_review.states.docs_comments_state import DocsCommentsState
from haybale_docs_review.states.docs_site_state import DocsSiteState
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
        ("edit_page", AccessTier.EDIT),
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


# -- edit_page (9 b) -----------------------------------------------------------

QUOTES_TEXT = "> A quote.\n\n> A second quote."


@pytest.fixture
def site(library_system: Any, checkout: Path) -> Iterator[DocsSiteState]:
    """The app's own site state, the one the tools reach, on the fixture checkout."""
    state = FarmhandContext().state(DocsSiteState)
    yield state
    state.release("s1", PAGE)


def test_edit_page_writes_the_page_and_reports_the_lines(site: DocsSiteState, checkout: Path) -> None:
    """S4, decision 5: the lines the new text takes, in the page as it is now."""
    before = (checkout / PAGE).read_text(encoding="utf-8")

    result = call(EditPageTool, page=PAGE, old_text=QUOTES_TEXT, new_text="> One quote\n> in two lines.")

    assert (checkout / PAGE).read_text(encoding="utf-8") == before.replace(
        QUOTES_TEXT, "> One quote\n> in two lines."
    )
    assert result == {
        "summary": f"{PAGE}: replaced lines 10–12 (3 lines) with 2 lines.",
        "page": PAGE,
        "lines": [10, 11],
        "total_lines": 35,
        "help": f"Run haybale-docs-review_read_page page={PAGE!r} offset=4 limit=12 to read it back, or "
        f"haybale-docs-review_reveal_page page={PAGE!r} line=10 to show the person; say what you changed "
        "with haybale-docs-review_reply_to_comment.",
    }


def test_edit_page_replaces_text_within_a_line(site: DocsSiteState, checkout: Path) -> None:
    result = call(EditPageTool, page=PAGE, old_text="second quote", new_text="second, longer quote")

    assert "> A second, longer quote." in (checkout / PAGE).read_text(encoding="utf-8")
    assert result["lines"] == [12, 12]
    assert result["summary"] == f"{PAGE}: replaced line 12 (1 line) with 1 line."


def test_edit_page_with_an_empty_new_text_removes_the_old(site: DocsSiteState, checkout: Path) -> None:
    result = call(EditPageTool, page=PAGE, old_text="> A second quote.\n\n", new_text="")

    assert "second quote" not in (checkout / PAGE).read_text(encoding="utf-8")
    assert result["lines"] == [12, 12]
    assert result["summary"] == f"{PAGE}: replaced lines 12–13 (2 lines) with 0 lines."


def test_edit_page_tells_every_session(site: DocsSiteState) -> None:
    """Design 18.2 a: every open tab of the page takes the new text."""
    with sessions(DocsPageChanged) as seen:
        call(EditPageTool, page=PAGE, old_text="A quote.", new_text="A changed quote.")

    assert seen == [[DocsPageChanged(path=PAGE)], [DocsPageChanged(path=PAGE)]]


def edit_refused(checkout: Path, page: str, old_text: str, new_text: str = "Changed.") -> FarmhandError:
    """Run ``edit_page``, expecting it refused, and check it wrote nothing."""
    files = {
        file: file.read_bytes()
        for file in checkout.rglob("*")
        if file.is_file() and ".git" not in file.parts
    }
    error = refused(EditPageTool, page=page, old_text=old_text, new_text=new_text)
    assert {file: file.read_bytes() for file in files} == files
    assert error.ids["page"] == page
    return error


@pytest.mark.parametrize("page", ["docs/nope.md", "mkdocs.yml", "snippets/example.py", "../outside.md"])
def test_edit_page_refuses_what_is_no_page(site: DocsSiteState, checkout: Path, page: str) -> None:
    assert edit_refused(checkout, page, "anything").code == "page_not_found"


def test_edit_page_refuses_a_page_outside_docs_dir(site: DocsSiteState, checkout: Path) -> None:
    (checkout / "notes").mkdir()
    (checkout / "notes" / "extra.md").write_text("# Notes\n\nA line.\n", encoding="utf-8")

    error = edit_refused(checkout, "notes/extra.md", "A line.")

    assert error.code == "outside_docs"
    assert "docs folder, docs" in error.message


def test_edit_page_refuses_a_symlink_under_docs_dir_that_leads_out_of_it(
    site: DocsSiteState, checkout: Path
) -> None:
    (checkout / "notes").mkdir()
    (checkout / "notes" / "extra.md").write_text("# Notes\n\nA line.\n", encoding="utf-8")
    (checkout / "docs" / "linked.md").symlink_to(checkout / "notes" / "extra.md")

    assert edit_refused(checkout, "docs/linked.md", "A line.").code == "outside_docs"


def test_edit_page_refuses_a_page_in_a_hidden_folder(site: DocsSiteState, checkout: Path) -> None:
    (checkout / "docs" / ".drafts").mkdir()
    (checkout / "docs" / ".drafts" / "draft.md").write_text("# Draft\n\nA line.\n", encoding="utf-8")

    error = edit_refused(checkout, "docs/.drafts/draft.md", "A line.")

    assert error.code == "outside_docs"
    assert "hidden folder, .drafts" in error.message


def test_edit_page_refuses_a_checkout_without_a_site(site: DocsSiteState, checkout: Path) -> None:
    (checkout / "mkdocs.yml").unlink()

    assert edit_refused(checkout, PAGE, "A quote.").code == "outside_docs"


def test_edit_page_refuses_a_generated_page(site: DocsSiteState, repo: Path) -> None:
    """Design 5 a; decision 3: git ignores it."""
    assert edit_refused(repo, GENERATED, "Made by a script.").code == "page_generated"


def test_edit_page_refuses_a_page_with_unsaved_changes_in_a_tab(site: DocsSiteState, checkout: Path) -> None:
    """Design 9.2 a."""
    site.hold("s1", PAGE)

    error = edit_refused(checkout, PAGE, "A quote.")

    assert error.code == "unsaved_changes"
    assert "save or discard" in error.help


@pytest.mark.parametrize(
    ("old_text", "new_text", "line"),
    [
        ('--8<-- "snippets/example.py:part"', '--8<-- "snippets/other.py"', 15),
        ("```python\n--8<--", "```python\n;--8<--", 15),
        ("A paragraph line", '--8<-- "snippets/example.py"\nA paragraph line', 7),
        ("```python\n", "```python ", 15),
    ],
    ids=["on-the-line", "across-it", "in-new-text", "joining-it-to-the-line-before"],
)
def test_edit_page_refuses_to_touch_a_snippet_line(
    site: DocsSiteState, checkout: Path, old_text: str, new_text: str, line: int
) -> None:
    """Design 9.3 a: a ``--8<--`` line is never written, nor made."""
    error = edit_refused(checkout, PAGE, old_text, new_text)

    assert error.code == "snippet_line"
    assert error.ids["line"] == str(line)


def test_edit_page_refuses_the_block_forms_list_of_files(site: DocsSiteState, checkout: Path) -> None:
    file = checkout / "docs" / "guide" / "index.md"
    file.write_text("# Guide\n\n--8<--\nsnippets/example.py\n--8<--\n", encoding="utf-8")

    error = edit_refused(checkout, "docs/guide/index.md", "snippets/example.py", "snippets/other.py")

    assert (error.code, error.ids["line"]) == ("snippet_line", "4")


@pytest.mark.parametrize(
    ("old_text", "new_text", "code"),
    [
        ("", "Something.", "empty_text"),
        ("Not on the page.", "Something.", "old_text_not_found"),
        ("A quote.", "A quote.", "no_change"),
    ],
)
def test_edit_page_refuses_an_old_text_it_cannot_use(
    site: DocsSiteState, checkout: Path, old_text: str, new_text: str, code: str
) -> None:
    assert edit_refused(checkout, PAGE, old_text, new_text).code == code


def test_edit_page_refuses_an_old_text_found_more_than_once(site: DocsSiteState, checkout: Path) -> None:
    error = edit_refused(checkout, PAGE, "> A ")

    assert (error.code, error.ids["count"]) == ("old_text_not_unique", "2")


def test_overlapping_occurrences_count_as_more_than_once(site: DocsSiteState, checkout: Path) -> None:
    (checkout / "docs" / "guide" / "index.md").write_text("# Guide\n\naaa\n", encoding="utf-8")

    error = edit_refused(checkout, "docs/guide/index.md", "aa")

    assert (error.code, error.ids["count"]) == ("old_text_not_unique", "2")
