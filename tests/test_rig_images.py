"""Rig's image workflow builds every Rig image Tank's release takes from products-lock.json."""
import importlib.util
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("product_dockerfiles", ROOT / "scripts/product_dockerfiles.py")
dockerfiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dockerfiles)


TANK_REF = "${{ github.event.client_payload.tank_ref || '' }}"


def test_image_dockerfiles_are_the_room_dockerfiles_at_root_paths():
    for name, build in dockerfiles.FILES.items():
        assert (ROOT / name).read_text() == build(), name
    room = (ROOT / "Dockerfile").read_text()
    assert "COPY _chassis/" not in room and "COPY rig/" not in room
    # One Tank: Tank's files enter the image only from the build context named tank.
    assert "COPY --from=tank agents/_chassis/chassis /app/chassis" in room
    assert "COPY --from=tank agents/_chassis/requirements.txt ." in room
    assert "vendor/" not in room and "vendor/" not in (ROOT / "Dockerfile.forge").read_text()
    forge = (ROOT / "Dockerfile.forge").read_text()
    assert "COPY agents/rig/forge /app/forge/" in forge and "AS test" not in forge
    assert forge.rstrip().endswith('"--no-proxy-headers"]')
    brain = (ROOT / "Dockerfile.brain").read_text()
    assert "COPY --from=tank agents/_brain /app/brain" in brain
    assert "COPY --from=tank agents/_chassis/chassis /app/chassis" in brain
    assert "COPY agents/rig/rig_brain /app/rig_brain" in brain and "vendor/" not in brain


def test_every_rig_release_image_is_built_by_tanks_pinned_product_workflow():
    workflow = yaml.safe_load((ROOT / ".github/workflows/image.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    # A push to main, a run by hand, or Tank asking for a rebuild against one of its commits.
    assert set(events) == {"push", "repository_dispatch", "workflow_dispatch"}
    assert events["push"]["branches"] == ["main"] and events["repository_dispatch"] == {"types": ["tank-updated"]}
    built = {}
    for job in workflow["jobs"].values():
        uses = job["uses"]
        match = re.fullmatch(r"Tervory-USA/tervory-tank/\.github/workflows/product-image\.yml@([0-9a-f]{40})", uses)
        assert match, uses
        assert job["permissions"] == {"contents": "read", "packages": "write"}
        assert job["secrets"] == {
            "TANK_LOCK_PR_TOKEN": "${{ secrets.TANK_LOCK_PR_TOKEN }}",
            "TANK_READ_TOKEN": "${{ secrets.TANK_READ_TOKEN }}",
        }
        built[job["with"]["product"]] = job["with"]
    # agent-rig runs ghcr.io/tervory-ai/rig (Tank keeps agents/rig as its mirror); rig-forge and
    # rig-forge-egress run ghcr.io/tervory-ai/rig-forge; rig-brain runs ghcr.io/tervory-ai/rig-brain.
    assert built == {"rig": {"product": "rig", "dockerfile": "Dockerfile", "mirror": "agents/rig", "tank_ref": TANK_REF},
                     "rig-forge": {"product": "rig-forge", "dockerfile": "Dockerfile.forge", "tank_ref": TANK_REF},
                     "rig-brain": {"product": "rig-brain", "dockerfile": "Dockerfile.brain", "tank_ref": TANK_REF}}
    assert len({job["uses"] for job in workflow["jobs"].values()}) == 1
