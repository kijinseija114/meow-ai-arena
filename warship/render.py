"""Export a Warship replay tick as a PNG with Boomerang's Blender voxel renderer."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys


HERE = Path(__file__).resolve().parent
KM = 1000


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--tick", type=int, help="default: first frame with projectiles, or tick 0")
    parser.add_argument("--camera", choices=("duel", "map", "0", "1"), default="duel")
    parser.add_argument("-o", "--output", type=Path, default=Path("warship.png"))
    parser.add_argument("--blender", help="Blender executable (or set DART_BLENDER)")
    args = parser.parse_args(argv)
    if not args.output.suffix:
        args.output = args.output.with_suffix(".png")
    if args.output.suffix.lower() != ".png":
        parser.error("the output filename must end in .png")
    return args


def blender_executable(arg):
    path = arg or os.getenv("DART_BLENDER") or shutil.which("blender")
    if path:
        return path
    base = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Blender Foundation"
    installs = sorted(base.glob("Blender */blender.exe"))
    if installs:
        return str(installs[-1])
    raise ValueError("Blender executable not found. Set DART_BLENDER or pass --blender.")


def framing(frame, chart, camera):
    """World positions are displayed as km; figure size grows with camera distance."""
    a, b = frame["ships"]
    if camera == "map":
        width = chart["size"] / KM
        return (width/2, width/2, 0), 0, 57, width*1.62, 2.5
    if camera in ("0", "1"):
        ship = frame["ships"][int(camera)]
        # From just off the bow, so both the face and the side rig are visible.
        yaw = -90 - ship["heading"] + 28
        return (ship["x"]/KM, ship["y"]/KM, 0.85), yaw, 24, 8.0, 1.85
    dx, dy = (b["x"]-a["x"])/KM, (b["y"]-a["y"])/KM
    distance = math.hypot(dx, dy)
    width = max(5.5, distance * 1.34)
    target = ((a["x"]+b["x"])/(2*KM), (a["y"]+b["y"])/(2*KM), width*0.032)
    yaw = 20 - math.degrees(math.atan2(dy, dx))
    size = min(max(width*0.097, 0.96), max(0.65, distance*0.39))
    return target, yaw, 35, width, size


def water(chart, frame, seconds, geom, sl):
    import bpy

    size = chart["size"]/KM
    # Sample world space so a wave keeps its place when the follow camera moves.
    # Independent phases come from replay time, including when seeking backwards.
    mat = bpy.data.materials.new("Tidal water")
    nb = sl.NB(mat)
    p = nb.out(nb.geo(), "Position")
    mapping = nb.node("ShaderNodeVectorMath", operation="MULTIPLY")
    nb.link(p, mapping.inputs[0])
    mapping.inputs[1].default_value = (0.55, 1.45, 0.0)
    uv = mapping.outputs[0]
    bands = nb.noise(uv, 0.33, 1.2)
    color = nb.mix(bands, nb.rgb(sl.hexc("#226D87")), nb.rgb(sl.hexc("#5CB5B5")))

    # Distance to the nearest collision shore gives each island its own shallow shelf.
    shore = None
    for island in chart["islands"]:
        distance = nb.node("ShaderNodeVectorMath", operation="DISTANCE")
        nb.link(p, distance.inputs[0])
        distance.inputs[1].default_value = (island["x"]/KM, island["y"]/KM, 0)
        edge = nb.math("SUBTRACT", distance.outputs["Value"], island["radius"]/KM)
        shore = edge if shore is None else nb.math("MINIMUM", shore, edge)
    if shore is not None:
        shelf = nb.smooth(shore, 2.0, 0.0)
        color = nb.mix(shelf, color, nb.rgb(sl.hexc("#83D6C1")))

    def wind_wave(direction, frequency, distortion, phase):
        wave = nb.node("ShaderNodeTexWave", wave_type="BANDS", bands_direction=direction)
        nb.link(uv, wave.inputs["Vector"])
        wave.inputs["Scale"].default_value = frequency
        wave.inputs["Distortion"].default_value = distortion
        wave.inputs["Detail Scale"].default_value = 0.8
        wave.inputs["Phase Offset"].default_value = phase
        return wave.outputs["Fac"]

    swell = wind_wave("Y", 0.32, 7.0, -seconds * 0.85)
    ripple = wind_wave("DIAGONAL", 0.94, 4.0, seconds * 1.15)
    height = nb.math("ADD", swell, nb.math("MULTIPLY", ripple, 0.24))
    color = nb.mix(nb.math("MULTIPLY", swell, 0.075), color, nb.rgb(sl.hexc("#A6D3CF")))
    # Break long crests into irregular foam streaks using a separate gust field.
    caps = nb.smooth(swell, 0.96, 0.995)
    gusts = nb.smooth(nb.noise(uv, 1.8, 1.5), 0.48, 0.70)
    coverage = nb.math("MULTIPLY", caps, gusts)
    color = nb.mix(nb.math("MULTIPLY", coverage, 0.44), color, nb.rgb(sl.hexc("#C8EEE1")))
    shader = nb.principled(color, rough=0.43, spec=0.27, emission=color, emis_strength=0.06)
    bump = nb.node("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.28
    bump.inputs["Distance"].default_value = 0.055
    nb.link(height, bump.inputs["Height"])
    nb.link(bump.outputs["Normal"], shader.inputs["Normal"])
    nb.output(shader)
    margin = size*2
    plane = geom.MeshBuilder()
    plane.add([(-margin, -margin, 0), (size+margin, -margin, 0),
               (size+margin, size+margin, 0), (-margin, size+margin, 0)], [(0, 1, 2, 3)])
    plane.build("Sea", [mat])

    border = geom.MeshBuilder()
    lo = frame["zone"]/KM
    hi = size-lo
    w = 0.09
    for x0, y0, x1, y1 in ((lo-w, lo-w, hi+w, lo+w), (lo-w, hi-w, hi+w, hi+w),
                            (lo-w, lo+w, lo+w, hi-w), (hi-w, lo+w, hi+w, hi-w)):
        border.add([(x0,y0,0.035), (x1,y0,0.035), (x1,y1,0.035), (x0,y1,0.035)],
                   [(0,1,2,3)], color=sl.hexc("#FFAB65"))
    border.build("Safe water boundary", [sl.mat_vcol("Boundary", emis=0.55)])


def terrain(chart, geom, sl):
    import numpy as np

    land, greenery, wood = geom.MeshBuilder(), geom.MeshBuilder(), geom.MeshBuilder()
    rng = np.random.default_rng(19)
    for island in chart["islands"]:
        x, y, r = island["x"]/KM, island["y"]/KM, island["radius"]/KM
        # Nearshore water sits just above the ocean plane. The sandy shore
        # meets the collision disk; cliff terraces step inward to a grassy top.
        layers = [
            ([(1.12*r, 0.012), (1.06*r, 0.016)], "#88D9C8"),
            ([(1.045*r, 0.021), (r, 0.03)], "#E3F2D9"),
            ([(r, 0.02), (0.88*r, r*0.09)], "#E7C996"),
            ([(0.90*r, r*0.085), (0.82*r, r*0.18), (0.78*r, r*0.21)], "#BFA684"),
            ([(0.81*r, r*0.17), (0.75*r, r*0.23)], "#93B974"),
        ]
        for profile, color in layers:
            verts, faces = geom.lathe(profile, seg=20)
            land.add(geom.transform(verts, loc=(x,y,0)), faces, color=sl.hexc(color), smooth=False)
        for _ in range(max(3, round(r*1.8))):
            theta = rng.uniform(0, math.tau)
            radius = r*0.65*math.sqrt(rng.random())
            sl.make_pine(x + radius*math.cos(theta), y + radius*math.sin(theta),
                         r*0.23, rng.uniform(0.6, 1.3), rng, wood, greenery)
    land.build("Island terraces", [sl.mat_vcol("Coast", rough=0.92)])
    wood.build("Trunks", [sl.mat_vcol("Bark")])
    greenery.build("Pines", [sl.mat_vcol("Needles")])


def sailor(ship, tick, scale, bpy, vox, models):
    root = bpy.data.objects.new("Sailor %s" % ship["seat"], None)
    coll = bpy.context.scene.collection
    coll.objects.link(root)
    root.location = (ship["x"]/KM, ship["y"]/KM, scale*(0.045+0.025*math.sin(tick*0.12+ship["seat"])))
    root.rotation_euler[2] = math.radians(ship["heading"]+90)
    if not ship["hp"]:
        root.rotation_euler[0] = math.radians(35)
        root.location.z -= scale*0.58
    root.scale = (scale,)*3
    model = models.build(ship["kind"], ship["seat"])
    for name, part in model.parts.items():
        if name not in ("face_tight", "face_happy"):
            mesh = vox.build_part(part, coll, name)
            mesh.parent = root


def wakes(frame, recent, scale, geom, sl):
    foam = geom.MeshBuilder()

    def arc(cx, cy, radius, start, sweep, width):
        vertices = []
        for i in range(21):
            a = start+sweep*i/20
            thickness = width*(0.15+0.85*math.sin(math.pi*i/20))
            for r in (radius-thickness, radius+thickness):
                vertices.append((cx+r*math.cos(a), cy+r*math.sin(a), 0.025))
        faces = [(2*i, 2*i+1, 2*i+3, 2*i+2) for i in range(20)]
        foam.add(vertices, faces, color=sl.hexc("#D1F2E6"), smooth=False)

    for ship in frame["ships"]:
        x, y = ship["x"]/KM, ship["y"]/KM
        bearing = math.radians(ship["heading"])
        arc(x, y, scale*0.60, bearing-1.35, 2.7, scale*0.022)
        speed = math.hypot(ship["vx"], ship["vy"])
        if speed > 10:
            for i in (1, 2, 3):
                lag = scale*i*min(0.72, speed/520)
                arc(x-ship["vx"]/speed*lag, y-ship["vy"]/speed*lag, scale*(0.64+i*0.07),
                    bearing+1.8, 2.6, scale*0.018)
    for old in recent:
        age = frame["tick"]-old["tick"]
        for event in old["events"]:
            if event["type"] in ("hit", "splash"):
                arc(event["x"]/KM, event["y"]/KM, scale*(0.16+age*0.035),
                    0, math.tau, scale*0.025*(1-age/12))
    foam.build("Surface wakes and impact rings", [sl.mat_vcol("Foam", emis=0.22)])


def ammunition(frame, scale, geom, sl):
    import numpy as np

    bodies, trails = geom.MeshBuilder(), geom.MeshBuilder()
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    faces = [(0,1,3,2), (4,6,7,5), (0,4,5,1), (2,3,7,6), (0,2,6,4), (1,5,7,3)]
    for p in frame["projectiles"]:
        unit = scale * (0.14 if p["ammo"] == "TORP" else 0.09)
        position = np.array([p["x"]/KM, p["y"]/KM, p["z"]/KM + unit*0.65])
        velocity = np.array([p["vx"], p["vy"], p["vz"]], dtype=float)
        direction = velocity / max(1, np.linalg.norm(velocity))
        yaw = math.atan2(direction[1], direction[0])
        pitch = -math.atan2(direction[2], math.hypot(*direction[:2]))
        rotation = geom.rot_matrix(ry=pitch, rz=yaw)
        verts = geom.transform(corners, scale=(unit*2,unit,unit), R=rotation, loc=position)
        bodies.add(verts, faces, color=sl.hexc("#394658"), smooth=False)
        color = "#FE6754" if p["ammo"] == "HE" else "#F0F6FF"
        for j in range(4):
            v = unit*(1-j*0.13)
            loc = position - direction*unit*(1.65+j*1.5)
            verts = geom.transform(corners, scale=(v*1.35,v,v*0.7), R=rotation, loc=loc)
            trails.add(verts, faces, color=sl.hexc(color), smooth=False)
    if bodies.n:
        bodies.build("Projectiles", [sl.mat_vcol("Ammunition", emis=0.12)])
        trails.build("Glowing tails and torpedo foam", [sl.mat_vcol("Tracers", emis=0.8)])


def render(args):
    sys.path.insert(0, str(HERE))
    import bpy
    import voxel_models  # also locates Boomerang's renderer modules
    import chars_voxel
    import geom
    import scene_lib as sl

    replay = json.loads(args.replay.read_text(encoding="utf-8"))
    if replay.get("version") != 1 or not replay.get("frames"):
        raise ValueError("Expected a Warship version 1 replay with recorded ticks")
    frames = replay["frames"]
    if args.tick is None:
        index = next((i for i, f in enumerate(frames) if f["projectiles"]), 0)
    else:
        index = next((i for i, f in enumerate(frames) if f["tick"] == args.tick), None)
        if index is None:
            raise ValueError("Tick %d is absent; recorded range %d..%d" %
                             (args.tick, frames[0]["tick"], frames[-1]["tick"]))
    frame = frames[index]
    chart = replay["map"]
    target, yaw, pitch, width, scale = framing(frame, chart, args.camera)
    sl.clear_scene()
    sl.setup_world(strength=0.8)
    sl.add_sun(azimuth_deg=235, elevation_deg=55, energy=2.5, angle_deg=7)
    sl.setup_render(1280, 720, samples=16)
    water(chart, frame, frame["tick"] / replay.get("hz", 20), geom, sl)
    terrain(chart, geom, sl)
    recent = [f for f in frames[max(0,index-11):index+1] if frame["tick"]-f["tick"] < 12]
    wakes(frame, recent, scale, geom, sl)
    for ship in frame["ships"]:
        sailor(ship, frame["tick"], scale, bpy, chars_voxel, voxel_models)
    ammunition(frame, scale, geom, sl)
    cam = sl.add_camera(target, yaw_deg=yaw, pitch_deg=pitch, dist=max(25, width*1.3))
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = width
    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.scene.render.filepath = str(out)
    bpy.ops.render.render(write_still=True)
    print("Warship tick %d -> %s" % (frame["tick"], out))


if __name__ == "__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        render(arguments(sys.argv[sys.argv.index("--")+1:]))
    else:
        args = arguments(sys.argv[1:])
        try:
            executable = blender_executable(args.blender)
            command = [executable, "-b", "--factory-startup", "--python-exit-code", "1",
                       "-P", str(Path(__file__).resolve()), "--", *sys.argv[1:]]
            sys.exit(subprocess.run(command).returncode)
        except (ValueError, OSError) as error:
            sys.exit(str(error))
