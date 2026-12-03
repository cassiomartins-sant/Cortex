#!/usr/bin/env bash
# Traz commits da main para a branch pessoal (pessoal = main + seus extras).
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

current="$(git branch --show-current)"
if [[ "$current" != "pessoal" ]]; then
  echo "[sync] checkout pessoal (estava em $current)"
  git checkout pessoal
fi

echo "[sync] fetch origin…"
git fetch origin main pessoal

echo "[sync] merge origin/main → pessoal…"
git merge origin/main -m "merge: main → pessoal"

echo "[sync] OK. Revise com git log -5 e depois: git push origin pessoal"