"""The docs menu and the docs page in a simulated page: what they show and what they ask for.

The editors are drawn into a NiceGUI page the way the studio's slots draw them; the session
they publish to records what they ask for, as the studio's session would carry it on.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from haybale_docs_review.editors.docs_menu_editor import DocsMenuEditor
from haybale_docs_review.editors.docs_page_editor import DocsPageEditor
from haybale_docs_review.signals import RevealDocsPage
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api.workbench import AccessTier, OpenBehavior, RevealSource, SlotName
from haywire.core.session.handlers import discover_reveal_handlers

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def user() -> AsyncGenerator[User, None]:
    async with user_simulation() as u:
        yield u


class Session:
    """Records what the editors publish."""

    def __init__(self) -> None:
        self.published: list[Any] = []

    def publish(self, signal: Any) -> None:
        self.published.append(signal)


class Context:
    """The parts of a session context the docs editors read and write."""

    def __init__(self, state: DocsSiteState) -> None:
        self.app_data = {DocsSiteState: state}
        self.session_id = "session-1"
        self.session = Session()
        self.active_file: Path | None = None
        self.active_workbench_theme_key = "dark"


class Wrapper:
    """A tab's handle, bound as the studio binds it: ``<editor key>::<page>``."""

    def __init__(self, binding_id: str | None) -> None:
        key = "haybale-docs-review:editor:Editor"
        self.editor_binding_id = f"{key}::{binding_id}" if binding_id else key
        self.redraw: Callable[[], None] = lambda: None


async def draw(user: User, cls: type, context: Context, binding_id: str | None = None) -> Any:
    """Open one editor of ``cls`` in a simulated page, drawn and redrawn as a slot does."""
    drawn: list[Any] = []

    @ui.page("/")
    def page() -> None:
        wrapper = Wrapper(binding_id)
        editor = cls(wrapper)
        container = ui.column()

        def redraw() -> None:
            container.clear()
            editor.draw(context, container)

        wrapper.redraw = redraw
        editor.draw(context, container)
        drawn.append(editor)

    await user.open("/")
    return drawn[0]


def reveal(context: Context, signal: RevealDocsPage) -> bool:
    """Offer ``signal`` to the page editor's reveal hook, as the studio's shell does."""
    name = discover_reveal_handlers(DocsPageEditor)[RevealDocsPage]
    return getattr(DocsPageEditor, name)(context, signal)


@pytest.fixture
def context(checkout: Path) -> Context:
    return Context(DocsSiteState())


def test_the_menu_sits_in_action_and_the_pages_open_a_tab_each_in_edit_for_editors() -> None:
    """Design 17.1 a and 17.2 a; no ``requires=`` keeps both at tier edit."""
    menu, page = DocsMenuEditor.class_identity, DocsPageEditor.class_identity

    assert menu.default_slot is SlotName.ACTION
    assert (page.default_slot, page.opens) == (SlotName.EDIT, OpenBehavior.ON_PAYLOAD)
    assert menu.requires is AccessTier.EDIT
    assert page.requires is AccessTier.EDIT


@pytest.mark.anyio
async def test_the_menu_shows_the_sites_sections_and_pages(user: User, context: Context) -> None:
    await draw(user, DocsMenuEditor, context)

    await user.should_see("Fixture Docs")
    for marker in ("docs-section-1", "docs-page-docs/index.md", "docs-page-docs/guide/page.md"):
        await user.should_see(marker=marker)
    await user.should_see(marker="docs-link-https://example.com/docs/")


@pytest.mark.anyio
async def test_a_click_on_a_page_asks_for_its_tab(user: User, context: Context) -> None:
    await draw(user, DocsMenuEditor, context)

    user.find(marker="docs-page-docs/guide/page.md").click()

    assert context.session.published == [RevealDocsPage(binding_id="docs/guide/page.md", label="The page")]


@pytest.mark.anyio
async def test_a_page_the_checkout_lacks_opens_nothing(user: User, context: Context) -> None:
    await draw(user, DocsMenuEditor, context)

    user.find(marker="docs-page-docs/guide/generated.md").click()

    assert context.session.published == []


@pytest.mark.anyio
async def test_a_click_on_a_section_folds_and_unfolds_it(user: User, context: Context) -> None:
    await draw(user, DocsMenuEditor, context)

    user.find(marker="docs-section-1").click()
    await user.should_not_see(marker="docs-page-docs/guide/page.md")
    user.find(marker="docs-section-1").click()
    await user.should_see(marker="docs-page-docs/guide/page.md")


@pytest.mark.anyio
async def test_the_menu_marks_the_page_the_session_shows(
    user: User, context: Context, checkout: Path
) -> None:
    context.active_file = checkout / "docs" / "guide" / "page.md"

    await draw(user, DocsMenuEditor, context)

    (shown,) = user.find(marker="docs-page-docs/guide/page.md").elements
    (other,) = user.find(marker="docs-page-docs/index.md").elements
    assert "hw-list-item-active" in shown.classes
    assert "hw-list-item-active" not in other.classes


@pytest.mark.anyio
async def test_a_checkout_without_a_site_says_so_in_the_menu(
    user: User, context: Context, checkout: Path
) -> None:
    (checkout / "mkdocs.yml").unlink()

    await draw(user, DocsMenuEditor, context)

    await user.should_see(marker="docs-menu-no-site")


@pytest.mark.anyio
async def test_the_page_draws_each_block_with_its_lines(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, "docs/guide/page.md")

    for first, last in ((1, 1), (3, 5), (7, 8), (10, 12), (14, 16), (24, 27), (35, 36)):
        await user.should_see(marker=f"docs-lines-{first}-{last}")
    assert len(user.find(marker="docs-block-1").elements) == 1


@pytest.mark.anyio
async def test_a_snippet_shows_its_line_and_opens_its_file(
    user: User, context: Context, checkout: Path
) -> None:
    await draw(user, DocsPageEditor, context, "docs/guide/page.md")

    await user.should_see('--8<-- "snippets/example.py:part"')
    user.find(marker="docs-snippet-source-15").click()

    source = (checkout / "snippets" / "example.py").resolve()
    assert context.session.published == [RevealSource(binding_id=str(source), label="example.py")]


@pytest.mark.anyio
async def test_a_link_to_another_page_asks_for_it_at_its_heading(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, "docs/index.md")

    user.find(marker="docs-page-docs/index.md").trigger("click", "guide/page.md#second-part")
    user.find(marker="docs-page-docs/index.md").trigger("click", "guide/generated.md")

    assert context.session.published == [
        RevealDocsPage(binding_id="docs/guide/page.md", label="The page", line=18)
    ]


@pytest.mark.anyio
async def test_a_page_the_checkout_lacks_says_so(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, "docs/guide/generated.md")

    await user.should_see(marker="docs-page-missing")


def test_the_reveal_claims_a_page_of_the_checkout_and_marks_it_shown(
    context: Context, checkout: Path
) -> None:
    assert reveal(context, RevealDocsPage(binding_id="docs/guide/page.md", line=18))

    assert context.active_file == checkout / "docs" / "guide" / "page.md"
    assert context.app_data[DocsSiteState].take_line(context.session_id, "docs/guide/page.md") == 18


@pytest.mark.parametrize("path", ["snippets/example.py", "docs/guide/generated.md", "../outside.md"])
def test_the_reveal_leaves_anything_but_a_page_of_the_checkout(context: Context, path: str) -> None:
    assert not reveal(context, RevealDocsPage(binding_id=path))
    assert context.active_file is None
