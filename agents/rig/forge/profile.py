"""Photo profile models: a 3D draft from a product's side photo, on the forge's own CPU.

Free and open: Pillow, NumPy, manifold3d and trimesh only, no model weights and no paid
service. The side photo is cut out from its plain background, its outline is extruded to
the store's measured width with rounded edges, and the photo is projected onto both sides
(an optional second photo for the other side). Length and height come from the measured
size, so the model is exact in profile. It is a draft: the forge checks and a person's
review still decide approval, and the reviewer places the mount points.
"""
from __future__ import annotations

import os
from collections import deque
from pathlib import Path

import numpy as np

MAX_PHOTO_BYTES = 20_000_000
WORK_PX = 640          # long side of the cut-out grid
TEXTURE_PX = 1024      # long side of each texture half


class ProfileError(RuntimeError):
    pass


def _inside_forge_data(path: Path) -> Path:
    root = os.path.realpath(os.environ.get("FORGE_DATA_DIR", "/data"))
    target = os.path.realpath(path)
    if not target.startswith(root + os.sep):
        raise ProfileError("Invalid job storage.")
    return Path(target)


def _load(path: Path):
    from PIL import Image, ImageOps
    if path.stat().st_size > MAX_PHOTO_BYTES:
        raise ProfileError("A photo is larger than 20 MB.")
    image = Image.open(path)
    image.load()
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        alpha = np.asarray(rgba)[..., 3]
        return Image.alpha_composite(white, rgba).convert("RGB"), alpha
    return image.convert("RGB"), None


def cut_out(image, alpha=None, threshold: float | None = None) -> np.ndarray:
    """Object mask: everything not connected to the border through background-coloured pixels."""
    rgb = np.asarray(image, dtype=np.float32)
    h, w = rgb.shape[:2]
    if alpha is not None and (alpha < 250).mean() > 0.05:
        mask = alpha >= 128
    else:
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        background = np.median(border, axis=0)
        distance = np.linalg.norm(rgb - background, axis=2)
        if threshold is None:
            spread = np.percentile(np.linalg.norm(border - background, axis=1), 95)
            threshold = float(min(max(28.0, spread * 2.5), 90.0))
        similar = distance <= threshold
        seen = np.zeros((h, w), bool)
        queue = deque()
        for y in range(h):
            for x in (0, w - 1):
                if similar[y, x] and not seen[y, x]:
                    seen[y, x] = True
                    queue.append((y, x))
        for x in range(w):
            for y in (0, h - 1):
                if similar[y, x] and not seen[y, x]:
                    seen[y, x] = True
                    queue.append((y, x))
        while queue:
            y, x = queue.popleft()
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and similar[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    queue.append((ny, nx))
        mask = ~seen
    return _largest(mask)


def _largest(mask: np.ndarray) -> np.ndarray:
    h, w = mask.shape
    labels = np.zeros((h, w), np.int32)
    best, best_size, label = 0, 0, 0
    for sy, sx in zip(*np.nonzero(mask)):
        if labels[sy, sx]:
            continue
        label += 1
        labels[sy, sx] = label
        queue, size = deque([(sy, sx)]), 0
        while queue:
            y, x = queue.popleft()
            size += 1
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = label
                    queue.append((ny, nx))
        if size > best_size:
            best, best_size = label, size
    if best_size < 0.01 * h * w:
        raise ProfileError("No product could be cut out of the photo. Use a plain background.")
    return labels == best


def _outline(mask: np.ndarray, length_mm: float, height_mm: float):
    """The mask as a manifold3d CrossSection in millimetres, x along the length, y up."""
    import manifold3d as m3d
    h, w = mask.shape
    sx, sy = length_mm / w, height_mm / h
    rects = []
    for row in range(h):
        line = mask[row]
        edges = np.flatnonzero(np.diff(np.concatenate([[0], line.view(np.int8), [0]])))
        y0, y1 = (h - row - 1) * sy, (h - row) * sy
        for start, stop in zip(edges[::2], edges[1::2]):
            rects.append(m3d.CrossSection.square((float((stop - start) * sx), float(sy)))
                         .translate((float(start * sx), float(y0))))
    if not rects:
        raise ProfileError("No product could be cut out of the photo.")
    section = m3d.CrossSection.batch_boolean(rects, m3d.OpType.Add)
    pixel = max(sx, sy)
    # Close pixel steps, then round the corners a little; keep the measured outline.
    section = section.offset(pixel, m3d.JoinType.Round).offset(-pixel, m3d.JoinType.Round)
    return section.simplify(pixel * 0.5), pixel


def _cs_offset(section, delta: float, join_type, segments: int = 12):
    """CrossSection.offset compatible with both manifold3d 2.x (circular_segments) and 3.x (quality)."""
    try:
        return section.offset(delta, join_type, circular_segments=segments)
    except TypeError:
        return section.offset(delta, join_type, 2.0, segments)


def _solid(section, width_mm: float, pixel: float):
    """Multi-tier elliptical 3D contour so the silhouette curves naturally instead of a flat slab."""
    import manifold3d as m3d
    max_bevel = max(min(width_mm * 0.24, 5.5), pixel * 1.5)
    # 5 progressive elliptical tiers from edge (t=0) to crown (t=1)
    tiers = (
        (0.00, 0.42),
        (0.22, 0.66),
        (0.48, 0.84),
        (0.76, 0.95),
        (1.00, 1.00),
    )
    base_area = section.area()
    parts = []
    for inset_frac, width_frac in tiers:
        thickness = width_mm * width_frac
        if inset_frac == 0.0:
            sec = section
        else:
            sec = _cs_offset(section, -max_bevel * inset_frac, m3d.JoinType.Round, segments=12)
            if sec.is_empty() or sec.area() < base_area * 0.12:
                continue
        parts.append(m3d.Manifold.extrude(sec, thickness).translate((0.0, 0.0, -thickness / 2.0)))
    # Ensure exact measured full width_mm is always preserved even on very thin silhouettes
    if len(parts) == 1:
        parts = [m3d.Manifold.extrude(section, width_mm).translate((0.0, 0.0, -width_mm / 2.0))]
    solid = m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)
    if solid.status() != m3d.Error.NoError or solid.is_empty():
        raise ProfileError("The outline could not be made into a closed solid.")
    return solid


def _pbr_maps(atlas):
    """Derive tangent-space normal map and glTF metallicRoughness map from the albedo atlas."""
    from PIL import Image
    rgb = np.asarray(atlas, dtype=np.float32) / 255.0
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    # Sobel gradients for micro-surface relief (serrations, rails, engravings, grip texture)
    padded = np.pad(lum, 1, mode="edge")
    gx = (
        -padded[:-2, :-2] + padded[:-2, 2:]
        - 2.0 * padded[1:-1, :-2] + 2.0 * padded[1:-1, 2:]
        - padded[2:, :-2] + padded[2:, 2:]
    ) * 0.25
    gy = (
        -padded[:-2, :-2] - 2.0 * padded[:-2, 1:-1] - padded[:-2, 2:]
        + padded[2:, :-2] + 2.0 * padded[2:, 1:-1] + padded[2:, 2:]
    ) * 0.25
    strength = 2.6
    nx = -gx * strength
    ny = -gy * strength
    nz = np.ones_like(lum)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    normal_rgb = np.stack([
        (nx / norm) * 0.5 + 0.5,
        (ny / norm) * 0.5 + 0.5,
        (nz / norm) * 0.5 + 0.5,
    ], axis=-1)
    normal_img = Image.fromarray(np.clip(normal_rgb * 255.0, 0, 255).astype(np.uint8), mode="RGB")

    # glTF metallicRoughness: G = roughness, B = metallic
    # Brighter / high-gradient machined surfaces read smoother & more metallic; dark matte polymer reads rougher.
    grad_mag = np.clip(np.sqrt(gx * gx + gy * gy) * 3.0, 0.0, 1.0)
    roughness = np.clip(0.62 - 0.26 * lum + 0.10 * grad_mag, 0.24, 0.82)
    metallic = np.clip(0.18 + 0.52 * lum, 0.12, 0.78)
    mr_rgb = np.stack([
        np.ones_like(lum),  # R (unused / AO channel)
        roughness,          # G = roughness
        metallic,           # B = metallic
    ], axis=-1)
    mr_img = Image.fromarray(np.clip(mr_rgb * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    return normal_img, mr_img


def _texture(images, masks):
    """One atlas: the near side on top, the far side (mirrored to match) below."""
    from PIL import Image
    halves = []
    for image, mask in zip(images, masks):
        rgb = np.asarray(image).copy()
        # Background pixels take the product's mean colour so edges never show the backdrop.
        rgb[~mask] = rgb[mask].mean(axis=0).astype(np.uint8)
        half = Image.fromarray(rgb)
        scale = TEXTURE_PX / max(half.size)
        halves.append(half.resize((max(1, round(half.width * scale)), max(1, round(half.height * scale))),
                                  Image.LANCZOS))
    if len(halves) == 1:
        halves.append(halves[0])
    width = max(h.width for h in halves)
    atlas = Image.new("RGB", (width, halves[0].height + halves[1].height))
    atlas.paste(halves[0].resize((width, halves[0].height)), (0, 0))
    atlas.paste(halves[1].resize((width, halves[1].height)), (0, halves[0].height))
    return atlas, halves[0].height / atlas.height


def _prepare(path: Path, flip: bool):
    from PIL import Image, ImageOps
    image, alpha = _load(path)
    scale = WORK_PX / max(image.size)
    if scale < 1:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.LANCZOS)
        alpha = None if alpha is None else np.asarray(Image.fromarray(alpha).resize(size))
    mask = cut_out(image, alpha)
    rows, cols = np.nonzero(mask)
    box = (cols.min(), rows.min(), cols.max() + 1, rows.max() + 1)
    image, mask = image.crop(box), mask[box[1]:box[3], box[0]:box[2]]
    if flip:
        image, mask = ImageOps.mirror(image), mask[:, ::-1]
    return image, mask


def build(photos: list[Path], destination: Path, dimensions_mm, *, muzzle_left: bool = False) -> dict:
    """Side photo (and optional far-side photo) to a sculpted PBR textured GLB in metres."""
    import trimesh
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    if not 1 <= len(photos) <= 2:
        raise ProfileError("One side photo, and optionally the other side, are required.")
    destination = _inside_forge_data(destination)
    width_mm, height_mm, length_mm = sorted(float(v) for v in dimensions_mm)
    near, near_mask = _prepare(photos[0], flip=muzzle_left)
    images, masks = [near], [near_mask]
    if len(photos) == 2:
        # The far side is photographed muzzle the other way; mirror it so x matches.
        far, far_mask = _prepare(photos[1], flip=not muzzle_left)
        images.append(far)
        masks.append(far_mask)
    section, pixel = _outline(near_mask, length_mm, height_mm)
    solid = _solid(section, width_mm, pixel)
    mesh = solid.to_mesh()
    vertices = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(mesh.tri_verts, dtype=np.int64)
    shape = trimesh.Trimesh(vertices, faces, process=False)
    normals = shape.face_normals
    corners = vertices[faces]                              # (n, 3, 3)
    atlas, split = _texture(images, masks)
    normal_map, mr_map = _pbr_maps(atlas)
    u = np.clip(corners[..., 0] / length_mm, 0, 1)
    v = np.clip(corners[..., 1] / height_mm, 0, 1)
    far_side = (normals[:, 2] < 0)[:, None]
    # Texture rows run downwards; glTF v=0 is the top of the image (trimesh flips on export).
    v_atlas = np.where(far_side, v * (1 - split), (1 - split) + v * split)
    uv = np.stack([u, v_atlas], axis=-1).reshape(-1, 2)
    flat = trimesh.Trimesh(corners.reshape(-1, 3), np.arange(len(faces) * 3).reshape(-1, 3), process=False)
    flat.visual = TextureVisuals(uv=uv, material=PBRMaterial(
        baseColorTexture=atlas,
        normalTexture=normal_map,
        metallicRoughnessTexture=mr_map,
        metallicFactor=1.0,
        roughnessFactor=1.0,
    ))
    flat.apply_translation([-length_mm / 2, 0, 0])
    flat.apply_scale(0.001)
    destination.write_bytes(flat.export(file_type="glb"))
    return {"method": "profile", "photos": len(photos), "triangles": int(len(faces)),
            "size_mm": [round(length_mm, 2), round(height_mm, 2), round(width_mm, 2)],
            "cut_out_share": round(float(near_mask.mean()), 4), "pbr_maps": True}

