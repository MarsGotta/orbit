"""Metadata reported by the hub and its integrations."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version


def hub_version() -> str:
    """Read the installed distribution's version, or report an uninstalled checkout."""
    try:
        return installed_version("orbit-hub")
    except PackageNotFoundError:
        return "unknown"
