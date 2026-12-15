#!/usr/bin/env bash
# Rebuild only the shared 3D viewer and terminal from pinned sources. No services/jobs.
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
git init -q "$build_dir/source"
cd "$build_dir/source"
git fetch --depth 1 https://github.com/Tervory-USA/tervory-rig.git f382f8da90944a3176c1bd43cfc77f14e78c6a0f
git checkout --detach FETCH_HEAD
git apply --unidiff-zero "$repo_root/docs/rig/widget-source.patch"
git apply "$repo_root/docs/rig/widget-info-points.patch"
git apply "$repo_root/docs/rig/widget-lighting.patch"
cp "$repo_root/agents/rig/rigbox/three_d/studio-lighting.mjs" widget/src/three/studio-lighting.mjs
npm ci --ignore-scripts --no-audit --no-fund --cache "$build_dir/npm-cache"
npm ci --prefix widget/src/three --ignore-scripts --no-audit --no-fund --cache "$build_dir/npm-cache"
node widget/src/three/build.mjs
widget="$repo_root/agents/rig/rigbox/three_d/widget"
cp "$widget/index.html" "$build_dir/terminal-index.html"
node widget/src/three/package-widget.mjs "$widget"
cp "$build_dir/terminal-index.html" "$widget/index.html"
cp widget/src/three/runtime.sha256 "$widget/preview/runtime.sha256"
cd "$repo_root"
npm ci --prefix scripts/browser-check --ignore-scripts --no-audit --no-fund --cache "$build_dir/npm-cache"
node scripts/build-terminal.mjs
node scripts/widget-integrity.mjs --write
