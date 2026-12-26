"""Minimal Home Assistant-stubbar så att de rena parsarna kan testas utan HA."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _module(name: str, package_path: str | None = None) -> types.ModuleType:
    module = sys.modules.setdefault(name, types.ModuleType(name))
    if package_path is not None:
        module.__path__ = [package_path]  # type: ignore[attr-defined]
    return module


_module("custom_components", str(ROOT / "custom_components"))
_module("custom_components.malarenergi", str(ROOT / "custom_components" / "malarenergi"))


@pytest.fixture(scope="session")
def coordinator():

    for name in (
        "homeassistant",
        "homeassistant.components",
        "homeassistant.helpers",
    ):
        _module(name, "")
    ha = sys.modules["homeassistant"]
    ha.components = sys.modules["homeassistant.components"]  # type: ignore[attr-defined]
    ha.helpers = sys.modules["homeassistant.helpers"]  # type: ignore[attr-defined]

    notification = _module("homeassistant.components.persistent_notification")
    notification.async_create = lambda *args, **kwargs: None  # type: ignore[attr-defined]

    config_entries = _module("homeassistant.config_entries")
    config_entries.ConfigEntry = type("ConfigEntry", (), {})  # type: ignore[attr-defined]

    core = _module("homeassistant.core")
    core.HomeAssistant = type("HomeAssistant", (), {})  # type: ignore[attr-defined]

    exceptions = _module("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    exceptions.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]

    storage = _module("homeassistant.helpers.storage")
    storage.Store = type("Store", (), {})  # type: ignore[attr-defined]

    updater = _module("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class DataUpdateCoordinator:
        def __class_getitem__(cls, _item):
            return cls

    updater.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    updater.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    return importlib.import_module("custom_components.malarenergi.coordinator")
