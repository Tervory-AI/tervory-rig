"""AR platform display models for Rig's 3D view, fitting and configurator.

One shared base (upper, lower, barrel, handguard, buffer tube, grip, magazine) built from
the platform's standard outside envelope, with the standard fitting points every brand
shares: top rail, handguard sides and bottom, muzzle, buffer tube, grip and magazine well.
Each brand is a style layer (colours, handguard shape and length, barrel length, stock,
grip angle) over that base. Parts are built around their own mount point at the origin, so
Rig's assembly snaps them onto the base's named points.

These are display models: outside shape and fitting points only, approximate to the
millimetre where it shows, no internal features. Free and open: manifold3d and trimesh.

    python -m forge.parametric_ar --style style.json --out DIR
writes base.glb, one GLB per part, and manifest.json (sizes and anchors in millimetres).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

# Coordinates in millimetres: x forward (muzzle), y up, z to the shooter's left.
# x = 0 is the rear face of the upper receiver, y = 0 the bore axis.
RAIL_TOP = 31.0           # top of the flat-top rail above the bore
RAIL_WIDTH = 21.2         # standard rail width
SLOT_PITCH = 10.0         # standard slot spacing
UPPER_LENGTH = 178.0
IDENTITY = [0.0, 0.0, 0.0, 1.0]

DEFAULT_STYLE = {
    "brand": "Standard",
    "name": "AR-15, 16 in",
    "colors": {"receiver": [42, 44, 46], "handguard": [42, 44, 46], "barrel": [30, 30, 32],
               "furniture": [36, 36, 38], "accent": [90, 92, 96]},
    "barrel_in": 16.0,
    "handguard_in": 15.0,
    "handguard": "octagon",     # octagon | round | slim
    "stock": "collapsible",     # collapsible | fixed
    "grip_angle_deg": 20.0,
}


def _m3d():
    import manifold3d as m3d
    return m3d


def box(size, at):
    m3d = _m3d()
    return m3d.Manifold.cube(tuple(float(v) for v in size), center=True).translate(tuple(float(v) for v in at))


def cylinder_x(radius, length, start_x, y=0.0, z=0.0, segments=40, radius_end=None):
    """A cylinder along +x from start_x."""
    m3d = _m3d()
    body = m3d.Manifold.cylinder(float(length), float(radius), float(radius if radius_end is None else radius_end),
                                 segments)
    return body.rotate((0.0, 90.0, 0.0)).translate((float(start_x), float(y), float(z)))


def prism_x(points_yz, length, start_x):
    """A cross-section given as (y, z) points, extruded along +x from start_x."""
    m3d = _m3d()
    # Extrude along +z with the section drawn as (x=z, y=y), then swap the x and z axes.
    ring = [(float(z), float(y)) for y, z in points_yz]
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))
    section = m3d.CrossSection([ring if area > 0 else ring[::-1]])
    return _swap_xz(m3d.Manifold.extrude(section, float(length))).translate((float(start_x), 0.0, 0.0))


def _swap_xz(solid):
    # Swapping two axes mirrors the solid; reversing each triangle keeps it facing outward.
    m3d = _m3d()
    mesh = solid.to_mesh()
    verts = np.asarray(mesh.vert_properties, dtype=np.float32).copy()
    verts[:, [0, 2]] = verts[:, [2, 0]]
    tris = np.asarray(mesh.tri_verts, dtype=np.uint32)[:, ::-1].copy()
    return m3d.Manifold(m3d.Mesh(vert_properties=verts, tri_verts=tris))


def union(parts):
    m3d = _m3d()
    return m3d.Manifold.batch_boolean([p for p in parts if p is not None], m3d.OpType.Add)


def subtract(solid, cuts):
    m3d = _m3d()
    return m3d.Manifold.batch_boolean([solid, *cuts], m3d.OpType.Subtract)


def rail(length, start_x, y_base, width=RAIL_WIDTH, height=None, z=0.0, side=None):
    """A slotted rail on top of y_base (or on a side when side is +1/-1), slots every 10 mm."""
    height = height if height is not None else RAIL_TOP - y_base
    body = box((length, height, width), (start_x + length / 2, y_base + height / 2, z))
    slots = [box((5.3, 3.0, width + 2), (start_x + 5 + i * SLOT_PITCH, y_base + height - 1.2, z))
             for i in range(int((length - 6) // SLOT_PITCH) + 1)]
    solid = subtract(body, slots)
    if side:
        solid = solid.rotate((float(-90 * side), 0.0, 0.0))
    return solid


# ------------------------------------------------------------------ the shared base

def base_parts(style):
    """The rifle without its stock, magazine or accessories: {material: solid}."""
    barrel_len = style["barrel_in"] * 25.4
    guard_len = style["handguard_in"] * 25.4
    front = UPPER_LENGTH
    # Upper receiver: body, flat-top rail, ejection port cover, forward assist, charging handle.
    upper = union([
        box((UPPER_LENGTH, 36, 26), (UPPER_LENGTH / 2, 4, 0)),
        rail(UPPER_LENGTH - 6, 3, 22),
        box((60, 12, 3), (95, 2, -14)),                       # port cover (right side)
        cylinder_x(6, 22, 150, 8, -13, 20),                   # forward assist boss
        box((20, 7, 18), (-8, 18, 0)),                         # charging handle latch
        cylinder_x(17, 14, front - 2, 0, 0, 40),              # barrel nut collar
    ])
    # Lower receiver envelope: body, magazine well, trigger guard, buffer tower.
    lower = union([
        box((182, 34, 24), (96, -31, 0)),
        box((70, 42, 30), (132, -60, 0)),                      # magazine well
        box((76, 6, 22), (62, -78, 0)),                        # trigger guard
        box((8, 26, 22), (26, -64, 0)),
        cylinder_x(19, 26, -16, -8, 0, 40),                    # buffer tower
    ])
    lower = subtract(lower, [box((60, 30, 26), (62, -63, 0))])
    buffer_tube = cylinder_x(15.5, 190, -200, -8, 0, 40)
    barrel = union([cylinder_x(9.5, barrel_len - 12, front, 0, 0, 32),
                    cylinder_x(11, 12, front + barrel_len - 12, 0, 0, 32)])
    guard = handguard(style["handguard"], guard_len, front + 10)
    grip = pistol_grip(style["grip_angle_deg"]).translate((36.0, -48.0, 0.0))
    return {"receiver": union([upper, lower, buffer_tube]), "handguard": guard,
            "barrel": barrel, "furniture": grip}


def handguard(kind, length, start_x):
    radius = {"octagon": 25.0, "round": 24.0, "slim": 21.0}[kind]
    if kind == "octagon":
        points = [(radius * math.sin(math.radians(22.5 + 45 * i)), radius * math.cos(math.radians(22.5 + 45 * i)))
                  for i in range(8)]
        body = prism_x([(y, z) for z, y in points], length, start_x)
    else:
        body = cylinder_x(radius, length, start_x, 0, 0, 48)
    bore = cylinder_x(radius - 3.5, length + 2, start_x - 1, 0, 0, 40)
    slots = []
    # Slots along the bottom and both sides (one row each), 7 x 32 mm, as on the common standard.
    for i in range(int((length - 40) // 40)):
        x = start_x + 30 + i * 40
        slots += [box((32, 8, 7), (x, -radius + 1, 0)),
                  box((32, 7, 8), (x, 0, radius - 1)), box((32, 7, 8), (x, 0, -radius + 1))]
    top = rail(length, start_x, radius - 4)
    return union([subtract(body, [bore, *slots]), top])


def pistol_grip(angle_deg):
    shape = union([box((32, 92, 24), (0, -46, 0)), box((34, 10, 26), (2, -4, 0))])
    return shape.rotate((0.0, 0.0, float(angle_deg)))


def base_anchors(style):
    barrel_len = style["barrel_in"] * 25.4
    guard_len = style["handguard_in"] * 25.4
    guard_r = {"octagon": 25.0, "round": 24.0, "slim": 21.0}[style["handguard"]]
    gx = UPPER_LENGTH + 10
    def at(x, y, z=0.0, q=IDENTITY):
        return {"position_mm": [round(float(x), 2), round(float(y), 2), round(float(z), 2)], "quaternion": q}
    roll_left = [math.sin(math.radians(45)), 0.0, 0.0, math.cos(math.radians(45))]     # +90 deg about x
    roll_right = [-math.sin(math.radians(45)), 0.0, 0.0, math.cos(math.radians(45))]
    roll_under = [1.0, 0.0, 0.0, 0.0]                                                # 180 deg about x
    return {
        "rail_top_optic": at(105, RAIL_TOP),                    # optics: receiver rail, eye relief fixed by the part
        "rail_top_front": at(gx + 60, guard_r + 4),          # handguard top rail (offset optics, lasers)
        "guard_left": at(gx + guard_len - 90, 0, guard_r, roll_left),
        "guard_right": at(gx + guard_len - 90, 0, -guard_r, roll_right),
        "guard_bottom": at(gx + 80, -guard_r, 0, roll_under),
        "muzzle": at(UPPER_LENGTH + barrel_len, 0),
        "buffer_tube": at(-60, -8),
        "magazine_well": at(132, -81),
    }


# ------------------------------------------------------------------ parts that snap on

def part_solids(kind):
    """{material: solid} for one part, built around its mount point at the origin."""
    if kind == "red_dot":
        return {"furniture": union([box((40, 9, 22), (0, 4.5, 0)), box((44, 28, 30), (2, 24, 0)),
                                     cylinder_x(13, 6, 22, 24, 0, 32)]),
                "accent": cylinder_x(11, 2, 27, 24, 0, 32)}
    if kind == "lpvo":
        tube = union([cylinder_x(15, 150, -75, 38, 0, 40), cylinder_x(15, 70, 75, 38, 0, 40, 19),
                      cylinder_x(21, 20, -105, 38, 0, 40, 15), cylinder_x(23, 30, 145, 38, 0, 40),
                      box((28, 22, 22), (10, 56, 0)), cylinder_x(10, 30, 0, 38, -15, 24)])
        mount = union([box((120, 8, 22), (0, 4, 0)), box((14, 26, 24), (-45, 20, 0)), box((14, 26, 24), (45, 20, 0))])
        return {"furniture": tube, "receiver": mount}
    if kind == "light":
        return {"furniture": union([box((30, 10, 20), (0, 5, 0)), cylinder_x(12.5, 110, -40, 22, 0, 32),
                                     cylinder_x(15, 30, 70, 22, 0, 32)]),
                "accent": cylinder_x(13, 2, 100, 22, 0, 32)}
    if kind == "vertical_grip":
        return {"furniture": union([box((40, 8, 22), (0, 4, 0)), box((30, 85, 28), (0, 50, 0))])}
    if kind == "brake":
        body = cylinder_x(11.5, 58, 0, 0, 0, 32)
        ports = [box((8, 30, 6), (12 + i * 12, 0, 0)) for i in range(4)]
        return {"barrel": subtract(body, ports)}
    if kind == "suppressor":
        return {"barrel": union([cylinder_x(19, 165, 0, 0, 0, 48), cylinder_x(17, 10, 165, 0, 0, 48)])}
    if kind == "stock_collapsible":
        return {"furniture": union([box((150, 22, 34), (-80, 0, 0)), box((60, 95, 40), (-170, -28, 0)),
                                     box((24, 110, 42), (-210, -30, 0))])}
    if kind == "stock_fixed":
        return {"furniture": union([cylinder_x(22, 200, -230, 0, 0, 40, 26),
                                     box((150, 70, 36), (-150, -40, 0)), box((22, 140, 44), (-232, -40, 0))])}
    if kind == "magazine_30":
        body = union([box((62, 60, 22), (0, -30, 0)), box((60, 110, 22), (8, -110, 0)).rotate((0.0, 0.0, 8.0)),
                      box((66, 8, 26), (18, -168, 0))])
        return {"furniture": body}
    raise ValueError("Unknown part: " + kind)


PARTS = {
    # kind: (category, base anchor it mounts on, display name)
    "red_dot": ("Optics", "rail_top_optic", "Red dot sight"),
    "lpvo": ("Optics", "rail_top_optic", "1-6x LPVO with mount"),
    "light": ("Lights", "guard_right", "Weapon light"),
    "vertical_grip": ("Grips", "guard_bottom", "Vertical grip"),
    "brake": ("Muzzle devices", "muzzle", "Muzzle brake"),
    "suppressor": ("Muzzle devices", "muzzle", "Suppressor"),
    "stock_collapsible": ("Stocks", "buffer_tube", "Collapsible stock"),
    "stock_fixed": ("Stocks", "buffer_tube", "Fixed stock"),
    "magazine_30": ("Magazines", "magazine_well", "30-round magazine"),
}


# ------------------------------------------------------------------ export

def _linear(channel: int) -> float:
    """Style colours are written as on screen (sRGB 0-255); glTF colour factors are linear."""
    c = channel / 255.0
    return round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 5)


def with_anchor_nodes(glb: bytes, anchors: dict) -> bytes:
    """Add each anchor as a named, empty root node (metres, glTF x,y,z,w rotation), the
    same contract forge models meet, so Rig's integrity check can verify every anchor."""
    import struct
    _, version, _, size, kind = struct.unpack_from("<4sIIII", glb)
    doc = json.loads(glb[20:20 + size])
    rest = glb[20 + size:]
    roots = doc["scenes"][doc.get("scene", 0)].setdefault("nodes", [])
    for name, anchor in anchors.items():
        roots.append(len(doc["nodes"]))
        doc["nodes"].append({"name": name, "translation": [v / 1000.0 for v in anchor["position_mm"]],
                             "rotation": list(anchor["quaternion"])})
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    body = struct.pack("<II", len(text), kind) + text + rest
    return struct.pack("<4sII", b"glTF", version, 12 + len(body)) + body


_PBR_CACHE: dict[str, tuple] = {}


def _surface_maps(kind: str):
    """Compact tileable PBR normal + roughness textures (128x128) for anodized metal, polymer, and steel."""
    if kind in _PBR_CACHE:
        return _PBR_CACHE[kind]
    from PIL import Image
    rng = np.random.default_rng(abs(hash(kind)) % (2**32))
    n = 128
    if kind in ("receiver", "slide", "handguard"):
        # Fine horizontal brushed anodized aluminum micro-grain
        base = rng.normal(0.0, 0.25, (n, n))
        grain = np.repeat(rng.normal(0.0, 0.45, (n, 1)), n, axis=1)
        h = 0.35 * base + 0.65 * grain
        strength, r_base, r_var, m_val = 0.85, 0.34, 0.06, 0.74
    elif kind == "barrel":
        # Turned satin steel finish
        grain = np.repeat(rng.normal(0.0, 0.35, (1, n)), n, axis=0)
        h = 0.25 * rng.normal(0.0, 0.2, (n, n)) + 0.75 * grain
        strength, r_base, r_var, m_val = 0.65, 0.28, 0.05, 0.86
    elif kind in ("furniture", "frame"):
        # Matte stippled polymer grip texture
        h = rng.normal(0.0, 0.85, (n, n))
        # Subtle regular stipple dots
        yy, xx = np.mgrid[0:n, 0:n]
        h += 0.45 * np.sin(xx * np.pi / 4.0) * np.sin(yy * np.pi / 4.0)
        strength, r_base, r_var, m_val = 1.45, 0.78, 0.08, 0.04
    elif kind == "lens":
        # Smooth anti-reflective coated optic glass
        h = np.zeros((n, n), dtype=np.float32)
        strength, r_base, r_var, m_val = 0.0, 0.08, 0.0, 0.12
    else:
        # Machined steel controls/accents
        h = rng.normal(0.0, 0.3, (n, n))
        strength, r_base, r_var, m_val = 0.55, 0.26, 0.05, 0.82

    gx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5 * strength
    gy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5 * strength
    nz = np.ones_like(h)
    inv = 1.0 / np.sqrt(gx * gx + gy * gy + nz * nz)
    n_rgb = np.stack([(-gx * inv) * 0.5 + 0.5, (-gy * inv) * 0.5 + 0.5, (nz * inv) * 0.5 + 0.5], axis=-1)
    normal_img = Image.fromarray(np.clip(n_rgb * 255.0, 0, 255).astype(np.uint8), mode="RGB")

    rough = np.clip(r_base + r_var * h, 0.05, 0.95)
    mr_rgb = np.stack([np.ones_like(h), rough, np.full_like(h, m_val)], axis=-1)
    mr_img = Image.fromarray(np.clip(mr_rgb * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    _PBR_CACHE[kind] = (normal_img, mr_img)
    return _PBR_CACHE[kind]


def _vertex_uv(vertices_m: np.ndarray, scale: float = 18.0) -> np.ndarray:
    """Continuous per-vertex UVs in metres preserving shared watertight manifold topology."""
    u = (vertices_m[:, 0] + 0.7 * vertices_m[:, 2]) * scale
    v = (vertices_m[:, 1] + 0.7 * vertices_m[:, 2]) * scale
    return np.stack([u, v], axis=-1).astype(np.float32)


def to_glb(solids: dict, colors: dict, path: Path, anchors: dict | None = None) -> dict:
    import trimesh
    from trimesh.visual.material import PBRMaterial
    scene = trimesh.Scene()
    for material, solid in solids.items():
        if solid is None or solid.is_empty():
            continue
        mesh = solid.to_mesh()
        verts = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3] / 1000.0
        faces = np.asarray(mesh.tri_verts, dtype=np.int64)
        uvs = _vertex_uv(verts)
        shape = trimesh.Trimesh(verts, faces, process=False)
        normal_img, mr_img = _surface_maps(material)
        default_rgb = [28, 62, 96] if material == "lens" else [60, 60, 60]
        shape.visual = trimesh.visual.TextureVisuals(uv=uvs, material=PBRMaterial(
            name=material,
            baseColorFactor=[*(_linear(c) for c in colors.get(material, default_rgb)), 1.0],
            normalTexture=normal_img,
            metallicRoughnessTexture=mr_img,
            metallicFactor=1.0,
            roughnessFactor=1.0,
        ))
        scene.add_geometry(shape, node_name=material, geom_name=material)
    path.write_bytes(with_anchor_nodes(scene.export(file_type="glb"), anchors or {}))
    bounds = scene.bounds * 1000.0
    return {"size_mm": [round(float(v), 2) for v in (bounds[1] - bounds[0])],
            "bounds_mm": bounds.round(2).tolist(), "anchors": anchors or {}}


def build(style: dict, out: Path) -> dict:
    style = {**DEFAULT_STYLE, **style, "colors": {**DEFAULT_STYLE["colors"], **style.get("colors", {})}}
    out.mkdir(parents=True, exist_ok=True)
    # The viewer turns the model about its origin: centre the base along its length.
    solids = base_parts(style)
    low = min(s.bounding_box()[0] for s in solids.values())
    high = max(s.bounding_box()[3] for s in solids.values())
    shift = -(low + high) / 2
    solids = {k: s.translate((shift, 0.0, 0.0)) for k, s in solids.items()}
    anchors = base_anchors(style)
    for anchor in anchors.values():
        anchor["position_mm"][0] = round(anchor["position_mm"][0] + shift, 2)
    manifest = {"platform": "AR-15", "brand": style["brand"], "name": style["name"], "style": style,
                "base": to_glb(solids, style["colors"], out / "base.glb", anchors), "parts": {}}
    for kind, (category, mount, name) in PARTS.items():
        info = to_glb(part_solids(kind), style["colors"], out / f"{kind}.glb",
                      {"mount": {"position_mm": [0.0, 0.0, 0.0], "quaternion": IDENTITY}})
        manifest["parts"][kind] = {**info, "category": category, "mounts_on": mount, "name": name}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


VARIANTS = {  # barrel length (in) -> handguard length (in)
    "10.5": 9.5, "14.5": 13.5, "16": 15.0, "18": 15.0, "20": 15.0}
# Which store products the shipped AR set covers, and which part shows each accessory
# (category words it may be listed under, words in its name; first match wins).
MATCH = {"words": r"\bAR[- ]?15\b|\bAR platform\b|\bAR-style\b", "categories": []}
SHOWS = {
    "lpvo": (["optic", "sight", "scope"], r"\b(lpvo|1-[468]x|scope|variable|magnif)"),
    "red_dot": (["optic", "sight", "red dot"], ""),
    "suppressor": (["muzzle", "suppressor"], r"\b(suppressor|silencer|moderator|can)\b"),
    "brake": (["muzzle", "brake", "compensator"], ""),
    "light": (["light"], ""),
    "vertical_grip": (["grip", "foregrip"], r"\b(vertical|foregrip|handstop|fore grip)\b"),
    "stock_fixed": (["stock"], r"\b(fixed|a2|precision)\b"),
    "stock_collapsible": (["stock"], ""),
    "magazine_30": (["magazine", "mag"], ""),
}


def library(out: Path, compress) -> dict:
    """Rig's shipped AR set: one base per barrel length plus the parts (see platform_library)."""
    from forge import platform_library

    def base(barrel, guard):
        def make(path):
            work = path.with_suffix("")
            manifest = build({"barrel_in": float(barrel), "handguard_in": guard, "name": f"AR-15, {barrel} in"}, work)
            path.write_bytes((work / "base.glb").read_bytes())
            return manifest["base"]
        return make, {"barrel_in": float(barrel)}

    def part(kind):
        category, mount, name = PARTS[kind]
        def make(path):
            return to_glb(part_solids(kind), DEFAULT_STYLE["colors"], path,
                          {"mount": {"position_mm": [0.0, 0.0, 0.0], "quaternion": IDENTITY}})
        categories, words = SHOWS[kind]
        return make, {"category": category, "mounts_on": mount, "name": name, "categories": categories, "words": words}

    meta = {"platform": "AR-15", "match": MATCH, "default": "16"}
    return platform_library.write(out, meta, {b: base(b, g) for b, g in VARIANTS.items()},
                                  {kind: part(kind) for kind in SHOWS}, compress)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--style", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--library", action="store_true", help="write Rig's shipped AR library")
    parser.add_argument("--gltf-transform", default="gltf-transform")
    args = parser.parse_args(argv)
    if args.library:
        from forge import platform_library
        index = library(args.out, platform_library.meshopt(args.gltf_transform))
        print(json.dumps({"bases": sorted(index["bases"]), "parts": sorted(index["parts"])}))
        return
    style = json.loads(args.style.read_text()) if args.style else {}
    manifest = build(style, args.out)
    print(json.dumps({"base": manifest["base"]["size_mm"], "parts": sorted(manifest["parts"])}))


if __name__ == "__main__":
    main()
