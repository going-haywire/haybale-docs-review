"""A page of the site, rendered block by block with the site's renderer.

Each block is rendered alone, so what the whole page would number across its blocks is
numbered again here, page-wide: a repeated heading id gets ``_1``, ``_2`` as toc gives it,
and the code-line anchors of ``pymdownx.highlight`` count on from block to block. A local
image is embedded as a data URL, so the studio shows it without serving the docs folder.
"""

from __future__ import annotations

import base64
import logging
import mimetypes
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import markdown
from markdown.extensions.toc import unique

from haybale_docs_review.docsite.blocks import Block, Heading, outline, split_blocks

logger = logging.getLogger(__name__)

_HEADING_ID = re.compile(r'<h([1-6])([^>]*?) id="([^"]*)"')
_CODE_COUNTER = re.compile(r"(__(?:span|codelineno)-)(\d+)-")
_IMG_SRC = re.compile(r'(<img\b[^>]*?)\s*\bsrc="([^"]*)"')
_WEB = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", re.I)

Stamp = tuple[int, int] | None
"""A file's ``(mtime_ns, size)``, or ``None`` when it does not exist."""


def stamp(path: Path) -> Stamp:
    """Return ``path``'s stamp: its modification time and size, ``None`` when it is not a file."""
    try:
        info = path.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


@dataclass(frozen=True)
class RenderedBlock:
    """A block and its HTML.

    Attributes:
        block: The block, with its lines.
        html: Its HTML as the site renders it, ids numbered page-wide.
        snippet_files: For each of its snippets, the embedded file found, or ``None``.
        error: Why it did not render, when it did not; ``html`` is then empty.
    """

    block: Block
    html: str
    snippet_files: tuple[Path | None, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class Page:
    """A page, read and rendered.

    Attributes:
        path: Its path in the checkout, POSIX.
        blocks: Its blocks, rendered, in order.
        headings: Each heading id on the page and the first line of the block that holds it.
        stamps: The stamp of every file it was made from: itself, ``mkdocs.yml`` and the
            files its snippets embed. The page is stale once one of them differs.
        text: The file as it was read, front matter included.
        outline: Its headings at the top level, in order: the chapters comments anchor to.
    """

    path: str
    blocks: tuple[RenderedBlock, ...]
    headings: dict[str, int]
    stamps: dict[Path, Stamp]
    text: str
    outline: tuple[Heading, ...]

    def is_current(self) -> bool:
        """Return whether every file it was made from is as it was."""
        return all(stamp(file) == was for file, was in self.stamps.items())

    def block_at(self, line: int) -> RenderedBlock | None:
        """Return the block that holds ``line``, or the first one after it, or ``None``."""
        for rendered in self.blocks:
            if line <= rendered.block.end:
                return rendered
        return None


def render_page(
    root: Path,
    path: str,
    renderer: markdown.Markdown,
    snippet_bases: Iterable[Path],
    config_file: Path,
) -> Page:
    """Read the page at ``path`` in the checkout ``root`` and render it block by block.

    Args:
        root: The checkout.
        path: The page's path in the checkout, POSIX.
        renderer: The site's renderer (``SiteConfig.renderer``).
        snippet_bases: Where ``--8<--`` looks for the files it embeds, in order.
        config_file: ``mkdocs.yml``, whose stamp the page keeps.

    Raises:
        OSError: The page cannot be read.
    """
    file = root / path
    before = stamp(file)
    text = file.read_text(encoding="utf-8")
    bases = list(snippet_bases)
    ids: set[str] = set()
    counters = _Counters()
    headings: dict[str, int] = {}
    stamps: dict[Path, Stamp] = {file: before, config_file: stamp(config_file)}
    blocks = []
    for block in split_blocks(text):
        found = tuple(_find(bases, snippet.file) for snippet in block.snippets)
        for embedded in found:
            if embedded is not None:
                stamps[embedded] = stamp(embedded)
        try:
            html = renderer.reset().convert(block.source)
        except Exception as exc:
            # A boundary: a third-party extension may raise anything for one block (a
            # snippet whose file is gone, say); the other blocks still render.
            logger.warning("Docs review: %s:%d does not render", path, block.start, exc_info=True)
            blocks.append(RenderedBlock(block, "", found, f"{type(exc).__name__}: {exc}"))
            continue
        html = _number_headings(html, ids, headings, block.start)
        html = counters.renumber(html)
        html = _embed_images(html, file.parent, root.resolve())
        blocks.append(RenderedBlock(block, html, found))
    return Page(path, tuple(blocks), headings, stamps, text, tuple(outline(text)))


def _find(bases: list[Path], name: str) -> Path | None:
    for base in bases:
        candidate = (base / name).resolve()
        if candidate.is_file():
            return candidate
    return None


def _number_headings(html: str, ids: set[str], headings: dict[str, int], line: int) -> str:
    """Give each heading in ``html`` an id not used before on the page, as toc does."""
    renamed: dict[str, str] = {}

    def rename(match: re.Match[str]) -> str:
        new = unique(match.group(3), ids)
        headings.setdefault(new, line)
        if new != match.group(3):
            renamed[match.group(3)] = new
        return f'<h{match.group(1)}{match.group(2)} id="{new}"'

    html = _HEADING_ID.sub(rename, html)
    for old, new in renamed.items():
        html = html.replace(f'href="#{old}"', f'href="#{new}"')
    return html


class _Counters:
    """Numbers the code blocks' line anchors across the page, as one render would."""

    def __init__(self) -> None:
        self._next = 0

    def renumber(self, html: str) -> str:
        local = sorted({int(m.group(2)) for m in _CODE_COUNTER.finditer(html)})
        if not local:
            return html
        mapping = {n: self._next + i for i, n in enumerate(local)}
        self._next += len(local)
        return _CODE_COUNTER.sub(lambda m: f"{m.group(1)}{mapping[int(m.group(2))]}-", html)


def _embed_images(html: str, folder: Path, root: Path) -> str:
    """Embed each image of the checkout as a data URL; any other keeps only its alt text."""

    def embed(match: re.Match[str]) -> str:
        src = match.group(2)
        if not src or _WEB.match(src) or src.startswith("data:"):
            return match.group(0)
        image = (folder / src.split("#", 1)[0].split("?", 1)[0]).resolve()
        data = _read(image) if image.is_relative_to(root) else None
        if data is None:
            return match.group(1)
        kind = mimetypes.guess_type(image.name)[0] or "application/octet-stream"
        return f'{match.group(1)} src="data:{kind};base64,{base64.b64encode(data).decode()}"'

    return _IMG_SRC.sub(embed, html)


def _read(image: Path) -> bytes | None:
    try:
        return image.read_bytes()
    except OSError:
        return None
