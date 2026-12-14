"""Compact striker platform display models for Rig's 3D view, fitting and configurator.

The same approach as parametric_ar: one shared base (slide, frame, grip, trigger guard,
barrel crown) from the common outside envelope, with the fitting points these products
share: the optic plate cut, the accessory rail under the dust cover, the muzzle, the
trigger and the magazine well. A brand is a style (colours, slide windows). Parts are built
around their own mount point at the origin. Display models only: outside shape and fitting
points, no internal features.

    python -m forge.parametric_compact --library --out DIR --gltf-transform PATH
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from forge.parametric_ar import IDENTITY, _m3d, box, cylinder_x, subtract, to_glb, union

# Millimetres: x forward (muzzle), y up, z to the left. x = 0 is the slide's rear face,
# y = 0 the bore axis.
SLIDE_LENGTH = 186.0
SLIDE_TOP = 22.0
SLIDE_WIDTH = 24.0
GRIP_ANGLE = 18.0           # degrees the grip leans back from vertical
GRIP_BOTTOM = -118.0
GRIP_FRONT, GRIP_BACK = 66.0, 18.0   # front and back strap where they meet the frame
DEFAULT_STYLE = {"name": "Compact striker, standard slide", "windows": False,
                 "colors": {"slide": [36, 36, 38], "frame": [28, 28, 30], "barrel": [70, 70, 72],
                            "accent": [90, 92, 96], "furniture": [32, 32, 34]}}


def prism_z(points_xy, width):
    """A side profile given as (x, y) points, extruded across z and centred."""
    m3d = _m3d()
    ring = [(float(x), float(y)) for x, y in points_xy]
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))
    section = m3d.CrossSection([ring if area > 0 else ring[::-1]])
    return m3d.Manifold.extrude(section, float(width)).translate((0.0, 0.0, -width / 2))


def _lean(angle_deg):
    # Rotation about z: the magazine axis leans back with the grip.
    half = math.radians(-angle_deg) / 2
    return [0.0, 0.0, round(math.sin(half), 6), round(math.cos(half), 6)]


def base_parts(style):
    lean = math.tan(math.radians(GRIP_ANGLE))
    slide = union([box((SLIDE_LENGTH, SLIDE_TOP + 7, SLIDE_WIDTH), (SLIDE_LENGTH / 2, (SLIDE_TOP - 7) / 2, 0)),
                   box((6, 5, 4), (8, SLIDE_TOP + 2.5, 0)),                      # rear sight
                   box((4, 5, 3), (SLIDE_LENGTH - 8, SLIDE_TOP + 2.5, 0))])      # front sight
    cuts = [box((46, 4, 20), (43, SLIDE_TOP - 1, 0))]                           # optic plate cut
    cuts += [box((1.6, 18, 2), (8 + i * 3.2, 9, side * (SLIDE_WIDTH / 2))) for i in range(8) for side in (1, -1)]
    cuts += [box((44, 30, 2), (110, 2, -SLIDE_WIDTH / 2))]                      # ejection port (right)
    if style.get("windows"):
        cuts += [box((12, 8, 12), (125 + i * 18, SLIDE_TOP - 2, 0)) for i in range(3)]
    slide = subtract(slide, cuts)
    drop = (-24 - GRIP_BOTTOM) * lean
    grip = prism_z([(-8, -7), (72, -7), (72, -21), (GRIP_FRONT, -24), (GRIP_FRONT - drop, GRIP_BOTTOM),
                    (GRIP_BACK - drop, GRIP_BOTTOM), (GRIP_BACK, -24), (-10, -13)], 29)
    dust_cover = box((120, 13, 27), (120, -13.5, 0))
    rail_body = box((44, 5, 21), (150, -22.5, 0))
    rail_slots = [box((5.3, 3, 23), (134 + i * 10, -24, 0)) for i in range(4)]
    guard = subtract(box((44, 26, 12), (92, -33, 0)), [box((36, 20, 14), (92, -33, 0))])
    frame = union([grip, dust_cover, subtract(rail_body, rail_slots), guard])
    barrel = subtract(cylinder_x(6.5, 8, SLIDE_LENGTH - 7, 0, 0, 32), [cylinder_x(4.5, 8, SLIDE_LENGTH - 5, 0, 0, 24)])
    trigger = box((5, 16, 6), (84, -31, 0))
    return {"slide": slide, "frame": frame, "barrel": barrel, "furniture": trigger}


def base_anchors(style):
    def at(x, y, z=0.0, q=IDENTITY):
        return {"position_mm": [round(float(x), 2), round(float(y), 2), round(float(z), 2)], "quaternion": q}
    drop = (-24 - GRIP_BOTTOM) * math.tan(math.radians(GRIP_ANGLE))
    well_x = (GRIP_FRONT + GRIP_BACK) / 2 - drop
    return {"optic_plate": at(43, SLIDE_TOP - 3),
            "accessory_rail": at(150, -25, 0, [1.0, 0.0, 0.0, 0.0]),      # parts built upward, hung below
            "muzzle": at(SLIDE_LENGTH + 1, 0),
            "trigger": at(84, -23),
            "magazine_well": at(round(well_x, 2), GRIP_BOTTOM, 0, _lean(GRIP_ANGLE))}


def part_solids(kind):
    """{material: solid} for one part, built around its mount point at the origin."""
    if kind in ("dot_open", "dot_small"):
        scale = 0.88 if kind == "dot_small" else 1.0
        hood = subtract(box((9, 24, 25), (16, 14, 0)), [box((11, 16, 19), (16, 16, 0))])
        body = union([box((46, 8, 25), (0, 4, 0)), box((10, 22, 25), (-16, 11, 0)), hood,
                      box((8, 4, 8), (-6, 10, 0))])
        return {"furniture": body.scale((scale, scale, scale)),
                "accent": box((1.5, 14, 17), (14, 16, 0)).scale((scale, scale, scale))}
    if kind == "dot_enclosed":
        shell = subtract(box((50, 27, 28), (0, 13.5, 0)), [box((52, 15, 20), (0, 15, 0))])
        return {"furniture": shell, "accent": box((1.5, 15, 20), (20, 15, 0))}
    if kind == "screws":
        return {"barrel": union([box((3, 2.5, 3), (x, 1.25, 0)) for x in (-15, 15)])}
    if kind == "light":
        return {"furniture": union([box((26, 8, 21), (0, 4, 0)), box((62, 26, 30), (10, 21, 0)),
                                    cylinder_x(14, 8, 41, 21, 0, 32)]),
                "accent": cylinder_x(12, 1.5, 48.5, 21, 0, 32)}
    if kind.startswith("magazine_"):
        drop = {"magazine_12": 0.0, "magazine_15": 11.0, "magazine_18": 22.0}[kind]
        body = union([box((36, 70, 20), (0, 35, 0)), box((46, 6 + drop, 27), (0, -(6 + drop) / 2, 0))])
        return {"frame": body}
    if kind == "trigger":
        return {"accent": union([box((6, 17, 7), (0, -9, 0)), box((3, 5, 5), (0, -1, 0))])}
    if kind in ("barrel_threaded", "barrel_lh"):
        protector = 10.0 if kind == "barrel_threaded" else 16.0
        thread = subtract(cylinder_x(6.3, 14, 0, 0, 0, 32), [cylinder_x(6.6, 0.8, 2 + i * 1.6, 0, 0, 32, 5.9)
                                                            for i in range(7)])
        return {"barrel": thread, "accent": cylinder_x(7.6, protector, 14 - protector + 6, 0, 0, 32)}
    raise ValueError("Unknown part: " + kind)


PARTS = {
    # kind: (category, base anchor, display name, category words it may be listed under, name words)
    "dot_enclosed": ("Sights", "optic_plate", "Enclosed red dot", ["sight", "optic", "dot"], r"\b(acro|enclosed)\b"),
    "dot_small": ("Sights", "optic_plate", "Slim red dot", ["sight", "optic", "dot"], r"\b(rms|slim|micro)\b"),
    "dot_open": ("Sights", "optic_plate", "Open red dot", ["sight", "optic", "dot"], ""),
    "screws": ("Parts", "optic_plate", "Optic screws", ["part"], r"\bscrews?\b"),
    "light": ("Lights", "accessory_rail", "Weapon light", ["light"], ""),
    "magazine_18": ("Magazines", "magazine_well", "Extended magazine", ["magazine", "mag"], r"\b(1[7-9]|2\d)\b"),
    "magazine_15": ("Magazines", "magazine_well", "Magazine with extension", ["magazine", "mag"], r"\b1[4-6]\b"),
    "magazine_12": ("Magazines", "magazine_well", "Flush magazine", ["magazine", "mag"], ""),
    "trigger": ("Triggers", "trigger", "Flat trigger", ["trigger"], ""),
    "barrel_lh": ("Barrels", "muzzle", "Threaded barrel, LH thread", ["barrel"], r"\b(lh|left)\b|13\.5"),
    "barrel_threaded": ("Barrels", "muzzle", "Threaded barrel", ["barrel"], ""),
}
MATCH = {"words": "", "categories": ["pistol", "handgun"]}


def build(style: dict, path: Path) -> dict:
    style = {**DEFAULT_STYLE, **style, "colors": {**DEFAULT_STYLE["colors"], **style.get("colors", {})}}
    # The viewer turns the model about its origin: centre the base on its bounding box.
    solids = base_parts(style)
    low = [min(s.bounding_box()[i] for s in solids.values()) for i in (0, 1)]
    high = [max(s.bounding_box()[i + 3] for s in solids.values()) for i in (0, 1)]
    shift = [-(lo + hi) / 2 for lo, hi in zip(low, high)]
    solids = {k: s.translate((shift[0], shift[1], 0.0)) for k, s in solids.items()}
    anchors = base_anchors(style)
    for anchor in anchors.values():
        for i in (0, 1):
            anchor["position_mm"][i] = round(anchor["position_mm"][i] + shift[i], 2)
    return to_glb(solids, style["colors"], path, anchors)


def library(out: Path, compress) -> dict:
    from forge import platform_library
    bases = {"standard": (lambda p: build({}, p), {}),
             "windows": (lambda p: build({"windows": True, "name": "Compact striker, slide windows"}, p),
                         {"words": r"\b(ported|windows?|cut)\b"})}
    parts = {}
    for kind, (category, mount, name, categories, words) in PARTS.items():
        def make(path, kind=kind):
            return to_glb(part_solids(kind), DEFAULT_STYLE["colors"], path,
                          {"mount": {"position_mm": [0.0, 0.0, 0.0], "quaternion": IDENTITY}})
        parts[kind] = (make, {"category": category, "mounts_on": mount, "name": name,
                              "categories": categories, "words": words})
    meta = {"platform": "Compact striker", "match": MATCH, "default": "standard"}
    return platform_library.write(out, meta, bases, parts, compress)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--library", action="store_true")
    parser.add_argument("--gltf-transform", default="gltf-transform")
    args = parser.parse_args(argv)
    if args.library:
        from forge import platform_library
        index = library(args.out, platform_library.meshopt(args.gltf_transform))
        print(json.dumps({"bases": sorted(index["bases"]), "parts": sorted(index["parts"])}))
        return
    args.out.mkdir(parents=True, exist_ok=True)
    print(json.dumps(build({}, args.out / "base.glb")))


if __name__ == "__main__":
    main()
