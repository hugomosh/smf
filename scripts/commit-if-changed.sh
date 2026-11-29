#!/usr/bin/env bash
# Commit regenerated docs/ only when the content actually changed.
# Shared by the scheduled update and the live-match watch loop.
set -euo pipefail

if git diff --quiet -- docs/; then
  echo "no changes"
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add docs/
git commit -m "Update fixtures $(date -u +%F)"
git pull --rebase origin "${GITHUB_REF_NAME:-main}"
git push
