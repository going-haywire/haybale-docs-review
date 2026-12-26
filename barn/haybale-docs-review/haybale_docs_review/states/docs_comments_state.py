"""DocsCommentsState — the comment threads on the docs of the checkout the studio runs in."""

from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from haybale_docs_review.docsite.anchors import KINDS, Anchor, FoundBy, place
from haybale_docs_review.docsite.page import Page, Stamp, stamp
from haybale_docs_review.signals import DocsCommentsChanged
from haywire.api import Refusal, get_workspace_root
from haywire.api.workbench import AppState, state

logger = logging.getLogger(__name__)

__all__ = [
    "COMMENTS_FILE",
    "Comment",
    "CommentsUnreadable",
    "DocsCommentsState",
    "Placement",
    "Thread",
]

COMMENTS_FILE = Path(".haywire") / "docs-review-comments.json"
"""Where the threads are kept, in the checkout the studio runs in (S2, decision 1)."""

VERSION = 1
"""The shape of the file this library writes; it reads no newer one."""

Side = Literal["person", "agent"]
"""Who wrote a comment: the person in the studio, or an agent through Farmhand."""

Status = Literal["open", "resolved"]

_SIDES = ("person", "agent")
_STATUSES = ("open", "resolved")


@dataclass(frozen=True)
class Comment:
    """One comment of a thread: the first one opens the thread, the rest reply to it.

    Attributes:
        by: ``person`` or ``agent``.
        name: The principal who wrote it, when authentication is on; else ``None``.
        at: When, ISO 8601 in UTC, to the second.
        text: What it says.
    """

    by: Side
    name: str | None
    at: str
    text: str


@dataclass(frozen=True)
class Thread:
    """A comment on a page with its replies, ``open`` until someone resolves it.

    Attributes:
        id: Eight hex characters, never given to another thread of the file.
        path: The page's path in the checkout, POSIX.
        anchor: Where on the page it points, as last found.
        comments: The comment that opened it, then the replies, oldest first.
        status: ``open`` or ``resolved``.
        resolved_by: Who resolved it, ``person`` or ``agent``; ``None`` while open.
        resolved_name: The principal who resolved it, when known.
        resolved_at: When it was resolved, ISO 8601 in UTC.
    """

    id: str
    path: str
    anchor: Anchor
    comments: tuple[Comment, ...]
    status: Status = "open"
    resolved_by: Side | None = None
    resolved_name: str | None = None
    resolved_at: str | None = None

    @property
    def is_open(self) -> bool:
        """Whether it is open."""
        return self.status == "open"


@dataclass(frozen=True)
class Placement:
    """A thread placed on a page as the page is now.

    Attributes:
        thread: The thread.
        start: Its first line now; for an outdated thread, the line it had.
        end: Its last line now; for an outdated thread, the line it had.
        by: How it was found, ``quote`` or ``heading``; ``None`` when it is outdated.
    """

    thread: Thread
    start: int
    end: int
    by: FoundBy | None

    @property
    def outdated(self) -> bool:
        """Whether neither its quote nor its heading path is on the page."""
        return self.by is None


class CommentsUnreadable(Refusal):
    """The comments file exists but cannot be read; it is left as it is, and nothing is written.

    Attributes:
        file: The file.
    """

    def __init__(self, file: Path, problem: str) -> None:
        super().__init__(f"{file}: {problem}")
        self.file = file


@state(
    label="Docs comments",
    description="The comment threads on the docs pages of the checkout the studio runs in, for the docs review",
)
class DocsCommentsState(AppState):
    """The comment threads on this checkout's docs, kept in its `.haywire/docs-review-comments.json`.

    Every session sees the same threads. The file is read when first asked, and again once
    it changed on disk; each change writes it whole and publishes `DocsCommentsChanged` for
    its page. An unreadable file is never overwritten: every call raises
    `CommentsUnreadable` until it is fixed.

    ```python
    thread = comments.start("docs/index.md", block_anchor(page, block), "Too long?")
    comments.reply(thread.id, "Shortened.", by="agent")
    comments.resolve(thread.id)
    comments.placements(page)  # each thread of the page, where it is now
    ```
    """

    def __init__(self) -> None:
        super().__init__()
        self._threads: tuple[Thread, ...] = ()
        self._read: tuple[Path, Stamp] | None = None
        self._problem: CommentsUnreadable | None = None
        # A change reads, changes and writes the file in one step, whichever thread calls.
        self._lock = threading.RLock()

    def on_disable(self) -> None:
        self._threads, self._read, self._problem = (), None, None

    @property
    def file(self) -> Path:
        """The comments file of the checkout the studio runs in."""
        return get_workspace_root() / COMMENTS_FILE

    # -- reading ---------------------------------------------------------------

    def threads(self, path: str | None = None) -> list[Thread]:
        """Return the threads, oldest first: every page's, or only those on the page at ``path``.

        Raises:
            CommentsUnreadable: The file cannot be read.
        """
        with self._lock:
            return [thread for thread in self._load() if path is None or thread.path == path]

    def thread(self, thread_id: str) -> Thread:
        """Return the thread ``thread_id``.

        Raises:
            Refusal: No thread has that id (another session may have cleared it).
            CommentsUnreadable: The file cannot be read.
        """
        with self._lock:
            return self._find(self._load(), thread_id)

    def placements(self, page: Page) -> list[Placement]:
        """Return each thread of ``page`` where it is on the page now, oldest first.

        A thread found by its quote at other lines keeps them in the file, if ``page`` is as
        it is on disk; nothing is published, since only its place moved. A thread found by its
        heading path, or outdated, keeps its anchor as it was.

        Args:
            page: The page, from ``DocsSiteState.page()``.

        Raises:
            CommentsUnreadable: The file cannot be read.
        """
        with self._lock:
            threads = self._load()
            placements, moved = [], {}
            for thread in threads:
                if thread.path != page.path:
                    continue
                found = place(thread.anchor, page)
                if found is None:
                    placements.append(Placement(thread, thread.anchor.start, thread.anchor.end, None))
                    continue
                start, end, by = found
                if by == "quote" and (start, end) != (thread.anchor.start, thread.anchor.end):
                    thread = replace(thread, anchor=replace(thread.anchor, start=start, end=end))
                    moved[thread.id] = thread
                placements.append(Placement(thread, start, end, by))
            if moved and page.is_current():
                try:
                    self._save(tuple(moved.get(thread.id, thread) for thread in threads))
                except OSError:
                    # The file keeps the lines it had; the next placing finds the quote again.
                    logger.warning("Docs review: could not write the moved comments", exc_info=True)
            return placements

    # -- changes ---------------------------------------------------------------

    def start(
        self, path: str, anchor: Anchor, text: str, *, by: Side = "person", name: str | None = None
    ) -> Thread:
        """Start a thread on the page at ``path`` with its first comment.

        Args:
            path: The page's path in the checkout, POSIX.
            anchor: Where on the page it points.
            text: The comment.
            by: ``person`` or ``agent``.
            name: The principal, when authentication is on.

        Raises:
            Refusal: ``text`` is blank.
            CommentsUnreadable: The file cannot be read.
        """
        comment = self._comment(text, by, name)
        with self._lock:
            threads = self._load()
            taken = {thread.id for thread in threads}
            thread_id = secrets.token_hex(4)
            while thread_id in taken:
                thread_id = secrets.token_hex(4)
            thread = Thread(thread_id, path, anchor, (comment,))
            self._change((*threads, thread), path)
            return thread

    def reply(self, thread_id: str, text: str, *, by: Side = "person", name: str | None = None) -> Thread:
        """Add a reply to the thread ``thread_id``; a resolved thread takes replies too.

        Raises:
            Refusal: ``text`` is blank, or no thread has that id.
            CommentsUnreadable: The file cannot be read.
        """
        comment = self._comment(text, by, name)
        return self._update(thread_id, lambda thread: replace(thread, comments=(*thread.comments, comment)))

    def resolve(self, thread_id: str, *, by: Side = "person", name: str | None = None) -> Thread:
        """Resolve the thread ``thread_id``; it stays in the file until its page's resolved threads are cleared.

        Raises:
            Refusal: No thread has that id.
            CommentsUnreadable: The file cannot be read.
        """
        return self._update(
            thread_id,
            lambda thread: replace(
                thread, status="resolved", resolved_by=by, resolved_name=name, resolved_at=_now()
            ),
        )

    def reopen(self, thread_id: str) -> Thread:
        """Open the resolved thread ``thread_id`` again.

        Raises:
            Refusal: No thread has that id.
            CommentsUnreadable: The file cannot be read.
        """
        return self._update(
            thread_id,
            lambda thread: replace(
                thread, status="open", resolved_by=None, resolved_name=None, resolved_at=None
            ),
        )

    def clear_resolved(self, path: str) -> int:
        """Remove the resolved threads of the page at ``path``; return how many there were.

        Raises:
            CommentsUnreadable: The file cannot be read.
        """
        with self._lock:
            threads = self._load()
            kept = tuple(thread for thread in threads if thread.path != path or thread.is_open)
            if len(kept) != len(threads):
                self._change(kept, path)
            return len(threads) - len(kept)

    # -- the file --------------------------------------------------------------

    def _load(self) -> tuple[Thread, ...]:
        file = self.file
        now = stamp(file)
        if self._read == (file, now):
            if self._problem is not None:
                raise self._problem
            return self._threads
        self._read, self._problem, self._threads = (file, now), None, ()
        if now is None:
            return self._threads
        try:
            self._threads = _parse(file.read_text(encoding="utf-8"), file)
        except OSError as exc:
            self._problem = CommentsUnreadable(file, f"cannot be read ({exc.strerror or exc})")
        except CommentsUnreadable as exc:
            self._problem = exc
        if self._problem is not None:
            raise self._problem
        return self._threads

    def _save(self, threads: tuple[Thread, ...]) -> None:
        """Write ``threads`` to a file beside the comments file, then put it in its place."""
        file = self.file
        file.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(_dump(threads))
            os.replace(temporary, file)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        self._threads, self._read, self._problem = threads, (file, stamp(file)), None

    def _change(self, threads: tuple[Thread, ...], path: str) -> None:
        self._save(threads)
        # Only a container-built state has a dispatcher; one built alone (a test) stays silent.
        if hasattr(self, "_dispatcher"):
            self._signal_emit(DocsCommentsChanged(path=path))

    def _update(self, thread_id: str, change: Any) -> Thread:
        with self._lock:
            threads = self._load()
            changed = change(self._find(threads, thread_id))
            self._change(tuple(changed if t.id == thread_id else t for t in threads), changed.path)
            return changed

    @staticmethod
    def _find(threads: tuple[Thread, ...], thread_id: str) -> Thread:
        for thread in threads:
            if thread.id == thread_id:
                return thread
        raise Refusal(f"No comment thread {thread_id!r}: it may have been cleared.")

    @staticmethod
    def _comment(text: str, by: Side, name: str | None) -> Comment:
        if not text.strip():
            raise Refusal("A comment needs text.")
        return Comment(by, name, _now(), text.strip())


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _dump(threads: tuple[Thread, ...]) -> str:
    data = {"version": VERSION, "threads": [_thread_data(thread) for thread in threads]}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _thread_data(thread: Thread) -> dict[str, Any]:
    anchor = thread.anchor
    resolved = (
        None
        if thread.resolved_at is None
        else {"by": thread.resolved_by, "name": thread.resolved_name, "at": thread.resolved_at}
    )
    return {
        "id": thread.id,
        "path": thread.path,
        "anchor": {
            "kind": anchor.kind,
            "start": anchor.start,
            "end": anchor.end,
            "quote": anchor.quote,
            "headings": list(anchor.headings),
        },
        "status": thread.status,
        "comments": [
            {"by": comment.by, "name": comment.name, "at": comment.at, "text": comment.text}
            for comment in thread.comments
        ],
        "resolved": resolved,
    }


def _parse(raw: str, file: Path) -> tuple[Thread, ...]:
    """Read the file's text into threads.

    Raises:
        CommentsUnreadable: It is not JSON, a newer version, or not the shape this library writes.
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CommentsUnreadable(file, f"not JSON (line {exc.lineno}: {exc.msg})") from exc
    reader = _Reader(file)
    version = reader.field(data, "version", int, "the file")
    if version > VERSION:
        raise CommentsUnreadable(file, f"version {version} is newer than this library reads ({VERSION})")
    return tuple(
        reader.thread(item, index)
        for index, item in enumerate(reader.field(data, "threads", list, "the file"))
    )


class _Reader:
    """Checks each value of the file against the shape this library writes, naming where one is wrong."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def field(self, data: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
        if not isinstance(data, dict):
            raise CommentsUnreadable(self.file, f"{where} is not an object")
        value = data.get(key)
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise CommentsUnreadable(self.file, f"{where} has no valid {key!r}")
        return value

    def choice(self, data: Any, key: str, choices: tuple[str, ...], where: str) -> Any:
        value = self.field(data, key, str, where)
        if value not in choices:
            raise CommentsUnreadable(self.file, f"{where} has {key!r} {value!r}, not one of {choices}")
        return value

    def thread(self, data: Any, index: int) -> Thread:
        where = f"thread {index + 1}"
        raw_anchor = self.field(data, "anchor", dict, where)
        anchor_where = f"the anchor of {where}"
        headings = self.field(raw_anchor, "headings", list, anchor_where)
        if not all(isinstance(heading, str) for heading in headings):
            raise CommentsUnreadable(self.file, f"{anchor_where} has a heading that is not text")
        anchor = Anchor(
            kind=self.choice(raw_anchor, "kind", KINDS, anchor_where),
            start=self.field(raw_anchor, "start", int, anchor_where),
            end=self.field(raw_anchor, "end", int, anchor_where),
            quote=self.field(raw_anchor, "quote", str, anchor_where),
            headings=tuple(headings),
        )
        comments = tuple(
            self.comment(item, f"comment {number + 1} of {where}")
            for number, item in enumerate(self.field(data, "comments", list, where))
        )
        if not comments:
            raise CommentsUnreadable(self.file, f"{where} has no comment")
        resolved = data.get("resolved")
        if resolved is not None and not isinstance(resolved, dict):
            raise CommentsUnreadable(self.file, f"{where} has no valid 'resolved'")
        status = self.choice(data, "status", _STATUSES, where)
        return Thread(
            id=self.field(data, "id", str, where),
            path=self.field(data, "path", str, where),
            anchor=anchor,
            comments=comments,
            status=status,
            resolved_by=None if resolved is None else self.choice(resolved, "by", _SIDES, where),
            resolved_name=None
            if resolved is None
            else self.field(resolved, "name", (str, type(None)), where),
            resolved_at=None if resolved is None else self.field(resolved, "at", str, where),
        )

    def comment(self, data: Any, where: str) -> Comment:
        return Comment(
            by=self.choice(data, "by", _SIDES, where),
            name=self.field(data, "name", (str, type(None)), where),
            at=self.field(data, "at", str, where),
            text=self.field(data, "text", str, where),
        )
