"""Rebuild the eight team maps from the terrain in battle/workspace (Python 3)."""
import json
import math
from pathlib import Path

TEAM = Path(__file__).resolve().parent
SOURCE = TEAM.parent / "battle" / "workspace"
MAPS = (
    # Rotate north/south battlefields so teams approach from the left and right.
    ("levels/第1关_草甸迎击", "meadow", "meadow", True, "穿过阵前泥塘会减至四成移速，离开后还会带泥四秒。可从林地或草丘绕行。"),
    ("levels/第2关_断龙桥", "dragonbridge", "canyon", False, "木桥横跨断崖，桥头岩壁形成隘口。向北绕过峡谷也能抵达对岸。"),
    ("levels/第3关_拔炮台", "battery", "ruins", True, "从林间接近炮台高地，沿正面宽坡、侧径或碎石阶穿过城垣。"),
    ("levels/第4关_一线天", "snowpass", "glacier", False, "四颗雪球停在冰道两侧，触碰后从坡口滚入谷底，一路向西加速。"),
    ("levels/第5关_镇山兽", "stonearena", "heath", False, "圆形石场由矮墙围合，六根立石可掩护两翼和中央的交锋。"),
    ("maps/樱丘", "sakurahill", "blossom", True, "中央草丘连接两侧樱花林，矮石垣挡住部分射线。"),
    ("maps/河心洲", "riverisle", "harbor", True, "沿大桥或独木桥登上河心洲，绕过钟楼突入对岸，两侧水面会使人落坑出局。"),
    ("maps/涨潮沙洲", "tidalshoal", "dunes", False, "环形岸线逐渐塌陷，双方围绕沙洲中央的礁石争夺最后的落脚点。"),
)


class Projection:
    """Fit the XZ footprint to a half-metre grid, preserving its aspect ratio."""

    def __init__(self, bounds, rotate):
        x0, z0, x1, z1 = bounds
        sx, sz = x1 - x0, z1 - z0
        self.rotate = rotate
        self.cx, self.cz = (x0 + x1) / 2, (z0 + z1) / 2
        self.scale = 32 / max(sx, sz)
        if rotate:
            sx, sz = sz, sx
        self.nx, self.ny = round(sx * self.scale * 2), round(sz * self.scale * 2)

    def project(self, x, z):
        u, v = x - self.cx, self.cz - z
        if self.rotate:
            u, v = -v, u
        return self.nx / 4 + u * self.scale, self.ny / 4 + v * self.scale

    def source(self, gx, gy):
        u = ((gx + 0.5) / 2 - self.nx / 4) / self.scale
        v = ((gy + 0.5) / 2 - self.ny / 4) / self.scale
        if self.rotate:
            u, v = v, -u
        return self.cx + u, self.cz - v


def covers(t, x, z, half_cell):
    kind = t["type"]
    if kind in ("cyl", "mound"):
        radius = t["r"] if kind == "cyl" else t["r0"]
        return math.dist((x, z), t["c"]) <= radius
    if kind == "ramp":
        x0, z0 = t["from"]
        x1, z1 = t["to"]
        dx, dz = x1 - x0, z1 - z0
        length = math.hypot(dx, dz)
        along = ((x - x0) * dx + (z - z0) * dz) / length
        across = ((z - z0) * dx - (x - x0) * dz) / length
        return 0 <= along <= length and abs(across) <= t["width"] / 2
    if "min" in t:
        x0, _, z0 = t["min"]
        x1, _, z1 = t["max"]
        cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
        hx, hz = (x1 - x0) / 2, (z1 - z0) / 2
    else:
        cx, _, cz = t["c"]
        hx, _, hz = t["h"]
    dx, dz = x - cx, z - cz
    if "yaw" in t:
        a = math.radians(t["yaw"])
        dx, dz = dx * math.cos(a) - dz * math.sin(a), dx * math.sin(a) + dz * math.cos(a)
    # The original outer fence is just outside the source bounds. Move its
    # inner face one cell inward so it still appears in the cropped grid.
    if t["mat"] == "edge":
        hx += 1.7 * half_cell
        hz += 1.7 * half_cell
    return abs(dx) <= max(hx, half_cell) and abs(dz) <= max(hz, half_cell)


def make_grid(scene, proj):
    walls = {"edge", "rock_wall", "city_wall", "stone_wall", "house", "bell_tower", "reef", "pillar"}
    water = {"sand_wet", "seabed", "riverbed"}
    trees = [t for t in scene["terrain"] if t["mat"] in ("tree", "cherry_tree")]
    terrain = [t for t in scene["terrain"] if t not in trees]
    props = scene.get("props", ())
    balls = [p for p in props if p["type"] == "snowball"]
    for p in props:
        if p["type"] == "pillar":
            sx, _, sz = p["size"]
            terrain.append({"type": "box", "c": [p["x"], 0, p["z"]],
                            "h": [sx / 2, 1, sz / 2], "mat": "pillar"})
    half_cell = 0.25 / proj.scale
    # Rasterize small trunks by their containing cell so none vanish on rounding.
    trunks = {(int(px * 2), int(py * 2)) for t in trees for px, py in [proj.project(*t["c"])]}
    grid = []
    for j in range(proj.ny):
        row = []
        for i in range(proj.nx):
            x, z = proj.source(i, j)
            tile = "~"
            for t in terrain:
                if not covers(t, x, z, half_cell):
                    continue
                mat = t["mat"]
                if mat in walls:
                    tile = "#"
                    break
                tile = "~" if mat in water else '"' if mat == "grass_hill" else "."
            if (i, j) in trunks:
                tile = "#"
            elif tile == "." and any(math.dist((x, z), t["c"]) < 2.2 for t in trees):
                tile = '"'
            # Project the snow shelf edges as walls. Leave openings at the two
            # mouths and below each source snowball's 30-degree release path.
            if balls and tile == "." and abs(abs(z) - 4.5) <= half_cell and abs(x) < 37:
                at_chute = any(z * p["z"] > 0 and
                               abs(x - (p["x"] - abs(p["z"] - z) * math.sqrt(3))) < 4.9
                               for p in balls)
                if not at_chute:
                    tile = "#"
            row.append(tile)
        grid.append("".join(row))
    return grid


def standing_room(grid, x, y):
    """Keep both teams' starts clear of walls/pits even with seed jitter."""
    for j in range(math.floor((y - 0.9) * 2), math.ceil((y + 0.9) * 2)):
        for i in range(math.floor((x - 0.9) * 2), math.ceil((x + 0.9) * 2)):
            if not (0 <= i < len(grid[0]) and 0 <= j < len(grid)) or grid[j][i] in "#~":
                return False
    return True


def formation(grid, balls):
    w, h = len(grid[0]) / 2, len(grid) / 2
    zone = (1, 1, round(w * 0.28, 1), h - 1)
    candidates = []
    for i in range(2, math.floor(zone[2] * 2) + 1):
        for j in range(2, math.floor(zone[3] * 2) + 1):
            x, y = i / 2, j / 2
            sides = [(x, y), (w - x, h - y)]
            if all(standing_room(grid, *p) and all(math.dist(p, (bx, by)) > r + 1.2
                   for bx, by, r, _, _ in balls) for p in sides):
                candidates.append((x, y))
    left = []
    for fx, fy in ((.13, .5), (.20, .29), (.20, .71), (.11, .34), (.11, .66)):
        p = min(candidates, key=lambda q: math.dist(q, (fx * w, fy * h)))
        left.append(p)
        candidates = [q for q in candidates if math.dist(p, q) >= 2]
    return zone, left, [(w - x, h - y) for x, y in left]


def numbers(values):
    return " ".join(f"{v:.3f}".rstrip("0").rstrip(".") for v in values)


def convert(order, source, map_id, theme, rotate, desc):
    scene = json.loads((SOURCE / (source + ".json")).read_text(encoding="utf-8"))
    proj = Projection(scene["bounds"], rotate)
    grid = make_grid(scene, proj)
    balls = []
    for p in scene.get("props", ()):
        if p["type"] == "snowball":
            x, y = proj.project(p["x"], p["z"])
            _, lane_y = proj.project(p["x"], math.copysign(1, p["z"]))
            balls.append((x, y, p["r"] * proj.scale, lane_y, p["release_speed"] * proj.scale))
    zone, left, right = formation(grid, balls)
    title = scene["name"].split("_")[-1]
    lines = [f"// TITLE {title}", f"// THEME {theme}", "// SOURCE 纸上谈兵", f"// DESC {desc}", f"// ORDER {order}",
             "CELL 500", f"NAME {map_id}", "MODES 3",
             "SPAWN 3 " + " ".join(numbers(p) for p in left + right), "DEPLOY " + numbers(zone)]
    for region in scene.get("zones", ()):
        if region.get("speed_mul") == 0.4 and region.get("stick_secs") == 4:
            x0, y0 = proj.project(*region["rect"][:2])
            x1, y1 = proj.project(*region["rect"][2:])
            lines.append("MUD " + numbers((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))))
    lines.extend("SNOWBALL " + numbers(ball) for ball in balls)
    lines.extend([f"GRID {proj.nx} {proj.ny}", *grid, "COLLAPSE"])
    # The team's shrinking arena advances from the shore/edges toward the
    # middle. Even the final ground disappears, as on the original 5v5 maps.
    # On Dragon Bridge keep the crossing accessible until the final wave.
    cx, cy = proj.project(0, 0) if map_id == "dragonbridge" else (proj.nx / 4, proj.ny / 4)
    for j, row in enumerate(grid):
        wave_row = ""
        for i, tile in enumerate(row):
            dist = math.hypot(((i + .5) / 2 - cx) * 4 / proj.nx, ((j + .5) / 2 - cy) * 4 / proj.ny)
            wave = max(0, round((1 - dist) * 16))
            wave_row += "." if tile == "~" else "0123456789abcdefg"[wave]
        lines.append(wave_row)
    workspace = TEAM / "workspace"
    (workspace / "maps" / (map_id + ".txt")).write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    form_dir = workspace / "默认布阵" / map_id
    form_dir.mkdir(parents=True, exist_ok=True)
    form = {"站位": {f"p{k}": list(p) for k, p in enumerate(left, 1)}}
    (form_dir / "布阵.json").write_bytes((json.dumps(form, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    for order, entry in enumerate(MAPS, 1):
        convert(order, *entry)
