"""Photo profile drafts: free, on the forge's CPU, exact to the measured size, closed and textured."""
import uuid

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

from forge import profile


@pytest.fixture(autouse=True)
def forge_data(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_DATA_DIR", str(tmp_path))


def side_photo(path, background=(246, 246, 244), size=(900, 600)):
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    draw.rectangle([100, 150, 800, 250], fill=(50, 52, 56))           # slide
    draw.rectangle([140, 250, 760, 300], fill=(40, 42, 44))           # frame
    draw.polygon([(160, 280), (300, 280), (270, 540), (120, 540)], fill=(38, 40, 42))  # grip
    for x in range(120, 220, 12):
        draw.line([x, 160, x, 240], fill=(25, 25, 28), width=4)      # texture detail
    image.save(path)
    return path


def check(path, size_mm):
    mesh = trimesh.load_scene(path, process=False, skip_materials=True).to_geometry()
    mesh.merge_vertices()
    assert np.allclose(np.sort(mesh.extents * 1000), np.sort(size_mm), rtol=0.01)
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0
    textured = trimesh.load(path, force="mesh")
    assert textured.visual.material.baseColorTexture is not None


def test_one_side_photo_becomes_a_closed_textured_model_at_the_measured_size(tmp_path):
    report = profile.build([side_photo(tmp_path / "side.jpg")], tmp_path / "out.glb", (32, 135, 185))
    assert report["size_mm"] == [185.0, 135.0, 32.0] and report["photos"] == 1
    check(tmp_path / "out.glb", (185, 135, 32))


def test_far_side_photo_and_muzzle_left_are_accepted(tmp_path):
    near, far = side_photo(tmp_path / "near.png"), side_photo(tmp_path / "far.png", (255, 255, 255))
    report = profile.build([near, far], tmp_path / "out.glb", (185, 135, 32), muzzle_left=True)
    assert report["photos"] == 2
    check(tmp_path / "out.glb", (185, 135, 32))


def test_transparent_cut_out_photos_use_their_alpha(tmp_path):
    image = Image.new("RGBA", (500, 300), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([50, 100, 450, 200], fill=(30, 30, 30, 255))
    image.save(tmp_path / "cut.png")
    profile.build([tmp_path / "cut.png"], tmp_path / "out.glb", (20, 40, 160))
    check(tmp_path / "out.glb", (160, 40, 20))


def test_a_blank_photo_is_refused(tmp_path):
    Image.new("RGB", (400, 300), (240, 240, 240)).save(tmp_path / "blank.jpg")
    with pytest.raises(profile.ProfileError, match="No product"):
        profile.build([tmp_path / "blank.jpg"], tmp_path / "out.glb", (20, 40, 160))


def test_output_stays_inside_forge_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(profile.ProfileError, match="Invalid job storage"):
        profile.build([side_photo(tmp_path / "side.jpg")], tmp_path / "out.glb", (32, 135, 185))


def test_forge_accepts_one_or_two_photos_for_the_profile():
    from forge.service import Job
    base = {"tenant_id": str(uuid.uuid4()), "job_id": str(uuid.uuid4()), "home_region": "us-east",
            "method": "profile", "unit_mm": 1, "dimensions_mm": [185, 135, 32]}
    assert Job(**base, inputs=["side.jpg", "far.jpg"]).method == "profile"
    with pytest.raises(ValueError):
        Job(**base, inputs=["a.jpg", "b.jpg", "c.jpg"])
    with pytest.raises(ValueError):
        Job(**base, inputs=["scan.glb"])
