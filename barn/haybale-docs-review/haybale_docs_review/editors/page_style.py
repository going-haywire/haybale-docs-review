"""The docs page's styles: what the site's renderer adds to ``hw-doc``, from theme tokens only.

``hw-doc`` (the studio's style for rendered Markdown) sets text, headings, code and inline
code; this adds what the site's extensions emit and ``ui.markdown`` never does: admonitions,
``details``, tables, task lists, heading permalinks and the block gutter. Scoped under
``.hw-docs-page``, the page editor's own class.
"""

from __future__ import annotations

PAGE_CLASS = "hw-docs-page"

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
            f".{PAGE_CLASS} .admonition.{kind}, .{PAGE_CLASS} details.{kind} {{ border-left-color: var({token}); }}"
        )
    return "\n".join(rules)


PAGE_CSS = f"""
.{PAGE_CLASS} .hw-docs-block {{ padding: 2px 0; border-radius: 3px; }}
.{PAGE_CLASS} .hw-docs-block:hover {{ background: var(--hw-bg-hover); }}
.{PAGE_CLASS} .hw-docs-gutter {{
  width: 3.5em; flex-shrink: 0; padding: 0.55em 0.75em 0 0; text-align: right;
  font-family: var(--hw-font-mono, monospace); font-size: 11px; color: var(--hw-text-dim);
  user-select: none;
}}
.{PAGE_CLASS} .hw-docs-block:hover .hw-docs-gutter {{ color: var(--hw-text-muted); }}
.{PAGE_CLASS} .hw-doc h1 {{ font-size: 18px; }}
.{PAGE_CLASS} .hw-doc h2 {{ font-size: 15px; }}
.{PAGE_CLASS} .hw-doc a, .{PAGE_CLASS} .hw-docs-snippet .hw-docs-source {{
  color: var(--hw-accent); cursor: pointer;
  text-decoration: underline; text-underline-offset: 2px;
  text-decoration-color: color-mix(in srgb, var(--hw-accent) 45%, transparent);
}}
.{PAGE_CLASS} .hw-doc a:hover, .{PAGE_CLASS} .hw-docs-snippet .hw-docs-source:hover {{
  color: var(--hw-accent-hover); text-decoration-color: currentColor;
}}
.{PAGE_CLASS} .hw-doc a code {{ color: inherit; }}
.{PAGE_CLASS} .hw-doc a.headerlink {{
  margin-left: 0.4em; color: var(--hw-text-dim); text-decoration: none; visibility: hidden;
}}
.{PAGE_CLASS} .hw-doc h1:hover a.headerlink, .{PAGE_CLASS} .hw-doc h2:hover a.headerlink,
.{PAGE_CLASS} .hw-doc h3:hover a.headerlink, .{PAGE_CLASS} .hw-doc h4:hover a.headerlink,
.{PAGE_CLASS} .hw-doc h5:hover a.headerlink, .{PAGE_CLASS} .hw-doc h6:hover a.headerlink {{ visibility: visible; }}
.{PAGE_CLASS} .hw-doc table {{ border-collapse: collapse; margin: 0.5em 0; display: block; overflow-x: auto; }}
.{PAGE_CLASS} .hw-doc th, .{PAGE_CLASS} .hw-doc td {{
  border: 1px solid var(--hw-border); padding: 3px 8px; text-align: left; vertical-align: top;
}}
.{PAGE_CLASS} .hw-doc th {{ background: var(--hw-bg-surface); font-weight: 600; }}
.{PAGE_CLASS} .hw-doc blockquote {{
  margin: 0.5em 0; padding: 0 0 0 0.8em; border-left: 3px solid var(--hw-border-strong);
  color: var(--hw-text-muted);
}}
.{PAGE_CLASS} .hw-doc .admonition, .{PAGE_CLASS} .hw-doc details {{
  margin: 0.6em 0; padding: 4px 10px; border: 1px solid var(--hw-border);
  border-left: 3px solid var(--hw-info); border-radius: 4px; background: var(--hw-bg-surface);
}}
.{PAGE_CLASS} .hw-doc .admonition-title, .{PAGE_CLASS} .hw-doc details > summary {{
  margin: 0.2em 0; font-weight: 600;
}}
.{PAGE_CLASS} .hw-doc details > summary {{ cursor: pointer; }}
{_tones()}
.{PAGE_CLASS} .hw-doc ul.task-list {{ list-style: none; padding-left: 1.2em; }}
.{PAGE_CLASS} .hw-doc .task-list-control input {{ margin-right: 0.4em; }}
.{PAGE_CLASS} .hw-doc dt {{ font-weight: 600; }}
.{PAGE_CLASS} .hw-doc dd {{ margin: 0 0 0.4em 1.2em; }}
.{PAGE_CLASS} .hw-doc img {{ max-width: 100%; }}
.{PAGE_CLASS} .hw-docs-snippet {{
  font-family: var(--hw-font-mono, monospace); font-size: 11px; color: var(--hw-text-muted);
  margin: -0.2em 0 0.4em;
}}
"""
"""The page editor's stylesheet, drawn once per tab inside its container."""
