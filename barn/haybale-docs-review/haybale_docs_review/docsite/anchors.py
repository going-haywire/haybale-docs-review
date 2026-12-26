"""Comment anchors: what a comment points at on a page, and where that is once the page changed.

An anchor holds a line range, a quote and a heading path (design 7 a):

- a **chapter** is a heading's lines down to the next heading of its level or above; its quote
  is the heading's own line, so a change in its body leaves it in place;
- a **block** is one block of the block map; its quote is the block's source;
- a **selection** is text selected inside one block, found in the block's source; its quote is
  the source it matched.

The heading path is the chain of headings above the anchor's first line, the page's title
first. Placing an anchor on the page as it is now looks for its quote, then for its heading
path; an anchor that finds neither is outdated.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Literal

from haybale_docs_review.docsite.blocks import Block, Heading, body_start
from haybale_docs_review.docsite.page import Page

AnchorKind = Literal["chapter", "block", "selection"]
"""What an anchor points at."""

KINDS: tuple[AnchorKind, ...] = ("chapter", "block", "selection")

FoundBy = Literal["quote", "heading"]
"""How a placed anchor was found: by its quote, or, its quote gone, by its heading path."""

_NEWLINE = re.compile("\n")


@dataclass(frozen=True)
class Anchor:
    """Where on a page a comment points.

    Attributes:
        kind: ``chapter``, ``block`` or ``selection``.
        start: Its first line in the file, 1-based, front matter counted.
        end: Its last line, inclusive.
        quote: The source it points at: a chapter's heading line, a block's source, or the
            selected text as the source writes it.
        headings: The headings above ``start``, the page's title first; a chapter's ends
            with its own heading. Empty above the first heading.

    Example::

        anchor = block_anchor(page, page.blocks[3].block)
        place(anchor, page)  # (12, 14, "quote") on the page as it is now
    """

    kind: AnchorKind
    start: int
    end: int
    quote: str
    headings: tuple[str, ...]


def heading_path(page: Page, line: int) -> tuple[str, ...]:
    """Return the headings above ``line`` on ``page``, the outermost first.

    A heading on ``line`` itself is the last of them.
    """
    stack: list[Heading] = []
    for heading in page.outline:
        if heading.start > line:
            break
        while stack and stack[-1].level >= heading.level:
            stack.pop()
        stack.append(heading)
    return tuple(heading.text for heading in stack)


def chapter_of(page: Page, line: int) -> Heading | None:
    """Return the heading of the innermost chapter that holds ``line``, or ``None`` above the first."""
    found = None
    for heading in page.outline:
        if heading.start > line:
            break
        found = heading
    return found


def chapter_end(page: Page, heading: Heading) -> int:
    """Return the last line of ``heading``'s chapter that is not blank.

    The chapter runs to the line before the next heading of its level or above, or to the
    end of the page.
    """
    lines = page.text.splitlines()
    end = len(lines)
    for later in page.outline:
        if later.start > heading.start and later.level <= heading.level:
            end = later.start - 1
            break
    while end > heading.end and not lines[end - 1].strip():
        end -= 1
    return end


def chapter_anchor(page: Page, heading: Heading) -> Anchor:
    """Return the anchor of ``heading``'s chapter."""
    quote = "\n".join(page.text.splitlines()[heading.start - 1 : heading.end])
    return Anchor(
        "chapter", heading.start, chapter_end(page, heading), quote, heading_path(page, heading.start)
    )


def block_anchor(page: Page, block: Block) -> Anchor:
    """Return the anchor of ``block``, a block of ``page``."""
    return Anchor("block", block.start, block.end, block.source, heading_path(page, block.start))


def selection_anchor(page: Page, block: Block, selected: str) -> Anchor | None:
    """Return the anchor of text selected inside ``block``, or ``None`` when its source lacks it.

    The page shows rendered text, which differs from the source where markup sits (``**``,
    a link) and where a line wraps. Each run of white space in ``selected`` matches any run of
    white space; the rest must be in the source as it is. The first match is the quote.

    Args:
        page: The page the block is on.
        block: The block the text was selected in.
        selected: The text as the browser gives it.

    Returns:
        A ``selection`` anchor on the lines the match spans; ``None`` when ``selected`` is
        blank or not found, so markup inside the selection leaves the whole block to anchor to.
    """
    words = selected.split()
    if not words:
        return None
    match = re.search(r"\s+".join(re.escape(word) for word in words), block.source)
    if match is None:
        return None
    start = block.start + block.source.count("\n", 0, match.start())
    end = block.start + block.source.count("\n", 0, match.end())
    return Anchor("selection", start, end, match.group(0), heading_path(page, start))


def place(anchor: Anchor, page: Page) -> tuple[int, int, FoundBy] | None:
    """Return where ``anchor`` is on ``page`` as the page is now, or ``None`` when it is outdated.

    1. By its quote: of every place the quote occurs in the page's body (a chapter's only
       where it is a whole heading line), the one on the anchor's heading path nearest its
       first line; with none on that path, the nearest.
    2. By its heading path, when the quote is gone: the chapter of the heading that has it.

    Returns:
        The first and last line now, and how they were found; ``None`` when neither the quote
        nor the heading path is on the page.
    """
    found = _by_quote(anchor, page)
    if found is not None:
        return (*found, "quote")
    for heading in page.outline:
        if anchor.headings and heading_path(page, heading.start) == anchor.headings:
            return heading.start, chapter_end(page, heading), "heading"
    return None


def _by_quote(anchor: Anchor, page: Page) -> tuple[int, int] | None:
    text, quote = page.text, anchor.quote
    if not quote:
        return None
    starts = _line_starts(text)
    offset = body_start(text)
    body = starts[offset] if offset < len(starts) else len(text)
    heads = {heading.start: heading for heading in page.outline}
    places: list[tuple[int, int]] = []
    at = text.find(quote, body)
    while at != -1:
        first = bisect_right(starts, at)
        last = bisect_right(starts, at + len(quote) - 1)
        if anchor.kind != "chapter":
            places.append((first, last))
        elif at == starts[first - 1] and _ends_line(text, at + len(quote)) and first in heads:
            places.append((first, chapter_end(page, heads[first])))
        at = text.find(quote, at + 1)
    if not places:
        return None
    on_path = [found for found in places if heading_path(page, found[0]) == anchor.headings]
    return min(on_path or places, key=lambda found: (abs(found[0] - anchor.start), found[0]))


def _line_starts(text: str) -> list[int]:
    """Return the offset each line of ``text`` starts at: line ``n`` starts at ``[n - 1]``."""
    return [0, *(newline.end() for newline in _NEWLINE.finditer(text))]


def _ends_line(text: str, at: int) -> bool:
    return at == len(text) or text[at] == "\n"
