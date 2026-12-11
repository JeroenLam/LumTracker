"""The committed OpenAPI document (source of the frontend's typed client) must be current."""

from __future__ import annotations

from pathlib import Path

import pytest

from lumtracker import export_openapi

COMMITTED = Path(__file__).resolve().parents[2] / "frontend" / "openapi.json"
CLIENT_TYPES = COMMITTED.parent / "src" / "api" / "schema.d.ts"


def test_main_writes_the_document(tmp_path: Path) -> None:
    out = tmp_path / "o.json"
    assert export_openapi.main([str(out)]) == 0
    assert out.read_text() == export_openapi.render(export_openapi.build_document())


def test_main_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert export_openapi.main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_committed_openapi_is_up_to_date() -> None:
    if not COMMITTED.exists():
        pytest.skip("frontend not present (e.g. wheel test run)")
    assert COMMITTED.read_text() == export_openapi.render(export_openapi.build_document()), (
        "frontend/openapi.json is stale: run `make openapi`"
    )


def test_generated_types_exist_for_committed_document() -> None:
    if not COMMITTED.exists():
        pytest.skip("frontend not present")
    assert CLIENT_TYPES.exists(), "run `make openapi` to generate the frontend client types"
