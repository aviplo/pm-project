#!/usr/bin/env bash
# Runs after Claude edits or writes a file: lint that file, then run only the tests
# affected by it. On failure it exits 2, which shows the output to Claude so it fixes
# the problem before moving on. Tools that are not installed are skipped silently.
set -u

input=$(cat)

read_field() {
    if command -v jq >/dev/null 2>&1; then
        printf '%s' "$input" | jq -r "$1 // empty"
    else
        printf '%s' "$input" | python3 -c "
import json, sys
data = json.load(sys.stdin)
for key in sys.argv[1].strip('.').split('.'):
    data = data.get(key, {}) if isinstance(data, dict) else {}
print(data if isinstance(data, str) else '')" "$1"
    fi
}

file=$(read_field '.tool_input.file_path')
[ -n "$file" ] && [ -f "$file" ] || exit 0

# Find the project root that owns the file, so this works in worktrees and in any repo.
find_root() {
    local dir
    dir=$(dirname "$1")
    while [ "$dir" != "/" ]; do
        if [ -f "$dir/$2" ]; then printf '%s' "$dir"; return 0; fi
        dir=$(dirname "$dir")
    done
    return 1
}

failures=""
run_step() {
    local label=$1; shift
    local output
    if ! output=$("$@" 2>&1); then
        failures+=$'\n'"--- $label failed ---"$'\n'"$(printf '%s' "$output" | tail -n 40)"$'\n'
    fi
}

case "$file" in
    *.py)
        root=$(find_root "$file" pyproject.toml) || exit 0
        cd "$root" || exit 0
        if command -v ruff >/dev/null 2>&1; then
            run_step "ruff format" ruff format "$file"
            run_step "ruff check" ruff check --fix "$file"
        fi
        if python3 -c "import testmon" >/dev/null 2>&1; then
            run_step "affected tests" python3 -m pytest --testmon -q -x --no-header
        fi
        ;;
    *)
        exit 0
        ;;
esac

if [ -n "$failures" ]; then
    printf 'Checks failed after editing %s. Fix these before continuing:\n%s' "$file" "$failures" >&2
    exit 2
fi
exit 0
