import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("inherited", [None, "0"])
def test_runtime_disables_telemetry_before_onnx_can_initialize(inherited):
    env = dict(os.environ)
    env.pop("ORT_DISABLE_TELEMETRY", None)
    if inherited is not None:
        env["ORT_DISABLE_TELEMETRY"] = inherited
    # A fresh interpreter catches late configuration hidden by imports in the test runner.
    code = """
import os
import sys
import otoutsushi.worker
assert 'onnxruntime' not in sys.modules
assert os.environ.get('ORT_DISABLE_TELEMETRY') == '1'
"""
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert run.returncode == 0, run.stderr
