#!/usr/bin/env bash
# PostToolUse hook: lint Python files Claude just edited.
# Exit 2 + stderr = errors are fed back to Claude to fix.
# Local change vs poc-starter: arguments are quoted/array-based so project paths containing spaces work.

input="$(cat)"
file="$(printf '%s' "$input" | python3 -c 'import sys, json; d = json.load(sys.stdin); print(d.get("tool_input", {}).get("file_path", ""))' 2>/dev/null)"

[ -z "$file" ] && exit 0
case "$file" in
  *.py) ;;
  *) exit 0 ;;
esac
[ -f "$file" ] || exit 0

root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
if [ -x "$root/backend/.venv/bin/ruff" ]; then
  ruff="$root/backend/.venv/bin/ruff"
elif command -v ruff >/dev/null 2>&1; then
  ruff="ruff"
else
  exit 0  # ruff not installed yet; skip quietly
fi

cfg=()
[ -f "$root/backend/pyproject.toml" ] && cfg=(--config "$root/backend/pyproject.toml")

"$ruff" check --fix --quiet "${cfg[@]}" "$file" >/dev/null 2>&1
out="$("$ruff" check "${cfg[@]}" "$file" 2>&1)"
if [ $? -ne 0 ]; then
  echo "ruff found issues in $file. Please fix them:" >&2
  echo "$out" >&2
  exit 2
fi
exit 0
