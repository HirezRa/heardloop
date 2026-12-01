#!/usr/bin/env bash
# Shared helpers for scripts/update.sh and scripts/test_update_decision.sh.
# shellcheck shell=bash

update_blocked_dirty_lines() {
  # Tracked changes block an update. Untracked files do not (git status -uno).
  # Local-only tracked paths that operators keep around are allowed through.
  git status --porcelain --untracked-files=no | while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    path="${line:3}"
    path="${path#\"}"
    path="${path%\"}"
    case "$path" in
      docker-compose.override.yml|.env|backups|backups/*) continue ;;
      *) printf '%s\n' "$line" ;;
    esac
  done
}
