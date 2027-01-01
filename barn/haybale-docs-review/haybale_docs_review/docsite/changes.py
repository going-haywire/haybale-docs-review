"""What git says about the checkout's pages: which lines changed since the last commit, which
pages are generated, and the branch the edits land on.

Read-only (design 13 a): every call is a git command that writes nothing, run with
``--no-optional-locks`` and ``GIT_OPTIONAL_LOCKS=0``, and with a timeout. The changed lines
come from the plumbing ``git diff-index``, not ``git diff``: ``git diff HEAD`` rewrites the
index to refresh a file's stat data once the file was touched, whatever the two settings say
(git 2.46), and ``diff-index`` never refreshes it. A checkout git cannot read (no git
installed, no repository, a command that fails or hangs) has no changes, no generated pages
and no branch: each function answers ``None`` or nothing, and the docs review works as
before.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from haybale_docs_review.docsite.blocks import Block

logger = logging.getLogger(__name__)

TIMEOUT_S = 5.0
"""How long one git command may take before its answer is given up."""

DEFAULT_NAMES = ("master", "main")
"""The default branch's names when the checkout has no ``origin/HEAD`` to say which it is."""

_LOCATION = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)
"""Variables that point git at another repository (a hook sets them): the checkout is the one asked."""

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


@dataclass(frozen=True)
class Repo:
    """The git repository the checkout is in.

    Attributes:
        root: The checkout, where each command runs.
        head_log: The file git appends to each time ``HEAD`` moves (a commit, a reset, a
            checkout, a merge): its stamp tells that the last commit changed.
    """

    root: Path
    head_log: Path


@dataclass(frozen=True)
class Branch:
    """The branch the checkout has out.

    Attributes:
        name: Its name; ``None`` when ``HEAD`` is detached.
        default: Whether it is the repository's default branch: ``origin/HEAD``'s, or
            ``master`` or ``main`` without one.
    """

    name: str | None
    default: bool


@dataclass(frozen=True)
class Changes:
    """How a page differs from the last commit.

    Attributes:
        new: The page is not in the last commit: every line is new.
        lines: The lines of the page now that are changed or added, 1-based.
        removals: For each place where lines were only removed, the line before it
            (0 for the top of the file).
    """

    new: bool = False
    lines: frozenset[int] = frozenset()
    removals: tuple[int, ...] = ()

    def marked(self, blocks: Sequence[Block]) -> set[int]:
        """Return the first line of each block that differs, of ``blocks`` in their order.

        A changed line between two blocks (a blank line, front matter) and a removal mark the
        block after it; a removal after the last block marks the last one.
        """
        if not blocks:
            return set()
        if self.new:
            return {block.start for block in blocks}
        marked = set()
        for line in (*self.lines, *(removed + 1 for removed in self.removals)):
            found = next((block for block in blocks if line <= block.end), blocks[-1])
            marked.add(found.start)
        return marked


def find_repo(root: Path) -> Repo | None:
    """Return the repository the checkout at ``root`` is in, or ``None`` when git cannot read one."""
    out = _git(root, "rev-parse", "--git-path", "logs/HEAD")
    if out is None or not out.strip():
        return None
    return Repo(root, (root / out.strip()).resolve())


def changes(repo: Repo, path: str) -> Changes | None:
    """Return how the page at ``path`` differs from the last commit; ``None`` when git cannot tell.

    Args:
        repo: The checkout's repository.
        path: The page's path in the checkout, POSIX.
    """
    tracked = _git(repo.root, "ls-files", "--", path)
    if tracked is None:
        return None
    if not tracked.strip():
        return Changes(new=True)
    diff = _git(
        repo.root,
        "diff-index",
        "-p",
        "--no-ext-diff",
        "--no-textconv",
        "--no-color",
        "-U0",
        "HEAD",
        "--",
        path,
    )
    if diff is None:
        return None
    lines: set[int] = set()
    removals: list[int] = []
    for hunk in _HUNK.finditer(diff):
        start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
        if count:
            lines.update(range(start, start + count))
        else:
            removals.append(start)
    return Changes(lines=frozenset(lines), removals=tuple(removals))


def is_ignored(repo: Repo, path: str) -> bool:
    """Return whether git ignores the page at ``path``: a generated page (S4, decision 3).

    A page git tracks is never ignored, whatever the ignore files say.
    """
    done = _run(repo.root, "check-ignore", "--quiet", "--", path)
    return done is not None and done.returncode == 0


def branch(repo: Repo) -> Branch | None:
    """Return the branch the checkout has out, or ``None`` when git cannot tell."""
    head = _run(repo.root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if head is None or head.returncode not in (0, 1):
        return None
    name = head.stdout.strip() if head.returncode == 0 else ""
    if not name:
        return Branch(None, default=False)
    origin = _git(repo.root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    origin = (origin or "").strip()
    default = origin.split("/", 1)[1] == name if "/" in origin else name in DEFAULT_NAMES
    return Branch(name, default)


def _git(root: Path, *args: str) -> str | None:
    """Run a read-only git command in ``root``: its output when it succeeds, else ``None``."""
    done = _run(root, *args)
    if done is None or done.returncode != 0:
        return None
    return done.stdout


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """Run a read-only git command in ``root``; ``None`` when git is missing or does not answer in time."""
    env = {key: value for key, value in os.environ.items() if key not in _LOCATION}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["LC_ALL"] = "C"
    try:
        done = subprocess.run(
            ["git", "--no-optional-locks", *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Docs review: git %s in %s did not run: %s", args[0], root, exc)
        return None
    if done.returncode > 1:
        logger.debug("Docs review: git %s in %s: %s", args[0], root, done.stderr.strip())
    return done
