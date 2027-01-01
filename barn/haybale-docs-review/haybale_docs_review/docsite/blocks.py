"""The block map: a page split into top-level blocks, each with its source lines.

markdown-it-py (CommonMark plus tables) finds the blocks and their line ranges. Three
merges adapt them to the site's dialect, Python-Markdown, so that each block rendered alone
gives the HTML the whole page gives for those lines (design 4 a, its spike):

- an admonition's indented body after a blank line reads as an indented code block in
  CommonMark, so it joins the admonition;
- a block that starts on the line right after the previous one, with no blank line between
  (a list or a fence under a paragraph line), is one block for Python-Markdown, which needs
  the blank line to start a new one;
- a quote after a quote joins it: Python-Markdown keeps ``>`` blocks separated by a blank
  line in one ``<blockquote>``; "after" means after the last element the block holds.

A block's lines end at its last line that is not blank.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from markdown_it import MarkdownIt

FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.S)
_ADMONITION = re.compile(r"^\s*(!!!|\?\?\?\+?) ")
_SNIPPET = re.compile(r"""^\s*-+8<-+\s+(["'])(?P<target>[^"']+)\1\s*$""")
"""A one-line ``--8<-- "file:section"`` of ``pymdownx.snippets``; ``;--8<--`` is escaped."""
_SNIPPET_MARK = re.compile(r"^\s*-+8<-+\s*$")
"""The bare ``--8<--`` line that opens and closes the block form, the files it embeds between."""
_ATTR_LIST = re.compile(r"\s*\{[^}]*\}\s*$")
"""An ``attr_list`` at the end of a heading (``## Rules {#rules}``), which the page does not show."""


@dataclass(frozen=True)
class Snippet:
    """A ``--8<--`` line in a block.

    Attributes:
        line: Its 1-based line in the file.
        directive: The line as written, without its indent.
        file: The embedded file as the line names it (``barn/…/__init__.py``).
        section: What follows the file's ``:``, a section name or lines; empty for none.
    """

    line: int
    directive: str
    file: str
    section: str


@dataclass(frozen=True)
class Block:
    """One top-level block of a page.

    Attributes:
        start: Its first line in the file, 1-based, front matter counted.
        end: Its last line in the file, 1-based, inclusive.
        source: Its lines, joined.
        snippets: Its ``--8<--`` lines.
        mermaid: The diagram's text when the block is one ``mermaid`` fence; else ``None``.
    """

    start: int
    end: int
    source: str
    snippets: tuple[Snippet, ...] = ()
    mermaid: str | None = None


@dataclass(frozen=True)
class Heading:
    """A heading at the top level of a page, where the block map finds its blocks.

    Attributes:
        start: Its first line in the file, 1-based, front matter counted.
        end: Its last line: ``start``, or the underline of a setext heading.
        level: 1 for ``#``, 2 for ``##``, and so on.
        text: Its text as written, without the ``#`` marks and an attribute list.
    """

    start: int
    end: int
    level: int
    text: str


def body_start(text: str) -> int:
    """Return how many lines of ``text`` its front matter takes, 0 for none."""
    front = FRONT_MATTER.match(text)
    return text[: front.end()].count("\n") if front else 0


def outline(text: str) -> list[Heading]:
    """Return the headings at the top level of a page's ``text``, in order.

    A heading inside a quote, a list or an admonition is not one of them: it starts no
    chapter of the page.

    Args:
        text: The whole file, front matter included; front matter holds no heading.
    """
    offset = body_start(text)
    body = "\n".join(text.splitlines()[offset:])
    tokens = MarkdownIt("commonmark").enable("table").parse(body)
    headings = []
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.level != 0 or token.map is None:
            continue
        start, end = token.map
        title = _ATTR_LIST.sub("", tokens[index + 1].content).strip()
        headings.append(Heading(offset + start + 1, offset + end, int(token.tag[1:]), title))
    return headings


def split_blocks(text: str) -> list[Block]:
    """Return the top-level blocks of a page's ``text``, in order.

    Args:
        text: The whole file, front matter included; front matter is not a block.
    """
    offset = body_start(text)
    lines = text.splitlines()[offset:]
    body = "\n".join(lines)
    ranges: list[tuple[int, int]] = []
    kinds: list[str] = []
    fences: list[tuple[str, str] | None] = []
    parser = MarkdownIt("commonmark").enable("table")
    for token in parser.parse(body):
        if token.level != 0 or token.map is None or token.nesting == -1:
            continue
        start, end = token.map
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1  # a list's range runs on over the blank lines after it
        if ranges:
            prev_start, prev_end = ranges[-1]
            admonition_body = token.type == "code_block" and _ADMONITION.match(lines[prev_start])
            touching = start == prev_end
            quote_after_quote = token.type == kinds[-1] == "blockquote_open"
            if admonition_body or touching or quote_after_quote:
                ranges[-1] = (prev_start, end)
                kinds[-1] = token.type
                fences[-1] = None
                continue
        ranges.append((start, end))
        kinds.append(token.type)
        fences.append((token.info.strip(), token.content) if token.type == "fence" else None)

    blocks = []
    for (start, end), fence in zip(ranges, fences, strict=True):
        first = offset + start + 1
        chunk = lines[start:end]
        blocks.append(
            Block(
                start=first,
                end=offset + end,
                source="\n".join(chunk),
                snippets=_snippets(chunk, first),
                mermaid=fence[1] if fence is not None and fence[0] == "mermaid" else None,
            )
        )
    return blocks


def _snippets(chunk: list[str], first: int) -> tuple[Snippet, ...]:
    found = []
    for number, line in enumerate(chunk, start=first):
        match = _SNIPPET.match(line)
        if match is None:
            continue
        file, _, section = match.group("target").partition(":")
        found.append(Snippet(number, line.strip(), file, section))
    return tuple(found)


def directive_lines(text: str) -> set[int]:
    """Return the 1-based lines of ``text`` that belong to a ``--8<--`` directive.

    Both forms of ``pymdownx.snippets``: a one-line ``--8<-- "file"``, and the block form,
    a bare ``--8<--`` line, the files it embeds one per line, and the bare line that closes
    it. An opening line with no closing one is a directive line alone. Lines are counted as
    the block map counts them, so a block holds a directive when one of its lines is here.
    """
    lines = text.splitlines()
    found: set[int] = set()
    opened: int | None = None
    for number, line in enumerate(lines, start=1):
        if _SNIPPET_MARK.match(line):
            if opened is None:
                opened = number
            else:
                found.update(range(opened, number + 1))
                opened = None
        elif opened is None and _SNIPPET.match(line):
            found.add(number)
    if opened is not None:
        found.add(opened)
    return found


def splice(text: str, edits: dict[tuple[int, int], str]) -> str:
    """Return ``text`` with lines replaced, every other character left as it was.

    Args:
        text: The whole file.
        edits: For each ``(start, end)`` range of lines, 1-based and inclusive, as a
            ``Block`` numbers them, its new lines, joined by newlines. The ranges must not
            overlap; they are spliced from the last to the first, so the numbers hold.
    """
    lines = text.splitlines(keepends=True)
    for (start, end), new in sorted(edits.items(), reverse=True):
        last = lines[end - 1]
        ending = last[len(last.splitlines()[0]) :]
        replacement = [line + "\n" for line in new.split("\n")]
        replacement[-1] = replacement[-1][:-1] + ending
        lines[start - 1 : end] = replacement
    return "".join(lines)
