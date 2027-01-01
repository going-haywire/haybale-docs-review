"""The docs review's signals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from haywire.api.workbench import RevealSignal, Signal


@dataclass(frozen=True, kw_only=True)
class RevealDocsPage(RevealSignal):
    """Ask the docs review to show a page of the site, at a line if one is given.

    Names no editor: ``DocsPageEditor`` claims it with ``@reveal_on``, so a publisher needs
    no import of the editor. The page's path is ``binding_id``, as ``RevealSource`` carries
    its file; a second field would hold the same string.

    Session-local and fire-and-forget: with no docs review installed nothing answers.

    Attributes:
        binding_id: The page's path in the checkout, POSIX
            (``docs/collaboration/workflow.md``). Required.
        label: The tab's title when the reveal opens one; falls back to the editor's label.
        line: The line of the page to show, 1-based, front matter counted; ``None`` for the
            top.

    Example::

        # Open the page, or bring its tab forward, at the top.
        context.session.publish(RevealDocsPage(binding_id="docs/index.md", label="Home"))
        # The same, scrolled to the block that holds line 12.
        context.session.publish(RevealDocsPage(binding_id="docs/index.md", line=12))
    """

    binding_id: str = field()
    line: int | None = None


@dataclass(frozen=True, kw_only=True)
class DocsCommentsChanged(Signal):
    """The comment threads of a page changed: one started, answered, resolved, reopened or cleared.

    Cross-session: every session's tab of the page draws its threads again, reading them from
    ``DocsCommentsState``. ``DocsCommentsState`` publishes it after each change it writes.

    Attributes:
        path: The page whose threads changed, its path in the checkout, POSIX
            (``docs/collaboration/workflow.md``), as ``RevealDocsPage`` names it.

    Example::

        @react_on(DocsCommentsChanged)
        def _on_comments(self, context: SessionContext, event: DocsCommentsChanged) -> None:
            if event.path == self.path:
                self._draw_threads()
    """

    cross_session: ClassVar[bool] = True

    path: str


@dataclass(frozen=True, kw_only=True)
class DocsPageChanged(Signal):
    """A page of the site was written: saved from a tab, or changed by the agent's ``edit_page``.

    Cross-session: every session's tab of the page compares the page with the disk again and
    takes the new text, or, over unsaved changes, marks itself *changed on disk*.
    ``DocsSiteState.write`` publishes it after each write; a change made outside the studio
    (an editor, git) reaches the tabs through their watch instead.

    Attributes:
        path: The page written, its path in the checkout, POSIX
            (``docs/collaboration/workflow.md``), as ``RevealDocsPage`` names it.

    Example::

        @react_on(DocsPageChanged)
        def _on_page_changed(self, context: SessionContext, event: DocsPageChanged) -> None:
            if event.path == self.path:
                self._check()
    """

    cross_session: ClassVar[bool] = True

    path: str
