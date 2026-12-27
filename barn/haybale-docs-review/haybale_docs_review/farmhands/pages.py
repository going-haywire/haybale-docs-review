"""Farmhand tools on the pages: read a page's lines, show the person a page at a line.

haybale-docs-review_read_page / haybale-docs-review_reveal_page.

Both take the pages the page tab opens: a Markdown file of the checkout, a symlink only when
it leads to a file inside the checkout (``DocsSiteState.is_page``, S3 decision 3).
"""

from __future__ import annotations

from pathlib import Path

from haybale_docs_review.farmhands._common import LIST_COMMENTS, READ_PAGE, page_not_found
from haybale_docs_review.signals import RevealDocsPage
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api.workbench import (
    AccessTier,
    Farmhand,
    FarmhandContext,
    FarmhandError,
    ToolAnnotations,
    farmhand,
    truncation_note,
)

_LINE_CAP = 400
"""Lines returned by default, as ``read_component_source`` returns: one call on the longest page
(1,847 lines) cannot fill the caller's context. The numbers stay the file's, so a window can be
cited against a thread's lines."""


@farmhand(
    label="Read page",
    description="A docs page's source, each line with its number, as the comment threads number lines.",
    instructions="Read a page of the checkout's docs as its Markdown source, each line with its number "
    "('133\\tSome text'). The numbers are the file's, front matter counted: the lines a comment "
    f"thread names ({LIST_COMMENTS}). page= is its path in the checkout, e.g. docs/index.md. Returns "
    f"the first {_LINE_CAP} lines by default; offset= skips that many lines, limit= sets how many, "
    "full=true gives the whole file. A cut result says so in its summary, with total_lines and the "
    "next offset in help.",
    registry_id="read_page",
    annotations=ToolAnnotations(read_only_hint=True),
    requires=AccessTier.VIEW,
)
class ReadPageTool(Farmhand):
    async def run(
        self,
        ctx: FarmhandContext,
        page: str,
        offset: int = 0,
        limit: int = _LINE_CAP,
        full: bool = False,
    ) -> dict:
        site = ctx.state(DocsSiteState)
        lines = await ctx.offload(_lines, site, page)
        if lines is None:
            raise page_not_found(page)
        total = len(lines)
        offset, limit = max(offset, 0), max(limit, 1)
        if offset and offset >= total:
            raise FarmhandError(
                "line_out_of_range",
                f"{page} has {total} lines; offset={offset} skips them all.",
                ids={"page": page, "offset": str(offset), "total_lines": str(total)},
                help=f"Pass an offset below {total} to {READ_PAGE}.",
            )
        window = lines[offset:] if full else lines[offset : offset + limit]
        summary = f"{page}: {total} lines."
        result: dict = {
            "summary": summary,
            "page": page,
            "total_lines": total,
            "source": "\n".join(f"{offset + i + 1}\t{line}" for i, line in enumerate(window)),
        }
        note = truncation_note(len(window), total, offset)
        if note:
            result["summary"] = f"{summary}{note}"
            end = offset + len(window)
            if end < total:
                result["help"] = (
                    f"Run {READ_PAGE} page={page!r} offset={end} for the next lines, or full=true for the "
                    "whole page."
                )
        return result


@farmhand(
    label="Reveal page",
    description="Show a docs page in the person's studio, at a line.",
    instructions="Show the person a page of the checkout's docs in their studio: every open studio "
    "window opens the page's tab, or brings it forward, scrolled to the block that holds line= "
    f"(the file's line, front matter counted, as a comment thread or {READ_PAGE} names it; leave it "
    "out for the top). Use it to point at what you changed or what you ask about. page= is its path "
    "in the checkout, e.g. docs/index.md. Changes nothing on disk.",
    registry_id="reveal_page",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True),
    requires=AccessTier.VIEW,
)
class RevealPageTool(Farmhand):
    async def run(self, ctx: FarmhandContext, page: str, line: int | None = None) -> dict:
        site = ctx.state(DocsSiteState)
        lines = await ctx.offload(_lines, site, page)
        if lines is None:
            raise page_not_found(page)
        if line is not None and not 1 <= line <= len(lines):
            raise FarmhandError(
                "line_out_of_range",
                f"{page} has lines 1 to {len(lines)}; line={line} is not one of them.",
                ids={"page": page, "line": str(line), "total_lines": str(len(lines))},
                help=f"Pass a line from 1 to {len(lines)}, or none for the top of the page.",
            )
        ctx.broadcast(RevealDocsPage(binding_id=page, label=site.title(page), line=line))
        at = f" at line {line}" if line is not None else ""
        return {
            "summary": f"Asked every open studio window to show {page}{at}: a window with its tab brings "
            "it forward, any other opens one.",
        }


def _lines(site: DocsSiteState, page: str) -> list[str] | None:
    """Return the page's lines as comment anchors count them, or ``None`` when it is no page."""
    if not site.is_page(page):
        return None
    try:
        text = Path(site.root / page).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]
