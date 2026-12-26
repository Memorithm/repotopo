#!/bin/sh
# repotopo installer for Linux and macOS.
#
#   curl -fsSL https://raw.githubusercontent.com/Memorithm/repotopo/main/install.sh | sh
#
# Installs the `repotopo` command for the current user (no sudo): with uv or
# pipx when present, otherwise in a private virtual environment under
# ~/.local/share/repotopo with a link in ~/.local/bin. Nothing else is
# downloaded: repotopo has no dependency.
#
# REPOTOPO_REF     branch, tag or full commit to install (default: main)
# REPOTOPO_SOURCE  local folder or archive URL to install from instead
set -eu

REF="${REPOTOPO_REF:-main}"
SRC="${REPOTOPO_SOURCE:-https://github.com/Memorithm/repotopo/archive/${REF}.zip}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/repotopo"
BIN="$HOME/.local/bin"

say() { printf 'repotopo: %s\n' "$*"; }
die() { printf 'repotopo: %s\n' "$*" >&2; exit 1; }

PY=""
for cand in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$cand" >/dev/null 2>&1 &&
     "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$(command -v "$cand")"; break
  fi
done
[ -n "$PY" ] || die "Python 3.11 or newer is required (https://www.python.org/downloads/)."
say "using $("$PY" -c 'import sys; print(sys.executable, sys.version.split()[0])')"

if command -v uv >/dev/null 2>&1; then
  say "installing with uv"
  uv tool install --force --python "$PY" "repotopo @ $SRC" || uv tool install --force --python "$PY" "$SRC"
elif command -v pipx >/dev/null 2>&1; then
  say "installing with pipx"
  pipx install --force --python "$PY" "$SRC"
  BIN="$(pipx environment --value PIPX_BIN_DIR)"
else
  say "installing in $DATA/venv"
  "$PY" -m venv "$DATA/venv" ||
    die "could not create a virtual environment (Debian/Ubuntu: sudo apt install python3-venv)."
  "$DATA/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade "$SRC"
  mkdir -p "$BIN"
  ln -sf "$DATA/venv/bin/repotopo" "$BIN/repotopo"
fi

command -v git >/dev/null 2>&1 || say "warning: git is not installed; repotopo needs it to fetch repositories."

if [ -x "$BIN/repotopo" ]; then
  say "installed: $("$BIN/repotopo" --version)"
fi
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) say "$BIN is not on your PATH. Add this line to your shell profile:"
     printf '    export PATH="%s:$PATH"\n' "$BIN" ;;
esac
say "start the window with:  repotopo serve --open"
