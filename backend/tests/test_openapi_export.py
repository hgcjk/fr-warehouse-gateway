"""api/openapi.yaml must match the code (same check CI runs with --check)."""

import subprocess
import sys

from scripts.export_openapi import TARGET, render


def test_exported_contract_is_up_to_date():
    assert TARGET.exists(), "run scripts/export_openapi.py"
    assert TARGET.read_text("utf-8") == render(), "api/openapi.yaml is stale: re-export it"


def test_check_mode_exit_code():
    result = subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--check"], capture_output=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
