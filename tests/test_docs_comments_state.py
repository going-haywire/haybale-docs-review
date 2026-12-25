"""DocsCommentsState: the threads, kept in the checkout's comments file, and what each change does.

The file's place and shape are S2's decisions 1 and 2; a moved thread keeps its new lines
(decision 4).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from haybale_docs_review.docsite.anchors import Anchor
from haybale_docs_review.signals import DocsCommentsChanged
from haybale_docs_review.states.docs_comments_state import (
    Comment,
    CommentsUnreadable,
    DocsCommentsState,
    Thread,
)
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api import Refusal

pytestmark = pytest.mark.unit

FROZEN = Path(__file__).parent / "fixtures" / "comments-v1.json"
"""A version 1 file as S2 wrote it, kept as written: a later library must still read it."""

PAGE = "docs/guide/page.md"
ANCHOR = Anchor("block", 7, 8, "A paragraph line\n- with a list right under it", ("The page",))
"""The fixture page's paragraph with the list joined under it, lines 7–8."""


def comments_file(checkout: Path) -> Path:
    return checkout / ".haywire" / "docs-review-comments.json"


def test_a_thread_its_reply_and_its_resolution_outlive_a_restart(checkout: Path) -> None:
    state = DocsCommentsState()
    thread = state.start(PAGE, ANCHOR, "  Too short?  ", name="owner")
    state.reply(thread.id, "Longer now.", by="agent")
    state.resolve(thread.id)

    (read,) = DocsCommentsState().threads()

    assert (read.id, read.path, read.anchor, read.status) == (thread.id, PAGE, ANCHOR, "resolved")
    assert [(c.by, c.name, c.text) for c in read.comments] == [
        ("person", "owner", "Too short?"),
        ("agent", None, "Longer now."),
    ]
    assert read.resolved_by == "person"


def test_the_threads_are_kept_in_the_checkouts_haywire_folder(checkout: Path) -> None:
    thread = DocsCommentsState().start(PAGE, ANCHOR, "A comment")

    data = json.loads(comments_file(checkout).read_text(encoding="utf-8"))

    assert data["version"] == 1
    assert [(t["id"], t["path"], t["anchor"]["start"]) for t in data["threads"]] == [(thread.id, PAGE, 7)]


def test_a_version_1_file_reads(checkout: Path) -> None:
    comments_file(checkout).parent.mkdir(exist_ok=True)
    shutil.copy(FROZEN, comments_file(checkout))

    resolved, open_ = DocsCommentsState().threads()

    assert resolved == Thread(
        id="5f3a9c1e",
        path=PAGE,
        anchor=Anchor("selection", 12, 12, "A second quote", ("The page",)),
        comments=(
            Comment("person", None, "2026-12-25T14:03:11+00:00", "Why a second one?"),
            Comment("agent", "agent", "2026-12-25T14:05:40+00:00", "It shows the merge rule."),
        ),
        status="resolved",
        resolved_by="person",
        resolved_name="owner",
        resolved_at="2026-12-25T14:06:02+00:00",
    )
    assert (open_.id, open_.anchor.kind, open_.is_open) == ("0b7d2e44", "chapter", True)


def test_a_file_changed_on_disk_is_read_again(checkout: Path) -> None:
    state = DocsCommentsState()
    assert state.threads() == []

    comments_file(checkout).parent.mkdir(exist_ok=True)
    shutil.copy(FROZEN, comments_file(checkout))

    assert [thread.id for thread in state.threads()] == ["5f3a9c1e", "0b7d2e44"]


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        '{"version": 2, "threads": []}',
        '{"version": 1, "threads": [{"id": "1", "path": "docs/index.md"}]}',
    ],
    ids=["not-json", "a-newer-version", "a-thread-without-its-anchor"],
)
def test_an_unreadable_file_is_reported_and_left_as_it_is(checkout: Path, content: str) -> None:
    file = comments_file(checkout)
    file.parent.mkdir(exist_ok=True)
    file.write_text(content, encoding="utf-8")
    state = DocsCommentsState()

    with pytest.raises(CommentsUnreadable) as raised:
        state.threads()
    with pytest.raises(CommentsUnreadable):
        state.start(PAGE, ANCHOR, "A comment")

    assert raised.value.file == file
    assert file.read_text(encoding="utf-8") == content


def test_a_reopened_thread_is_open_and_no_longer_resolved(checkout: Path) -> None:
    state = DocsCommentsState()
    thread = state.start(PAGE, ANCHOR, "A comment")
    state.resolve(thread.id)

    state.reopen(thread.id)

    (read,) = DocsCommentsState().threads()
    assert (read.status, read.resolved_by, read.resolved_at) == ("open", None, None)


def test_clearing_removes_the_resolved_threads_of_that_page_only(checkout: Path) -> None:
    state = DocsCommentsState()
    gone = state.start(PAGE, ANCHOR, "Resolved here")
    kept_open = state.start(PAGE, ANCHOR, "Open here")
    elsewhere = state.start("docs/index.md", ANCHOR, "Resolved elsewhere")
    state.resolve(gone.id)
    state.resolve(elsewhere.id)

    assert state.clear_resolved(PAGE) == 1

    assert [thread.id for thread in DocsCommentsState().threads()] == [kept_open.id, elsewhere.id]


def test_a_blank_comment_is_refused_and_nothing_is_written(checkout: Path) -> None:
    with pytest.raises(Refusal):
        DocsCommentsState().start(PAGE, ANCHOR, " \n ")

    assert not comments_file(checkout).exists()


def test_a_thread_no_one_has_is_refused(checkout: Path) -> None:
    state = DocsCommentsState()
    state.start(PAGE, ANCHOR, "A comment")

    with pytest.raises(Refusal, match="nope"):
        state.reply("nope", "An answer")


def test_a_thread_found_by_its_quote_at_other_lines_keeps_them_in_the_file(checkout: Path) -> None:
    state = DocsCommentsState()
    thread = state.start(PAGE, ANCHOR, "A comment")
    file = checkout / PAGE
    file.write_text(
        file.read_text(encoding="utf-8").replace("# The page\n", "# The page\n\nAdded.\n"), "utf-8"
    )
    page = DocsSiteState().page(PAGE)
    assert page is not None

    (placement,) = state.placements(page)

    assert (placement.start, placement.end, placement.by) == (9, 10, "quote")
    (read,) = DocsCommentsState().threads()
    assert (read.id, read.anchor.start, read.anchor.end) == (thread.id, 9, 10)


def test_a_page_no_longer_as_on_disk_moves_nothing_in_the_file(checkout: Path) -> None:
    """The tab shows the page as it drew it; its lines are not the file's any more."""
    state = DocsCommentsState()
    state.start(PAGE, ANCHOR, "A comment")
    file = checkout / PAGE
    file.write_text(
        file.read_text(encoding="utf-8").replace("# The page\n", "# The page\n\nAdded.\n"), "utf-8"
    )
    page = DocsSiteState().page(PAGE)
    assert page is not None
    file.write_text(file.read_text(encoding="utf-8") + "\nLater.\n", "utf-8")

    state.placements(page)

    (read,) = DocsCommentsState().threads()
    assert (read.anchor.start, read.anchor.end) == (7, 8)


def test_an_outdated_thread_is_placed_at_the_lines_it_had(checkout: Path) -> None:
    state = DocsCommentsState()
    state.start(PAGE, Anchor("block", 30, 31, "Text that is gone", ("A heading that is gone",)), "Old")
    page = DocsSiteState().page(PAGE)
    assert page is not None

    (placement,) = state.placements(page)

    assert (placement.outdated, placement.start, placement.end) == (True, 30, 31)


@pytest.fixture
def shared(library_system: Any, checkout: Path) -> Iterator[DocsCommentsState]:
    """The app's own comments state, as the studio's sessions share it."""
    from haywire.core.state import LibraryStateContainer
    from haywire.core.state.data_namespace import AppDataNamespace

    container = library_system.injector.get(LibraryStateContainer)
    yield AppDataNamespace(container)[DocsCommentsState]


@pytest.mark.integration
def test_a_change_tells_every_session_which_page_changed(shared: DocsCommentsState) -> None:
    from haywire.core.di.context import get_signal_dispatcher
    from haywire.core.signals.peer import SignalPeer

    dispatcher = get_signal_dispatcher()
    seen: dict[str, list[DocsCommentsChanged]] = {"one": [], "two": []}
    peers = [SignalPeer(dispatcher), SignalPeer(dispatcher)]
    for peer, name in zip(peers, seen, strict=True):
        peer.subscribe(DocsCommentsChanged, seen[name].append)
    try:
        thread = shared.start(PAGE, ANCHOR, "A comment")
        shared.resolve(thread.id)
    finally:
        for peer in peers:
            dispatcher.unregister(peer)

    assert seen["one"] == seen["two"] == [DocsCommentsChanged(path=PAGE)] * 2
