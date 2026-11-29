"""Positiv: the installable package exposes its version."""

from importlib import metadata

import asso


def test_version_matches_metadata() -> None:
    """The installed distribution version equals the package __version__."""
    assert asso.__version__ == metadata.version("asso")


def test_package_has_expected_subpackages() -> None:
    """Every documented core subpackage is importable."""
    for submodule in ("engine", "protocol", "sdk", "runtime", "lab", "bench", "arena"):
        assert len(submodule) > 0
        assert __import__(f"asso.{submodule}") is not None
