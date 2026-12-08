#!/usr/bin/env bash
# SK Game Studio v5.0 (Master Final) — Central Pipeline Entry Point
# Called by Thin Wrapper workflows; NEVER logs or prints any secret token.
set -euo pipefail

STAGE="${1:-stage0_verify_apis}"
TARGET_INPUT="${2:-com.doodle.turboracing3d}"
HF_REPO="${3:-}"

echo "[pipeline_entry.sh] Starting SK Game Studio v5.0 stage: ${STAGE} | target: ${TARGET_INPUT}"

# 1. Temporary-only workspace cleanup (NEVER touches published_games/)
rm -rf /tmp/ref_apk_* /tmp/forma_offline_tool 2>/dev/null || true

# 2. Ensure cached tool directories exist
export SK_STUDIO_TOOLS_CACHE="${HOME}/.cache/sk_studio_tools"
mkdir -p "${SK_STUDIO_TOOLS_CACHE}" "${HOME}/.local/share/godot/export_templates" /tmp/godot_cache

# 3. Headless software OpenGL3 + PulseAudio virtual audio sink setup
export GALLIUM_DRIVER="llvmpipe"
export LIBGL_ALWAYS_SOFTWARE="1"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-skstudio}"
mkdir -p "${XDG_RUNTIME_DIR}"
chmod 700 "${XDG_RUNTIME_DIR}" || true

if command -v pulseaudio >/dev/null 2>&1; then
  if ! pulseaudio --check >/dev/null 2>&1; then
    pulseaudio --start --exit-idle-time=-1 --log-target=stderr || true
    sleep 1
  fi
  if command -v pactl >/dev/null 2>&1; then
    if ! pactl list short sinks 2>/dev/null | grep -q "sk_studio_sink"; then
      pactl load-module module-null-sink sink_name=sk_studio_sink sink_properties=device.description=SK_Studio_Virtual_Audio >/dev/null 2>&1 || true
    fi
    pactl set-default-sink sk_studio_sink >/dev/null 2>&1 || true
    echo "[pipeline_entry.sh] PulseAudio ready (default sink: sk_studio_sink)"
  fi
fi

# 4. Safe presence-only check of required secrets (never prints values)
echo "[pipeline_entry.sh] Env check: NVIDIA_API_KEY=${NVIDIA_API_KEY:+SET} GEMINI_API_KEY=${GEMINI_API_KEY:+SET} HF_TOKEN=${HF_TOKEN:+SET} STUDIO_PAT=${STUDIO_PAT:+SET} GITHUB_TOKEN=${GITHUB_TOKEN:+SET}"

# 5. Dispatch v5:* targets or standard studio_v3 stages
if [[ "${TARGET_INPUT}" == v5:* ]]; then
  python3 -m studio_v3.v5_dispatcher \
    --target-input "${TARGET_INPUT}" \
    --hf-repo "${HF_REPO}"
else
  python3 -m studio_v3.run_stage \
    --stage "${STAGE}" \
    --target-input "${TARGET_INPUT}" \
    --hf-repo "${HF_REPO}"
fi
