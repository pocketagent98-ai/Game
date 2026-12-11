#!/usr/bin/env bash
# SK Game Studio v6.0 — Cached Runner Bootstrap (Xvfb, PulseAudio, Godot 4.8, Sculta, dsh, Godot MCP, genny)
set -euo pipefail

CACHE_ROOT="${HOME}/.cache/sk_studio_v6"
mkdir -p "${CACHE_ROOT}/godot" "${CACHE_ROOT}/sculta" "${CACHE_ROOT}/mcp" "${CACHE_ROOT}/bin"
export PATH="${CACHE_ROOT}/bin:${CACHE_ROOT}/godot:${CACHE_ROOT}/sculta:${HOME}/.cargo/bin:${PATH}"

echo "[v6-entry] 1/5 Ensuring system packages (Xvfb, PulseAudio, FFmpeg, GL libs)..."
if ! command -v xvfb-run >/dev/null 2>&1 || ! command -v pulseaudio >/dev/null 2>&1 || ! command -v ffmpeg >/dev/null 2>&1; then
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true update -qq
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq \
    xvfb pulseaudio pulseaudio-utils ffmpeg libgl1 libglu1-mesa libfontconfig1 \
    libxcursor1 libxinerama1 libxrandr2 libxi6 unzip curl jq git >/dev/null
fi

echo "[v6-entry] 2/5 Ensuring cached Godot 4.8 + Android Export Templates..."
GODOT_BIN="${CACHE_ROOT}/godot/godot48"
if [ ! -x "${GODOT_BIN}" ]; then
  # Resolve 4.8-stable first, fallback to latest 4.8-rc* on godotengine/godot-builds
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
    echo "[v6-entry] ERROR: Could not resolve Godot 4.8 binary URL" >&2
    exit 1
  fi
  echo "[v6-entry] Downloading Godot from ${GODOT_URL}..."
  curl -fsSL --ipv4 "${GODOT_URL}" -o /tmp/godot48.zip
  unzip -qo /tmp/godot48.zip -d /tmp/godot48_extract
  mv /tmp/godot48_extract/Godot_*_linux.x86_64 "${GODOT_BIN}"
  chmod +x "${GODOT_BIN}"
  rm -rf /tmp/godot48.zip /tmp/godot48_extract
  echo "${GODOT_VER_DIR}" > "${CACHE_ROOT}/godot/version.txt"

  TPL_DEST="${CACHE_ROOT}/godot/templates/${GODOT_VER_DIR}"
  mkdir -p "${TPL_DEST}"
  if [ ! -f "${TPL_DEST}/android_release.apk" ]; then
    echo "[v6-entry] Downloading Godot Export Templates from ${TPL_URL}..."
    curl -fsSL --ipv4 "${TPL_URL}" -o /tmp/godot48_tpl.tpz
    unzip -qo /tmp/godot48_tpl.tpz -d /tmp/godot48_tpl_extract
    cp -rf /tmp/godot48_tpl_extract/templates/* "${TPL_DEST}/"
    rm -rf /tmp/godot48_tpl.tpz /tmp/godot48_tpl_extract
  fi
fi

# Symlink cached templates into Godot's default Linux data path
if [ -f "${CACHE_ROOT}/godot/version.txt" ]; then
  VER_DIR="$(cat "${CACHE_ROOT}/godot/version.txt")"
  mkdir -p "${HOME}/.local/share/godot/export_templates"
  ln -sfn "${CACHE_ROOT}/godot/templates/${VER_DIR}" "${HOME}/.local/share/godot/export_templates/${VER_DIR}"
fi
ln -sfn "${GODOT_BIN}" "${CACHE_ROOT}/bin/godot"

echo "[v6-entry] 3/5 Ensuring real wrong-nebula/sculta (offline-only /tmp & cache; NEVER in APK)..."
SCULTA_BIN="${CACHE_ROOT}/sculta/sculta"
if [ ! -x "${SCULTA_BIN}" ]; then
  if command -v cargo >/dev/null 2>&1; then
    echo "[v6-entry] Building native wrong-nebula/sculta Rust binary..."
    rm -rf /tmp/sculta_src
    git clone --depth 1 https://github.com/wrong-nebula/sculta.git /tmp/sculta_src || true
    if [ -f /tmp/sculta_src/Cargo.toml ]; then
      (cd /tmp/sculta_src && cargo build --release) || true
      if [ -x /tmp/sculta_src/target/release/sculta ]; then
        cp /tmp/sculta_src/target/release/sculta "${SCULTA_BIN}"
        chmod +x "${SCULTA_BIN}"
      fi
    fi
    rm -rf /tmp/sculta_src
  fi
fi
if [ -x "${SCULTA_BIN}" ]; then
  ln -sfn "${SCULTA_BIN}" "${CACHE_ROOT}/bin/sculta"
  echo "[v6-entry] Native Sculta ready: $(ls -lh "${SCULTA_BIN}" | awk '{print $5}')"
else
  # Fallback wrapper via official zero-install WASM npm package `sculta-3d`
  cat << 'WASM_EOF' > "${CACHE_ROOT}/bin/sculta"
#!/usr/bin/env bash
exec npx -y sculta-3d "$@"
WASM_EOF
  chmod +x "${CACHE_ROOT}/bin/sculta"
  echo "[v6-entry] Sculta WASM wrapper ready (npx -y sculta-3d)"
fi

echo "[v6-entry] 4/5 Ensuring Godot MCP (hi-godot/godot-ai + @coding-solo/godot-mcp) & dsh..."
if [ ! -d "${CACHE_ROOT}/mcp/godot-ai" ]; then
  git clone --depth 1 https://github.com/hi-godot/godot-ai.git "${CACHE_ROOT}/mcp/godot-ai" || true
fi
if command -v npm >/dev/null 2>&1; then
  export npm_config_cache="${CACHE_ROOT}/npm_cache"
  mkdir -p "${npm_config_cache}"
fi

echo "[v6-entry] 5/5 Starting PulseAudio null-sink (real audio capture for walkthrough.mp4)..."
pulseaudio --check >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 || true
pactl list short sinks 2>/dev/null | grep -q "sk_null" || pactl load-module module-null-sink sink_name=sk_null >/dev/null 2>&1 || true
pactl set-default-sink sk_null >/dev/null 2>&1 || true

echo "[v6-entry] Ready: Godot=$(godot --version 2>/dev/null | head -n1 || echo missing) | FFmpeg=$(ffmpeg -version 2>/dev/null | head -n1 | awk '{print $3}' || echo missing)"
exec "$@"
