"""``python -m app.export_openapi`` writes a complete schema and ``--check`` detects drift.

The gate runs the module as a command on every run (``scripts/check.sh`` checks the
committed ``openapi.json`` with it), so this test calls ``main`` in the test process
instead of starting Python three more times.
"""

from __future__ import annotations

import json

from app import export_openapi


def test_export_writes_the_schema_and_check_detects_drift(tmp_path, capsys):
    target = tmp_path / "openapi.json"
    assert export_openapi.main([str(target)]) == 0
    schema = json.loads(target.read_text(encoding="utf-8"))
    assert schema["openapi"].startswith("3.")
    assert "/api/videos" in schema["paths"]
    assert "VideoPage" in schema["components"]["schemas"]
    assert "ErrorResponse" in schema["components"]["schemas"]
    assert "/api/e2e/reset" not in schema["paths"]

    assert export_openapi.main(["--check", str(target)]) == 0
    target.write_text("{}\n", encoding="utf-8")
    assert export_openapi.main(["--check", str(target)]) == 1
    assert "out of date" in capsys.readouterr().err
