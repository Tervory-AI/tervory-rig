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
# y = 0 the bore axis. Envelope from the published Type B class dimensions: about 186 mm
# slide, 140 mm high, 30 mm wide, grip raked about 16 degrees.
DEFAULT_STYLE = {"name": "Compact striker, standard slide", "windows": False,
                 "colors": {"slide": [34, 34, 36], "frame": [26, 26, 28], "barrel": [58, 58, 60],
                            "accent": [90, 92, 96], "furniture": [30, 30, 32]}}


def _lean(angle_deg):
    # Rotation about z: the magazine axis leans back with the grip.
    half = math.radians(-angle_deg) / 2
    return [0.0, 0.0, round(math.sin(half), 6), round(math.cos(half), 6)]


def _round():
    return _m3d().JoinType.Round




def _cs_offset(cs, delta: float, segments: int = 16):
    try:
        return cs.offset(delta, _round(), circular_segments=segments)
    except TypeError:
        return cs.offset(delta, _round(), 2.0, segments)


def section(points, r_in=0.0, r_out=0.0):
    pts = [(float(x), float(y)) for x, y in points]
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    cs = _m3d().CrossSection([pts if area > 0 else pts[::-1]])
    if r_out:
        cs = _cs_offset(_cs_offset(cs, -r_out, 16), r_out, 16)
    if r_in:
        cs = _cs_offset(_cs_offset(cs, r_in, 16), -r_in, 16)
    return cs


def side(points, width, r_in=0.0, r_out=0.0):
    """Profile in (x, y) extruded across z, centred."""
    return _m3d().Manifold.extrude(section(points, r_in, r_out), float(width)).translate((0, 0, -width / 2))


def front(points_zy, length, start_x):
    """Section in (z, y) extruded along +x from start_x."""
    cs = section([(-z, y) for z, y in points_zy])  # drawn looking from the muzzle
    body = _m3d().Manifold.extrude(cs, float(length))   # along +z, section in (x=-z, y)
    return body.rotate((0.0, 90.0, 0.0)).translate((float(start_x), 0.0, 0.0))


def top(points_xz, height, start_y):
    """Plan in (x, z) extruded along +y from start_y."""
    cs = section([(x, -z) for x, z in points_xz])
    body = _m3d().Manifold.extrude(cs, float(height))   # along +z
    return body.rotate((-90.0, 0.0, 0.0)).translate((0.0, float(start_y), 0.0))


def stadium(length, width, at_x, y, thick=1.0, r=None):
    r = width / 2 if r is None else r
    cs = _cs_offset(_m3d().CrossSection.square((length - 2 * r, width - 2 * r), center=True), r, 24)
    slab = _m3d().Manifold.extrude(cs, thick).rotate((-90.0, 0.0, 0.0))  # x-z plan, extruded along +y
    return slab.translate((at_x, y, 0.0))


L = 186.0          # slide length
TOP = 21.0         # slide top above bore
BOT = -8.0         # slide bottom
W = 24.0           # slide width
GRIP = 16.0        # grip angle from vertical, degrees
GRIP_X, GRIP_TOP, GRIP_BASE = 35.0, -26.0, -114.0   # grip plan centre (top), grip top and base


def slide(windows=False):
    prof = side([(0, BOT), (0, TOP - 2), (2, TOP), (166, TOP), (L, TOP - 9), (L, BOT + 4), (L - 5, BOT)], 40, r_out=1.2)
    sec = front([(-W / 2, BOT), (W / 2, BOT), (W / 2, 12), (W / 2 - 4.5, TOP), (-W / 2 + 4.5, TOP), (-W / 2, 12)], L + 2, -1)
    plan = top([(0, -W / 2), (160, -W / 2), (L, -W / 2 + 3), (L, W / 2 - 3), (160, W / 2), (0, W / 2)], 60, -30)
    body = prof ^ sec ^ plan
    cuts = []
    # Rear and front cocking serrations, slanted, on both sides.
    for i in range(9):
        for s in (1, -1):
            cuts.append(box((1.5, 26, 4), (0, 0, 0)).rotate((0, 0, -12)).translate((7 + i * 3.3, 4, s * (W / 2 + 0.8))))
    for i in range(6):
        for s in (1, -1):
            cuts.append(box((1.5, 18, 4), (0, 0, 0)).rotate((0, 0, -12)).translate((146 + i * 3.3, 0, s * (W / 2 + 0.8))))
    # Ejection port (right side and top) and optic plate pocket.
    cuts.append(box((44, 20, 16), (114, 15, -6)))
    cuts.append(box((40, 3, 16.5), (42, TOP - 0.5, 0)))
    if windows:
        for i in range(3):
            cuts.append(box((11, 12, 9), (138 + i * 14, TOP - 2, 0)))
    body = subtract(body, cuts)
    plate = box((39, 2.4, 16), (42, TOP - 1.3, 0))
    rear = subtract(box((9, 6, 18), (9, TOP + 3, 0)), [box((10, 3.5, 3.4), (9, TOP + 5, 0))])
    rear = rear ^ side([(4, TOP), (14, TOP), (14, TOP + 6), (8, TOP + 6)], 30)
    front_sight = side([(166, TOP - 0.5), (172, TOP - 2.5), (171, TOP + 4.5), (167, TOP + 4.5)], 3.6)
    extractor = box((22, 4, 1.2), (126, 9, -W / 2 + 0.2))
    return body, union([plate, rear, front_sight, extractor])


def frame():
    lean = math.tan(math.radians(GRIP))
    # Upper frame: beavertail, rails under the slide, dust cover with accessory rail.
    upper = side([(-12, BOT - 3), (-5, BOT), (176, BOT), (176, -19), (172, -23), (100, -23), (96, -21),
                  (60, -21), (57, -27), (14, -27), (6, -21), (-6, -16), (-13, -12)], 26, r_in=3, r_out=1.5)
    # Chamfer the dust cover's lower edges only.
    chamfer = front([(-13, BOT), (13, BOT), (13, -19), (10, -23.5), (-10, -23.5), (-13, -19)], 120, 60)
    upper = union([subtract(upper, [box((122, 30, 40), (120, -15, 0))]), upper ^ chamfer])
    rail = subtract(box((48, 4, 21), (150, -24.5, 0)), [box((5.3, 3, 23), (132 + i * 10, -26, 0)) for i in range(4)])
    # Trigger guard: squared front, rounded, 10 mm thick.
    guard_out = side([(58, -23), (104, -23), (108, -44), (102, -50), (64, -50), (56, -42)], 10, r_out=5)
    guard_in = side([(66, -26), (99, -26), (101, -43), (97, -46), (68, -46), (65, -40)], 14, r_out=4)
    guard = subtract(guard_out, [guard_in])
    # Grip: hull of rounded plan sections from the top of the grip to the base, leaning back.
    top_y, base_y = GRIP_TOP, GRIP_BASE
    drop = (top_y - base_y) * lean
    grip = _m3d().Manifold.batch_hull([
        stadium(48, 29, GRIP_X, top_y - 1, 1, 11),
        stadium(51, 30, GRIP_X - drop * 0.5, (top_y + base_y) / 2, 1, 12),
        stadium(52, 30, GRIP_X - drop - 1, base_y, 1, 11)])
    # Front-strap relief under the guard and a flared magazine well.
    grip = subtract(grip, [box((12, 6, 40), (60, -52, 0))])
    flare = _m3d().Manifold.batch_hull([stadium(54, 31.5, GRIP_X - drop - 2, base_y, 1, 12),
                                    stadium(52, 30, GRIP_X - drop - 0.5, base_y + 9, 1, 11)])
    well = _m3d().Manifold.batch_hull([stadium(36, 21, GRIP_X - drop - 1, base_y - 1, 1, 8),
                                   stadium(34, 19, GRIP_X - drop + 1, base_y + 5, 1, 7)])
    grip = subtract(union([grip, flare]), [well])
    # Grip texture: shallow horizontal grooves on the front strap and side panels.
    tex = []
    for i in range(16):
        y = -40 - i * 5.5
        x = GRIP_X - (top_y - y) * lean
        for s in (1, -1):
            tex.append(box((34, 1.2, 2), (x - 2, y, s * 15.6)).rotate((0, 0, 0)))
    grip = subtract(grip, tex)
    # Controls: slide stop lever (left), takedown lever, magazine release, both sides.
    controls = union([box((22, 3, 2), (70, -14, 13.6)), box((8, 8, 2), (60, -16, 13.6)),
                      box((9, 9, 1.6), (78, -12, 13.4)), box((9, 9, 1.6), (78, -12, -13.4)),
                      box((5, 9, 2), (58, -30, 14.8)), box((5, 9, 2), (58, -30, -14.8))])
    return union([upper, rail, guard, grip]), controls


def base_parts(style):
    slide_body, slide_parts = slide(style.get("windows", False))
    frame_body, controls = frame()
    barrel = union([cylinder_x(6.4, 10, L - 9, 0, 0, 40), box((44, 13, 15), (114, 9, 0))])
    barrel = subtract(barrel, [cylinder_x(4.6, 12, L - 6, 0, 0, 32)])
    trigger = side([(78, -24), (83, -24), (84, -30), (82, -40), (78, -41), (79, -32)], 6, r_out=1)
    return {"slide": slide_body, "frame": frame_body, "barrel": barrel,
            "furniture": union([slide_parts, controls, trigger])}


def base_anchors(style):
    def at(x, y, z=0.0, q=IDENTITY):
        return {"position_mm": [round(float(x), 2), round(float(y), 2), round(float(z), 2)], "quaternion": q}
    drop = (GRIP_TOP - GRIP_BASE) * math.tan(math.radians(GRIP))
    return {"optic_plate": at(42, TOP - 2),
            "accessory_rail": at(150, -26.5, 0, [1.0, 0.0, 0.0, 0.0]),    # parts built upward, hung below
            "muzzle": at(L + 1, 0),
            "trigger": at(80, -24),
            "magazine_well": at(round(GRIP_X - drop - 1, 2), GRIP_BASE)}   # the base is level


def part_solids(kind):
    """{material: solid} for one part, built around its mount point at the origin."""
    if kind in ("dot_open", "dot_small"):
        # Open reflex sight: low base, rear body, arched hood around the lens.
        k = 0.88 if kind == "dot_small" else 1.0
        sec = front([(-12.5, 0), (12.5, 0), (12.5, 8), (8.5, 25), (-8.5, 25), (-12.5, 8)], 60, -30)
        base = side([(-22, 0), (22, 0), (22, 5), (-22, 5)], 25)
        rear = side([(-22, 4), (-3, 4), (-3, 15), (-19, 15), (-22, 12)], 25, r_out=2) ^ sec
        hood = side([(3, 4), (19, 4), (22, 12), (17, 25), (8, 25), (3, 19)], 25, r_out=2) ^ sec
        hood = subtract(hood, [front([(-8.5, 9), (8.5, 9), (8.5, 21.5), (-8.5, 21.5)], 40, -10)])
        buttons = union([box((5, 2, 4), (-12, 15.5, s)) for s in (6, -6)])
        lens = box((1.2, 12.5, 17), (12, 15.3, 0))
        return {"furniture": union([base, rear, hood, buttons]).scale((k, k, k)), "accent": lens.scale((k, k, k))}
    if kind == "dot_enclosed":
        # Enclosed emitter: a closed housing with a tunnel window, front and rear glass.
        sec = front([(-14, 0), (14, 0), (14, 20), (10, 27), (-10, 27), (-14, 20)], 60, -30)
        shell = side([(-24, 0), (24, 0), (24, 27), (-20, 27), (-24, 22)], 28, r_out=3) ^ sec
        shell = subtract(shell, [front([(-10, 9), (10, 9), (10, 23), (-10, 23)], 60, -30)])
        glass = union([box((1, 14, 20), (x, 16, 0)) for x in (21, -21)])
        return {"furniture": shell, "accent": glass}
    if kind == "screws":
        return {"barrel": union([box((3, 2.5, 3), (x, 1.25, 0)) for x in (-15, 15)])}
    if kind == "light":
        # Compact light: rail clamp on top (hung under the rail), rounded body, bezel and lens.
        clamp = side([(-14, 0), (14, 0), (12, 6), (-12, 6)], 22)
        body = side([(-24, 5), (28, 5), (30, 9), (30, 30), (-18, 30), (-24, 24)], 30, r_out=4)
        body = body ^ front([(-15, 5), (15, 5), (15, 26), (11, 31), (-11, 31), (-15, 26)], 80, -30)
        bezel = cylinder_x(13.5, 8, 30, 18, 0, 40)
        switches = union([box((10, 6, 2), (-18, 20, s)) for s in (15.5, -15.5)])
        return {"furniture": union([clamp, body, bezel, switches]), "accent": cylinder_x(11.5, 1.2, 38, 18, 0, 40)}
    if kind.startswith("magazine_"):
        drop = {"magazine_12": 0.0, "magazine_15": 11.0, "magazine_18": 22.0}[kind]
        # The tube sits inside the grip; below the grip only the base pad (and its extension,
        # tapering from the grip's flared base) shows.
        lean = math.tan(math.radians(GRIP))
        tube = box((34, 70, 19), (0, 35, 0)).rotate((0.0, 0.0, -GRIP))
        pad = _m3d().Manifold.batch_hull([stadium(52, 30, 0, -1, 1, 11),
                                          stadium(47, 27.5, -(3 + drop) * lean, -(3 + drop), 1, 10)])
        return {"frame": union([tube, pad])}
    if kind == "trigger":
        return {"accent": side([(-2, 0), (3, 0), (4.5, -6), (4.5, -17), (0.5, -17), (0, -6)], 6.5, r_out=0.8)}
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
