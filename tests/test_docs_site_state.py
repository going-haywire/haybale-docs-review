"""DocsSiteState: the checkout's site, read again when it changes, and links between its pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from conftest import sessions
from haybale_docs_review.signals import DocsPageChanged
from haybale_docs_review.states.docs_site_state import DocsSiteState, PageChangedOnDisk, SiteUnreadable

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


# -- writing a page (design 18.1 a) ------------------------------------------

PAGE = "docs/guide/page.md"


def test_a_write_puts_the_text_in_the_page(checkout: Path) -> None:
    state = DocsSiteState()
    before = state.read(PAGE)
    assert before is not None

    state.write(PAGE, before.replace("A quote.", "A changed quote."), over=before)

    assert (checkout / PAGE).read_text(encoding="utf-8") == before.replace("A quote.", "A changed quote.")


def test_the_page_renders_again_after_a_write(checkout: Path) -> None:
    state = DocsSiteState()
    page = state.page(PAGE)
    assert page is not None

    state.write(PAGE, page.text + "\nAn added paragraph.\n", over=page.text)

    after = state.page(PAGE)
    assert after is not None
    assert len(after.blocks) == len(page.blocks) + 1


def test_a_write_over_text_that_changed_on_disk_is_refused_and_writes_nothing(checkout: Path) -> None:
    state = DocsSiteState()
    read = state.read(PAGE)
    assert read is not None
    changed = read.replace("# The page", "# Changed elsewhere")
    (checkout / PAGE).write_text(changed, encoding="utf-8")

    with pytest.raises(PageChangedOnDisk):
        state.write(PAGE, read + "Mine.\n", over=read)

    assert (checkout / PAGE).read_text(encoding="utf-8") == changed


def test_a_write_over_none_writes_whatever_is_there(checkout: Path) -> None:
    """*Save anyway*: the tab's text wins over the change on disk."""
    state = DocsSiteState()
    (checkout / PAGE).write_text("# Changed elsewhere\n", encoding="utf-8")

    state.write(PAGE, "# Mine\n", over=None)

    assert (checkout / PAGE).read_text(encoding="utf-8") == "# Mine\n"


def test_a_write_through_a_symlink_writes_its_file_and_keeps_the_link(checkout: Path) -> None:
    link = checkout / "docs" / "linked.md"
    link.symlink_to(checkout / PAGE)
    state = DocsSiteState()

    state.write("docs/linked.md", "# Through the link\n", over=state.read("docs/linked.md"))

    assert link.is_symlink()
    assert (checkout / PAGE).read_text(encoding="utf-8") == "# Through the link\n"


def test_a_write_keeps_the_files_mode(checkout: Path) -> None:
    (checkout / PAGE).chmod(0o600)
    state = DocsSiteState()

    state.write(PAGE, "# Mode kept\n", over=state.read(PAGE))

    assert (checkout / PAGE).stat().st_mode & 0o777 == 0o600


def test_a_write_keeps_the_files_crlf_line_endings(checkout: Path) -> None:
    (checkout / PAGE).write_bytes(b"# The page\r\n\r\nA paragraph.\r\n")
    state = DocsSiteState()
    read = state.read(PAGE)
    assert read == "# The page\n\nA paragraph.\n"

    state.write(PAGE, read.replace("A paragraph.", "A changed paragraph."), over=read)

    assert (checkout / PAGE).read_bytes() == b"# The page\r\n\r\nA changed paragraph.\r\n"


def test_a_write_leaves_no_file_beside_the_page(checkout: Path) -> None:
    state = DocsSiteState()

    state.write(PAGE, "# Written\n", over=state.read(PAGE))

    assert sorted(p.name for p in (checkout / "docs" / "guide").iterdir()) == ["index.md", "page.md"]


@pytest.mark.parametrize("path", ["../outside.md", "/etc/passwd.md", "mkdocs.yml", "docs/escape.md"])
def test_a_write_outside_the_checkouts_pages_is_refused(checkout: Path, tmp_path: Path, path: str) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("# Not the checkout's\n", encoding="utf-8")
    (checkout / "docs" / "escape.md").symlink_to(outside)

    with pytest.raises(ValueError):
        DocsSiteState().write(path, "# Written\n", over=None)

    assert outside.read_text(encoding="utf-8") == "# Not the checkout's\n"


def test_a_page_is_unsaved_while_any_session_holds_it(checkout: Path) -> None:
    state = DocsSiteState()
    state.hold("s1", PAGE)
    state.hold("s2", PAGE)

    state.release("s1", PAGE)
    assert state.unsaved(PAGE)
    assert not state.unsaved("docs/index.md")

    state.release("s2", PAGE)
    assert not state.unsaved(PAGE)


@pytest.mark.integration
def test_a_write_tells_every_session(library_system: Any, checkout: Path) -> None:
    """Design 18.2 a: ``DocsPageChanged`` is cross-session."""
    from haywire.api.workbench import FarmhandContext

    state = FarmhandContext().state(DocsSiteState)
    with sessions(DocsPageChanged) as seen:
        state.write(PAGE, "# Written\n", over=state.read(PAGE))

    assert seen == [[DocsPageChanged(path=PAGE)], [DocsPageChanged(path=PAGE)]]


def test_a_checkout_that_is_no_repository_has_no_marks_branch_or_generated_pages(checkout: Path) -> None:
    state = DocsSiteState()

    assert state.changes(PAGE) is None
    assert state.branch() is None
    assert not state.is_generated(PAGE)
    assert state.head_stamp() is None
