#!/usr/bin/env bash
# SK Game Studio v7.0 — Cached Runner Bootstrap (Real dsh + CCGS + Godot 4.8 + Sculta + Godot MCP)
set -euo pipefail

CACHE_ROOT="${HOME}/.cache/sk_studio_v6"
DSH_HOME="${CACHE_ROOT}/dsh_home"
mkdir -p "${CACHE_ROOT}/godot" "${CACHE_ROOT}/sculta" "${CACHE_ROOT}/mcp" "${CACHE_ROOT}/bin" "${CACHE_ROOT}/skills" "${CACHE_ROOT}/roles_upstream" "${CACHE_ROOT}/dsh" "${DSH_HOME}"
export PATH="${CACHE_ROOT}/bin:${CACHE_ROOT}/dsh/node_modules/.bin:${CACHE_ROOT}/godot:${CACHE_ROOT}/sculta:${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"
export DSH_HOME="${DSH_HOME}"
export DSH_TELEMETRY_DISABLED="1"
export DSH_PERMISSION_MODE="danger-full-access"

ensure_stage1_tools() {
  echo "[v7-entry] Ensuring Stage 1 real APK inspection tools (apktool + apkeep)..."
  if ! command -v apktool >/dev/null 2>&1 || ! command -v jq >/dev/null 2>&1 || ! command -v curl >/dev/null 2>&1; then
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true update -qq
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends \
      apktool curl jq unzip >/dev/null
  fi
  if [ ! -x "${CACHE_ROOT}/bin/apkeep" ] && ! command -v apkeep >/dev/null 2>&1; then
    APKEEP_URL=$(curl -fsSL "https://api.github.com/repos/EFForg/apkeep/releases/latest" \
      | jq -r '.assets[] | select(.name | test("x86_64-unknown-linux-gnu")) | .browser_download_url' | head -n 1 || true)
    if [ -n "${APKEEP_URL}" ]; then
      curl -fsSL -L "${APKEEP_URL}" -o /tmp/apkeep_bin
      chmod +x /tmp/apkeep_bin
      mv /tmp/apkeep_bin "${CACHE_ROOT}/bin/apkeep"
      echo "[v7-entry] Installed apkeep -> ${CACHE_ROOT}/bin/apkeep"
    else
      echo "[v7-entry] WARNING: Could not resolve apkeep release URL; APKPure direct curl will be used."
    fi
  fi
  echo "[v7-entry] Stage 1 tools: apktool=$(command -v apktool || echo missing) | apkeep=$(command -v apkeep || echo missing)"
}

ensure_dsh_harness() {
  echo "[v7-entry] Ensuring real DeepSeek Harness (dsh) in ${CACHE_ROOT}/dsh..."
  if [ ! -x "${CACHE_ROOT}/bin/dsh" ] && ! command -v dsh >/dev/null 2>&1; then
    if command -v npm >/dev/null 2>&1; then
      export npm_config_cache="${CACHE_ROOT}/npm_cache"
      mkdir -p "${npm_config_cache}"
      npm install --prefix "${CACHE_ROOT}/dsh" --no-audit --no-fund @deepseek-ai/dsh || true
      if [ -x "${CACHE_ROOT}/dsh/node_modules/.bin/dsh" ]; then
        ln -sfn "${CACHE_ROOT}/dsh/node_modules/.bin/dsh" "${CACHE_ROOT}/bin/dsh"
      fi
    fi
    if [ ! -x "${CACHE_ROOT}/bin/dsh" ] && ! command -v dsh >/dev/null 2>&1; then
      python3 -m pip install -q deepseek-harness-sdk || true
      PY_DSH="$(command -v dsh || true)"
      if [ -n "${PY_DSH}" ]; then
        ln -sfn "${PY_DSH}" "${CACHE_ROOT}/bin/dsh"
      fi
    fi
  fi

  cat << 'DSH_YAML' > "${DSH_HOME}/cordis.patch.yml"
- id: llm-pi-ai
  config:
    providers:
      nvidia-nim:
        apiKeyEnv: NVIDIA_API_KEY
        api: openai-completions
        baseURL: https://integrate.api.nvidia.com/v1
        models:
          - id: deepseek-ai/deepseek-v3.2
            name: DeepSeek V3.2 (NVIDIA NIM)
          - id: qwen/qwen3-coder-480b-a35b-instruct
            name: Qwen3 Coder 480B (NVIDIA NIM)
DSH_YAML

  echo "[v7-entry] dsh=$(command -v dsh || echo missing) | version=$(dsh --version 2>/dev/null | head -n1 || echo unavailable)"
}

# Fast-path for Stage 1 only
IS_STAGE1_ONLY=0
for ((i=1; i<=$#; i++)); do
  arg="${!i}"
  if [ "${arg}" = "--stage" ]; then
    next_i=$((i+1))
    if [ "${next_i}" -le $# ] && [ "${!next_i}" = "stage1" ]; then
      IS_STAGE1_ONLY=1
    fi
  elif [ "${arg}" = "--stage=stage1" ]; then
    IS_STAGE1_ONLY=1
  fi
done

if [ "${IS_STAGE1_ONLY}" -eq 1 ]; then
  cleanup_stage1() {
    rm -rf /tmp/sk_stage1_ref /tmp/ephemeral_re /tmp/apkeep_bin
    if [ -e /tmp/sk_stage1_ref ]; then
      echo "[Stage1 Cleanup] ERROR: /tmp/sk_stage1_ref still exists!" >&2
    else
      echo "[Stage1 Cleanup] VERIFIED: /tmp/sk_stage1_ref permanently deleted."
    fi
  }
  trap cleanup_stage1 EXIT
  ensure_stage1_tools
  "$@"
  exit $?
fi

# Fast-path for Part A (stage1_video_study) + Part B (stage2)
IS_STAGE2_ONLY=0
for ((i=1; i<=$#; i++)); do
  arg="${!i}"
  if [ "${arg}" = "--stage" ]; then
    next_i=$((i+1))
    if [ "${next_i}" -le $# ] && { [ "${!next_i}" = "stage2" ] || [ "${!next_i}" = "stage1_video_study" ]; }; then
      IS_STAGE2_ONLY=1
    fi
  elif [ "${arg}" = "--stage=stage2" ] || [ "${arg}" = "--stage=stage1_video_study" ]; then
    IS_STAGE2_ONLY=1
  fi
done

if [ "${IS_STAGE2_ONLY}" -eq 1 ]; then
  cleanup_stage2() {
    rm -rf /tmp/sk_video_ref /tmp/sculta_stage2_* /tmp/sk_v6_sculta_* /tmp/sk_stage2_dl_* /tmp/sculta_src /tmp/sf_raw_cars_* /tmp/sf_wheels_* /tmp/stage2_*
    if ls -d /tmp/sk_video_ref /tmp/sculta_stage2_* /tmp/sk_v6_sculta_* /tmp/sk_stage2_dl_* >/dev/null 2>&1; then
      echo "[Stage2 Cleanup] ERROR: /tmp stage2/video temp directories still exist!" >&2
    else
      echo "[Stage2 Cleanup] VERIFIED: /tmp/sk_video_ref, sculta & stage2 temp folders permanently deleted."
    fi
  }
  trap cleanup_stage2 EXIT
  if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1 || ! command -v jq >/dev/null 2>&1; then
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true update -qq
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends ffmpeg curl unzip jq >/dev/null
  fi
  if [ ! -x "${CACHE_ROOT}/bin/apkeep" ] && ! command -v apkeep >/dev/null 2>&1; then
    APKEEP_URL=$(curl -fsSL "https://api.github.com/repos/EFForg/apkeep/releases/latest" \
      | jq -r '.assets[] | select(.name | test("x86_64-unknown-linux-gnu")) | .browser_download_url' | head -n 1 || true)
    if [ -n "${APKEEP_URL}" ]; then
      curl -fsSL -L "${APKEEP_URL}" -o /tmp/apkeep_bin && chmod +x /tmp/apkeep_bin && mv /tmp/apkeep_bin "${CACHE_ROOT}/bin/apkeep" || true
    fi
  fi
  if ! command -v yt-dlp >/dev/null 2>&1; then
    python3 -m pip install -q --upgrade yt-dlp || true
  fi
  SCULTA_BIN="${CACHE_ROOT}/sculta/sculta"
  if [ -x "${SCULTA_BIN}" ]; then
    ln -sfn "${SCULTA_BIN}" "${CACHE_ROOT}/bin/sculta"
  else
    cat << 'WASM_EOF' > "${CACHE_ROOT}/bin/sculta"
#!/usr/bin/env bash
exec npx -y sculta-3d "$@"
WASM_EOF
    chmod +x "${CACHE_ROOT}/bin/sculta"
  fi
  echo "[v7-entry] PartA+Stage2 tools: ffmpeg=$(command -v ffmpeg || echo missing) | yt-dlp=$(command -v yt-dlp || echo missing) | apkeep=$(command -v apkeep || echo missing) | sculta=$(command -v sculta || echo missing)"
  "$@"
  exit $?
fi

echo "[v7-entry] 1/7 Ensuring system packages (Xvfb, PulseAudio, FFmpeg, GL libs)..."
if ! command -v xvfb-run >/dev/null 2>&1 || ! command -v pulseaudio >/dev/null 2>&1 || ! command -v ffmpeg >/dev/null 2>&1; then
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true update -qq
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq \
    xvfb pulseaudio pulseaudio-utils ffmpeg libgl1 libglu1-mesa libfontconfig1 \
    libxcursor1 libxinerama1 libxrandr2 libxi6 unzip curl jq git >/dev/null
fi
ensure_stage1_tools

echo "[v7-entry] 2/7 Ensuring real DeepSeek Harness (dsh)..."
ensure_dsh_harness

echo "[v7-entry] 3/7 Ensuring cached Godot 4.8 + Android Export Templates..."
GODOT_BIN="${CACHE_ROOT}/godot/godot48"
if [ ! -x "${GODOT_BIN}" ]; then
  GODOT_URL=""
  TPL_URL=""
  for pair in \
    "https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_linux.x86_64.zip|https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_export_templates.tpz|4.8.stable" \
    "https://github.com/godotengine/godot-builds/releases/download/4.8-rc3/Godot_v4.8-rc3_linux.x86_64.zip|https://github.com/godotengine/godot-builds/releases/download/4.8-rc3/Godot_v4.8-rc3_export_templates.tpz|4.8.rc3" \
    "https://github.com/godotengine/godot-builds/releases/download/4.8-rc2/Godot_v4.8-rc2_linux.x86_64.zip|https://github.com/godotengine/godot-builds/releases/download/4.8-rc2/Godot_v4.8-rc2_export_templates.tpz|4.8.rc2" \
    "https://github.com/godotengine/godot-builds/releases/download/4.8-rc1/Godot_v4.8-rc1_linux.x86_64.zip|https://github.com/godotengine/godot-builds/releases/download/4.8-rc1/Godot_v4.8-rc1_export_templates.tpz|4.8.rc1"
  do
    u_bin="${pair%%|*}"
    rest="${pair#*|}"
    u_tpl="${rest%%|*}"
    ver_dir="${rest##*|}"
    if curl -fsSLI --ipv4 "${u_bin}" >/dev/null 2>&1; then
      GODOT_URL="${u_bin}"
      TPL_URL="${u_tpl}"
      GODOT_VER_DIR="${ver_dir}"
      break
    fi
  done

  if [ -z "${GODOT_URL}" ]; then
    echo "[v7-entry] ERROR: Could not resolve Godot 4.8 binary URL" >&2
    exit 1
  fi
  echo "[v7-entry] Downloading Godot from ${GODOT_URL}..."
  curl -fsSL --ipv4 "${GODOT_URL}" -o /tmp/godot48.zip
  unzip -qo /tmp/godot48.zip -d /tmp/godot48_extract
  mv /tmp/godot48_extract/Godot_*_linux.x86_64 "${GODOT_BIN}"
  chmod +x "${GODOT_BIN}"
  rm -rf /tmp/godot48.zip /tmp/godot48_extract
  echo "${GODOT_VER_DIR}" > "${CACHE_ROOT}/godot/version.txt"

  TPL_DEST="${CACHE_ROOT}/godot/templates/${GODOT_VER_DIR}"
  mkdir -p "${TPL_DEST}"
  if [ ! -f "${TPL_DEST}/android_release.apk" ]; then
    echo "[v7-entry] Downloading Godot Export Templates from ${TPL_URL}..."
    curl -fsSL --ipv4 "${TPL_URL}" -o /tmp/godot48_tpl.tpz
    unzip -qo /tmp/godot48_tpl.tpz -d /tmp/godot48_tpl_extract
    cp -rf /tmp/godot48_tpl_extract/templates/* "${TPL_DEST}/"
    rm -rf /tmp/godot48_tpl.tpz /tmp/godot48_tpl_extract
  fi
fi

if [ -f "${CACHE_ROOT}/godot/version.txt" ]; then
  VER_DIR="$(cat "${CACHE_ROOT}/godot/version.txt")"
  mkdir -p "${HOME}/.local/share/godot/export_templates"
  ln -sfn "${CACHE_ROOT}/godot/templates/${VER_DIR}" "${HOME}/.local/share/godot/export_templates/${VER_DIR}"
fi
ln -sfn "${GODOT_BIN}" "${CACHE_ROOT}/bin/godot"

echo "[v7-entry] 4/7 Ensuring real wrong-nebula/sculta (offline-only /tmp & cache; NEVER in APK)..."
SCULTA_BIN="${CACHE_ROOT}/sculta/sculta"
if [ -x "${SCULTA_BIN}" ]; then
  ln -sfn "${SCULTA_BIN}" "${CACHE_ROOT}/bin/sculta"
else
  cat << 'WASM_EOF' > "${CACHE_ROOT}/bin/sculta"
#!/usr/bin/env bash
exec npx -y sculta-3d "$@"
WASM_EOF
  chmod +x "${CACHE_ROOT}/bin/sculta"
fi

echo "[v7-entry] 5/7 Ensuring Godot MCP (hi-godot/godot-ai)..."
if [ ! -d "${CACHE_ROOT}/mcp/godot-ai" ]; then
  git clone --depth 1 https://github.com/hi-godot/godot-ai.git "${CACHE_ROOT}/mcp/godot-ai" || true
fi

echo "[v7-entry] 6/7 Ensuring Godot-only gamedev-skills & Donchitos/Claude-Code-Game-Studios roles..."
SKILLS_DIR="${CACHE_ROOT}/skills/awesome-gamedev-agent-skills"
if [ ! -d "${SKILLS_DIR}/skills/godot" ]; then
  rm -rf "${SKILLS_DIR}"
  git clone --depth 1 https://github.com/gamedev-skills/awesome-gamedev-agent-skills.git "${SKILLS_DIR}" || true
fi
if [ -d "${SKILLS_DIR}/skills" ]; then
  rm -rf \
    "${SKILLS_DIR}/skills/unity" \
    "${SKILLS_DIR}/skills/unreal" \
    "${SKILLS_DIR}/skills/ebitengine" \
    "${SKILLS_DIR}/skills/other-engines" \
    "${SKILLS_DIR}/skills/web-engines" \
    "${SKILLS_DIR}/skills/godot/godot-csharp" \
    "${SKILLS_DIR}/.git"
  echo "[v7-entry] Godot-only skills filtered: $(find "${SKILLS_DIR}/skills" -name 'SKILL.md' 2>/dev/null | wc -l) SKILL.md files"
fi

ROLES_UPSTREAM_DIR="${CACHE_ROOT}/roles_upstream/claude-code-game-studios"
if [ ! -d "${ROLES_UPSTREAM_DIR}/.claude/agents" ] || [ ! -d "${ROLES_UPSTREAM_DIR}/docs/engine-reference/godot" ]; then
  rm -rf "${ROLES_UPSTREAM_DIR}" /tmp/ccgs_src
  git clone --depth 1 https://github.com/Donchitos/Claude-Code-Game-Studios.git /tmp/ccgs_src || true
  if [ -d /tmp/ccgs_src/.claude/agents ]; then
    mkdir -p "${ROLES_UPSTREAM_DIR}/.claude" "${ROLES_UPSTREAM_DIR}/docs/engine-reference"
    cp -rf /tmp/ccgs_src/.claude/agents "${ROLES_UPSTREAM_DIR}/.claude/"
    if [ -d /tmp/ccgs_src/docs/engine-reference/godot ]; then
      cp -rf /tmp/ccgs_src/docs/engine-reference/godot "${ROLES_UPSTREAM_DIR}/docs/engine-reference/"
    fi
  fi
  rm -rf /tmp/ccgs_src
fi

echo "[v7-entry] 7/7 Starting PulseAudio null-sink (real audio capture for walkthrough.mp4)..."
pulseaudio --check >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 || true
pactl list short sinks 2>/dev/null | grep -q "sk_null" || pactl load-module module-null-sink sink_name=sk_null >/dev/null 2>&1 || true
pactl set-default-sink sk_null >/dev/null 2>&1 || true

echo "[v7-entry] Ready: Godot=$(godot --version 2>/dev/null | head -n1 || echo missing) | dsh=$(dsh --version 2>/dev/null | head -n1 || echo missing) | FFmpeg=$(ffmpeg -version 2>/dev/null | head -n1 | awk '{print $3}' || echo missing)"
exec "$@"
