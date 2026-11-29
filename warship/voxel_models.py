"""Warship's original sailor and rigging models, built with Boomerang's voxel kit.

Run this file with NumPy installed to regenerate the offline browser mesh.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "boomerang" / "renderer" / "src"))
from voxkit import DIRS, Model, arms, face, hair_back, head, legs, team_scarf


AIR_FORMATION = [(0, 1.4), (-1, 0), (1, 0), (-2, -1.4), (0, -1.4), (2, -1.4)]


def carrier_deck(rig, kind, accent):
    """Floating side decks leave the sailor's boots on open water."""
    deck, line, hull = "#746954", "#FFF3D4", "#687E86"
    rig.box(-7, 7, 4, 6, 5, 7, "#354B58")
    for side in (-1, 1):
        short = kind == "cve" and side == -1
        bow, stern = (-4, 7) if short else (-10, 10)
        width = 4 if kind == "cve" else 5
        def block(inner, outer, y0, y1, z0, z1, color):
            x0, x1 = (inner, outer) if side == 1 else (-outer, -inner)
            rig.box(x0, x1, y0, y1, z0, z1, color)

        block(6, 6+width, bow+2, stern-1, 3, 5, hull)
        block(6, 6+width, bow+3, stern-1, 2, 3, accent)
        block(5, 6+width, bow+1, stern, 5, 6, deck)
        block(6, 5+width, bow, bow+1, 5, 6, line)
        for mark in range(bow+3, stern-1, 4):
            block(7, 8, mark, mark+2, 5, 6, line)
        block(5, 6+width, stern-1, stern, 5, 6, line)
        if side == 1:
            block(5+width, 7+width, 1, 6, 6, 8, hull)
            block(5+width, 7+width, 2, 5, 8, 9, "#89D8DD")
            block(6+width, 7+width, 3, 4, 9, 13, "#354B58")
            block(5+width, 8+width, 3, 4, 12, 13, accent)
    return rig


def aircraft(kind, seat):
    """A small voxel aircraft. As on the sailors, the nose points towards -Y."""
    m = Model("air-" + kind)
    hull, wing = {"fighter": ("#C7E7DC", "#4B9386"), "bomber": ("#DDC49D", "#A76D47"),
                  "torpedo": ("#CBDDE4", "#6B91AF")}[kind]
    trim = ("#207889", "#C45341")[seat]
    p = m.part("airframe")
    p.box(-1, 1, -5, 5, 0, 2, hull).box(-1, 1, -1, 1, 2, 3, "#45637A")
    span = 6 if kind == "bomber" else 5
    p.box(-span, span, -1, 1, 0, 1, wing)
    for side in (-1, 1):
        tip = -span if side < 0 else span-1
        p.box(tip, tip+1, -1, 1, 0, 1, trim)
    p.box(-3, 3, 3, 4, 1, 2, wing).box(-1, 0, 3, 5, 2, 3, trim)
    p.box(-1, 1, -5, -4, 0, 2, trim)
    if kind == "bomber":
        for x in (-4, 3):
            p.box(x, x+1, -3, 2, 0, 2, hull)
    elif kind == "torpedo":
        p.box(-1, 1, -3, 3, -1, 0, "#384B54")
        p.box(-4, 4, -2, -1, 0, 1, wing)
    else:
        p.box(-4, 4, 1, 2, 0, 1, wing)
    return m


def build(kind, seat):
    """Return a voxkit.Model; local forward is -Y, the waterline is Z=0."""
    m = Model(kind, hz=8)
    accent = ("#157786", "#CD6546")[seat]
    navy, ivory, gold = "#2E4559", "#F5EBD7", "#E8B85F"
    steel, light, dark = "#698493", "#ABC2C4", "#354B58"
    hair, shine = {
        "dd": ("#875941", "#BB8660"), "cl": ("#9C7949", "#E1C38A"), "ca": ("#829CA6", "#C3D5D5"),
        "bc": ("#78435C", "#B78097"), "bb": ("#544657", "#877282"),
        "cve": ("#AC7259", "#DDA787"), "cv": ("#515778", "#8C98B3"),
    }[kind]
    legs(m, navy, ivory, h=4, shoe_h=2, sole="#795C51")
    body = m.part("body")
    body.box(-2, 2, -1, 2, 4, 8, ivory)
    body.box(-3, 3, -2, 3, 3, 5, navy).chamfer(-3, 3, -2, 3, 3, 5)
    body.box(-2, 2, -1, 2, 5, 6, accent)
    body.slab(-0.5, 0.5, -1.12, -1, 5.2, 5.7, gold)
    arms(m, ivory, n=4, deep=2, cuff=navy)
    h = head(m, hair, shine, bangs=(-3, -2, 0, 2), bangs2=(-3, 2))
    face(m, eye=navy)
    team_scarf(m, accent)
    h.box(-4, 4, -3, 3, 14, 15, ivory)
    h.box(-3, 3, -2, 3, 15, 16, ivory)
    h.box(-3, 3, -4, -2, 14, 15, navy)
    h.put(0, -3, 15, gold)
    if kind == "dd":
        for sign in (-1, 1):
            x = 4 if sign == 1 else -6
            h.box(x, x + 2, 1, 3, 7, 12, hair).put(x, 1, 12, accent)
    else:
        hair_back(m, hair, z0=4 if kind == "bb" else 6, tip=shine, wavy=True)

    # A spine and two articulated side pods. Deck length, turrets and tube
    # racks give each silhouette its own profile even at the overview scale.
    rig = m.part("rig")
    if kind in ("cve", "cv"):
        carrier_deck(rig, kind, accent)
        # A flight helmet with side earcups and goggles raised onto the visor.
        h.box(-5, -3, -1, 2, 10, 13, navy).box(3, 5, -1, 2, 10, 13, navy)
        h.box(-3, 3, -4, -3, 13, 14, "#74BDC6")
        return m
    rig.box(-6, 6, 4, 6, 5, 7, dark)
    rig.box(-2, 2, 5, 8, 5, 10, steel)
    rig.box(-1, 1, 6, 8, 10, 12, dark)
    if kind != "dd":
        rig.box(-1, 0, 6, 7, 12, 17 if kind == "bb" else 15, light)
        rig.box(-3, 3, 6, 7, 13, 14, dark)
    if kind == "cl":
        # Compact boat-shaped pods and a striped short stack.
        rig.box(-2, 2, 7, 10, 7, 11, accent).box(-2, 2, 7, 10, 10, 11, ivory)
    if kind == "bc":
        # Tall paired funnels distinguish the longer rig at fleet-map scale.
        for x in (-4, 2):
            rig.box(x, x+2, 6, 9, 7, 14, accent).box(x, x+2, 6, 9, 13, 15, dark)
    for sx in (-1, 1):
        def pod(x0, x1, y0, y1, z0, z1, color):
            lo, hi = (x0, x1) if sx == 1 else (-x1, -x0)
            rig.box(lo, hi, y0, y1, z0, z1, color)

        width = {"dd": 3, "cl": 3, "ca": 4, "bc": 4, "bb": 5}[kind]
        bow = {"dd": -4, "cl": -5, "ca": -6, "bc": -9, "bb": -8}[kind]
        pod(5, 5 + width, bow + 2, 8, 3, 6, steel)
        pod(6, 5 + width, bow, bow + 2, 4, 6, steel)
        pod(6, 5 + width, bow + 2, 7, 2, 3, accent)
        pod(5, 5 + width, bow + 2, 8, 6, 7, light)
        pod(5, 7, 5, 7, 7, 9, navy)
        if kind == "dd":
            for y in (0, 2, 4):
                pod(6, 8, y - 1, y, 7, 8, dark)
            pod(6, 7, -6, -2, 7, 8, dark)
        else:
            for y in (bow + 2, 3):
                pod(5, 5 + width, y, y + 2, 7, 9, steel)
                for x in range(5, 5 + width, 2):
                    pod(x, x + 1, y - (4 if kind == "bb" else 3), y, 8, 9, dark)
    return m


def browser_mesh(model):
    """Merge adjacent exposed voxkit faces of the same color into rectangles."""
    cells, paint, slabs = {}, {}, []
    for name, part in model.parts.items():
        if name in ("face_tight", "face_happy"):
            continue
        cells.update(part.vox)
        paint.update(part.paint)
        slabs += part.slabs
    planes = defaultdict(set)
    for pos, color in cells.items():
        for d, step in enumerate(DIRS):
            if tuple(a + b for a, b in zip(pos, step)) in cells:
                continue
            axis = d // 2
            u, v = (i for i in range(3) if i != axis)
            plane = pos[axis] + (1 if d % 2 == 0 else 0)
            planes[d, plane, paint.get((*pos, d), color)].add((pos[u], pos[v]))
    palette, quads = [], []

    def emit(d, plane, u, v, w, h, color):
        if color not in palette:
            palette.append(color)
        quads.append([d, plane, u, v, w, h, palette.index(color)])

    for (d, plane, color), points in sorted(planes.items()):
        while points:
            u, v = min(points)
            w = h = 1
            while (u + w, v) in points:
                w += 1
            while all((i, v + h) in points for i in range(u, u + w)):
                h += 1
            points.difference_update((i, j) for i in range(u, u + w) for j in range(v, v + h))
            emit(d, plane, u, v, w, h, color)
    for x0, x1, y0, y1, z0, z1, color in slabs:
        bounds = [(x0, x1), (y0, y1), (z0, z1)]
        for d in range(6):
            axis = d // 2
            (u, u1), (v, v1) = (bounds[i] for i in range(3) if i != axis)
            emit(d, bounds[axis][1 - d % 2], u, v, round(u1 - u, 3), round(v1 - v, 3), color)
    return {"palette": palette, "quads": quads}


if __name__ == "__main__":
    meshes = {k: [browser_mesh(build(k, s)) for s in (0, 1)] for k in ("dd", "cl", "ca", "bc", "bb", "cve", "cv")}
    for kind in ("fighter", "bomber", "torpedo"):
        meshes["air-" + kind] = [browser_mesh(aircraft(kind, s)) for s in (0, 1)]
    output = json.dumps(meshes, ensure_ascii=False, separators=(",", ":"))
    with (HERE / "voxel-models.js").open("w", encoding="utf-8", newline="\n") as file:
        file.write("// Generated by voxel_models.py from Boomerang's voxel kit.\nwindow.WARSHIP_MODELS=" + output +
                   ";\nwindow.WARSHIP_AIR_FORMATION=" + json.dumps(AIR_FORMATION, separators=(",", ":")) + ";\n")
