"""The Meshroom GPU image is published from main only, by digest, with no extra secrets."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "rig-meshroom-image.yml"


def test_meshroom_image_publishes_from_main_with_only_the_package_token():
    flow = yaml.safe_load(WORKFLOW.read_text())
    events = flow.get("on", flow.get(True))
    assert set(events) == {"push", "workflow_dispatch"}
    assert events["push"]["branches"] == ["main"]
    assert "agents/rig/forge/gpu/**" in events["push"]["paths"]
    assert flow["permissions"] == {"contents": "read"}
    job = flow["jobs"]["publish"]
    assert job["permissions"] == {"contents": "read", "packages": "write"}
    text = WORKFLOW.read_text()
    assert "secrets.GITHUB_TOKEN" in text and text.count("secrets.") == 1
    assert "-f agents/rig/forge/gpu/Dockerfile.meshroom" in text
    assert "ghcr.io/tervory-usa/rig-meshroom@sha256:" in text
    for step in job["steps"]:
        if "uses" in step:
            ref = step["uses"].split("@", 1)[1]
            assert len(ref) == 40 and all(c in "0123456789abcdef" for c in ref), step["uses"]
