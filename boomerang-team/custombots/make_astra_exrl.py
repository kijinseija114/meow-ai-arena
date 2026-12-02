"""Build Astra EXRL's uploadable boomerang skin from the original white dragon rig."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "renderer" / "src"))

from voxkit import BACK, FRONT, arms, from_json, legs

KEY = "astra_exrl"
LABEL = "Astra EXRL"
COLOR = "#977BC7"


def pixel_rows(part, rows, x, y, top, step, depth, inks):
    """Extrude like-coloured pixel runs. Spaces leave the silhouette open."""
    for row, line in enumerate(rows):
        start = 0
        while start < len(line):
            ink = line[start]
            end = start + 1
            while end < len(line) and line[end] == ink:
                end += 1
            if ink != " ":
                part.slab(x + start * step, x + end * step, y, y + depth,
                          top - (row + 1) * step, top - row * step, inks[ink])
            start = end


def horns_and_hair(model, c):
    h = model.parts["head"]
    # Keep the face, pointed ears and head grid of the RLHF white dragon.
    # Replace the old block horns and forehead emblem with swept, ribbed horns.
    h.slabs.clear()
    h.cut(-6, 6, -1, 6, 12, 17)
    h.box(-3, 3, -2, 3, 12, 13, c["hair"])
    # Sharpen the tips of the original ears, keeping the roots at eye height.
    h.cut(-7, -4, -1, 3, 8, 12)
    h.cut(4, 7, -1, 3, 8, 12)
    for side in (-1, 1):
        for a, b, front, back, low, high in (
            (3.82, 4.48, -0.18, 0.94, 8.94, 9.91),
            (4.48, 5.03, -0.12, 0.88, 9.18, 10.04),
            (5.03, 5.49, -0.02, 0.74, 9.52, 10.18),
            (5.49, 5.82,  0.14, 0.65, 9.86, 10.33),
        ):
            left, right = sorted((side * a, side * b))
            h.slab(left, right, front, back, low, high, c["skin"])
            h.slab(left, right, front - 0.03, front, low + 0.21, high - 0.15, c["ear_in"])
    # Small cheek dabs, with the skin still visible under the eyes.
    for x in (-3, 2):
        h.face(x, -3, 6, FRONT, c["skin"])
        h.slab(x + 0.11, x + 0.88, -3.06, -2.99, 6.39, 6.70, c["cheek"])

    for side in (-1, 1):
        bands = (
            (2.66, 4.18, -0.15, 1.78, 11.48, 12.35),
            (3.02, 4.54, -0.06, 1.74, 12.35, 13.05),
            (3.40, 4.75,  0.08, 1.68, 13.05, 13.73),
            (3.64, 4.78,  0.25, 1.61, 13.73, 14.35),
            (3.62, 4.53,  0.43, 1.62, 14.35, 14.95),
            (3.44, 4.18,  0.62, 1.59, 14.95, 15.44),
            (3.18, 3.76,  0.83, 1.60, 15.44, 15.85),
            (2.94, 3.38,  1.03, 1.58, 15.85, 16.15),
        )
        for a, b, front, back, low, high in bands:
            left, right = sorted((side * a, side * b))
            h.slab(left, right, front, back, low, low + 0.14, c["horn_ring"])
            h.slab(left, right, front + 0.035, back - 0.035, low + 0.14, high, c["bone"])

    # A small hooked forelock above the part, and a violet underlayer between locks.
    h.slab(-0.66, -0.34, -0.96, -0.46, 12.9, 13.88, c["hair_d"])
    h.slab(-0.50, -0.13, -1.00, -0.50, 13.48, 14.06, c["hair"])
    h.slab(-0.13,  0.50, -0.94, -0.45, 13.82, 14.14, c["hair"])
    h.slab( 0.49,  0.84, -0.90, -0.47, 13.57, 13.96, c["hair_d"])
    # Each lock has a stepped point at the fringe, leaving both eyes visible.
    for x, width, low, top, shade in (
        (-3.00, 0.68, 7.55, 10.75, "hair_d"), (-2.70, 0.42, 8.02, 11.20, "hair"),
        (-2.26, 0.60, 9.36, 11.72, "pearl"), (-1.66, 0.66, 9.72, 12.01, "hair"),
        (-1.00, 0.55, 9.38, 11.86, "hair"), (-0.45, 0.67, 8.93, 11.60, "pearl"),
        ( 0.22, 0.51, 9.19, 10.78, "hair"), ( 0.73, 0.70, 9.59, 11.68, "hair"),
        ( 1.43, 0.69, 9.95, 11.80, "pearl"), ( 2.12, 0.48, 9.44, 11.28, "hair"),
        ( 2.60, 0.43, 7.69, 10.96, "hair_d"),
    ):
        h.slab(x, x + width, -3.22, -2.93, low + 0.17, top, c[shade])
        h.slab(x + width * 0.24, x + width, -3.19, -2.93, low, low + 0.17, c["hair_d"])

    for side in (-1, 1):
        # Side locks frame the jaw and join the larger mass of hair at the back.
        for a, b, front, back, low, high, shade in (
            (3.05, 3.92, -2.28, -0.50, 6.75, 10.9, "hair"),
            (3.26, 4.19, -2.05, -0.40, 5.86, 7.35, "pearl"),
            (3.61, 4.38, -1.84, -0.52, 5.34, 6.30, "hair_d"),
            (3.95, 4.56, -1.47, -0.57, 5.12, 5.71, "hair"),
        ):
            left, right = sorted((side * a, side * b))
            h.slab(left, right, front, back, low, high, c[shade])

    # A silver rosette with a dark spiral and a short pendant at the left temple.
    pixel_rows(h, (
        "    ddd    ", "  ddpppdd  ", " dpppddppd ", " dppdppdppd",
        "dpddpppsdpd", "dpdppddpppd", "dppdppddppd", " dppddppdd ",
        " ddspppdppd", "  ddpppddd ", "    ddd    ",
    ), 2.70, -3.33, 11.75, 0.175, 0.70,
        {"p": c["bone"], "s": c["silver"], "d": c["rosette"]})
    h.slab(4.28, 4.43, -1.95, -1.67, 8.79, 10.39, c["silver"])
    h.slab(4.13, 4.58, -2.01, -1.62, 8.70, 9.06, c["ink"])
    h.slab(4.22, 4.49, -2.02, -1.61, 7.97, 8.71, c["silver"])

    hair = model.parts["hairback"]
    # Carve the back into staggered locks so the cloak peeks through the tips.
    for x, low in ((-5, 3), (-4, 2), (-3, 4), (-2, 3), (-1, 2),
                   (0, 3), (1, 4), (2, 3), (3, 2), (4, 3)):
        hair.cut(x, x + 1, 3, 5, 2, low)
        hair.faces(x, x + 1, 4, 5, low, low + 1, BACK, c["hair_d"])
    for x, z0, z1 in ((-3, 4, 7), (0, 5, 8), (3, 3, 6)):
        hair.slab(x + 0.06, x + 0.68, 4.94, 5.17, z0, z1, c["pearl"])

    for side in (-1, 1):
        # Separate the outside locks from the sheet at the back of the head.
        for a, b, front, back, low, high, tone in (
            (3.55, 4.25, 0.71, 3.52, 7.48, 10.84, "hair"),
            (3.80, 4.53, 0.84, 3.64, 6.58, 8.38, "pearl"),
            (4.05, 4.78, 1.14, 3.76, 5.73, 7.20, "hair"),
            (4.37, 5.05, 1.53, 3.91, 5.37, 6.10, "hair_d"),
        ):
            left, right = sorted((side * a, side * b))
            hair.slab(left, right, front, back, low, high, c[tone])

    # Violet irises with upper lashes and a lighter lower rim, on the open pose only.
    eyes = model.parts["face_open"]
    for x in (-2, 1):
        eyes.slab(x + 0.26, x + 0.72, -3.13, -3.10, 7.69, 8.57, c["eye_d"])
        eyes.slab(x, x + 1, -3.16, -3.10, 7.02, 7.54, c["iris_light"])
        eyes.slab(x - 0.14, x + 1.12, -3.18, -3.10, 8.84, 9.06, c["lash"])
        outer = x - 0.26 if x < 0 else x + 0.92
        eyes.slab(outer, outer + 0.32, -3.19, -3.10, 8.98, 9.18, c["lash"])


def coat_and_boots(model, c):
    b = model.part("body")
    b.box(-2, 2, -2, 2, 2, 6, c["dress"])
    # Stepped ivory skirt, cool side pleats and black cloak with a split front.
    b.box(-3, 3, -2, 3, 1, 3, c["dress"]).chamfer(-3, 3, -2, 3, 1, 3)
    b.slab(-2.70, 2.70, -2.36, 1.86, 1.03, 2.38, c["dress"])
    b.slab(-2.43, 2.43, -2.18, 1.60, 2.38, 3.05, c["pearl"])
    b.slab(-1.68, 1.70, -2.40, -2.34, 1.04, 1.21, c["silver"])
    for side in (-1, 1):
        for a, outer, front, back, low, high, ink in (
            (2.44, 3.80, -1.73, 2.98, 0.90, 1.80, "cloak"),
            (2.35, 3.55, -0.90, 2.96, 1.80, 2.90, "cloak"),
            (2.12, 3.30, -0.58, 2.94, 2.90, 4.00, "cloak"),
            (1.82, 3.08, -0.45, 2.92, 4.00, 5.10, "cloak"),
            (1.48, 2.08, -2.39, -2.01, 1.14, 3.32, "ink"),
            (1.30, 1.83, -2.14, -1.95, 3.32, 5.43, "ink"),
            (1.54, 1.98, -2.43, -2.32, 1.13, 1.47, "silver"),
        ):
            left, right = sorted((side * a, side * outer))
            b.slab(left, right, front, back, low, high, c[ink])
    b.box(-3, 3, 2, 3, 1, 5, c["cloak"])
    b.box(-3, 3, -1, 3, 5, 6, c["ink"]).chamfer(-3, 3, -1, 3, 5, 6)

    # Layered black fur collar. The uneven fringe runs down over the shoulders.
    for side in (-1, 1):
        for a, outer, front, low, high, ink in (
            (0.42, 1.26, -2.14, 5.35, 6.12, "cloak"),
            (1.10, 2.07, -2.03, 5.18, 6.15, "ink"),
            (1.87, 2.89, -1.80, 4.91, 6.03, "cloak"),
            (2.62, 3.39, -1.51, 4.70, 5.83, "ink"),
            (3.17, 3.65, -1.25, 4.61, 5.43, "cloak"),
        ):
            left, right = sorted((side * a, side * outer))
            b.slab(left, right, front, 1.52, low, high, c[ink])

    # Two chest clasps and the collar. The leather sash crosses at the hip.
    for z, width in ((3.57, 1.92), (4.58, 1.90), (5.57, 0.78)):
        b.slab(-width, width, -2.22, -1.97, z, z + 0.34, c["ink"])
        b.slab(-0.44, 0.50, -2.29, -2.20, z - 0.07, z + 0.40, c["silver"])
        b.slab(-0.27, 0.31, -2.32, -2.28, z + 0.04, z + 0.28, c["cloak"])
    for i in range(7):
        x = -2.00 + 0.57 * i
        z = 3.05 - i * 0.145
        b.slab(x, x + 0.57, -2.46, -2.05, z, z + 0.36, c["leather"])
    b.slab(-1.29, -0.76, -2.49, -2.45, 2.79, 3.28, c["silver"])
    b.slab(-1.15, -0.90, -2.52, -2.47, 2.89, 3.16, c["leather"])

    # A short tab with paired silver lozenges, low on the front panel.
    b.slab(-0.72, 0.49, -2.45, -2.34, 1.52, 1.85, c["ink"])
    for x in (-0.56, -0.10):
        b.slab(x, x + 0.35, -2.49, -2.44, 1.63, 1.75, c["silver"])
        b.slab(x + 0.09, x + 0.26, -2.49, -2.44, 1.57, 1.81, c["silver"])

    feet = legs(model, c["boot"], leg=c["ink"], h=2, sole=c["ink"])
    for foot in feet:
        x = foot.pivot[0]
        foot.slab(x - 0.51, x + 0.51, -0.88, -0.56, 0.93, 1.09, c["silver"])
    sleeves = arms(model, c["dress"])
    # The exposed index finger points towards the little cloud in the portrait.
    palm_x = sleeves[0].pivot[0]
    sleeves[0].slab(palm_x - 0.22, palm_x + 0.22, -0.02, 0.44, 2.48, 3.08, c["skin"])
    for arm in sleeves:
        x = arm.pivot[0]
        arm.slab(x - 0.59, x + 0.59, -0.34, 1.15, 4.66, 5.39, c["dress"])
        arm.slab(x - 0.56, x + 0.56, -0.15, 1.13, 4.04, 4.79, c["pearl"])
        arm.slab(x - 0.57, x + 0.57, -0.18, 1.14, 4.04, 4.32, c["ink"])


def cloud_spirit(model, c):
    # Body space keeps the familiar floating above the left hand while throwing.
    body = model.part("body")
    cloud = (
        "   mm  mm   ", "  mhmmmhmm  ", " mhhhhhlhhm ", " mhhhhllllm ",
        "mhhhlllllllm", "mllllllllllm", " mlllllllmm ", "  mlllllmm  ", "   mmmmmm   ",
    )
    pixel_rows(body, cloud, 6.02, -1.73, 9.84, 0.235, 0.84,
               {"m": c["cloud_edge"], "l": c["cloud"], "h": c["cloud_light"]})
    body.slab(6.61, 8.16, -0.94, -0.45, 8.21, 9.32, c["cloud"])
    body.slab(6.86, 7.88, -0.51, -0.29, 8.45, 9.22, c["cloud_light"])
    for x in (6.81, 7.77):
        body.slab(x, x + 0.36, -1.80, -1.70, 8.63, 9.16, c["cloud_eye"])
        body.slab(x + 0.03, x + 0.15, -1.83, -1.79, 8.99, 9.12, c["bone"])


def add_dragon_parts(model, palette):
    """Folded bat wings on the cloak; the joint at the tail base follows the hips."""
    body = model.part("body")
    membrane = palette["membrane"]
    shade = palette["wing_shadow"]
    ivory = palette["bone"]

    # Each half-voxel column describes bottom, leading edge and depth. Two
    # low fingers interrupt the trailing edge; the last one tapers to a point.
    wing = (
        (4.0, 5.5, 2.00), (4.0, 6.0, 2.25), (4.0, 6.5, 2.50),
        (3.5, 7.0, 2.75), (3.0, 7.5, 3.00), (3.5, 7.0, 3.25),
        (4.0, 6.5, 3.50), (3.5, 6.0, 3.50), (2.5, 5.5, 3.75),
        (3.0, 5.0, 3.75), (3.5, 4.5, 4.00), (2.5, 4.0, 4.00),
        (1.5, 3.0, 4.25),
    )
    for side in (-1, 1):
        for i, (low, high, y) in enumerate(wing):
            x = 2.0 + i * 0.5
            left, right = sorted((side * x, side * (x + 0.5)))
            # Fold the web away from the shoulders. A pale segmented spar
            # sits proud of both membrane surfaces, visible front and back.
            body.slab(left, right, y, y + 0.62, low, high - 0.36,
                      shade if i in (3, 4, 8) else membrane)
            body.slab(left, right, y - 0.09, y + 0.71, high - 0.36, high, ivory)
        # The short finger bones fan out from the highest knuckle.
        for x, y, low, high in ((4.0, 3.0, 3.0, 7.15), (4.5, 3.25, 5.6, 6.55),
                                (5.0, 3.5, 4.9, 5.75), (5.5, 3.5, 4.1, 5.05),
                                (6.0, 3.75, 2.5, 4.25)):
            left, right = sorted((side * (x + 0.1), side * (x + 0.35)))
            body.slab(left, right, y - 0.045, y + 0.665, low, high, ivory)

    tail = model.part("tail", (0, 3, 3.5))
    # The tail comes around the right hip, descends in front of the wing and
    # turns back on itself below the hem. Leave the middle of the curl open.
    # Successive cross sections overlap, gradually thinning toward the tip.
    sections = (
        (-0.9, 1.1, 2.2, 4.3, 2.9, 4.6),
        (0.7, 2.2, 2.6, 4.8, 2.7, 4.2),
        (1.7, 3.1, 2.8, 4.8, 2.1, 3.6),
        (2.5, 3.7, 2.7, 4.6, 1.65, 3.1),
        (3.05, 4.15, 2.48, 4.2, 1.18, 2.55),
        (3.57, 4.44, 2.2, 3.85, 0.82, 1.98),
        (4.05, 4.9, 1.85, 3.32, 0.54, 1.58),
        (4.57, 5.41, 1.64, 2.88, 0.32, 1.16),
        (5.14, 6.01, 1.58, 2.67, 0.23, 0.91),
        (5.82, 6.49, 1.62, 2.56, 0.31, 0.89),
        (6.33, 6.94, 1.7, 2.55, 0.5, 1.06),
        (6.75, 7.24, 1.87, 2.6, 0.72, 1.2),
        (7.07, 7.42, 2.1, 2.77, 1.03, 1.57),
        (7.15, 7.46, 2.32, 2.95, 1.46, 1.93),
        (6.98, 7.36, 2.52, 3.04, 1.82, 2.13),
        (6.78, 7.09, 2.64, 3.06, 2.04, 2.28),
        (6.59, 6.88, 2.72, 3.04, 2.19, 2.36),
    )
    for i, (left, right, front, back, low, high) in enumerate(sections):
        tail.slab(left, right, front, back, low, high,
                  ivory if i >= len(sections) - 3 else membrane)
        # A narrow pearly row catches the light along the upper flank.
        if i in (2, 4, 6, 8, 10):
            tail.slab(left + 0.15, right - 0.12, front + 0.20, back - 0.19,
                      high - 0.04, high + 0.09, ivory)


def build():
    template = json.loads((HERE / "white-dragon.json").read_text(encoding="utf-8"))
    model = from_json(template)
    model.key = KEY
    model.parts = {name: part for name, part in model.parts.items()
                   if name in ("head", "hairback") or name.startswith("face_")}
    base = template["palette"]
    c = {key: base[key] for key in ("skin", "hair", "hair_d", "hair_hi", "ear_in",
                                     "blush", "dress", "eye", "eye_d")}
    c.update(cheek="#EBB8C3", pearl="#E8E2F2", bone="#F8F2FA", horn_ring="#C1ACC9",
             iris_light="#BFADEA", lash="#50405E", ink="#282431", cloak="#443E50", rosette="#534857",
             silver="#BEB7CC", leather="#88674F", boot="#706879",
             membrane="#D8C7E9", wing_shadow="#AE94C7",
             cloud="#B6C9F5", cloud_light="#DFE9FE", cloud_edge="#899BCE", cloud_eye="#3F5088")
    model.skin = c["skin"]
    model.pal = c
    model.hair_swing = 0.62
    model.tail_rest = 0.03
    horns_and_hair(model, c)
    coat_and_boots(model, c)
    add_dragon_parts(model, c)
    cloud_spirit(model, c)
    return model


if __name__ == "__main__":
    data = build().to_json()
    data.update(label=LABEL, color=COLOR)
    target = HERE / "astra-exrl.json"
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                      encoding="utf-8")
