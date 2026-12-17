#!/bin/bash
# SessionStart hook: find a Python that really runs, then hand it load_vault_context.py with the
# hook's stdin. Each candidate is tried by running it, because the Windows Store "python3" stub is
# on PATH but only prints a hint and fails. Order: python3, python, py -3, uv run --no-project
# python. With none, print one plain notice line. Always exit 0. Bash 3.2 only: no mapfile, no
# associative arrays, no ${var,,}. Uses shell builtins alone so it works on a bare PATH.
# The first line names bash in full: `env bash` takes one from PATH, and so from the vault.

here="${BASH_SOURCE[0]:-$0}"
case "$here" in
  */*) here="${here%/*}" ;;
  *) here="." ;;
esac
# -W (Git Bash): C:/..., because a /c/... path reaches Windows Python unchanged under MSYS_NO_PATHCONV.
here="$(cd "$here" && { pwd -W 2>/dev/null || pwd; })"
loader="$here/load_vault_context.py"

# No program from the vault or the current folder: the rule of scripts/program_search.py, whose Python is
# not found yet. Compared as text, so a link into the vault is not noticed. The vault is read where
# meridian_env.py reads it.
set -f
case "$OSTYPE" in msys|cygwin) shopt -s nocasematch ;; esac
export NoDefaultCurrentDirectoryInExePath=1

# Drop from PATH empty and relative entries, the current folder and all folders in the vault $1 (may be empty).
keep_out() {
  local IFS=: dir kept="" root=""
  [ -z "$1" ] || root="$(cd "$1" 2>/dev/null && pwd)"
  for dir in $PATH; do
    case "$dir/" in
      "${root:-none}"/*|"$PWD"/|*/../*|/) ;;
      /*) kept="$kept:$dir" ;;
    esac
  done
  kept="${kept#:}"
  PATH="${kept:-/}"  # an empty PATH would mean the current folder
}

keep_out "${MERIDIAN_MEM_VAULT_PATH:-${OBSIDIAN_VAULT_PATH:-}}"
home="${USERPROFILE:-$HOME}"
config="${MERIDIAN_MEM_ENV_FILE:-${OBSIDIAN_ENV_FILE:-$home/.config/meridian-memory/.env}}"
config="${config/#\~/$home}"
if [ -f "$config" ] && [ -r "$config" ]; then
  while read -r line || [ -n "$line" ]; do
    case "$line" in
      \#*) ;;
      *MERIDIAN_MEM_VAULT_PATH*=*|*OBSIDIAN_VAULT_PATH*=*)
        value="${line#*=}"
        value="${value%$'\r'}"
        value="${value#"${value%%[![:space:]]*}"}"
        value="${value#[\"\']}"
        keep_out "${value%[\"\']}" ;;
    esac
  done < "$config"
fi

works() {
  "$@" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" </dev/null >/dev/null 2>&1
}

if works python3; then
  python3 "$loader"
elif works python; then
  python "$loader"
elif works py -3; then
  py -3 "$loader"
# --directory: uv would take a .venv from the session's folder, and that can be the vault.
elif works uv run --directory "$here" --no-project python; then
  uv run --directory "$here" --no-project python "$loader"
else
  printf '%s\n' "Meridian: no working Python found (tried python3, python, py -3, uv), so the vault context was not loaded."
fi
exit 0
