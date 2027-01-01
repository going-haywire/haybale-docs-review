"""Farmhand tools on the pages: read a page's lines, show the person a page at a line, edit a page.

haybale-docs-review_read_page / haybale-docs-review_reveal_page / haybale-docs-review_edit_page.

All three take the pages the page tab opens: a Markdown file of the checkout, a symlink only
when it leads to a file inside the checkout (``DocsSiteState.is_page``, S3 decision 3).
``edit_page`` writes fewer of them (design 9.3 a): a hand-written page under the site's
``docs_dir``, no generated one, none a tab holds unsaved changes to, no ``--8<--`` line.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from haybale_docs_review.docsite.blocks import directive_lines
from haybale_docs_review.farmhands._common import (
    EDIT_PAGE,
    LIST_COMMENTS,
    READ_PAGE,
    REPLY_TO_COMMENT,
    REVEAL_PAGE,
    page_not_found,
    read_window,
)
from haybale_docs_review.signals import RevealDocsPage
from haybale_docs_review.states.docs_site_state import DocsSiteState, PageChangedOnDisk, SiteUnreadable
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


_ATTEMPTS = 3
"""How often ``edit_page`` reads and writes again when a program outside the studio changed the
page between its read and its write; ``DocsSiteState.write`` refuses such a write."""


@dataclass(frozen=True)
class _Edit:
    """A replacement found on a page: the page's text after it, the lines it replaced and took."""

    text: str
    old_first: int
    old_last: int
    first: int
    last: int
    new_lines: int


@farmhand(
    label="Edit page",
    description="Replace text on a hand-written docs page; every open tab of the page shows it at once.",
    instructions="Change an existing page of the checkout's docs: old_text= is replaced by new_text=, and "
    "the page is written at once. old_text= must occur exactly once in the page's Markdown source, as "
    f"{READ_PAGE} shows it (without the line numbers and the tab after them); take enough of the lines "
    "around it to make it unique. Every open studio tab of the page shows the change at once, and each "
    "block that differs from the last commit is marked there. Nothing is committed. Only hand-written "
    "pages under the site's docs folder are written: never mkdocs.yml, a generated page, a page the "
    "person has unsaved changes to in a tab, or a --8<-- line that embeds a file. After an edit, say "
    f"what you changed in your reply on the comment thread ({REPLY_TO_COMMENT}).",
    registry_id="edit_page",
    annotations=ToolAnnotations(destructive_hint=True, idempotent_hint=False),
    requires=AccessTier.EDIT,
)
class EditPageTool(Farmhand):
    async def run(self, ctx: FarmhandContext, page: str, old_text: str, new_text: str) -> dict:
        # On the studio's loop, as a tab's save is: the two never interleave, and
        # DocsSiteState.write publishes DocsPageChanged to every session from here.
        site = ctx.state(DocsSiteState)
        for attempt in range(_ATTEMPTS):
            text = _writable(site, page)
            edit = _replace(page, text, old_text, new_text)
            try:
                site.write(page, edit.text, over=text)
            except PageChangedOnDisk:
                if attempt == _ATTEMPTS - 1:
                    raise
                continue
            return _edited(page, edit)
        raise AssertionError("unreachable")  # pragma: no cover


def _writable(site: DocsSiteState, page: str) -> str:
    """Return the page's text, or raise why ``edit_page`` may not write it (9.3 a)."""
    if not site.is_page(page):
        raise page_not_found(page)
    try:
        found = site.site()
    except SiteUnreadable as exc:
        raise _outside_docs(page, f"mkdocs.yml cannot be read ({exc})") from exc
    if found is None:
        raise _outside_docs(page, "the checkout has no mkdocs.yml")
    docs = found.config.docs_dir
    target = (site.root / page).resolve()
    if not target.is_relative_to(docs):
        where = docs.relative_to(site.root.resolve()) if docs.is_relative_to(site.root.resolve()) else docs
        raise _outside_docs(page, f"it is not under the site's docs folder, {where}")
    hidden = [part for part in (*Path(page).parts, *target.relative_to(docs).parts) if part.startswith(".")]
    if hidden:
        raise _outside_docs(page, f"it is in a hidden folder, {hidden[0]}")
    if site.is_generated(page):
        raise FarmhandError(
            "page_generated",
            f"{page} is generated: git ignores it, and a docs build writes it again; nothing was written.",
            ids={"page": page},
            help="Change what generates it (its script or the source it is made from) instead.",
        )
    if site.unsaved(page):
        raise FarmhandError(
            "unsaved_changes",
            f"{page} has unsaved changes in a studio tab; nothing was written.",
            ids={"page": page},
            help=f"Ask the person to save or discard their changes to {page}, then run {EDIT_PAGE} again.",
        )
    text = site.read(page)
    if text is None:
        raise page_not_found(page)
    return text


def _outside_docs(page: str, reason: str) -> FarmhandError:
    return FarmhandError(
        "outside_docs",
        f"{page} is not a page {EDIT_PAGE} writes: {reason}. Nothing was written.",
        ids={"page": page},
        help="It writes existing hand-written pages under the site's docs folder (docs_dir in mkdocs.yml).",
    )


def _replace(page: str, text: str, old: str, new: str) -> _Edit:
    """Find ``old`` exactly once in ``text`` and put ``new`` in its place, or raise why not."""
    if not old:
        raise FarmhandError(
            "empty_text",
            "old_text is empty: there is nothing to find.",
            ids={"page": page},
            help=f"Pass the text to replace as old_text=, copied from {READ_PAGE}.",
        )
    found = [i for i in range(len(text) - len(old) + 1) if text.startswith(old, i)]
    if not found:
        raise FarmhandError(
            "old_text_not_found",
            f"old_text is not on {page}; nothing was written.",
            ids={"page": page},
            help=f"Read the page with {READ_PAGE} page={page!r} and copy the text without the line numbers.",
        )
    if len(found) > 1:
        raise FarmhandError(
            "old_text_not_unique",
            f"old_text occurs {len(found)} times on {page}; nothing was written.",
            ids={"page": page, "count": str(len(found))},
            help="Take more of the lines around it into old_text= (and new_text=), until it occurs once.",
        )
    if new == old:
        raise FarmhandError(
            "no_change",
            "new_text is the same as old_text; nothing was written.",
            ids={"page": page},
            help="Pass the text that should take its place as new_text=.",
        )
    start = found[0]
    old_first = text.count("\n", 0, start) + 1
    old_last = text.count("\n", 0, start + len(old) - 1) + 1
    touched = sorted(line for line in directive_lines(text) if old_first <= line <= old_last)
    if touched:
        raise _snippet_line(page, touched[0])
    result = text[:start] + new + text[start + len(old) :]
    moved = _directive_moved(text, result)
    if moved is not None:
        raise _snippet_line(page, moved)
    last = result.count("\n", 0, start + len(new) - 1) + 1 if new else old_first
    return _Edit(result, old_first, old_last, old_first, last, last - old_first + 1 if new else 0)


def _directive_moved(before: str, after: str) -> int | None:
    """Return a line whose ``--8<--`` directive the edit made, changed or removed, or ``None``.

    Compares the directive lines' texts: a replacement beside a directive line, not on it,
    can still join it to the line before (a newline removed) or split one out of a line.
    The line is the directive's in ``after`` when the edit made it, else in ``before``.
    """

    def directives(text: str) -> dict[int, str]:
        lines = text.splitlines()
        return {line: lines[line - 1] for line in sorted(directive_lines(text))}

    was, now = directives(before), directives(after)
    if Counter(was.values()) == Counter(now.values()):
        return None
    made = Counter(now.values()) - Counter(was.values())
    if made:
        return next(line for line, text in now.items() if text in made)
    gone = Counter(was.values()) - Counter(now.values())
    return next(line for line, text in was.items() if text in gone)


def _snippet_line(page: str, line: int) -> FarmhandError:
    return FarmhandError(
        "snippet_line",
        f"The edit touches line {line} of {page}, a --8<-- line that embeds a file; nothing was written.",
        ids={"page": page, "line": str(line)},
        help="Leave --8<-- lines as they are: edit the embedded file itself, or the text around the line.",
    )


def _edited(page: str, edit: _Edit) -> dict:
    total = len(edit.text.split("\n")) - (1 if edit.text.endswith("\n") else 0)
    old_count = edit.old_last - edit.old_first + 1
    return {
        "summary": f"{page}: replaced {_span(edit.old_first, edit.old_last)} ({_count(old_count)}) with "
        f"{_count(edit.new_lines)}.",
        "page": page,
        "lines": [edit.first, edit.last],
        "total_lines": total,
        "help": f"Run {READ_PAGE} page={page!r} {read_window(edit.first, edit.last)} to read it back, or "
        f"{REVEAL_PAGE} page={page!r} line={edit.first} to show the person; say what you changed with "
        f"{REPLY_TO_COMMENT}.",
    }


def _span(first: int, last: int) -> str:
    return f"line {first}" if first == last else f"lines {first}–{last}"


def _count(lines: int) -> str:
    return f"{lines} line" if lines == 1 else f"{lines} lines"
