"""Studio media rules that need no Blender (the real render runs in the forge-image job)."""
import pytest

import agents.rig.forge.pipeline as pipeline
from agents.rig.forge.storage import CONTENT_TYPES, Storage


@pytest.mark.asyncio
async def test_studio_failure_never_blocks_a_checked_model(tmp_path, monkeypatch):
    monkeypatch.setitem(pipeline.STUDIO_SETTINGS, "enabled", True)
    async def broken(*args, **kwargs):
        raise pipeline.StageFailed("Tool exited unsuccessfully.")
    monkeypatch.setattr(pipeline, "command", broken)
    steps = []
    async def receipt(stage, outcome):
        steps.append((stage, outcome))
    assert await pipeline.studio_media(tmp_path / "model.glb", tmp_path, receipt) == []
    assert steps == [("studio", "failed")]


def test_studio_files_use_fixed_draft_keys_and_types():
    store = Storage("t", "j", client=object())
    for name in pipeline.STUDIO_FILES:
        assert store.key("drafts/studio-" + name) == "forge/t/j/drafts/studio-" + name
    with pytest.raises(ValueError):
        store.key("drafts/studio/../model.glb")
    assert {CONTENT_TYPES[s] for s in (".png", ".jpg", ".mp4")} == {"image/png", "image/jpeg", "video/mp4"}


def test_engine_and_forge_agree_on_studio_names():
    from rigbox.three_d.contracts import STUDIO_FILES
    assert STUDIO_FILES == pipeline.STUDIO_FILES
