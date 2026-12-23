"""Shared pytest setup for the Jablotron Cloud integration tests.

Tests run without Home Assistant installed. A synthetic package loads only the
pure modules under test (``const``, ``v22_adapter`` and ``jablotron_client``)
so ``custom_components/jablotron_web/__init__.py`` (and its Home Assistant
imports) is never executed. Minimal ``homeassistant`` stubs are injected
before ``jablotron_client`` is loaded.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = REPO_ROOT / "custom_components" / "jablotron_web"
PACKAGE_NAME = "jablotron_web_under_test"


def _install_homeassistant_stubs() -> None:
    """Install the minimal Home Assistant modules needed by the client."""
    if "homeassistant" not in sys.modules:
        ha_package = types.ModuleType("homeassistant")
        ha_package.__path__ = []  # mark as package
        sys.modules["homeassistant"] = ha_package

    if "homeassistant.core" not in sys.modules:
        core_module = types.ModuleType("homeassistant.core")

        class HomeAssistant:
            """Minimal stand-in for homeassistant.core.HomeAssistant."""

        core_module.HomeAssistant = HomeAssistant
        sys.modules["homeassistant.core"] = core_module
        sys.modules["homeassistant"].core = core_module


def _load_module(package: types.ModuleType, module_name: str) -> types.ModuleType:
    full_name = f"{PACKAGE_NAME}.{module_name}"
    if full_name in sys.modules:
        module = sys.modules[full_name]
        setattr(package, module_name, module)
        return module
    spec = importlib.util.spec_from_file_location(
        full_name, COMPONENT_DIR / f"{module_name}.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {module_name} from {COMPONENT_DIR}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    setattr(package, module_name, module)
    spec.loader.exec_module(module)
    return module


def _load_component_modules() -> SimpleNamespace:
    _install_homeassistant_stubs()

    if PACKAGE_NAME not in sys.modules:
        package = types.ModuleType(PACKAGE_NAME)
        package.__path__ = [str(COMPONENT_DIR)]
        sys.modules[PACKAGE_NAME] = package
    else:
        package = sys.modules[PACKAGE_NAME]

    return SimpleNamespace(
        const=_load_module(package, "const"),
        v22_adapter=_load_module(package, "v22_adapter"),
        jablotron_client=_load_module(package, "jablotron_client"),
    )


@pytest.fixture(scope="session")
def component() -> SimpleNamespace:
    """Loaded integration modules (without executing __init__.py)."""
    return _load_component_modules()


@pytest.fixture(scope="session")
def const(component: SimpleNamespace):
    """The integration const module."""
    return component.const


@pytest.fixture(scope="session")
def adapter(component: SimpleNamespace):
    """The v2.2 payload adapter module."""
    return component.v22_adapter


@pytest.fixture(scope="session")
def client_module(component: SimpleNamespace):
    """The Jablotron API client module."""
    return component.jablotron_client
