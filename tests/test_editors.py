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

from haybale_docs_review.docsite.anchors import Anchor
from haybale_docs_review.editors.docs_menu_editor import DocsMenuEditor
from haybale_docs_review.editors.docs_page_editor import DocsPageEditor
from haybale_docs_review.editors.page_style import WITH_SIDE_CLASS
from haybale_docs_review.signals import DocsCommentsChanged, RevealDocsPage
from haybale_docs_review.states.docs_comments_state import DocsCommentsState
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api.workbench import AccessTier, OpenBehavior, RevealSource, SessionContext, SlotName
from haywire.core.session.handlers import discover_handlers, discover_reveal_handlers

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

    def __init__(self, state: DocsSiteState, comments: DocsCommentsState | None = None) -> None:
        self.app_data: dict[type, Any] = {
            DocsSiteState: state,
            DocsCommentsState: comments or DocsCommentsState(),
        }
        self.session_id = "session-1"
        self.principal: str | None = None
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


def deliver(editor: Any, context: Context, signal: Any) -> None:
    """Hand ``signal`` to the editor's handlers, as the studio's session bus does."""
    for binding in discover_handlers(type(editor)).get(type(signal), []):
        getattr(editor, binding.method_name)(context, signal)
        if binding.kind == "redraw_on":
            editor.wrapper.redraw()


def inside(user: User, marker: str, container: str) -> bool:
    """Whether the one element marked ``marker`` is drawn inside the one marked ``container``."""
    (outer,) = user.find(marker=container).elements
    (element,) = user.find(marker=marker).elements
    return element in outer.descendants()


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
async def test_folding_changes_the_menu_in_place(user: User, context: Context) -> None:
    """The rows stay the elements they were: a redraw would scroll the menu back to its top."""
    await draw(user, DocsMenuEditor, context)
    (before,) = user.find(marker="docs-page-docs/index.md").elements

    user.find(marker="docs-section-1").click()
    user.find(marker="docs-section-1").click()

    assert user.find(marker="docs-page-docs/index.md").elements == {before}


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
async def test_the_mark_follows_the_page_shown_in_place(
    user: User, context: Context, checkout: Path
) -> None:
    """The rows stay the elements they were: a redraw would scroll the menu back to its top."""
    context.active_file = checkout / "docs" / "guide" / "page.md"
    menu = await draw(user, DocsMenuEditor, context)
    (before,) = user.find(marker="docs-page-docs/guide/page.md").elements
    (other,) = user.find(marker="docs-page-docs/index.md").elements

    context.active_file = checkout / "docs" / "index.md"
    deliver(menu, context, SessionContext.active_file())

    assert user.find(marker="docs-page-docs/guide/page.md").elements == {before}
    assert "hw-list-item-active" not in before.classes
    assert "hw-list-item-active" in other.classes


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


def test_the_reveal_leaves_a_symlink_that_leads_out_of_the_checkout(
    context: Context, checkout: Path, tmp_path: Path
) -> None:
    """S3, decision 3: the tab opens what the agent's tools read, and no more."""
    outside = tmp_path / "outside.md"
    outside.write_text("# Not the checkout's\n", encoding="utf-8")
    (checkout / "docs" / "outside.md").symlink_to(outside)

    assert not reveal(context, RevealDocsPage(binding_id="docs/outside.md"))


PAGE = "docs/guide/page.md"
QUOTES = Anchor("block", 10, 12, "> A quote.\n\n> A second quote.", ("The page",))
"""The fixture page's two quotes, one block on lines 10–12."""


def comments_of(context: Context) -> DocsCommentsState:
    return context.app_data[DocsCommentsState]


def side_shown(user: User) -> bool:
    """Whether the page column gives the threads their column beside the blocks."""
    (column,) = user.find(marker=f"docs-page-{PAGE}").elements
    return WITH_SIDE_CLASS in column.classes


@pytest.mark.anyio
async def test_the_threads_column_takes_room_only_while_a_comment_is_written_or_sits_beside_a_block(
    user: User, context: Context
) -> None:
    """A page without comments keeps its whole width for the text."""
    await draw(user, DocsPageEditor, context, PAGE)
    assert not side_shown(user)

    user.find(marker="docs-comment-10").trigger("click", "")
    assert side_shown(user)
    user.find(marker="docs-draft-cancel").click()
    assert not side_shown(user)

    user.find(marker="docs-comment-10").trigger("click", "")
    user.find(marker="docs-draft-text").type("Two quotes?")
    user.find(marker="docs-draft-post").click()
    assert side_shown(user)


@pytest.mark.anyio
async def test_outdated_and_hidden_resolved_threads_leave_the_text_its_whole_width(
    user: User, context: Context
) -> None:
    comments = comments_of(context)
    comments.start(PAGE, Anchor("block", 40, 41, "Gone text", ("Gone heading",)), "Old")
    thread = comments.start(PAGE, QUOTES, "Two quotes?")
    comments.resolve(thread.id)
    await draw(user, DocsPageEditor, context, PAGE)

    assert not side_shown(user)
    user.find(marker="docs-resolved-toggle").click()
    assert side_shown(user)


@pytest.mark.anyio
async def test_a_comment_on_a_block_sits_beside_it(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-comment-10").trigger("click", "")
    user.find(marker="docs-draft-text").type("Two quotes?")
    user.find(marker="docs-draft-post").click()

    (thread,) = comments_of(context).threads(PAGE)
    assert (thread.anchor, thread.comments[0].text) == (QUOTES, "Two quotes?")
    await user.should_see(marker=f"docs-thread-{thread.id}")
    assert inside(user, f"docs-thread-{thread.id}", "docs-block-10")
    await user.should_not_see(marker="docs-draft")


@pytest.mark.anyio
async def test_a_comment_on_text_selected_in_a_block_anchors_to_that_text(
    user: User, context: Context
) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-comment-10").trigger("click", "A second quote")
    user.find(marker="docs-draft-text").type("Why?")
    user.find(marker="docs-draft-post").click()

    (thread,) = comments_of(context).threads(PAGE)
    assert thread.anchor == Anchor("selection", 12, 12, "A second quote", ("The page",))
    assert inside(user, f"docs-thread-{thread.id}", "docs-block-10")


@pytest.mark.anyio
async def test_text_selected_across_markup_leaves_the_block_to_comment_on(
    user: User, context: Context
) -> None:
    """The quote mark ``>`` sits between the two quotes in the source, not in the rendered text."""
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-comment-10").trigger("click", "A quote. A second")

    await user.should_see(marker="docs-draft-selection-lost")
    await user.should_not_see(marker="docs-draft-kind-selection")


@pytest.mark.anyio
async def test_a_comment_on_a_chapter_sits_beside_its_heading(user: User, context: Context) -> None:
    """The table on lines 20–22 is in the chapter of ``## Second part``, line 18, to the end (36)."""
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-comment-20").trigger("click", "")
    user.find(marker="docs-draft-kind-chapter").click()
    user.find(marker="docs-draft-text").type("Split it?")
    user.find(marker="docs-draft-post").click()

    (thread,) = comments_of(context).threads(PAGE)
    assert thread.anchor == Anchor("chapter", 18, 36, "## Second part", ("The page", "Second part"))
    assert inside(user, f"docs-thread-{thread.id}", "docs-block-18")


@pytest.mark.anyio
async def test_cancel_closes_the_composer_and_posts_nothing(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-comment-10").trigger("click", "")
    user.find(marker="docs-draft-cancel").click()

    await user.should_not_see(marker="docs-draft")
    assert comments_of(context).threads() == []


@pytest.mark.anyio
async def test_a_reply_joins_its_thread(user: User, context: Context) -> None:
    thread = comments_of(context).start(PAGE, QUOTES, "Two quotes?")
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker=f"docs-reply-{thread.id}").type("On purpose.")
    user.find(marker=f"docs-reply-post-{thread.id}").click()

    (read,) = comments_of(context).threads(PAGE)
    assert [comment.text for comment in read.comments] == ["Two quotes?", "On purpose."]


@pytest.mark.anyio
async def test_a_resolved_thread_is_hidden_until_the_toolbar_shows_it(user: User, context: Context) -> None:
    thread = comments_of(context).start(PAGE, QUOTES, "Two quotes?")
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker=f"docs-resolve-{thread.id}").click()

    assert not comments_of(context).thread(thread.id).is_open
    await user.should_not_see(marker=f"docs-thread-{thread.id}")
    user.find(marker="docs-resolved-toggle").click()
    await user.should_see(marker=f"docs-reopen-{thread.id}")


@pytest.mark.anyio
async def test_clearing_asks_first_then_removes_the_resolved_threads(user: User, context: Context) -> None:
    comments = comments_of(context)
    comments.resolve(comments.start(PAGE, QUOTES, "Two quotes?").id)
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-clear-resolved").click()
    assert comments.threads(PAGE) != []
    user.find(marker="docs-clear-confirm").click()

    assert comments.threads(PAGE) == []
    await user.should_not_see(marker="docs-clear-resolved")


@pytest.mark.anyio
async def test_an_outdated_thread_is_listed_above_the_blocks(user: User, context: Context) -> None:
    thread = comments_of(context).start(PAGE, Anchor("block", 40, 41, "Gone text", ("Gone heading",)), "Old")

    await draw(user, DocsPageEditor, context, PAGE)

    await user.should_see(marker="docs-outdated")
    assert not any(
        inside(user, f"docs-thread-{thread.id}", marker)
        for marker in ("docs-block-1", "docs-block-10", "docs-block-35")
    )


@pytest.mark.anyio
async def test_a_thread_whose_text_changed_sits_at_its_chapter_marked(
    user: User, context: Context, checkout: Path
) -> None:
    thread = comments_of(context).start(
        PAGE, Anchor("block", 20, 22, "| gone |", ("The page", "Second part")), "?"
    )

    await draw(user, DocsPageEditor, context, PAGE)

    await user.should_see(marker=f"docs-moved-{thread.id}")
    assert inside(user, f"docs-thread-{thread.id}", "docs-block-18")


@pytest.mark.anyio
async def test_another_sessions_comment_appears_and_the_blocks_stay(user: User, context: Context) -> None:
    """The blocks are not drawn again, so the tab keeps its scroll while threads come and go."""
    editor = await draw(user, DocsPageEditor, context, PAGE)
    (block,) = user.find(marker="docs-block-10").elements

    thread = comments_of(context).start(PAGE, QUOTES, "From another session")
    deliver(editor, context, DocsCommentsChanged(path=PAGE))

    await user.should_see(marker=f"docs-thread-{thread.id}")
    assert user.find(marker="docs-block-10").elements == {block}


@pytest.mark.anyio
async def test_a_change_on_another_page_draws_nothing(user: User, context: Context) -> None:
    editor = await draw(user, DocsPageEditor, context, PAGE)

    thread = comments_of(context).start(PAGE, QUOTES, "Not announced for this page")
    deliver(editor, context, DocsCommentsChanged(path="docs/index.md"))

    await user.should_not_see(marker=f"docs-thread-{thread.id}")


@pytest.mark.anyio
async def test_an_unreadable_comments_file_shows_its_error_above_the_page(
    user: User, context: Context, checkout: Path
) -> None:
    (checkout / ".haywire").mkdir(exist_ok=True)
    (checkout / ".haywire" / "docs-review-comments.json").write_text("{not json", encoding="utf-8")

    await draw(user, DocsPageEditor, context, PAGE)

    await user.should_see(marker="docs-comments-unreadable")
    await user.should_see(marker="docs-block-10")


@pytest.fixture
def shared_context(library_system: Any, checkout: Path) -> Context:
    """A session context holding the app's own states, the ones the agent's tools reach."""
    from haywire.api.workbench import FarmhandContext

    tools = FarmhandContext()
    return Context(tools.state(DocsSiteState), tools.state(DocsCommentsState))


@pytest.mark.anyio
@pytest.mark.integration
async def test_an_open_tab_shows_the_agents_reply_and_hides_the_thread_it_resolves(
    user: User, shared_context: Context
) -> None:
    """The agent's tools change the threads; the tab hears of it as every session does."""
    from haybale_docs_review.farmhands.comments import ReplyToCommentTool, ResolveCommentTool
    from haywire.api.workbench import FarmhandContext
    from haywire.core.di.context import get_signal_dispatcher
    from haywire.core.signals.peer import SignalPeer

    thread = comments_of(shared_context).start(PAGE, QUOTES, "Two quotes?")
    editor = await draw(user, DocsPageEditor, shared_context, PAGE)
    dispatcher = get_signal_dispatcher()
    session = SignalPeer(dispatcher)
    session.subscribe(DocsCommentsChanged, lambda signal: deliver(editor, shared_context, signal))
    try:
        await ReplyToCommentTool().run(FarmhandContext(), id=thread.id, text="On purpose, to show the rule.")
        await user.should_see("On purpose, to show the rule.")

        await ResolveCommentTool().run(FarmhandContext(), id=thread.id)
        await user.should_not_see(marker=f"docs-thread-{thread.id}")
    finally:
        dispatcher.unregister(session)
