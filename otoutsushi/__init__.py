"""Otoutsushi analysis and score engine."""

import os

# ORT's API opt-out leaves its initialization event and uploader active. Set the
# process-wide opt-out before any model library can initialize ONNX Runtime.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

__version__ = "0.1.0"
