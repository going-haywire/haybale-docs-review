"""Editing a page in its tab (S4): a block's lines, the raw mode, saving, and the close.

Drawn in a simulated page (``editor_harness``); what reaches the disk is read from the file.
The fixture page's blocks start at lines 1, 3, 7, 10, 14 (the snippet), 18, 20, 24, 29, 33
and 35 (``test_docsite_blocks``).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from nicegui.testing import User

from conftest import GENERATED, git
from editor_harness import Context, deliver, draw
from haybale_docs_review.editors.docs_page_editor import DocsPageEditor
from haybale_docs_review.editors.page_style import CHANGED_CLASS
from haybale_docs_review.signals import DocsPageChanged
from haybale_docs_review.states.docs_site_state import DocsSiteState
from haywire.api.workbench import Save

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60), pytest.mark.anyio]

PAGE = "docs/guide/page.md"


def site_of(context: Context) -> DocsSiteState:
    return context.app_data[DocsSiteState]


def type_into(user: User, marker: str, text: str) -> None:
    """Put ``text`` in the editor marked ``marker``, as typing there would."""
    (editor,) = user.find(marker=marker).elements
    editor.value = text


def save(editor: DocsPageEditor, context: Context) -> None:
    """Press Ctrl+S in the tab: the studio delivers ``Save`` to the tab pressed last."""
    deliver(editor, context, Save(binding_id=editor.wrapper.editor_binding_id))


async def page_with_a_quote_changed(user: User, context: Context) -> DocsPageEditor:
    editor = await draw(user, DocsPageEditor, context, PAGE)
    user.find(marker="docs-edit-10").click()
    type_into(user, "docs-editor-10", "> A changed quote.\n\n> A second quote.")
    return editor


async def test_a_blocks_pencil_opens_its_lines_in_an_editor(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-edit-10").click()

    (editor,) = user.find(marker="docs-editor-10").elements
    assert editor.value == "> A quote.\n\n> A second quote."


async def test_a_double_click_on_a_block_opens_it(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    user.find(marker="docs-body-18").trigger("dblclick")

    await user.should_see(marker="docs-editor-18")


async def test_a_change_marks_the_tab_and_holds_the_page(user: User, context: Context) -> None:
    editor = await page_with_a_quote_changed(user, context)

    assert editor.wrapper.dirty
    assert site_of(context).unsaved(PAGE)
    await user.should_see(marker="docs-save")


async def test_save_writes_those_lines_only_and_shows_the_page_again(
    user: User, context: Context, checkout: Path
) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    editor = await page_with_a_quote_changed(user, context)

    save(editor, context)

    assert (checkout / PAGE).read_text(encoding="utf-8") == before.replace("A quote.", "A changed quote.")
    assert not editor.wrapper.dirty
    assert not site_of(context).unsaved(PAGE)
    await user.should_not_see(marker="docs-editor-10")
    await user.should_see("A changed quote.")


async def test_the_save_button_saves(user: User, context: Context, checkout: Path) -> None:
    await page_with_a_quote_changed(user, context)

    user.find(marker="docs-save").click()

    assert "A changed quote." in (checkout / PAGE).read_text(encoding="utf-8")


async def test_two_open_blocks_save_in_one_write(
    user: User, context: Context, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    site = site_of(context)
    writes: list[str] = []
    write = site.write
    monkeypatch.setattr(
        site, "write", lambda path, text, over: (writes.append(path), write(path, text, over=over))
    )
    editor = await page_with_a_quote_changed(user, context)
    user.find(marker="docs-edit-18").click()
    type_into(user, "docs-editor-18", "## Second part, renamed")

    save(editor, context)

    assert writes == [PAGE]
    assert (checkout / PAGE).read_text(encoding="utf-8") == before.replace(
        "A quote.", "A changed quote."
    ).replace("## Second part", "## Second part, renamed")


async def test_a_blocks_close_drops_its_changes(user: User, context: Context, checkout: Path) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    editor = await page_with_a_quote_changed(user, context)

    user.find(marker="docs-editor-close-10").click()

    await user.should_not_see(marker="docs-editor-10")
    assert not editor.wrapper.dirty
    assert not site_of(context).unsaved(PAGE)
    save(editor, context)
    assert (checkout / PAGE).read_text(encoding="utf-8") == before


async def test_a_block_holding_a_snippet_offers_no_edit(user: User, context: Context) -> None:
    """Design 4 a: the embedded file is edited in the Code Editor, through its link."""
    await draw(user, DocsPageEditor, context, PAGE)

    await user.should_not_see(marker="docs-edit-14")
    user.find(marker="docs-body-14").trigger("dblclick")
    await user.should_not_see(marker="docs-editor-14")
    await user.should_see(marker="docs-snippet-source-15")


async def test_a_clean_tab_closes_without_asking(user: User, context: Context) -> None:
    editor = await draw(user, DocsPageEditor, context, PAGE)

    assert await editor.handle_close_request()


async def answer_close(user: User, editor: DocsPageEditor, marker: str) -> bool:
    closing = asyncio.create_task(editor.handle_close_request())
    await user.should_see("Save changes before closing?")
    user.find(marker=marker).click()
    return await asyncio.wait_for(closing, 5)


async def test_closing_with_unsaved_changes_asks_and_discard_leaves_the_file(
    user: User, context: Context, checkout: Path
) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    editor = await page_with_a_quote_changed(user, context)

    assert await answer_close(user, editor, "docs-unsaved-discard")

    assert (checkout / PAGE).read_text(encoding="utf-8") == before
    assert not site_of(context).unsaved(PAGE)


async def test_save_and_close_writes_the_page(user: User, context: Context, checkout: Path) -> None:
    editor = await page_with_a_quote_changed(user, context)

    assert await answer_close(user, editor, "docs-unsaved-save")

    assert "A changed quote." in (checkout / PAGE).read_text(encoding="utf-8")


async def test_cancel_keeps_the_tab_and_its_changes(user: User, context: Context) -> None:
    editor = await page_with_a_quote_changed(user, context)

    assert not await answer_close(user, editor, "docs-unsaved-cancel")

    assert editor.wrapper.dirty
    await user.should_see(marker="docs-editor-10")


async def test_a_tab_that_goes_away_holds_nothing(user: User, context: Context) -> None:
    """The shell cleans a tab up when it closes, its class reloads or the browser goes."""
    editor = await page_with_a_quote_changed(user, context)

    editor.cleanup()

    assert not site_of(context).unsaved(PAGE)


async def test_a_redraw_keeps_the_unsaved_changes(user: User, context: Context) -> None:
    editor = await page_with_a_quote_changed(user, context)

    editor.wrapper.redraw()

    (cm,) = user.find(marker="docs-editor-10").elements
    assert cm.value == "> A changed quote.\n\n> A second quote."
    assert editor.wrapper.dirty


async def test_a_generated_page_is_read_only_and_takes_comments(user: User, repo: Path) -> None:
    """Design 5 a; decision 3: git ignores the page."""
    context = Context(DocsSiteState())
    await draw(user, DocsPageEditor, context, GENERATED)

    await user.should_see(marker="docs-generated")
    await user.should_see(marker="docs-comment-1")
    await user.should_not_see(marker="docs-edit-1")
    user.find(marker="docs-body-1").trigger("dblclick")
    await user.should_not_see(marker="docs-editor-1")


async def test_a_page_git_tracks_is_not_marked_generated(user: User, repo: Path) -> None:
    context = Context(DocsSiteState())
    await draw(user, DocsPageEditor, context, PAGE)

    await user.should_not_see(marker="docs-generated")
    await user.should_see(marker="docs-edit-10")


# -- the raw mode (6 a) --------------------------------------------------------


async def switch(user: User) -> None:
    user.find(marker="docs-raw-toggle").click()
    await user.should_see(marker="docs-raw")


async def test_the_raw_mode_shows_the_whole_file_front_matter_included(
    user: User, context: Context, checkout: Path
) -> None:
    await draw(user, DocsPageEditor, context, "docs/index.md")

    await switch(user)

    (raw,) = user.find(marker="docs-raw").elements
    assert raw.value == (checkout / "docs" / "index.md").read_text(encoding="utf-8")
    assert raw.value.startswith("---\nstatus: current\n")
    await user.should_not_see(marker="docs-block-6")


async def test_a_save_in_the_raw_mode_writes_the_file(user: User, context: Context, checkout: Path) -> None:
    editor = await draw(user, DocsPageEditor, context, "docs/index.md")
    await switch(user)
    text = (
        (checkout / "docs" / "index.md")
        .read_text(encoding="utf-8")
        .replace("status: current", "status: draft")
    )

    type_into(user, "docs-raw", text)
    assert editor.wrapper.dirty
    save(editor, context)

    assert (checkout / "docs" / "index.md").read_text(encoding="utf-8") == text
    assert not editor.wrapper.dirty
    (raw,) = user.find(marker="docs-raw").elements
    assert raw.value == text


async def test_the_raw_switch_goes_back_to_the_page(user: User, context: Context) -> None:
    await draw(user, DocsPageEditor, context, PAGE)

    await switch(user)
    user.find(marker="docs-raw-toggle").click()

    await user.should_see(marker="docs-block-10")
    await user.should_not_see(marker="docs-raw")


async def switch_with(user: User, marker: str) -> None:
    user.find(marker="docs-raw-toggle").click()
    await user.should_see("Save changes before switching?")
    user.find(marker=marker).click()


async def test_switching_with_unsaved_changes_asks_and_discard_drops_them(
    user: User, context: Context, checkout: Path
) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    editor = await page_with_a_quote_changed(user, context)

    await switch_with(user, "docs-unsaved-discard")

    await user.should_see(marker="docs-raw")
    (raw,) = user.find(marker="docs-raw").elements
    assert raw.value == before
    assert not editor.wrapper.dirty
    assert (checkout / PAGE).read_text(encoding="utf-8") == before


async def test_switching_with_unsaved_changes_can_save_them_first(
    user: User, context: Context, checkout: Path
) -> None:
    await page_with_a_quote_changed(user, context)

    await switch_with(user, "docs-unsaved-save")

    await user.should_see(marker="docs-raw")
    assert "A changed quote." in (checkout / PAGE).read_text(encoding="utf-8")


async def test_switching_can_be_cancelled(user: User, context: Context) -> None:
    editor = await page_with_a_quote_changed(user, context)

    await switch_with(user, "docs-unsaved-cancel")

    await user.should_see(marker="docs-editor-10")
    await user.should_not_see(marker="docs-raw")
    assert editor.wrapper.dirty


async def test_the_raw_mode_of_a_generated_page_is_read_only(user: User, repo: Path) -> None:
    await draw(user, DocsPageEditor, Context(DocsSiteState()), GENERATED)

    await switch(user)

    (raw,) = user.find(marker="docs-raw").elements
    assert not raw.enabled


# -- the watch (20 a) ----------------------------------------------------------


def change_on_disk(checkout: Path, old: str, new: str, page: str = PAGE) -> str:
    """Change the page as another program would; the size changes too, so its stamp does."""
    file = checkout / page
    text = file.read_text(encoding="utf-8").replace(old, new, 1)
    file.write_text(text, encoding="utf-8")
    return text


async def test_a_change_on_disk_redraws_a_clean_tab_when_it_is_shown(
    user: User, context: Context, checkout: Path
) -> None:
    editor = await draw(user, DocsPageEditor, context, PAGE)
    change_on_disk(checkout, "A quote.", "A quote changed elsewhere.")

    editor.on_focus(context)

    await user.should_see("A quote changed elsewhere.")
    await user.should_not_see(marker="docs-changed-on-disk")


async def test_a_shown_tab_takes_a_change_on_disk_within_a_second(
    user: User, context: Context, checkout: Path
) -> None:
    editor = await draw(user, DocsPageEditor, context, PAGE)
    editor.on_focus(context)

    change_on_disk(checkout, "A quote.", "A quote changed elsewhere.")

    await user.should_see("A quote changed elsewhere.", retries=30)


async def test_a_hidden_tab_takes_a_change_on_disk_once_it_is_shown_again(
    user: User, context: Context, checkout: Path
) -> None:
    editor = await draw(user, DocsPageEditor, context, PAGE)
    editor.on_focus(context)
    editor.on_blur(context)

    change_on_disk(checkout, "A quote.", "A quote changed elsewhere.")
    await asyncio.sleep(1.5)
    await user.should_not_see("A quote changed elsewhere.")

    editor.on_focus(context)
    await user.should_see("A quote changed elsewhere.")


async def test_over_unsaved_changes_a_change_on_disk_shows_changed_on_disk(
    user: User, context: Context, checkout: Path
) -> None:
    editor = await page_with_a_quote_changed(user, context)
    elsewhere = change_on_disk(checkout, "# The page", "# The page, renamed elsewhere")

    editor.on_focus(context)

    await user.should_see(marker="docs-changed-on-disk")
    (cm,) = user.find(marker="docs-editor-10").elements
    assert cm.value.startswith("> A changed quote.")
    save(editor, context)
    assert (checkout / PAGE).read_text(encoding="utf-8") == elsewhere
    assert editor.wrapper.dirty


async def test_reload_from_disk_drops_the_tabs_changes(user: User, context: Context, checkout: Path) -> None:
    editor = await page_with_a_quote_changed(user, context)
    elsewhere = change_on_disk(checkout, "# The page", "# The page, renamed elsewhere")
    editor.on_focus(context)
    await user.should_see(marker="docs-changed-on-disk")

    user.find(marker="docs-reload-from-disk").click()

    await user.should_not_see(marker="docs-changed-on-disk")
    await user.should_not_see(marker="docs-editor-10")
    await user.should_see("The page, renamed elsewhere")
    assert not editor.wrapper.dirty
    assert not site_of(context).unsaved(PAGE)
    assert (checkout / PAGE).read_text(encoding="utf-8") == elsewhere


async def test_save_anyway_writes_the_tabs_changes_over_the_other(
    user: User, context: Context, checkout: Path
) -> None:
    before = (checkout / PAGE).read_text(encoding="utf-8")
    editor = await page_with_a_quote_changed(user, context)
    change_on_disk(checkout, "# The page", "# The page, renamed elsewhere")
    editor.on_focus(context)
    await user.should_see(marker="docs-changed-on-disk")

    user.find(marker="docs-save-anyway").click()

    assert (checkout / PAGE).read_text(encoding="utf-8") == before.replace("A quote.", "A changed quote.")
    await user.should_not_see(marker="docs-changed-on-disk")
    assert not editor.wrapper.dirty


async def test_a_change_of_mkdocs_yml_alone_keeps_the_unsaved_changes_without_a_banner(
    user: User, context: Context, checkout: Path
) -> None:
    editor = await page_with_a_quote_changed(user, context)
    change_on_disk(checkout, "Fixture Docs", "Fixture Docs, renamed", page="mkdocs.yml")

    editor.on_focus(context)

    await user.should_not_see(marker="docs-changed-on-disk")
    await user.should_see(marker="docs-editor-10")
    save(editor, context)
    assert "A changed quote." in (checkout / PAGE).read_text(encoding="utf-8")


async def test_the_tab_puts_the_block_in_sight_back_after_drawing_the_page_again(
    user: User, context: Context, checkout: Path
) -> None:
    """The scroll itself is the browser's (the live check); the tab asks for it, by the block's text."""
    editor = await draw(user, DocsPageEditor, context, PAGE)
    scripts: list[str] = []
    editor._root.client.run_javascript = lambda code, **_: scripts.append(code)  # type: ignore[union-attr]
    change_on_disk(checkout, "A quote.", "A quote changed elsewhere.")

    editor.on_focus(context)

    await user.should_see("A quote changed elsewhere.")
    assert any("hwDocsPlaces" in script and json.dumps(PAGE) in script for script in scripts)


# -- the marks and the branch --------------------------------------------------


def is_marked(user: User, start: int) -> bool:
    (bar,) = user.find(marker=f"docs-changed-{start}").elements
    return CHANGED_CLASS in bar.classes


async def test_the_blocks_changed_since_the_last_commit_are_marked(user: User, repo: Path) -> None:
    change_on_disk(repo, "> A second quote.", "> A second quote, changed.")

    await draw(user, DocsPageEditor, Context(DocsSiteState()), PAGE)

    assert is_marked(user, 10)
    assert not is_marked(user, 1)
    assert not is_marked(user, 18)


async def test_a_save_marks_the_block_it_changed(user: User, repo: Path) -> None:
    context = Context(DocsSiteState())
    editor = await page_with_a_quote_changed(user, context)
    assert not is_marked(user, 10)

    save(editor, context)

    assert is_marked(user, 10)


async def test_the_marks_follow_a_commit_in_place(user: User, repo: Path) -> None:
    """Decision 4: the watch sees ``HEAD`` move, and the blocks stay the elements they were."""
    change_on_disk(repo, "> A second quote.", "> A second quote, changed.")
    context = Context(DocsSiteState())
    editor = await draw(user, DocsPageEditor, context, PAGE)
    (block,) = user.find(marker="docs-block-10").elements

    git(repo, "commit", "-q", "-am", "Change a quote")
    editor.on_focus(context)

    assert not is_marked(user, 10)
    assert user.find(marker="docs-block-10").elements == {block}


async def test_the_tab_warns_on_the_default_branch(user: User, repo: Path) -> None:
    await draw(user, DocsPageEditor, Context(DocsSiteState()), PAGE)

    await user.should_see(marker="docs-page-branch-warning")


async def test_the_tab_does_not_warn_on_another_branch(user: User, repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "docs/review")

    await draw(user, DocsPageEditor, Context(DocsSiteState()), PAGE)

    await user.should_not_see(marker="docs-page-branch-warning")


# -- every session -------------------------------------------------------------


@pytest.fixture
def shared_context(library_system: Any, checkout: Path) -> Context:
    """A session context holding the app's own states, the ones every session and the agent reach."""
    from haywire.api.workbench import FarmhandContext
    from haybale_docs_review.states.docs_comments_state import DocsCommentsState

    tools = FarmhandContext()
    return Context(tools.state(DocsSiteState), tools.state(DocsCommentsState))


@contextmanager
def tab_hears(editor: DocsPageEditor, context: Context) -> Iterator[None]:
    """The tab's session: it delivers ``DocsPageChanged`` to the tab, as the studio's bus does."""
    from haywire.core.di.context import get_signal_dispatcher
    from haywire.core.signals.peer import SignalPeer

    dispatcher = get_signal_dispatcher()
    session = SignalPeer(dispatcher)
    session.subscribe(DocsPageChanged, lambda signal: deliver(editor, context, signal))
    try:
        yield
    finally:
        dispatcher.unregister(session)


@pytest.mark.integration
async def test_a_write_in_another_session_redraws_a_clean_tab(
    user: User, shared_context: Context, checkout: Path
) -> None:
    editor = await draw(user, DocsPageEditor, shared_context, PAGE)
    site = site_of(shared_context)
    with tab_hears(editor, shared_context):
        text = site.read(PAGE)
        assert text is not None
        site.write(PAGE, text.replace("A quote.", "A quote from another window."), over=text)

        await user.should_see("A quote from another window.")


@pytest.mark.integration
async def test_the_tabs_own_save_comes_back_as_no_change(
    user: User, shared_context: Context, checkout: Path
) -> None:
    editor = await page_with_a_quote_changed(user, shared_context)
    with tab_hears(editor, shared_context):
        save(editor, shared_context)

        await user.should_see("A changed quote.")
        await user.should_not_see(marker="docs-changed-on-disk")
    assert not editor.wrapper.dirty


@pytest.mark.integration
async def test_the_agents_edit_shows_in_an_open_tab_marked(
    user: User, library_system: Any, repo: Path
) -> None:
    """Design 9 b: ``edit_page`` writes at once, and every open tab of the page shows it."""
    from haybale_docs_review.farmhands.pages import EditPageTool
    from haybale_docs_review.states.docs_comments_state import DocsCommentsState
    from haywire.api.workbench import FarmhandContext

    tools = FarmhandContext()
    context = Context(tools.state(DocsSiteState), tools.state(DocsCommentsState))
    editor = await draw(user, DocsPageEditor, context, PAGE)
    with tab_hears(editor, context):
        await EditPageTool().run(
            FarmhandContext(), page=PAGE, old_text="A quote.", new_text="An agent's quote."
        )

        await user.should_see("An agent's quote.")
    assert is_marked(user, 10)


@pytest.mark.integration
async def test_the_agents_edit_is_refused_while_the_tab_has_unsaved_changes(
    user: User, shared_context: Context, checkout: Path
) -> None:
    from haybale_docs_review.farmhands.pages import EditPageTool
    from haywire.api.workbench import FarmhandContext, FarmhandError

    editor = await page_with_a_quote_changed(user, shared_context)
    before = (checkout / PAGE).read_text(encoding="utf-8")

    with pytest.raises(FarmhandError) as refused:
        await EditPageTool().run(
            FarmhandContext(), page=PAGE, old_text="## Second part", new_text="## Part two"
        )

    assert refused.value.code == "unsaved_changes"
    assert (checkout / PAGE).read_text(encoding="utf-8") == before
    save(editor, shared_context)
    await EditPageTool().run(FarmhandContext(), page=PAGE, old_text="## Second part", new_text="## Part two")
    assert "## Part two" in (checkout / PAGE).read_text(encoding="utf-8")
