#!/usr/bin/env bash
set -euo pipefail

# Public-release hygiene check: ensure no private hostnames, /home paths, or emails
# are committed in the repository.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

FAIL=0

check_pattern() {
    local label="$1"
    local pattern="$2"
    local matches
    matches="$(git ls-files -z | xargs -0 grep -En "$pattern" -- 2>/dev/null || true)"
    if [[ -n "$matches" ]]; then
        echo "[FAIL] Hygiene violation ($label):"
        echo "$matches"
        FAIL=1
    fi
}

# Check tracked and untracked non-ignored files (skipping docs/ except RELEASE-WRITEUP.md, and this script)
FILES="$(git ls-files --cached --others --exclude-standard \
    | grep -Ev '^(docs/|scripts/check-hygiene\.sh$)' || true)"
if [[ -f "docs/RELEASE-WRITEUP.md" ]]; then
    FILES="${FILES}"$'\n'"docs/RELEASE-WRITEUP.md"
fi

check_files() {
    local label="$1"
    local pattern="$2"
    local matches
    # shellcheck disable=SC2086
    matches="$(grep -En "$pattern" $FILES 2>/dev/null || true)"
    if [[ -n "$matches" ]]; then
        echo "[FAIL] Hygiene violation ($label):"
        echo "$matches"
        FAIL=1
    fi
}

check_files "private /home path" '/home/[a-zA-Z0-9._-]+'
check_files "private LAN domain" '\.home\.arpa'
check_files "private hostname" '\b(nimo-[0-9]+|agent-pc)\b'
check_files "email address" '[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'

if [[ "$FAIL" -ne 0 ]]; then
    echo "Hygiene check FAILED."
    exit 1
fi

echo "[OK] Public-release hygiene check passed."
