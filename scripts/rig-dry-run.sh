#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
# In Tank's own tree the chassis is beside agents/rig; in this repo Tank arrives at run time.
rig_shared="$PWD"
if [[ ! -d "$PWD/agents/_chassis" ]]; then
  rig_shared="$("$PWD/scripts/tank.sh")"
fi
export PYTHONPATH="$PWD/agents/rig:$rig_shared/agents/_chassis:$rig_shared/agents/_brain:$rig_shared${PYTHONPATH:+:$PYTHONPATH}"
exec "${RIG_PYTHON:-python3}" -m rigbox.dry_run "$@"
