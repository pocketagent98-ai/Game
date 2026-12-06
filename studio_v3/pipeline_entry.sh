#!/usr/bin/env bash
# SK Game Studio Master Final v3.2 — Central Pipeline Entry Point
# Called by Thin Wrapper workflows; never logs or prints any secret token.
set -euo pipefail

STAGE="${1:-stage0_verify_apis}"
TARGET_INPUT="${2:-com.doodle.turboracing3d}"
HF_REPO="${3:-}"

echo "[pipeline_entry.sh] Starting SK Game Studio v3.2 stage: ${STAGE}"
python3 -m studio_v3.run_stage \
  --stage "${STAGE}" \
  --target-input "${TARGET_INPUT}" \
  --hf-repo "${HF_REPO}"
