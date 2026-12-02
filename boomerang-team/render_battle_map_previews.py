"""Render the selection cards and aligned 2D maps with the Paper Battlefield renderer.

blender -b --python-exit-code 1 -P render_battle_map_previews.py [-- meadow ...]
"""
import math
import sys
from pathlib import Path

import bpy

TEAM = Path(__file__).resolve().parent
sys.path.insert(0, str(TEAM))
sys.path.insert(0, str(TEAM.parent / "battle" / "renderer" / "src"))
from import_battle_maps import MAPS, Projection, SOURCE
from scene import Battle
import stage


def render_view(camera, path, width, height):
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.image_settings.file_format = "WEBP"
    scene.render.image_settings.quality = 92
    stage.render_to(str(path))


def render_map(source, name, rotate):
    scene = Battle(str(SOURCE / (source + ".json")), samples=8, tide_t=0)
    # Snowballs are drawn from replay state in 2D. The card shows them at spawn.
    balls = [i for i, p in enumerate(scene.mp.get("props", [])) if p["type"] == "snowball"]
    scene.place_props(skip=balls)
    scene.finish_decor()
    proj = Projection(scene.mp["bounds"], rotate)
    out = TEAM / "workspace" / "maps" / "previews"
    out.mkdir(exist_ok=True)
    target = (proj.cx, proj.cz, 0)
    camera = stage.camera(target, pitch=90, dist=200)
    camera.rotation_euler = (0, 0, math.pi / 2 if rotate else 0)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(proj.nx, proj.ny) * 0.5 / proj.scale
    render_view(camera, out / (name + "-top.webp"), proj.nx * 16, proj.ny * 16)

    if balls:
        scene.place_props(skip=[i for i in range(len(scene.mp["props"])) if i not in balls])
    x0, z0, x1, z1 = scene.mp["bounds"]
    framing = scene.mp.get("render", {}).get("camera", {})
    pitch = framing.get("pitch", 45)
    yaw = framing.get("yaw", 0)
    camera = stage.camera(target, pitch=pitch, yaw=yaw, dist=160)
    a = math.radians(yaw)
    width = abs(math.cos(a)) * (x1 - x0) + abs(math.sin(a)) * (z1 - z0)
    depth = abs(math.sin(a)) * (x1 - x0) + abs(math.cos(a)) * (z1 - z0)
    camera.data.ortho_scale = max(width, depth * math.sin(math.radians(pitch)) * 1.6) * 1.08
    render_view(camera, out / (name + ".webp"), 640, 400)


if __name__ == "__main__":
    selected = set(sys.argv[sys.argv.index("--") + 1:]) if "--" in sys.argv else set()
    if unknown := selected - {entry[1] for entry in MAPS}:
        raise SystemExit(f"Unknown map IDs: {sorted(unknown)}")
    for source, name, _, rotate, _ in MAPS:
        if not selected or name in selected:
            render_map(source, name, rotate)
