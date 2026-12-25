"""Reading mkdocs.yml: the site's extensions, their settings and the tags they carry."""

from __future__ import annotations

from pathlib import Path

import pytest
from pymdownx.superfences import fence_code_format

from conftest import SITE
from haybale_docs_review.docsite.config import SiteUnreadable, read_config

pytestmark = pytest.mark.unit


def test_a_python_name_tag_gives_the_object_it_names() -> None:
    config = read_config(SITE / "mkdocs.yml")

    fence = config.extension_configs["pymdownx.superfences"]["custom_fences"][0]
    assert fence["format"] is fence_code_format


def test_mkdocs_builtins_come_first_and_once() -> None:
    """mkdocs always adds toc, tables and fenced_code; the file lists toc and tables again."""
    config = read_config(SITE / "mkdocs.yml")

    assert config.extensions[:3] == ["toc", "tables", "fenced_code"]
    assert config.extensions.count("toc") == 1
    assert config.extensions[3:6] == ["admonition", "attr_list", "md_in_html"]


def test_the_site_names_its_pages_folder_and_title() -> None:
    config = read_config(SITE / "mkdocs.yml")

    assert config.name == "Fixture Docs"
    assert config.docs_dir == (SITE / "docs").resolve()


def test_a_snippet_embeds_from_the_checkout_wherever_the_studio_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """mkdocs runs from the checkout, so ``base_path: .`` means the checkout, not the cwd."""
    monkeypatch.chdir(tmp_path)
    renderer = read_config(SITE / "mkdocs.yml").renderer()

    html = renderer.convert('```python\n--8<-- "snippets/example.py:part"\n```')

    assert "embedded" in html


@pytest.mark.parametrize(
    ("text", "tag", "line"),
    [
        ("site_name: X\nmarkdown_extensions:\n  - toc:\n      title: !ENV TITLE\n", "!ENV", 4),
        ("site_name: X\nmarkdown_extensions:\n  - toc: !relative docs\n", "!relative", 3),
    ],
)
def test_a_tag_other_than_python_name_is_refused_with_its_line(
    tmp_path: Path, text: str, tag: str, line: int
) -> None:
    file = tmp_path / "mkdocs.yml"
    file.write_text(text, encoding="utf-8")

    with pytest.raises(SiteUnreadable, match=tag) as raised:
        read_config(file)

    assert raised.value.line == line


def test_a_python_name_naming_nothing_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "mkdocs.yml"
    file.write_text(
        "markdown_extensions:\n  - pymdownx.superfences:\n      custom_fences:\n"
        "        - name: x\n          class: x\n          format: !!python/name:pymdownx.nowhere.thing\n",
        encoding="utf-8",
    )

    with pytest.raises(SiteUnreadable, match="pymdownx.nowhere.thing") as raised:
        read_config(file)

    assert raised.value.line == 6


def test_a_file_that_is_not_yaml_is_refused_with_its_line(tmp_path: Path) -> None:
    file = tmp_path / "mkdocs.yml"
    file.write_text("site_name: X\nnav:\n  - [unclosed\n", encoding="utf-8")

    with pytest.raises(SiteUnreadable) as raised:
        read_config(file)

    assert raised.value.line is not None
    assert raised.value.path == file


def test_an_extension_that_does_not_load_makes_the_site_unreadable(tmp_path: Path) -> None:
    file = tmp_path / "mkdocs.yml"
    file.write_text("markdown_extensions:\n  - pymdownx.nowhere\n", encoding="utf-8")

    with pytest.raises(SiteUnreadable, match="pymdownx.nowhere"):
        read_config(file).renderer()
