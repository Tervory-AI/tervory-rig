#!/usr/bin/env bash
# One Tank: the engine's source is fetched at run time. This repo keeps no copy of it.
# Prints the path of a Tervory-AI/tervory-tank checkout. TANK_SOURCE_DIR wins when it is set.
set -euo pipefail
if [ -n "${TANK_SOURCE_DIR:-}" ]; then
  git -C "$TANK_SOURCE_DIR" rev-parse HEAD >/dev/null
  printf '%s\n' "$TANK_SOURCE_DIR"
  exit 0
fi
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dir="$root/.tank"
ref="${TANK_REF:-main}"
url="${TANK_SOURCE_URL:-https://github.com/Tervory-AI/tervory-tank.git}"
if [ ! -d "$dir/.git" ]; then
  git init --quiet "$dir"
  git -C "$dir" remote add origin "$url"
fi
git -C "$dir" fetch --quiet --filter=blob:none origin "$ref"
git -C "$dir" checkout --quiet --detach FETCH_HEAD
git -C "$dir" clean --quiet -fdx
printf '%s\n' "$dir"
