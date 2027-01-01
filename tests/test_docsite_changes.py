"""What git says of the pages: the blocks changed since the last commit, generated pages, the branch.

Real git on the fixture site committed in a temporary repository (the ``repo`` fixture): git
is a program at the edge of the process, and a fake of it would test nothing. The expected
blocks are the fixture page's, by their first lines (``test_docsite_blocks``).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import GENERATED, git
from haybale_docs_review.docsite.blocks import split_blocks
from haybale_docs_review.docsite.changes import Branch, Changes, branch, changes, find_repo, is_ignored
from haybale_docs_review.docsite.page import stamp
from haybale_docs_review.states.docs_site_state import DocsSiteState

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

PAGE = "docs/guide/page.md"


def edit(root: Path, path: str, old: str, new: str) -> str:
    file = root / path
    text = file.read_text(encoding="utf-8").replace(old, new, 1)
    file.write_text(text, encoding="utf-8")
    return text


def marked(root: Path, path: str) -> set[int]:
    repo = find_repo(root)
    assert repo is not None
    found = changes(repo, path)
    assert found is not None
    return found.marked(split_blocks((root / path).read_text(encoding="utf-8")))


def test_a_committed_page_has_no_changed_block(repo: Path) -> None:
    found = find_repo(repo)
    assert found is not None

    assert changes(found, PAGE) == Changes()
    assert marked(repo, PAGE) == set()


def test_a_changed_line_marks_its_block_only(repo: Path) -> None:
    edit(repo, PAGE, "> A second quote.", "> A second quote, changed.")

    assert marked(repo, PAGE) == {10}


def test_lines_only_removed_mark_the_block_after_them(repo: Path) -> None:
    """The paragraph on lines 7–8 goes, with its blank line: the quotes now start at line 7."""
    edit(repo, PAGE, "A paragraph line\n- with a list right under it\n\n", "")

    assert marked(repo, PAGE) == {7}


def test_lines_removed_at_the_end_mark_the_last_block(repo: Path) -> None:
    edit(repo, PAGE, "- [x] done\n- [ ] open\n", "- [x] done\n")

    assert marked(repo, PAGE) == {35}


def test_a_blank_line_added_between_blocks_marks_the_block_after_it(repo: Path) -> None:
    edit(repo, PAGE, "> A quote.\n", "\n> A quote.\n")

    assert marked(repo, PAGE) == {11}


def test_a_page_git_does_not_track_has_every_block_marked(repo: Path) -> None:
    (repo / "docs" / "extra.md").write_text("# Extra\n\nA paragraph.\n", encoding="utf-8")

    assert marked(repo, "docs/extra.md") == {1, 3}


def test_the_state_marks_follow_a_commit(repo: Path) -> None:
    """S4, decision 4: a commit moves ``HEAD``'s log, and the marks are asked for again."""
    state = DocsSiteState()
    edit(repo, PAGE, "> A quote.", "> A changed quote.")
    changed = state.changes(PAGE)
    assert changed is not None and changed.lines == {10}
    head = state.head_stamp()

    git(repo, "commit", "-q", "-am", "Change a quote")

    assert state.head_stamp() != head
    assert state.changes(PAGE) == Changes()


def test_asking_git_writes_nothing_to_the_repository(repo: Path) -> None:
    """Design 13 a: not even the stat data of a page touched but not changed, which ``git diff`` writes."""
    index = repo / ".git" / "index"
    later = (index.stat().st_mtime_ns // 1_000_000_000 + 5) * 1_000_000_000
    os.utime(repo / PAGE, ns=(later, later))
    before = stamp(index)

    state = DocsSiteState()
    assert state.changes(PAGE) == Changes()
    state.is_generated(PAGE)
    state.branch()

    assert stamp(index) == before


def test_a_page_git_ignores_is_generated(repo: Path) -> None:
    found = find_repo(repo)
    assert found is not None

    assert is_ignored(found, GENERATED)
    assert not is_ignored(found, PAGE)
    assert DocsSiteState().is_generated(GENERATED)
    assert DocsSiteState().changes(GENERATED) is None


def test_a_page_git_tracks_is_not_generated_whatever_the_ignore_file_says(repo: Path) -> None:
    (repo / ".gitignore").write_text(f"{GENERATED}\n{PAGE}\n", encoding="utf-8")

    assert not DocsSiteState().is_generated(PAGE)


def test_the_branch_is_the_default_one_on_master(repo: Path) -> None:
    found = find_repo(repo)
    assert found is not None

    assert branch(found) == Branch("master", default=True)


def test_another_branch_is_not_the_default(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "docs/review")
    found = find_repo(repo)
    assert found is not None

    assert branch(found) == Branch("docs/review", default=False)


def test_origins_head_names_the_default_branch(repo: Path) -> None:
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    found = find_repo(repo)
    assert found is not None

    assert branch(found) == Branch("master", default=False)
    git(repo, "checkout", "-q", "-b", "trunk")
    assert branch(found) == Branch("trunk", default=True)


def test_a_detached_head_is_no_branch(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    found = find_repo(repo)
    assert found is not None

    assert branch(found) == Branch(None, default=False)


def test_the_state_branch_follows_a_checkout(repo: Path) -> None:
    state = DocsSiteState()
    assert state.branch() == Branch("master", default=True)

    git(repo, "checkout", "-q", "-b", "feature")

    assert state.branch() == Branch("feature", default=False)
