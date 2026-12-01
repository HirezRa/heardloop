#!/usr/bin/env bash
# Unit-style checks for update-script decision matrix and dirty-tree (no Docker required).
# Run: bash scripts/test_update_decision.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=update_common.sh
source "$ROOT/scripts/update_common.sh"

decision() {
  local running="$1" files="$2" target="$3"
  local need_checkout=0 need_rebuild=0
  [[ "$files" != "$target" ]] && need_checkout=1
  if [[ -z "$running" || "$running" != "$target" ]]; then
    need_rebuild=1
  fi
  if [[ "$need_rebuild" -eq 0 ]]; then
    echo up_to_date
  elif [[ "$need_checkout" -eq 0 ]]; then
    echo rebuild_only
  else
    echo checkout_and_rebuild
  fi
}

fail=0
check() {
  local name="$1" running="$2" files="$3" target="$4" expect="$5"
  local got
  got="$(decision "$running" "$files" "$target")"
  if [[ "$got" != "$expect" ]]; then
    echo "FAIL ${name}: got=${got} expect=${expect}"
    fail=$((fail + 1))
  else
    echo "ok   ${name} -> ${got}"
  fi
}

check "running older + files current" "v0.9.0" "v0.9.1" "v0.9.1" "rebuild_only"
check "all equal" "v0.9.1" "v0.9.1" "v0.9.1" "up_to_date"
check "stack down" "" "v0.9.1" "v0.9.1" "rebuild_only"
check "files behind" "v0.9.0" "v0.9.0" "v0.9.1" "checkout_and_rebuild"

tmp="$(mktemp -d)"
cleanup() { rm -rf "$tmp"; }
trap cleanup EXIT
cd "$tmp"
git init -q
git config user.email 'test@example.com'
git config user.name 'test'
printf 'a\n' > tracked.txt
mkdir -p backups
printf 'b\n' > backups/x
printf 'x=1\n' > .env
git add tracked.txt
git commit -qm init

printf 'u\n' > untracked.txt
blocked="$(update_blocked_dirty_lines || true)"
if [[ -n "$blocked" ]]; then
  echo "FAIL untracked alone must not block: ${blocked}"
  fail=$((fail + 1))
else
  echo "ok   untracked alone -> not blocked"
fi

printf 'changed\n' > tracked.txt
blocked="$(update_blocked_dirty_lines || true)"
if [[ -z "$blocked" ]]; then
  echo "FAIL modified tracked must block"
  fail=$((fail + 1))
else
  echo "ok   modified tracked -> blocked"
fi

git checkout -q -- tracked.txt
blocked="$(update_blocked_dirty_lines || true)"
if [[ -n "$blocked" ]]; then
  echo "FAIL .env/backups should be ignored when clean tracked: ${blocked}"
  fail=$((fail + 1))
else
  echo "ok   .env and backups/ ignored"
fi

# stderr + set -e: redirect must not abort (bash already safe; keep as a smoke assert).
set +e
cmd_out="$( { echo warn 1>&2; echo after; } 2>/dev/null )"
cmd_rc=$?
set -e
if [[ "$cmd_out" != "after" || "$cmd_rc" -ne 0 ]]; then
  echo "FAIL stderr redirect smoke: out='${cmd_out}' rc=${cmd_rc}"
  fail=$((fail + 1))
else
  echo "ok   stderr redirect smoke -> after"
fi

[[ "$fail" -eq 0 ]] || exit 1
echo "All decision and dirty-tree cases passed."
