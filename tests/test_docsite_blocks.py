"""The block map: a page's top-level blocks and their lines in the file.

The expected line ranges are written by hand from the pages they split.
"""

from __future__ import annotations

import pytest

from conftest import SITE
from haybale_docs_review.docsite.blocks import (
    Heading,
    Snippet,
    directive_lines,
    outline,
    splice,
    split_blocks,
)

pytestmark = pytest.mark.unit


def _ranges(text: str) -> list[tuple[int, int]]:
    return [(block.start, block.end) for block in split_blocks(text)]


def test_the_fixture_page_splits_into_its_blocks() -> None:
    text = (SITE / "docs" / "guide" / "page.md").read_text(encoding="utf-8")

    assert _ranges(text) == [
        (1, 1),  # heading
        (3, 5),  # admonition, its body joined
        (7, 8),  # paragraph, the list under it joined
        (10, 12),  # quote, the next quote joined
        (14, 16),  # the fence holding a snippet
        (18, 18),  # heading
        (20, 22),  # table
        (24, 27),  # mermaid
        (29, 31),  # plain fence
        (33, 33),  # images
        (35, 36),  # task list
    ]


@pytest.mark.parametrize(
    ("text", "ranges"),
    [
        ('!!! note "N"\n\n    Body.\n', [(1, 3)]),
        ("!!! note\n    Body.\n\n    code after a blank line\n", [(1, 4)]),
        ("Line\n- item\n", [(1, 2)]),
        ("Line\n\n- item\n", [(1, 1), (3, 3)]),
        ("> one\n\n> two\n", [(1, 3)]),
        ("> one\n\nText\n", [(1, 1), (3, 3)]),
        ("Text\n> one\n\n> two\n", [(1, 4)]),
        ("- item\n\n> one\n", [(1, 1), (3, 3)]),
    ],
    ids=[
        "admonition-body",
        "admonition-code-body",
        "touching",
        "blank-line-between",
        "quote-after-quote",
        "text-after-quote",
        "quote-after-a-quote-joined-to-text",
        "a-list-ends-at-its-last-line",
    ],
)
def test_a_merge_rule_joins_what_python_markdown_reads_as_one_block(
    text: str, ranges: list[tuple[int, int]]
) -> None:
    assert _ranges(text) == ranges


def test_lines_count_the_front_matter() -> None:
    text = "---\nstatus: x\n---\n\n# Title\n\nText.\n"

    assert _ranges(text) == [(5, 5), (7, 7)]


def test_a_block_names_its_snippet_lines() -> None:
    text = '```python\n--8<-- "barn/lib/mod.py:example"\n;--8<-- "escaped.py"\n```\n'

    (block,) = split_blocks(text)

    assert block.snippets == (Snippet(2, '--8<-- "barn/lib/mod.py:example"', "barn/lib/mod.py", "example"),)


def test_only_a_lone_mermaid_fence_is_a_diagram() -> None:
    text = "```mermaid\ngraph LR\n```\n\nText\n```mermaid\ngraph TD\n```\n"

    diagram, joined = split_blocks(text)

    assert diagram.mermaid == "graph LR\n"
    assert joined.mermaid is None


def test_the_outline_holds_the_top_level_headings_with_their_lines() -> None:
    """Lines by hand: front matter on 1–3, a setext heading on 7–8, an attribute list on 10."""
    text = (
        "---\nstatus: x\n---\n\n# Title\n\nSetext\n------\n\n## Rules {#rules}\n\n"
        "> ## In a quote\n\n!!! note\n\n    ## In an admonition\n"
    )

    assert outline(text) == [
        Heading(5, 5, 1, "Title"),
        Heading(7, 8, 2, "Setext"),
        Heading(10, 10, 2, "Rules"),
    ]


# -- directives and splicing (S4) ----------------------------------------------


def test_the_fixture_pages_snippet_line_is_a_directive_line() -> None:
    text = (SITE / "docs" / "guide" / "page.md").read_text(encoding="utf-8")

    assert directive_lines(text) == {15}


def test_the_block_form_is_directive_lines_from_its_opening_to_its_closing_line() -> None:
    text = 'Before.\n\n--8<--\nsnippets/a.md\nsnippets/b.md\n--8<--\n\n;--8<-- "escaped.md"\n'

    assert directive_lines(text) == {3, 4, 5, 6}


def test_a_block_form_left_open_is_its_opening_line_alone() -> None:
    assert directive_lines("--8<--\nnot closed\n") == {1}


def test_a_splice_replaces_only_the_lines_named() -> None:
    text = "# Title\n\nFirst.\n\nSecond\nparagraph.\n\nLast, no newline"

    spliced = splice(text, {(5, 6): "Second, changed.", (3, 3): "First\nin two lines."})

    assert spliced == "# Title\n\nFirst\nin two lines.\n\nSecond, changed.\n\nLast, no newline"


def test_a_splice_of_the_last_line_keeps_its_missing_newline() -> None:
    assert splice("One.\n\nTwo.", {(3, 3): "Two, changed."}) == "One.\n\nTwo, changed."


def test_a_spliced_block_rejoins_the_page_as_it_was_when_unchanged() -> None:
    text = (SITE / "docs" / "guide" / "page.md").read_text(encoding="utf-8")
    edits = {(block.start, block.end): block.source for block in split_blocks(text)}

    assert splice(text, edits) == text
