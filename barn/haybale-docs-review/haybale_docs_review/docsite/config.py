"""Reading ``mkdocs.yml``: the site's name, where its pages are, its menu and its renderer.

The file is read with ruamel.yaml in round-trip mode, the reader that will also write the
menu back. That reader keeps a tag it does not know as a ``TaggedScalar``; turning the
settings into plain values for Python-Markdown imports what a ``!!python/name:`` tag names,
as mkdocs does, and refuses any other tag.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import markdown
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedBase, TaggedScalar
from ruamel.yaml.error import MarkedYAMLError, YAMLError

CONFIG_FILE = "mkdocs.yml"

PYTHON_NAME = "tag:yaml.org,2002:python/name:"
"""The prefix of a ``!!python/name:`` tag, which names an object to import."""

BUILTIN_EXTENSIONS = ("toc", "tables", "fenced_code")
"""The extensions mkdocs always adds before the file's own."""


class SiteUnreadable(Exception):
    """``mkdocs.yml`` exists but cannot be read into a site.

    Attributes:
        path: The file.
        line: The 1-based line the problem is on, when known.
    """

    def __init__(self, path: Path, problem: str, line: int | None = None) -> None:
        where = f"{path}:{line}" if line is not None else str(path)
        super().__init__(f"{where}: {problem}")
        self.path = path
        self.line = line


@dataclass(frozen=True)
class SiteConfig:
    """What the docs review needs from ``mkdocs.yml``.

    Attributes:
        root: The checkout: the folder that holds ``mkdocs.yml``.
        name: ``site_name``, or the checkout's folder name when there is none.
        docs_dir: The folder of the site's pages, absolute.
        nav: ``nav:`` as plain lists and mappings; ``None`` when the file has none.
        extensions: Python-Markdown's extensions, mkdocs' built-ins first.
        extension_configs: Each extension's settings, plain values, tags resolved.
    """

    root: Path
    name: str
    docs_dir: Path
    nav: list[Any] | None
    extensions: list[str]
    extension_configs: dict[str, dict[str, Any]] = field(default_factory=dict)

    def snippet_bases(self) -> list[Path]:
        """Return where ``--8<--`` looks for the files it embeds, in order, absolute.

        ``pymdownx.snippets``' ``base_path``, each resolved against the checkout, where
        mkdocs runs; ``.`` when the file sets none.
        """
        base = self.extension_configs.get("pymdownx.snippets", {}).get("base_path", ["."])
        bases = [base] if isinstance(base, str) else list(base)
        return [(self.root / b).resolve() for b in bases]

    def renderer(self) -> markdown.Markdown:
        """Return a new Python-Markdown configured as the site renders, set for the studio.

        Two settings differ from the file's, neither of which changes what a block renders
        to: a relative ``pymdownx.snippets`` ``base_path`` is resolved against the checkout,
        where mkdocs runs; ``pymdownx.highlight`` marks its code blocks ``codehilite``, the
        class the studio colours code by.

        Raises:
            SiteUnreadable: An extension cannot be loaded or refuses its settings.
        """
        configs = {name: dict(conf) for name, conf in self.extension_configs.items()}
        if "pymdownx.snippets" in configs:
            configs["pymdownx.snippets"]["base_path"] = [str(b) for b in self.snippet_bases()]
        if "pymdownx.highlight" in self.extensions:
            configs.setdefault("pymdownx.highlight", {})["css_class"] = "codehilite"
        try:
            return markdown.Markdown(extensions=self.extensions, extension_configs=configs)
        except (ImportError, AttributeError, KeyError, TypeError, ValueError) as exc:
            raise SiteUnreadable(self.root / CONFIG_FILE, f"markdown_extensions: {exc}") from exc


def read_config(path: Path) -> SiteConfig:
    """Read the site described by the ``mkdocs.yml`` at ``path``.

    Args:
        path: The ``mkdocs.yml`` file.

    Raises:
        SiteUnreadable: The file is not YAML, is not a mapping, or holds a tag other
            than ``!!python/name:`` in ``markdown_extensions``, or one that names
            nothing importable.
    """
    try:
        document = YAML().load(path.read_text(encoding="utf-8"))
    except MarkedYAMLError as exc:
        line = exc.problem_mark.line + 1 if exc.problem_mark is not None else None
        raise SiteUnreadable(path, exc.problem or "not YAML", line) from exc
    except YAMLError as exc:
        raise SiteUnreadable(path, str(exc)) from exc
    if not isinstance(document, Mapping):
        raise SiteUnreadable(path, "not a mapping of settings")

    root = path.parent
    extensions = list(BUILTIN_EXTENSIONS)
    configs: dict[str, dict[str, Any]] = {}
    for item in document.get("markdown_extensions") or []:
        if isinstance(item, str):
            name, conf = item, None
        elif isinstance(item, Mapping) and len(item) == 1:
            ((name, conf),) = item.items()
        else:
            raise SiteUnreadable(path, f"markdown_extensions: an entry of an unknown shape, {item!r}")
        if name not in extensions:
            extensions.append(name)
        if conf:
            configs[name] = _plain(conf, path, item, name)

    return SiteConfig(
        root=root,
        name=str(document.get("site_name") or root.name),
        docs_dir=(root / str(document.get("docs_dir") or "docs")).resolve(),
        nav=_plain(document["nav"], path, document, "nav") if document.get("nav") else None,
        extensions=extensions,
        extension_configs=configs,
    )


def _plain(value: Any, path: Path, parent: Any, key: Any = None) -> Any:
    """Return ``value`` as plain dicts, lists and scalars, with its tags resolved."""
    if isinstance(value, TaggedScalar):
        return _resolve_tag(value, path, _line(parent, key))
    if isinstance(value, Mapping):
        return {k: _plain(v, path, value, k) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_plain(v, path, value, i) for i, v in enumerate(value)]
    return value


def _resolve_tag(value: TaggedScalar, path: Path, line: int | None) -> Any:
    tag = value.tag.value if value.tag is not None else ""
    if not tag.startswith(PYTHON_NAME):
        raise SiteUnreadable(path, f"the tag {tag} is not one the docs review reads", line)
    module_name, _, attribute = tag[len(PYTHON_NAME) :].rpartition(".")
    try:
        return getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError, ValueError) as exc:
        raise SiteUnreadable(path, f"{tag} names nothing importable: {exc}", line) from exc


def _line(parent: Any, key: Any) -> int | None:
    """The 1-based line of ``parent[key]`` in the file, when ruamel.yaml recorded it."""
    if key is None or not isinstance(parent, CommentedBase):
        return None
    try:
        return parent.lc.value(key)[0] + 1 if isinstance(parent, Mapping) else parent.lc.item(key)[0] + 1
    except (KeyError, IndexError, TypeError):
        return None
