"""The page's colours hold inside the studio's editor area.

The shell colours every element of an editor's area with one rule (core's ``STATIC_CSS``,
``.hw-panel *:not(...)``). A colour the page sets on an element loses to it unless the page's
selector weighs more: the live check found links drawn in body text for that reason.
"""

from __future__ import annotations

import re

from haywire.ui.app.shell import STATIC_CSS

from haybale_docs_review.editors.page_style import PAGE_CSS

_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_SETS_COLOUR = re.compile(r"(?<![-\w])color\s*:")
_FUNCTIONAL = ("not", "is", "has")


def _split(selectors: str) -> list[str]:
    """Split a selector list at its top-level commas."""
    parts, depth, start = [], 0, 0
    for i, char in enumerate(selectors):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(selectors[start:i])
            start = i + 1
    parts.append(selectors[start:])
    return [part.strip() for part in parts if part.strip()]


def _specificity(selector: str) -> tuple[int, int, int]:
    """Specificity of one complex selector, as Selectors Level 4 counts it."""
    ids = classes = types = 0
    i = 0
    while i < len(selector):
        char = selector[i]
        name = re.match(r"::?([\w-]+)\(", selector[i:])
        if name:
            open_at = i + name.end()
            depth, j = 1, open_at
            while depth:
                depth += {"(": 1, ")": -1}.get(selector[j], 0)
                j += 1
            if name.group(1) in _FUNCTIONAL:
                inner = [_specificity(part) for part in _split(selector[open_at : j - 1])]
                best = max(inner, default=(0, 0, 0))
                ids, classes, types = ids + best[0], classes + best[1], types + best[2]
            elif name.group(1) != "where":
                classes += 1
            i = j
        elif selector.startswith("::", i):
            types += 1
            i += 2 + len(re.match(r"[\w-]*", selector[i + 2 :]).group(0))
        elif char == "#":
            ids += 1
            i += 1 + len(re.match(r"[\w-]*", selector[i + 1 :]).group(0))
        elif char in ".:":
            classes += 1
            i += 1 + len(re.match(r"[\w-]*", selector[i + 1 :]).group(0))
        elif char == "[":
            classes += 1
            i = selector.index("]", i) + 1
        elif re.match(r"[A-Za-z]", char):
            types += 1
            i += len(re.match(r"[\w-]*", selector[i:]).group(0))
        else:
            i += 1
    return ids, classes, types


def _panel_rule() -> tuple[str, tuple[int, int, int]]:
    """Core's rule that colours every element of an editor's area, and its weight."""
    for selectors, body in _RULE.findall(STATIC_CSS):
        for selector in _split(selectors):
            if selector.startswith(".hw-panel *") and _SETS_COLOUR.search(body):
                return selector, _specificity(selector)
    raise AssertionError("core's STATIC_CSS has no `.hw-panel *` colour rule any more")


def test_the_specificity_count_matches_the_selectors_spec_examples():
    """The examples of Selectors Level 4, section 17, count as the spec says."""
    assert _specificity("*") == (0, 0, 0)
    assert _specificity("li") == (0, 0, 1)
    assert _specificity("ul li") == (0, 0, 2)
    assert _specificity("UL OL+LI") == (0, 0, 3)
    assert _specificity("H1 + *[REL=up]") == (0, 1, 1)
    assert _specificity("UL OL LI.red") == (0, 1, 3)
    assert _specificity("LI.red.level") == (0, 2, 1)
    assert _specificity("#x34y") == (1, 0, 0)
    assert _specificity("#s12:not(FOO)") == (1, 0, 1)
    assert _specificity(".foo :is(.bar, #baz)") == (1, 1, 0)


def test_every_colour_the_page_sets_outweighs_the_shells_panel_rule():
    panel, weight = _panel_rule()
    light = [
        f"{selector} {_specificity(selector)}"
        for selectors, body in _RULE.findall(PAGE_CSS)
        if _SETS_COLOUR.search(body)
        for selector in _split(selectors)
        if _specificity(selector) <= weight
    ]
    assert not light, f"these lose to {panel} {weight}: {light}"


def test_links_and_the_gutter_set_a_colour_of_their_own():
    """The elements the panel rule recolours carry a colour rule, not only their container."""
    coloured = {
        selector.split()[-1]
        for selectors, body in _RULE.findall(PAGE_CSS)
        if _SETS_COLOUR.search(body)
        for selector in _split(selectors)
    }
    assert {"a", ".hw-docs-gutter", ".hw-docs-source"} <= coloured
