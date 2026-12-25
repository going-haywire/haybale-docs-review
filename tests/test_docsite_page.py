"""A page rendered block by block, against the same renderer's render of the whole page.

The whole-page render is what the site shows (mkdocs runs the same Python-Markdown over
the whole file), so it is the expected value: the blocks, joined, must give it, ids and
counters included. Only whitespace between tags and image sources differ by design.
"""

from __future__ import annotations

import re
from pathlib import Path

import markdown
import pytest

from conftest import CORE, SITE
from haybale_docs_review.docsite.blocks import FRONT_MATTER
from haybale_docs_review.docsite.config import read_config
from haybale_docs_review.docsite.page import Page, render_page

pytestmark = pytest.mark.unit

_TAGS_BETWEEN = re.compile(r">\s+<")
_IMG_SRC = re.compile(r'(<img\b[^>]*?)\s*\bsrc="[^"]*"')
_ID = re.compile(r'\bid="([^"]*)"')


def _normalise(html: str) -> str:
    """Whitespace between tags and image sources out: the page embeds images, the site links them."""
    return _TAGS_BETWEEN.sub("><", _IMG_SRC.sub(r"\1", html)).strip()


def _render(root: Path, path: str) -> tuple[Page, markdown.Markdown]:
    config = read_config(root / "mkdocs.yml")
    renderer = config.renderer()
    return render_page(root, path, renderer, config.snippet_bases(), root / "mkdocs.yml"), renderer


def _whole(root: Path, path: str, renderer: markdown.Markdown) -> str:
    text = (root / path).read_text(encoding="utf-8")
    front = FRONT_MATTER.match(text)
    return renderer.reset().convert(text[front.end() :] if front else text)


def _joined(page: Page) -> str:
    return "".join(rendered.html for rendered in page.blocks)


@pytest.mark.parametrize("path", ["docs/index.md", "docs/guide/index.md", "docs/guide/page.md"])
def test_a_fixture_page_renders_block_by_block_as_the_whole_page(path: str) -> None:
    page, renderer = _render(SITE, path)

    assert page.blocks
    assert _normalise(_joined(page)) == _normalise(_whole(SITE, path, renderer))


@pytest.mark.parametrize(
    "text",
    ["Text\n> one\n\n> two\n", "- item\n\n> one\n\n> two\n", "!!! note\n\n    body\n\n> quote\n"],
)
def test_a_page_of_block_rules_renders_block_by_block_as_whole(site_copy: Path, text: str) -> None:
    (site_copy / "docs" / "case.md").write_text(text, encoding="utf-8")

    page, renderer = _render(site_copy, "docs/case.md")

    assert _normalise(_joined(page)) == _normalise(_whole(site_copy, "docs/case.md", renderer))


@pytest.mark.integration
def test_every_hand_written_page_of_cores_site_renders_block_by_block_as_whole() -> None:
    """The design's spike, kept: a change to core's mkdocs.yml that breaks the block map fails here."""
    if not (CORE / "mkdocs.yml").is_file():
        pytest.skip("core's checkout is not beside this repository")
    config = read_config(CORE / "mkdocs.yml")
    renderer = config.renderer()
    generated = ("docs/reference/api/", "docs/reference/cli/")
    paths = sorted(
        p.relative_to(CORE).as_posix()
        for p in (CORE / "docs").rglob("*.md")
        if not p.relative_to(CORE).as_posix().startswith(generated)
    )
    assert len(paths) > 100

    differ = []
    for path in paths:
        page = render_page(CORE, path, renderer, config.snippet_bases(), CORE / "mkdocs.yml")
        if _normalise(_joined(page)) != _normalise(_whole(CORE, path, renderer)):
            differ.append(path)

    assert differ == []


def test_a_repeated_heading_gets_the_id_the_whole_page_gives_it() -> None:
    page, renderer = _render(SITE, "docs/index.md")

    ids = _ID.findall(_joined(page))

    assert ids == _ID.findall(_whole(SITE, "docs/index.md", renderer))
    assert {"notes", "notes_1"} <= set(ids)


def test_code_line_ids_never_repeat_across_blocks() -> None:
    """Each block counts its code from 0, so two code blocks would share ``__span-0-1``."""
    page, _ = _render(SITE, "docs/guide/page.md")

    ids = [i for i in _ID.findall(_joined(page)) if i.startswith("__span-")]

    assert len({i.split("-")[1] for i in ids}) >= 2
    assert len(ids) == len(set(ids))


def test_a_heading_is_found_at_the_line_of_its_block() -> None:
    page, _ = _render(SITE, "docs/index.md")

    assert page.headings == {"fixture-home": 6, "notes": 11, "notes_1": 15}


def test_a_checkout_image_is_embedded_and_a_missing_one_keeps_its_alt_text() -> None:
    page, _ = _render(SITE, "docs/guide/page.md")
    (images,) = [r for r in page.blocks if "<img" in r.html]

    pixel, gone = re.findall(r"<img\b[^>]*>", images.html)

    assert 'src="data:image/png;base64,' in pixel
    assert "src=" not in gone
    assert 'alt="Gone"' in gone


def test_a_snippet_block_finds_the_file_it_embeds() -> None:
    page, _ = _render(SITE, "docs/guide/page.md")
    (rendered,) = [r for r in page.blocks if r.block.snippets]

    assert rendered.snippet_files == ((SITE / "snippets" / "example.py").resolve(),)
    assert "embedded" in rendered.html


def test_a_block_that_cannot_render_says_why_and_the_others_render(site_copy: Path) -> None:
    (site_copy / "snippets" / "example.py").unlink()

    page, _ = _render(site_copy, "docs/guide/page.md")

    failed = [r for r in page.blocks if r.error is not None]
    assert [r.block.start for r in failed] == [14]
    assert failed[0].snippet_files == (None,)
    assert all(r.html for r in page.blocks if r.error is None)


@pytest.mark.parametrize(
    "change",
    ["docs/guide/page.md", "mkdocs.yml", "snippets/example.py"],
)
def test_a_page_is_stale_once_a_file_it_was_made_from_changes(site_copy: Path, change: str) -> None:
    page, _ = _render(site_copy, "docs/guide/page.md")
    assert page.is_current()

    with (site_copy / change).open("a", encoding="utf-8") as file:
        file.write("\n# changed\n")

    assert not page.is_current()


def test_a_line_finds_the_block_that_holds_it() -> None:
    page, _ = _render(SITE, "docs/guide/page.md")

    starts = [page.block_at(line).block.start for line in (1, 4, 6, 36)]  # type: ignore[union-attr]

    assert starts == [1, 3, 7, 35]
    assert page.block_at(37) is None
