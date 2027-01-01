"""The docs page's styles: what the site's renderer adds to ``hw-doc``, from theme tokens only.

``hw-doc`` (the studio's style for rendered Markdown) sets text, headings, code and inline
code; this adds what the site's extensions emit and ``ui.markdown`` never does: admonitions,
``details``, tables, task lists, heading permalinks; and the block gutter with its comment
and edit buttons, a block open in its editor, the threads beside the blocks and the outdated
ones above them. The threads' column
beside the blocks takes room only while the page column has ``WITH_SIDE_CLASS``: a page with no
thread beside a block keeps its whole width for the text. Scoped under
``.hw-docs-page``, the page editor's own class, written twice: the shell colours every element
of an editor's area with ``.hw-panel *:not(.hw-cm-isolate):not(.hw-cm-isolate *)``, specificity
(0,3,0), so a colour set here must weigh more than that, and on the elements themselves, since
that rule beats any colour they would inherit.
"""

from __future__ import annotations

PAGE_CLASS = "hw-docs-page"
WITH_SIDE_CLASS = "hw-docs-with-side"
CHANGED_CLASS = "hw-docs-changed"
"""A block's bar with this class marks the block as changed since the last commit."""
_SCOPE = f".{PAGE_CLASS}.{PAGE_CLASS}"

_ADMONITION_TONES = {
    "note": "--hw-info",
    "info": "--hw-info",
    "abstract": "--hw-info",
    "tip": "--hw-positive",
    "success": "--hw-positive",
    "question": "--hw-info",
    "warning": "--hw-warning",
    "failure": "--hw-danger",
    "danger": "--hw-danger",
    "bug": "--hw-danger",
    "example": "--hw-accent",
    "quote": "--hw-text-muted",
}


def _tones() -> str:
    rules = []
    for kind, token in _ADMONITION_TONES.items():
        rules.append(
            f"{_SCOPE} .admonition.{kind}, {_SCOPE} details.{kind} {{ border-left-color: var({token}); }}"
        )
    return "\n".join(rules)


PAGE_CSS = f"""
/* No scroll anchoring of the browser's own: the editor puts the block pressed back in place itself. */
{_SCOPE} {{ max-width: 60rem; overflow-anchor: none; }}
{_SCOPE}.{WITH_SIDE_CLASS} {{ max-width: 79rem; }}
{_SCOPE} .hw-docs-block {{ padding: 2px 0; border-radius: 3px; }}
{_SCOPE} .hw-docs-block:hover {{ background: var(--hw-bg-hover); }}
{_SCOPE} .hw-docs-block .hw-docs-gutter {{
  width: 3.5em; flex-shrink: 0; padding: 0.55em 0.75em 0 0; text-align: right;
  font-family: var(--hw-font-mono, monospace); font-size: 11px; user-select: none;
}}
{_SCOPE} .hw-docs-block .hw-docs-gutter, {_SCOPE} .hw-docs-block .hw-docs-gutter * {{ color: var(--hw-text-dim); }}
{_SCOPE} .hw-docs-block:hover .hw-docs-gutter, {_SCOPE} .hw-docs-block:hover .hw-docs-gutter * {{
  color: var(--hw-text-muted);
}}
/* The comment and edit buttons: quiet until their block is hovered or one has the keyboard's focus. */
{_SCOPE} .hw-docs-block .hw-docs-comment, {_SCOPE} .hw-docs-block .hw-docs-edit {{
  visibility: hidden; margin-top: 2px;
}}
{_SCOPE} .hw-docs-block:hover .hw-docs-comment, {_SCOPE} .hw-docs-block:hover .hw-docs-edit,
{_SCOPE} .hw-docs-block .hw-docs-comment:focus-visible,
{_SCOPE} .hw-docs-block .hw-docs-edit:focus-visible {{ visibility: visible; }}
/* The bar beside a block that differs from the last commit; room kept for it on every block. */
{_SCOPE} .hw-docs-block .hw-docs-bar {{
  width: 3px; flex-shrink: 0; align-self: stretch; margin: 3px 6px 3px 0; border-radius: 2px;
}}
{_SCOPE} .hw-docs-block .hw-docs-bar.{CHANGED_CLASS} {{ background: var(--hw-info); }}
/* A block open for editing: its lines in an editor as high as they are. */
{_SCOPE} .hw-docs-block .hw-docs-editing {{ padding: 2px 0 4px; }}
{_SCOPE} .hw-docs-block .hw-docs-cm {{
  min-height: 1.6em; border: 1px solid var(--hw-border); border-radius: 3px; overflow: hidden;
}}
/* The threads' column: up to 18rem, less in a narrow tab, and none while no thread sits beside a block. */
{_SCOPE} .hw-docs-block .hw-docs-side {{
  width: clamp(12rem, 30%, 18rem); flex-shrink: 0; padding: 2px 0 2px 0.75rem;
}}
{_SCOPE}:not(.{WITH_SIDE_CLASS}) .hw-docs-block .hw-docs-side {{ display: none; }}
{_SCOPE} .hw-docs-outdated {{ padding-left: 3.5em; }}
{_SCOPE} .hw-docs-outdated:not(:empty) {{ margin-bottom: 0.75rem; }}
{_SCOPE} .hw-docs-thread {{
  padding: 4px 8px; border: 1px solid var(--hw-border); border-radius: 4px;
  background: var(--hw-bg-surface);
}}
{_SCOPE} .hw-docs-thread.hw-docs-thread-resolved {{ border-style: dashed; opacity: 0.75; }}
{_SCOPE} .hw-docs-thread .hw-docs-quote {{
  padding-left: 6px; border-left: 2px solid var(--hw-accent); font-size: 11px; white-space: pre-wrap;
  overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical;
  overflow: hidden;
}}
{_SCOPE} .hw-docs-thread .hw-docs-quote {{ color: var(--hw-text-muted); }}
{_SCOPE} .hw-docs-thread .hw-docs-comment-text {{
  font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere;
}}
{_SCOPE} .hw-docs-thread .hw-docs-moved, {_SCOPE} .hw-docs-outdated .hw-docs-moved {{ color: var(--hw-warning); }}
{_SCOPE} .hw-doc h1 {{ font-size: 18px; }}
{_SCOPE} .hw-doc h2 {{ font-size: 15px; }}
{_SCOPE} .hw-doc table {{ border-collapse: collapse; margin: 0.5em 0; display: block; overflow-x: auto; }}
{_SCOPE} .hw-doc th, {_SCOPE} .hw-doc td {{
  border: 1px solid var(--hw-border); padding: 3px 8px; text-align: left; vertical-align: top;
}}
{_SCOPE} .hw-doc th {{ background: var(--hw-bg-surface); font-weight: 600; }}
{_SCOPE} .hw-doc blockquote {{
  margin: 0.5em 0; padding: 0 0 0 0.8em; border-left: 3px solid var(--hw-border-strong);
}}
{_SCOPE} .hw-doc blockquote, {_SCOPE} .hw-doc blockquote * {{ color: var(--hw-text-muted); }}
{_SCOPE} .hw-doc .admonition, {_SCOPE} .hw-doc details {{
  margin: 0.6em 0; padding: 4px 10px; border: 1px solid var(--hw-border);
  border-left: 3px solid var(--hw-info); border-radius: 4px; background: var(--hw-bg-surface);
}}
{_SCOPE} .hw-doc .admonition-title, {_SCOPE} .hw-doc details > summary {{
  margin: 0.2em 0; font-weight: 600;
}}
{_SCOPE} .hw-doc details > summary {{ cursor: pointer; }}
{_tones()}
{_SCOPE} .hw-doc ul.task-list {{ list-style: none; padding-left: 1.2em; }}
{_SCOPE} .hw-doc .task-list-control input {{ margin-right: 0.4em; }}
{_SCOPE} .hw-doc dt {{ font-weight: 600; }}
{_SCOPE} .hw-doc dd {{ margin: 0 0 0.4em 1.2em; }}
{_SCOPE} .hw-doc img {{ max-width: 100%; }}
{_SCOPE} .hw-docs-block .hw-docs-snippet {{
  font-family: var(--hw-font-mono, monospace); font-size: 11px; margin: -0.2em 0 0.4em;
}}
{_SCOPE} .hw-docs-block .hw-docs-snippet, {_SCOPE} .hw-docs-block .hw-docs-snippet * {{
  color: var(--hw-text-muted);
}}
/* Links last: one in a quote keeps the link's colour (same weight, later rule). */
{_SCOPE} .hw-doc a, {_SCOPE} .hw-docs-block .hw-docs-snippet .hw-docs-source {{
  color: var(--hw-accent); cursor: pointer;
  text-decoration: underline; text-underline-offset: 2px;
  text-decoration-color: color-mix(in srgb, var(--hw-accent) 45%, transparent);
}}
{_SCOPE} .hw-doc a:hover, {_SCOPE} .hw-docs-block .hw-docs-snippet .hw-docs-source:hover {{
  color: var(--hw-accent-hover); text-decoration-color: currentColor;
}}
{_SCOPE} .hw-doc a code {{ color: inherit; }}
{_SCOPE} .hw-doc a.headerlink {{
  margin-left: 0.4em; color: var(--hw-text-dim); text-decoration: none; visibility: hidden;
}}
{_SCOPE} .hw-doc h1:hover a.headerlink, {_SCOPE} .hw-doc h2:hover a.headerlink,
{_SCOPE} .hw-doc h3:hover a.headerlink, {_SCOPE} .hw-doc h4:hover a.headerlink,
{_SCOPE} .hw-doc h5:hover a.headerlink, {_SCOPE} .hw-doc h6:hover a.headerlink {{ visibility: visible; }}
"""
"""The page editor's stylesheet, drawn once per tab inside its container."""
