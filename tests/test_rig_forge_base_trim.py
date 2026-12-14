"""The forge cuts the capture base mat and Meshroom's closed underside off before measured scaling."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1] / "agents/rig/forge/gpu"
spec = importlib.util.spec_from_file_location("forge_gpu_base_trim", ROOT / "base_trim.py")
base_trim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base_trim)

TURN = trimesh.transformations.rotation_matrix(0.7, [0.3, 0.2, 1.0])
UNITS_PER_METRE = 1.9


def rings():
    centres = []
    for elevation, count in ((15, 24), (35, 24), (60, 16)):
        for k in range(count):
            angle, rise = 2 * np.pi * k / count, np.radians(elevation)
            point = 0.62 * np.array([np.cos(rise) * np.cos(angle), np.cos(rise) * np.sin(angle), np.sin(rise)])
            centres.append(TURN[:3, :3] @ point * UNITS_PER_METRE)
    return np.array(centres)


def as_meshroom_obj(mesh):
    mesh = mesh.copy()
    mesh.apply_transform(TURN)
    mesh.apply_scale(UNITS_PER_METRE)
    return trimesh.Trimesh(mesh.vertices * base_trim.OBJ_TO_SFM, mesh.faces, process=False)


def rings_in_obj_frame():
    return rings() * base_trim.OBJ_TO_SFM


def fine(mesh, times):
    for _ in range(times):
        mesh = mesh.subdivide()
    return mesh


def box_on_mat(flap=False):
    box = fine(trimesh.creation.box([0.24, 0.16, 0.09]), 5)
    mat = trimesh.creation.box([0.5, 0.5, 0.002]).subdivide().subdivide().subdivide().subdivide()
    mat.apply_translation([0, 0, -0.046])
    parts = [box, mat]
    if flap:
        # The closed underside Meshroom adds below the mat: wider than the box.
        under = trimesh.creation.box([0.30, 0.27, 0.015]).subdivide().subdivide()
        under.apply_translation([0, 0, -0.06])
        parts.append(under)
    return as_meshroom_obj(trimesh.util.concatenate(parts))


def box_extents_mm(mesh):
    # The result stands upright: its axis-aligned extents are the box's sides.
    return np.round(np.asarray(mesh.extents) / UNITS_PER_METRE * 1000, 1).tolist()


def test_the_mat_and_the_hidden_underside_are_cut_and_the_box_is_kept():
    mesh, report = base_trim.trim(box_on_mat(flap=True), rings_in_obj_frame())
    assert report["trimmed"] and report["layer_share"] >= base_trim.MIN_LAYER_SHARE
    assert report["base_loops"] == 1 and report["open_edges_off_base"] == 0
    x, height, z = box_extents_mm(mesh)
    assert abs(height - 90) < 0.5 and abs(max(x, z) - 240) < 0.5 and abs(min(x, z) - 160) < 0.5
    assert abs(mesh.vertices[:, 1].min()) < 1e-9
    # Closed and outward, as the CPU forge's model check requires.
    welded = mesh.copy()
    welded.merge_vertices()
    assert welded.is_watertight and welded.is_winding_consistent and welded.volume > 0


def test_without_cameras_or_a_mat_layer_the_mesh_is_kept_whole():
    whole = box_on_mat()
    same, report = base_trim.trim(whole, None)
    assert same is whole and report == {"trimmed": False, "reason": "no cameras"}
    lone = as_meshroom_obj(trimesh.creation.icosphere(subdivisions=3, radius=0.1))
    same, report = base_trim.trim(lone, rings_in_obj_frame())
    assert same is lone and report["reason"] == "no base mat layer"


def test_camera_centres_come_from_the_one_structure_from_motion_result(tmp_path):
    assert base_trim.camera_centres(tmp_path) is None
    folder = tmp_path / "StructureFromMotion" / "abc"
    folder.mkdir(parents=True)
    poses = [{"poseId": "1", "pose": {"transform": {"center": ["1", "2", "3"]}}}]
    (folder / "cameras.sfm").write_text(json.dumps({"poses": poses}))
    assert base_trim.camera_centres(tmp_path).tolist() == [[1.0, -2.0, -3.0]]


def test_photogrammetry_runs_full_resolution_depth_maps_and_trims_before_scaling(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("forge_gpu_reconstruct", ROOT / "reconstruct.py")
    reconstruct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reconstruct)
    monkeypatch.syspath_prepend(str(ROOT))
    calls = []

    def meshroom(args, check):
        calls.append(args)
        out = tmp_path / "meshroom-output"
        out.mkdir()
        box_on_mat(flap=True).export(out / "texturedMesh.obj")
        poses = [{"poseId": str(i), "pose": {"transform": {"center": [str(x) for x in c]}}}
                 for i, c in enumerate(rings())]
        sfm = tmp_path / "cache" / "StructureFromMotion" / "abc"
        sfm.mkdir(parents=True)
        (sfm / "cameras.sfm").write_text(json.dumps({"poses": poses}))
    monkeypatch.setattr(reconstruct.subprocess, "run", meshroom)
    (tmp_path / "outputs").mkdir()
    reconstruct.photogrammetry(tmp_path, {"dimensions_mm": [240, 160, 90]})
    assert "DepthMap:downscale=1" in calls[0]
    assert json.loads((tmp_path / "outputs" / "base_trim.json").read_text())["trimmed"] is True
    extents = trimesh.load(tmp_path / "outputs" / "result.glb", force="mesh").extents * 1000
    assert np.allclose(sorted(extents), [90, 160, 240], rtol=0.01)
