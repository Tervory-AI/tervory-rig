"""AR platform display models: one shared base with the standard fitting points, brands as styles."""
import json

import pytest
import trimesh

from forge import parametric_ar


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("ar")
    return out, parametric_ar.build({}, out)


def test_base_and_every_part_are_closed_models(built):
    out, manifest = built
    for name in ["base", *manifest["parts"]]:
        scene = trimesh.load(out / f"{name}.glb")
        assert scene.geometry and all(g.is_watertight and g.volume > 0 for g in scene.geometry.values()), name


def test_base_carries_the_standard_fitting_points(built):
    _, manifest = built
    anchors = manifest["base"]["anchors"]
    assert {"rail_top_optic", "rail_top_front", "guard_left", "guard_right", "guard_bottom",
            "muzzle", "buffer_tube", "magazine_well"} <= set(anchors)
    for part in manifest["parts"].values():
        assert part["mounts_on"] in anchors and part["anchors"]["mount"]["position_mm"] == [0.0, 0.0, 0.0]
    # Optic rail sits on top, the muzzle is the front of the model, centred along its length.
    low, high = manifest["base"]["bounds_mm"]
    assert anchors["muzzle"]["position_mm"][0] == pytest.approx(high[0], abs=0.5)
    assert anchors["rail_top_optic"]["position_mm"][1] == pytest.approx(high[1], abs=0.5)
    assert low[0] == pytest.approx(-high[0], abs=0.5)


def test_a_brand_style_changes_the_look_not_the_fitting_points(tmp_path, built):
    _, standard = built
    short = parametric_ar.build({"brand": "Example", "barrel_in": 10.5, "handguard_in": 9.5, "handguard": "round",
                                 "colors": {"receiver": [140, 120, 90]}}, tmp_path)
    assert short["base"]["size_mm"][0] < standard["base"]["size_mm"][0] - 100
    assert set(short["base"]["anchors"]) == set(standard["base"]["anchors"])
    assert json.loads((tmp_path / "manifest.json").read_text())["brand"] == "Example"


def test_compact_platform_base_and_parts_are_closed_models(tmp_path):
    from forge import parametric_compact
    for name, solids in [("base", parametric_compact.base_parts(parametric_compact.DEFAULT_STYLE)),
                         *((kind, parametric_compact.part_solids(kind)) for kind in parametric_compact.PARTS)]:
        parametric_ar.to_glb(solids, parametric_compact.DEFAULT_STYLE["colors"], tmp_path / f"{name}.glb")
        scene = trimesh.load(tmp_path / f"{name}.glb")
        assert scene.geometry and all(g.is_watertight and g.volume > 0 for g in scene.geometry.values()), name
