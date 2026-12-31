#!/usr/bin/env bash
# keel-managed Claude Code PostToolUse hook (format_hook in .keel/config.yml).
# Formats the file the assistant just edited. Mode: {mode}
#   changed-lines  only lines changed against HEAD, with formatters that support ranges
#                  (ruff for Python, prettier for JS/TS/CSS/JSON); other files are left alone
#   file           the whole file (gofmt, ruff, prettier)
set -euo pipefail
mode="{mode}"
input=$(cat)
file=$(printf '%s' "$input" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null || true)
[ -n "$file" ] && [ -f "$file" ] || exit 0

prettier_bin() {
  local dir
  dir=$(dirname "$file")
  while [ "$dir" != "/" ] && [ ! -f "$dir/package.json" ]; do dir=$(dirname "$dir"); done
  [ -x "$dir/node_modules/.bin/prettier" ] && echo "$dir/node_modules/.bin/prettier"
}

ruff_cmd() {
  if command -v ruff >/dev/null 2>&1; then echo ruff
  elif command -v uvx >/dev/null 2>&1; then echo "uvx --quiet ruff"; fi
}

# Changed line ranges ("start end" per hunk) of $file against HEAD; new files count entirely.
changed_ranges() {
  if ! git ls-files --error-unmatch "$file" >/dev/null 2>&1; then
    echo "1 $(wc -l <"$file" | tr -d ' ')"
    return
  fi
  git diff -U0 --no-color HEAD -- "$file" | sed -n 's/^@@ -[0-9,]* +\([0-9]*\)\(,\([0-9]*\)\)\{0,1\} @@.*/\1 \3/p' |
    while read -r start count; do
      count=${count:-1}
      [ "$count" -eq 0 ] && continue
      echo "$start $((start + count - 1))"
    done
}

case "$file" in
  *.py)
    ruff=$(ruff_cmd) || true
    [ -n "${ruff:-}" ] || exit 0
    if [ "$mode" = file ]; then
      $ruff format --quiet "$file"
    else
      changed_ranges | sort -rn | while read -r a b; do $ruff format --quiet --range "$a:1-$((b + 1)):1" "$file" || true; done
    fi ;;
  *.go)
    [ "$mode" = file ] && command -v gofmt >/dev/null 2>&1 && gofmt -s -w "$file" ;;
  *.ts|*.tsx|*.js|*.jsx|*.mjs|*.cjs|*.css|*.scss|*.json)
    bin=$(prettier_bin) || exit 0
    if [ "$mode" = file ]; then
      "$bin" --write --log-level warn "$file"
    else
      changed_ranges | sort -rn | while read -r a b; do
        start=$(head -n $((a - 1)) "$file" | wc -c | tr -d ' ')
        end=$(head -n "$b" "$file" | wc -c | tr -d ' ')
        "$bin" --write --log-level warn --range-start "$start" --range-end "$end" "$file" || true
      done
    fi ;;
esac
exit 0
