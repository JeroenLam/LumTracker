"""Smoke tests proving the package is importable and versioned."""

import lumtracker


def test_version_is_semver_like() -> None:
    parts = lumtracker.__version__.split(".")
    assert len(parts) == 3
    assert all(p.isdigit() for p in parts)
