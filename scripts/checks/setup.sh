#!/bin/bash
# Sourced by checks.sh. Nothing here installs system packages or needs sudo.
need() {
  local tool
  for tool in "$@"; do
    command -v "$tool" >/dev/null || {
      echo "checks.sh: missing $tool (see docs/checks.md for setup)" >&2
      return 1
    }
  done
}

linux_setup() {
  # On a minimal Debian host the libraries may have been unpacked locally by debian.sh.
  if [ -n "${LEADERTAPE_CHECKS_DIR:-}" ]; then
    # A cloud checkout can have a read-only home directory.
    export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$CHECKS_DIR/cache}"
    export npm_config_cache="${npm_config_cache:-$XDG_CACHE_HOME/npm}"
  fi
  local root=$CHECKS_DIR/debian/usr
  if [ -d "$root" ]; then
    export PATH="$root/bin:$PATH"
    export LD_LIBRARY_PATH="$root/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export XDG_DATA_DIRS="$root/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
    # Playwright consults the system ldconfig cache. Check the actual browser and decoder below.
    export PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1
  fi
  export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  export WRANGLER_SEND_METRICS=false
}

prepare() {
  local browsers=$1 python=python3.13
  if [ "$OS" = Darwin ] && command -v brew >/dev/null && [ -x "$(brew --prefix)/bin/python3.13" ]; then
    python="$(brew --prefix)/bin/python3.13"
  fi
  need "$python" node npm ffmpeg ffprobe xmllint
  node --version
  ffmpeg -version | sed -n '1p'
  if [ ! -d .venv ]; then
    if "$python" -c 'import ensurepip' 2>/dev/null; then
      "$python" -m venv .venv
    else
      need uv || return 1
      uv venv --python "$python" .venv
    fi
  fi
  .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else "checks.sh: .venv needs Python 3.13")'
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then
    .venv/bin/python -m pip install -q -e '.[dev]'
  else
    need uv
    uv pip install --python .venv/bin/python -e '.[dev]'
  fi
  if [ "$OS" = Linux ]; then
    .venv/bin/python -c 'import sounddevice' || {
      echo "checks.sh: PortAudio is required. See docs/checks.md." >&2
      return 1
    }
  fi
  if [ ! -d web/node_modules ]; then npm --prefix web ci --no-audit --no-fund; fi
  if [ ! -f src/leadertape/server/static/index.html ]; then
    echo "checks.sh: the page did not build. Check Node and run npm ci and npm run build in web/." >&2
    return 1
  fi
  if [ "$browsers" = true ]; then
    .venv/bin/playwright install webkit
    if [ "$OS" = Linux ]; then
      # WebKit for Linux can lack a draggable textarea corner. The gesture still runs in Chromium.
      if ! command -v chromium >/dev/null; then .venv/bin/playwright install --only-shell chromium; fi
      .venv/bin/python "$HERE/scripts/checks/playback.py"
    fi
  fi
}
