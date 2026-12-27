"""haybale-docs-review: read, comment on and edit the checkout's docs site in the studio.

The docs review editor (going-haywire/haywire#548, #683). ``DocsSiteState`` reads the
checkout's ``mkdocs.yml``; ``DocsMenuEditor`` shows its menu and ``DocsPageEditor`` a page,
rendered block by block with its source lines and the comment threads on it, which
``DocsCommentsState`` keeps. The reading itself is in ``docsite/``; ``farmhands/`` gives an
agent the threads and the pages.
"""

from pathlib import Path

from haywire.api import (
    AdapterRegistry,
    BaseLibrary,
    MacroRegistry,
    NodeRegistry,
    SettingsRegistry,
    SkinRegistry,
    ThemeRegistry,
    TypeRegistry,
    WidgetRegistry,
    library,
)
from haywire.api.workbench import EditorRegistry, FarmhandRegistry, PanelRegistry, StateRegistry


@library(
    file_watcher=True,
)
class Library(BaseLibrary):
    """Read the checkout's docs site in the studio: its menu, and each page as the site renders it."""

    def register_components(self):
        """Register all components with the global registries."""
        base_path = Path(__file__).parent

        self.add_folder_to_registry(
            folder_path=str(base_path / "settings"),
            registry_cls=SettingsRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "states"),
            registry_cls=StateRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "themes"),
            registry_cls=ThemeRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "types"),
            registry_cls=TypeRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "adapters"),
            registry_cls=AdapterRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "widgets"),
            registry_cls=WidgetRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "skins"),
            registry_cls=SkinRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "nodes"),
            registry_cls=NodeRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "macros"),
            registry_cls=MacroRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "panels"),
            registry_cls=PanelRegistry,
        )

        self.add_folder_to_registry(
            folder_path=str(base_path / "editors"),
            registry_cls=EditorRegistry,
        )

        # The agent's tools: after states, so they hold the state classes the registry does.
        self.add_folder_to_registry(
            folder_path=str(base_path / "farmhands"),
            registry_cls=FarmhandRegistry,
        )

    def validate(self) -> bool:
        """Validate library structure."""
        return True
