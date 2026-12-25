"""DocsSiteState: the checkout's site, read again when it changes, and links between its pages."""

from __future__ import annotations

from pathlib import Path

import pytest

from haybale_docs_review.states.docs_site_state import DocsSiteState, SiteUnreadable

pytestmark = pytest.mark.unit


def test_a_checkout_without_mkdocs_yml_has_no_site(checkout: Path) -> None:
    (checkout / "mkdocs.yml").unlink()

    state = DocsSiteState()

    assert state.site() is None
    assert state.page("docs/index.md") is None


def test_the_site_is_read_again_once_mkdocs_yml_changed(checkout: Path) -> None:
    state = DocsSiteState()
    assert state.site().config.name == "Fixture Docs"  # type: ignore[union-attr]

    config = checkout / "mkdocs.yml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("Fixture Docs", "Renamed Fixture Docs"), encoding="utf-8"
    )

    assert state.site().config.name == "Renamed Fixture Docs"  # type: ignore[union-attr]


def test_an_unreadable_mkdocs_yml_is_reported(checkout: Path) -> None:
    (checkout / "mkdocs.yml").write_text("nav: [unclosed\n", encoding="utf-8")

    with pytest.raises(SiteUnreadable):
        DocsSiteState().site()


def test_a_page_is_rendered_again_once_it_changed(checkout: Path) -> None:
    state = DocsSiteState()
    before = state.page("docs/guide/index.md")
    assert before is not None
    assert state.page("docs/guide/index.md") is before

    with (checkout / "docs" / "guide" / "index.md").open("a", encoding="utf-8") as file:
        file.write("\nAn added paragraph.\n")

    after = state.page("docs/guide/index.md")
    assert after is not None
    assert len(after.blocks) == len(before.blocks) + 1


@pytest.mark.parametrize(
    ("path", "is_page"),
    [
        ("docs/index.md", True),
        ("snippets/example.py", False),
        ("docs/guide/generated.md", False),
        ("docs/../docs/index.md", False),
        ("/etc/hosts.md", False),
    ],
)
def test_only_a_markdown_file_of_the_checkout_is_a_page(checkout: Path, path: str, is_page: bool) -> None:
    assert DocsSiteState().is_page(path) is is_page


@pytest.mark.parametrize(
    ("href", "found"),
    [
        ("guide/page.md#second-part", ("docs/guide/page.md", 18)),
        ("guide/page.md", ("docs/guide/page.md", None)),
        ("guide/page.md#no-such-heading", ("docs/guide/page.md", None)),
        ("guide/", ("docs/guide/index.md", None)),
        ("#notes_1", ("docs/index.md", 15)),
        ("guide/generated.md", None),
        ("../mkdocs.yml", None),
    ],
)
def test_a_link_leads_to_a_page_and_the_line_of_its_heading(
    checkout: Path, href: str, found: tuple[str, int | None] | None
) -> None:
    """Lines by hand: ``## Second part`` is line 18 of the page, the second ``## Notes`` line 15."""
    assert DocsSiteState().resolve_link("docs/index.md", href) == found


def test_a_page_takes_its_title_from_the_menu_else_from_itself(checkout: Path) -> None:
    state = DocsSiteState()
    state.site()
    (checkout / "docs" / "extra.md").write_text("# Not in the menu\n", encoding="utf-8")

    assert state.title("docs/guide/page.md") == "The page"
    assert state.title("docs/extra.md") == "Not in the menu"


def test_a_line_asked_for_is_taken_once_by_its_own_session(checkout: Path) -> None:
    state = DocsSiteState()
    state.ask_line("s1", "docs/index.md", 11)

    assert state.take_line("s2", "docs/index.md") is None
    assert state.take_line("s1", "docs/index.md") == 11
    assert state.take_line("s1", "docs/index.md") is None
