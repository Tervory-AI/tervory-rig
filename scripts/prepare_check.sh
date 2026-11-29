# Sourced by scripts/check.sh. Provisions the pinned test tools the moved Rig tests need when the
# caller has not (Tank's product-image.yml installs only Tank's hash-locked dependencies). Each step
# runs only when its tool is missing, uses the existing pins and checksums, and writes under .tmp/
# or .checks/ (both ignored); nothing is installed globally.
tools="$PWD/.tmp/check-tools"
mkdir -p "$tools/bin"
export PATH="$tools/bin:$PATH"
fetch() {  # url sha256 output: the release file, checked before use
  curl --fail --silent --show-error --location --retry 3 --retry-all-errors --retry-delay 1 \
    --connect-timeout 20 --max-time 300 "$1" --output "$3"
  echo "$2  $3" | sha256sum --check --quiet
}
if ! command -v gitleaks >/dev/null; then
  # The same release and checksum as Tank's .github/scripts/install-security-tools.sh.
  fetch https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
    551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb "$tools/gitleaks.tar.gz"
  tar -xzf "$tools/gitleaks.tar.gz" -C "$tools/bin" gitleaks
fi
for folder in scripts/browser-check agents/rig/forge; do
  [[ -d $folder/node_modules ]] || npm ci --prefix "$folder" --ignore-scripts --no-audit --no-fund
done
# Workspace's own locked packages, from Tank's source (scripts/check.sh exports TANK_SOURCE_DIR).
# The lock's hash names the folder, so a newer Tank installs its own lock.
workspace_lock="$(sha256sum "$TANK_SOURCE_DIR/workspace/package-lock.json" | cut -c1-16)"
if [[ ! -d .checks/workspace-node/node_modules || "$(cat .checks/workspace-node/.lock 2>/dev/null)" != "$workspace_lock" ]]; then
  rm -rf .checks/workspace-node
  mkdir -p .checks/workspace-node
  cp "$TANK_SOURCE_DIR/workspace/package.json" "$TANK_SOURCE_DIR/workspace/package-lock.json" .checks/workspace-node/
  npm ci --prefix .checks/workspace-node --ignore-scripts --no-audit --no-fund
  printf '%s' "$workspace_lock" > .checks/workspace-node/.lock
fi
# Forge's own pins (as Tank's CI installed them beside Tank's locks for these tests).
python -c 'import boto3, trimesh' 2>/dev/null \
  || python -m pip install --disable-pip-version-check --require-hashes -r agents/rig/forge/requirements.lock
# The pinned Hermes SDK the opt-in Rig worker uses (offline worker and Gate 7/8 acceptance).
python -c 'import run_agent' 2>/dev/null || RUNNER_TEMP="${RUNNER_TEMP:-$PWD/.tmp}" bash .github/scripts/install-rig-sdk.sh
# The pinned Traefik release for the host-split proof.
if [[ -z ${RIG_TRAEFIK_TEST_BINARY:-} ]]; then
  [[ -x .tmp/rig-traefik/traefik ]] || bash .github/scripts/install-rig-traefik.sh
  export RIG_TRAEFIK_TEST_BINARY="$PWD/.tmp/rig-traefik/traefik"
fi
# Forge's CPU conversion tools, installed by the production Forge image's own installer and lock.
if ! command -v blender >/dev/null; then
  [[ -d .tmp/forge-tools/bin ]] || python agents/rig/forge/install_tools.py .tmp/forge-tools
  export PATH="$PWD/.tmp/forge-tools/bin:$PATH"
fi
# The offline-box journey runs the room inside a user and network namespace (unshare -rn).
# GitHub's Ubuntu 24.04 runners restrict unprivileged user namespaces by default; on that
# disposable runner only, lift the restriction for this job.
if [[ ${GITHUB_ACTIONS:-} == true ]] && ! unshare -rn true 2>/dev/null && sudo -n true 2>/dev/null; then
  sudo -n sysctl -q -w kernel.apparmor_restrict_unprivileged_userns=0
fi
