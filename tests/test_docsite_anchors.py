"""Comment anchors: made from a chapter, a block or a selection, and placed again once the page changed.

The pages are written here; every expected line is counted by hand from them (design 7 a).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from haybale_docs_review.docsite.anchors import (
    Anchor,
    block_anchor,
    chapter_anchor,
    chapter_of,
    heading_path,
    place,
    selection_anchor,
)
from haybale_docs_review.docsite.blocks import Block
from haybale_docs_review.docsite.page import Page
from haybale_docs_review.states.docs_site_state import DocsSiteState

pytestmark = pytest.mark.unit

PAGE = """---
title: Comments
---

# Comments

An intro paragraph.

## First

A paragraph that wraps
onto a second line, with **bold** words.

See below.

### Inner

Inner text.

## Second

See below.

Last words.
"""
"""Front matter on lines 1–3; ``# Comments`` on 5, ``## First`` on 9, ``### Inner`` on 16,
``## Second`` on 20; ``See below.`` on 14 and on 22; the last line is 24."""

FIRST = ("Comments", "First")


def page_of(checkout: Path, text: str) -> Page:
    """The page ``text`` as the docs review reads it, from a file of the checkout."""
    (checkout / "docs" / "comments.md").write_text(text, encoding="utf-8")
    page = DocsSiteState().page("docs/comments.md")
    assert page is not None
    return page


def block_at(page: Page, line: int) -> Block:
    rendered = page.block_at(line)
    assert rendered is not None
    return rendered.block


@pytest.fixture
def page(checkout: Path) -> Page:
    return page_of(checkout, PAGE)


@pytest.mark.parametrize(
    ("heading_line", "lines"),
    [(9, (9, 18)), (16, (16, 18)), (20, (20, 24)), (5, (5, 24))],
    ids=["to-the-next-of-its-level", "to-the-next-above-it", "to-the-end", "the-title-holds-the-page"],
)
def test_a_chapter_runs_to_the_next_heading_of_its_level_or_above(
    page: Page, heading_line: int, lines: tuple[int, int]
) -> None:
    heading = chapter_of(page, heading_line)
    assert heading is not None

    anchor = chapter_anchor(page, heading)

    assert (anchor.kind, anchor.start, anchor.end) == ("chapter", *lines)


def test_a_chapter_quotes_its_heading_line_and_ends_its_path_with_it(page: Page) -> None:
    heading = chapter_of(page, 18)
    assert heading is not None

    assert chapter_anchor(page, heading) == Anchor("chapter", 16, 18, "### Inner", (*FIRST, "Inner"))


@pytest.mark.parametrize(
    ("line", "path"),
    [(4, ()), (7, ("Comments",)), (9, FIRST), (18, (*FIRST, "Inner")), (22, ("Comments", "Second"))],
    ids=["above-the-title", "under-the-title", "on-a-heading", "nested", "a-sibling-closes-the-inner"],
)
def test_the_heading_path_runs_from_the_title_down(page: Page, line: int, path: tuple[str, ...]) -> None:
    assert heading_path(page, line) == path


def test_a_block_quotes_its_source(page: Page) -> None:
    assert block_anchor(page, block_at(page, 11)) == Anchor(
        "block", 11, 12, "A paragraph that wraps\nonto a second line, with **bold** words.", FIRST
    )


def test_a_selection_on_one_line_quotes_it(page: Page) -> None:
    assert selection_anchor(page, block_at(page, 18), "Inner text") == Anchor(
        "selection", 18, 18, "Inner text", (*FIRST, "Inner")
    )


def test_a_selection_across_a_wrapped_line_quotes_the_source_as_written(page: Page) -> None:
    """The browser gives a wrapped line's break as a space."""
    assert selection_anchor(page, block_at(page, 11), "wraps onto a second") == Anchor(
        "selection", 11, 12, "wraps\nonto a second", FIRST
    )


@pytest.mark.parametrize("selected", ["with bold words", "  \n "], ids=["across-markup", "blank"])
def test_a_selection_the_source_lacks_anchors_nothing(page: Page, selected: str) -> None:
    """The caller then anchors to the whole block (7 a)."""
    assert selection_anchor(page, block_at(page, 11), selected) is None


def test_an_anchor_stays_where_it_was_on_an_unchanged_page(page: Page) -> None:
    assert place(block_anchor(page, block_at(page, 11)), page) == (11, 12, "quote")


def test_an_anchor_follows_its_quote_when_lines_are_added_above(checkout: Path, page: Page) -> None:
    anchor = block_anchor(page, block_at(page, 11))

    moved = page_of(checkout, PAGE.replace("An intro paragraph.\n", "An intro paragraph.\n\nOne more.\n"))

    assert place(anchor, moved) == (13, 14, "quote")


def test_of_two_places_of_its_quote_an_anchor_takes_the_one_on_its_heading_path(
    checkout: Path, page: Page
) -> None:
    """Seven lines added in *First* put its ``See below.`` on 21, nearer 22 than *Second*'s on 29."""
    anchor = block_anchor(page, block_at(page, 22))

    moved = page_of(
        checkout, PAGE.replace("words.\n\nSee below.", "words.\n\n" + "x\n" * 6 + "\nSee below.")
    )

    assert place(anchor, moved) == (29, 29, "quote")


@pytest.mark.parametrize(("start", "found"), [(15, 14), (21, 22)], ids=["the-first", "the-second"])
def test_with_neither_place_on_its_heading_path_an_anchor_takes_the_nearer(
    page: Page, start: int, found: int
) -> None:
    anchor = Anchor("block", start, start, "See below.", ("Comments", "Gone"))

    assert place(anchor, page) == (found, found, "quote")


def test_a_chapter_follows_its_heading_when_its_body_changes(checkout: Path, page: Page) -> None:
    heading = chapter_of(page, 9)
    assert heading is not None
    anchor = chapter_anchor(page, heading)

    changed = page_of(checkout, PAGE.replace("Inner text.\n", "Inner text, longer.\n\nMore.\n"))

    assert place(anchor, changed) == (9, 20, "quote")


def test_an_anchor_whose_quote_is_gone_sits_at_its_heading(checkout: Path, page: Page) -> None:
    anchor = block_anchor(page, block_at(page, 11))

    changed = page_of(checkout, PAGE.replace("**bold** words", "other words"))

    assert place(anchor, changed) == (9, 18, "heading")


def test_an_anchor_whose_quote_and_heading_are_gone_is_outdated(checkout: Path, page: Page) -> None:
    anchor = block_anchor(page, block_at(page, 11))

    changed = page_of(
        checkout, PAGE.replace("**bold** words", "other words").replace("## First", "## Renamed")
    )

    assert place(anchor, changed) is None


def test_a_chapter_is_found_only_by_its_whole_heading_line(checkout: Path, page: Page) -> None:
    """``## Second`` starts ``## Second thoughts``, which is another heading."""
    heading = chapter_of(page, 20)
    assert heading is not None
    anchor = chapter_anchor(page, heading)

    changed = page_of(checkout, PAGE.replace("## Second", "## Second thoughts"))

    assert place(anchor, changed) is None


def test_a_quote_in_the_front_matter_is_not_found(page: Page) -> None:
    assert place(Anchor("block", 2, 2, "title: Comments", ()), page) is None
