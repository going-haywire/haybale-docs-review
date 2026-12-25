"""The menu: nav: read as mkdocs reads it, each page named by its path in the checkout."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import SITE
from haybale_docs_review.docsite.config import read_config
from haybale_docs_review.docsite.nav import NavLink, NavPage, NavSection, page_title, read_nav

pytestmark = pytest.mark.unit


def test_the_menu_holds_each_kind_of_entry_in_order() -> None:
    nav = read_nav(read_config(SITE / "mkdocs.yml"))

    assert nav == (
        NavPage("Home", "docs/index.md", True),
        NavSection(
            "Guide",
            (
                NavPage("The guide", "docs/guide/index.md", True),
                NavPage("The page", "docs/guide/page.md", True),
                NavPage("Not built", "docs/guide/generated.md", False),
                NavLink("Elsewhere", "https://example.com/docs/"),
            ),
        ),
    )


def test_without_nav_every_page_is_listed_by_path(site_copy: Path) -> None:
    config_file = site_copy / "mkdocs.yml"
    text = config_file.read_text(encoding="utf-8")
    config_file.write_text(text[: text.index("nav:")], encoding="utf-8")

    nav = read_nav(read_config(config_file))

    assert [(entry.path, entry.title) for entry in nav if isinstance(entry, NavPage)] == [
        ("docs/guide/index.md", "The guide"),
        ("docs/guide/page.md", "The page"),
        ("docs/index.md", "Fixture home"),
    ]


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("---\ntitle: From the front matter\n---\n\n# A heading\n", "From the front matter"),
        ("---\nstatus: current\n---\n\n# A heading {#an-id}\n", "A heading"),
        ("No heading at all.\n", "Some page name"),
    ],
)
def test_a_page_titles_itself_as_mkdocs_does(tmp_path: Path, text: str, title: str) -> None:
    file = tmp_path / "some-page_name.md"
    file.write_text(text, encoding="utf-8")

    assert page_title(file) == title
