"""Export a Warship replay tick as a PNG with Boomerang's Blender voxel renderer."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


HERE = Path(__file__).resolve().parent
KM = 1000
TEAM_COLORS = ("#087083","#AA4937","#6C5B98","#526F3F","#A76B2F","#476DA2",
               "#A65383","#487A67","#7B604B","#4C6073","#967853","#804E63",
               "#3B698B","#7C762F","#9B564C","#626296")


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--tick", type=int, help="default: first frame with projectiles, or tick 0")
    parser.add_argument("--camera", default="duel", help="duel, map, a seat number, or air:SEAT:HANGAR_ID")
    parser.add_argument("--view", default="all", help="all or a seat number for its team's visibility")
    parser.add_argument("-o", "--output", type=Path, default=Path("warship.png"))
    parser.add_argument("--blender", help="Blender executable (or set DART_BLENDER)")
    args = parser.parse_args(argv)
    if args.camera not in ("duel", "map") and not re.fullmatch(r"[0-9]+|air:[0-9]+:[0-9]+", args.camera):
        parser.error("camera must be duel, map, a seat number, or air:SEAT:HANGAR_ID")
    if args.view!="all" and not args.view.isdecimal():
        parser.error("view must be all or a seat number")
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


def framing(frame, chart, camera, recent=()):
    """World positions are displayed as km; figure size grows with camera distance."""
    if camera.startswith("air:"):
        _, owner, group_id = camera.split(":")
        wing = next((g for g in frame.get("aircraft", []) if (g["owner"],g["id"])==(int(owner),int(group_id))), None)
        if wing:
            return (wing["x"]/KM, wing["y"]/KM, wing["z"]*1.6/KM), 10-wing["heading"], 48, 10.5, 1.25
        for past in reversed(recent):
            loss=next((e for e in past["events"] if e["type"]=="plane_down" and
                       (e["owner"],e["id"])==(int(owner),int(group_id))),None)
            if loss and not any((g["owner"],g["id"])==(int(owner),int(group_id)) for g in past.get("aircraft",())):
                return (loss["x"]/KM,loss["y"]/KM,loss["z"]*1.6/KM),10,48,10.5,1.25
        camera = "map"
    if camera.isdecimal() and frame["ships"][int(camera)] is None:
        camera = "map"
    elif camera=="duel" and (len(frame["ships"])!=2 or any(s is None for s in frame["ships"])):
        camera = "map"
    if camera == "map":
        width = chart["size"] / KM
        return (width/2, width/2, 0), 0, 57, width*1.62, 2.5
    if camera.isdecimal():
        ship = frame["ships"][int(camera)]
        # From just off the bow, so both the face and the side rig are visible.
        yaw = -90 - ship["heading"] + 28
        return (ship["x"]/KM, ship["y"]/KM, 0.85), yaw, 24, 8.0, 1.85
    a,b=frame["ships"]
    dx, dy = (b["x"]-a["x"])/KM, (b["y"]-a["y"])/KM
    distance = math.hypot(dx, dy)
    width = max(5.5, distance * 1.34)
    target = ((a["x"]+b["x"])/(2*KM), (a["y"]+b["y"])/(2*KM), width*0.032)
    yaw = 20 - math.degrees(math.atan2(dy, dx))
    size = min(max(width*0.097, 0.96), max(0.65, distance*0.39))
    return target, yaw, 35, width, size


def observed(frame, view, air_sight=None):
    if view=="all":
        return frame
    seat=int(view)
    if "plane_visibility" in frame:
        visible=frame["visible"][seat]
        wings={(w["owner"],w["id"]) for w in frame["plane_visibility"][seat]}
        ship_range = air_sight["from_ship"] if air_sight else 15000
        plane_range = air_sight["from_plane"] if air_sight else 8000
        friendly=lambda i: frame["ships"][i]["team"]==frame["ships"][seat]["team"]
        def can_see_wing(i,g):
            return friendly(i) or (i,g) in wings
        def observed_wing(i,g,x,y):
            if can_see_wing(i,g):
                return True
            # Earlier replays used the firing unit as a spotter as well.
            if air_sight is None and any(a["type"] in ("aa_flak","aa_tracer") and friendly(a["owner"]) and
                   (a["target"],a["target_group"])==(i,g) for a in frame["events"]):
                return True
            return (any(friendly(s["seat"]) and s["hp"]>0 and math.hypot(x-s["x"],y-s["y"])<=ship_range
                        for s in frame["ships"]) or
                    any(friendly(a["owner"]) and math.hypot(x-a["x"],y-a["y"])<=plane_range for a in frame["aircraft"]))
        def can_see_event(e):
            kind=e["type"]
            if air_sight and kind in ("launch","land"):
                return visible[e["owner"]] and observed_wing(e["owner"],e["id"],e["x"],e["y"])
            if kind in ("sink","score"): return True
            if kind in ("aa_tracer","aa_flak"):
                source=visible[e["owner"]] if e["group"]<0 else can_see_wing(e["owner"],e["group"])
                return source and observed_wing(e["target"],e["target_group"],e["target_x"],e["target_y"])
            if kind in ("aa","plane_down","dive"): return observed_wing(e["owner"],e["id"],e["x"],e["y"])
            if kind=="fire" and "group" in e: return can_see_wing(e["owner"],e["group"])
            return all(i<0 or visible[i] for i in (e.get("owner",-1),e.get("target",-1)))
        ships=[]
        for i,s in enumerate(frame["ships"]):
            ghost=frame["ghosts"][seat][i]
            ships.append(s if visible[i] or friendly(i) else
                         (dict(ghost,ghost=True) if ghost and frame["alive"][i] else None))
        return dict(frame,ships=ships,aircraft=[g for g in frame["aircraft"] if can_see_wing(g["owner"],g["id"])],
                    events=[e for e in frame["events"] if can_see_event(e)])
    if frame["visible"][seat]:
        return frame
    ghost=frame["ghosts"][seat]
    ships=list(frame["ships"])
    ships[1-seat]=dict(ghost, ghost=True) if ghost else None
    def public(event):
        if event["type"] in ("aa", "plane_down", "dive") or event["type"]=="fire" and "group" in event:
            return True
        return all(event.get(key,seat)==seat for key in ("owner","target"))
    return dict(frame,ships=ships,events=[e for e in frame["events"] if public(e)])


def exterior_scenery(chart):
    if "scenery" in chart:
        return chart["scenery"]
    # Older archived matches predate scenery and use the same fallback as the viewer.
    size=chart["size"]
    return [dict(kind=kind,x=x*size,y=y*size,radius=r*size) for kind,x,y,r in (
        ("coast",-.15,.68,.115),("harbor",.24,1.15,.115),
        ("island",1.15,.18,.13),("coast",.72,-.15,.11))]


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
    lines=[(0, "#E5F6EB")]
    if frame["zone"]>0:
        lines.append((frame["zone"]/KM,"#FFAB65"))
    for lo,color_hex in lines:
        hi, w = size-lo, .09
        for x0, y0, x1, y1 in ((lo-w, lo-w, hi+w, lo+w), (lo-w, hi-w, hi+w, hi+w),
                                (lo-w, lo+w, lo+w, hi-w), (hi-w, lo+w, hi+w, hi-w)):
            border.add([(x0,y0,0.035), (x1,y0,0.035), (x1,y1,0.035), (x0,y1,0.035)],
                       [(0,1,2,3)], color=sl.hexc(color_hex))
    border.build("Navigation and safe water boundaries", [sl.mat_vcol("Boundary", emis=0.55)])


def boundary_lights(frame, recent, chart, hz, scale, geom, sl):
    glow=geom.MeshBuilder()
    edges=set()
    size=chart["size"]/KM
    for past in reversed(recent):
        age=(frame["tick"]-past["tick"])/(hz*.6)
        if age>=1:
            break
        for event in past["events"]:
            if event["type"]!="boundary":
                continue
            key=event["owner"],event["side"]
            if key in edges:
                continue
            edges.add(key)
            along_x=event["side"] in ("north","south")
            base_x,base_y=event["x"]/KM,event["y"]/KM
            width=max(size*.024,scale*1.6)
            height=max(size*.021,scale*1.55)
            fade=min(1,(1-age)*3.3)
            verts,colors=[],[]
            for i in range(-8,9):
                t=i/8
                dx=t*width
                x,y=base_x+(dx if along_x else 0),base_y+(0 if along_x else dx)
                for h,alpha in ((0,fade*(1-t*t)),(height*(1-t*t),0)):
                    verts.append((x,y,.04+h))
                    colors.append((1,1,1,alpha))
            glow.add(verts,[(2*i,2*i+1,2*i+3,2*i+2) for i in range(16)],vcolors=colors)
            # Give the curtain a narrow luminous core when a camera looks along its plane.
            for t in (-.65,-.35,0,.35,.65):
                x=base_x+(width*t if along_x else 0)
                y=base_y+(0 if along_x else width*t)
                radius=height*.055
                verts,faces=geom.lathe([(radius,.045),(radius*.67,height*.5),(radius*.08,height*(1-t*t))],seg=8)
                colors=[(1,1,1,fade*max(0,1-z/(height*(1-t*t)))) for _,_,z in verts]
                glow.add(geom.transform(verts,loc=(x,y,0)),faces,vcolors=colors)
    if glow.n:
        glow.build("White boundary contact", [sl.mat_emit_alpha("Boundary light",strength=2)])


def terrain(chart, geom, sl):
    import numpy as np

    land, greenery, wood = geom.MeshBuilder(), geom.MeshBuilder(), geom.MeshBuilder()
    rng = np.random.default_rng(19)
    for island in [*chart["islands"],*exterior_scenery(chart)]:
        x, y, r = island["x"]/KM, island["y"]/KM, island["radius"]/KM
        kind=island.get("kind")
        # Nearshore water sits just above the ocean plane. The sandy shore
        # meets the collision disk; cliff terraces step inward to a grassy top.
        layers = [
            ([(1.12*r, 0.012), (1.06*r, 0.016)], "#88D9C8"),
            ([(1.045*r, 0.021), (r, 0.03)], "#E3F2D9"),
            ([(r, 0.02), (0.88*r, r*0.09)], "#E7C996"),
            ([(0.90*r, r*0.085), (0.82*r, r*0.18), (0.78*r, r*0.21)], "#BFA684"),
            ([(0.81*r, r*0.17), (0.75*r, r*0.23)], "#93B974"),
        ]
        if kind in ("cliff","coast"):
            layers=[([(r,.02),(.92*r,.22*r),(.83*r,.28*r)],"#98A79E"),
                    ([(.84*r,.26*r),(.70*r,.43*r)],"#82968D"),
                    ([(.70*r,.43*r),(.63*r,.46*r)],"#91A88B")]
        elif kind=="coral":
            layers=[([(1.4*r,.012),(r,.025)],"#91DCC9"),
                    ([(r,.026),(.82*r,.05*r)],"#E1C9AC"),
                    ([(.76*r,.05*r),(.59*r,.075*r)],"#C69387")]
        for profile, color in layers:
            verts, faces = geom.lathe(profile, seg=20)
            land.add(geom.transform(verts, loc=(x,y,0)), faces, color=sl.hexc(color), smooth=False)
        if kind=="harbor":
            corners=[(a,b,c) for a in (0,1) for b in (0,1) for c in (0,1)]
            faces=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
            def dock(dx,dy,z,w,d,h,color_hex):
                vertices=geom.transform(corners,scale=(r*w,r*d,r*h),loc=(x+dx*r,y+dy*r,z*r))
                land.add(vertices,faces,color=sl.hexc(color_hex),smooth=False)
            dock(-.62,-.66,.08,1.16,.27,.12,"#AC9D83")
            for dx in (-.42,.03,.41):
                dock(dx,-.91,.07,.075,.30,.05,"#947E66")
            for dx in (-.47,-.12,.24):
                dock(dx,-.32,.23,.26,.23,.13,"#DECAAA")
                dock(dx-.02,-.34,.36,.3,.27,.04,"#A96D56")
        if kind in ("harbor","coral"):
            continue
        tree_z=r*(.46 if kind in ("cliff","coast") else .23)
        for _ in range(max(3, round(r*1.8))):
            theta = rng.uniform(0, math.tau)
            radius = r*0.65*math.sqrt(rng.random())
            sl.make_pine(x + radius*math.cos(theta), y + radius*math.sin(theta),
                         tree_z, rng.uniform(0.6, 1.3), rng, wood, greenery)
    land.build("Island terraces", [sl.mat_vcol("Coast", rough=0.92)])
    wood.build("Trunks", [sl.mat_vcol("Bark")])
    greenery.build("Pines", [sl.mat_vcol("Needles")])


def faction_model(model_builder, kind, faction):
    model=model_builder(kind,faction%2)
    if faction>1:
        accents={"#157786","#207889","#CD6546","#C45341"}
        color=TEAM_COLORS[faction%len(TEAM_COLORS)]
        for part in model.parts.values():
            for material in (part.vox,part.paint):
                for key,old in material.items():
                    if old in accents: material[key]=color
            part.slabs=[(*slab[:-1],color if slab[-1] in accents else slab[-1]) for slab in part.slabs]
    return model


def sailor(ship, tick, scale, bpy, vox, models, sl):
    root = bpy.data.objects.new("Sailor %s" % ship["seat"], None)
    coll = bpy.context.scene.collection
    coll.objects.link(root)
    bob = 0 if ship.get("ghost") else 0.025*math.sin(tick*0.12+ship["seat"])
    root.location = (ship["x"]/KM, ship["y"]/KM, scale*(0.045+bob))
    root.rotation_euler[2] = math.radians(ship["heading"]+90)
    if not ship["hp"]:
        root.rotation_euler[0] = math.radians(35)
        root.location.z -= scale*0.58
    root.scale = (scale,)*3
    model = faction_model(models.build,ship["kind"],ship.get("team",ship["seat"]))
    for name, part in model.parts.items():
        if name not in ("face_tight", "face_happy"):
            mesh = vox.build_part(part, coll, name)
            mesh.parent = root
            if ship.get("ghost"):
                mat=sl.mat_emit_alpha("Last surface contact", "#B3D8D1", use_vcol=False, alpha=.43, alpha_from_vcol=False)
                for index in range(len(mesh.data.materials)):
                    mesh.data.materials[index]=mat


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
        if not ship or ship.get("ghost"):
            continue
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
            if age<12 and event["type"] in ("hit", "splash"):
                arc(event["x"]/KM, event["y"]/KM, scale*(0.16+age*0.035),
                    0, math.tau, scale*0.025*(1-age/12))
            if age<10 and event["type"]=="fire" and "group" in event:
                arc(event["x"]/KM, event["y"]/KM, scale*(.2+age*.04), 0, math.tau, scale*.025)
    foam.build("Surface wakes and impact rings", [sl.mat_vcol("Foam", emis=0.22)])


def ammunition(frame, scale, geom, sl, teams, view):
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
        color="#394658"
        if teams:
            faction=teams[p["owner"]]
            color=TEAM_COLORS[faction%len(TEAM_COLORS)] if view=="all" else (
                "#127580" if teams[int(view)]==faction else "#BC5843")
        bodies.add(verts, faces, color=sl.hexc(color), smooth=False)
        color = "#FE6754" if p["ammo"] == "HE" else "#F0F6FF"
        for j in range(4):
            v = unit*(1-j*0.13)
            loc = position - direction*unit*(1.65+j*1.5)
            verts = geom.transform(corners, scale=(v*1.35,v,v*0.7), R=rotation, loc=loc)
            trails.add(verts, faces, color=sl.hexc(color), smooth=False)
    if bodies.n:
        bodies.build("Projectiles", [sl.mat_vcol("Ammunition", emis=0.12)])
        trails.build("Glowing tails and torpedo foam", [sl.mat_vcol("Tracers", emis=0.8)])


def plane_location(formation, slot, x, y, z, heading, unit):
    side, forward = formation[slot]
    angle = math.radians(heading)
    spacing = unit*.07*15
    return (x/KM+spacing*(forward*math.cos(angle)-side*math.sin(angle)),
            y/KM+spacing*(forward*math.sin(angle)+side*math.cos(angle)), z*2/KM)


def wing_pose(wing, seconds, turn_rate=0):
    """Display a fighter formation banking around its reported patrol centre."""
    if wing["kind"] != "fighter":
        return wing
    patrol = max(0, 1-math.hypot(wing["vx"],wing["vy"])/1600)
    phase = seconds*.90 + wing["owner"]*1.7 + wing["id"]
    heading = math.radians(wing["heading"])
    yaw = math.atan2((1-patrol)*math.sin(heading)+patrol*math.cos(phase),
                     (1-patrol)*math.cos(heading)-patrol*math.sin(phase))
    return dict(wing, x=wing["x"]+520*patrol*math.cos(phase), y=wing["y"]+520*patrol*math.sin(phase),
                heading=math.degrees(yaw), bank=patrol*.48+(1-patrol)*max(-.48,min(.48,turn_rate*.008)))


def air_wings(frame, recent, scale, hz, bpy, vox, models, geom, sl, teams):
    from mathutils import Euler
    coll=bpy.context.scene.collection
    unit=max(.8,scale*.62)
    templates={}
    foam=geom.MeshBuilder()
    flashes=geom.MeshBuilder()
    smoke=geom.MeshBuilder()
    def location(slot, x, y, z, heading):
        return plane_location(models.AIR_FORMATION,slot,x,y,z,heading,unit)

    def place(kind, owner, pos, heading, tilt=0.0, bank=0.0):
        faction=teams[owner] if teams else owner
        key=kind,faction
        if key not in templates:
            part=faction_model(models.aircraft,kind,faction).parts["airframe"]
            templates[key]=vox.build_part(part,coll,kind+" template")
            templates[key].hide_render=True
        ob=templates[key].copy()
        ob.hide_render=False
        coll.objects.link(ob)
        angle=math.radians(heading)
        ob.location=pos
        ob.scale=(unit,)*3
        ob.rotation_euler=Euler((tilt,bank,angle+math.pi/2),"YXZ")

    for wing in frame.get("aircraft", []):
        tilt=(.24 if wing["kind"]=="torpedo" else .63) if wing["state"]=="dive" else 0
        for slot in range(wing["count"]):
            pos=location(slot,wing["x"],wing["y"],wing["z"],wing["heading"])
            place(wing["kind"],wing["owner"],pos,wing["heading"],tilt,wing.get("bank",0))
            if wing["hp"]<=15 and slot==wing["count"]-1:
                verts, faces = geom.icosphere(0)
                angle = math.radians(wing["heading"])
                for i in range(5):
                    a = (i+(frame["tick"]/hz*2.8)%1)/5
                    back = unit*.07*(4+18*a)
                    center = (pos[0]-back*math.cos(angle),pos[1]-back*math.sin(angle),pos[2]+unit*.07*(1+5*a*a))
                    radius = unit*.07*(1.15+2.8*a)
                    smoke.add(geom.transform(verts,scale=(radius,)*3,loc=center),faces,
                              color=sl.hexc("#31393B" if i<3 else "#546063"))
    for index,old in enumerate(recent):
        elapsed=(frame["tick"]-old["tick"])/hz
        if elapsed>=1.4:
            continue
        for event in old["events"]:
            if event["type"]!="plane_down":
                continue
            def group_at(f):
                return next((g for g in f.get("aircraft",[]) if (g["owner"],g["id"])==(event["owner"],event["id"])), None)
            remaining=group_at(old)
            prior=remaining or (group_at(recent[index-1]) if index else None)
            origin = dict(event,heading=0)
            if prior:
                origin = wing_pose(dict(prior,x=event["x"],y=event["y"],z=event["z"]),old["tick"]/hz)
            heading=origin["heading"]
            count=remaining["count"] if remaining else 0
            t=min(1,elapsed/1.1)
            for slot in range(count,min(6,count+event["count"])):
                x=origin["x"]+math.cos(math.radians(heading))*unit*600*t
                y=origin["y"]+math.sin(math.radians(heading))*unit*600*t
                pos=location(slot,x,y,event["z"]*(1-t*t),heading)
                if event.get("reason")=="carrier_sunk" and elapsed<.38:
                    verts,faces=geom.icosphere(0)
                    r=unit*(.31+.22*elapsed)
                    flashes.add(geom.transform(verts,scale=(r,r,r),loc=pos),faces,color=sl.hexc("#FF9E40"))
                if t<1:
                    place(event["kind"],event["owner"],pos,heading+t*34,t*1.1,t*2.7)
                else:
                    r=unit*(.15+(elapsed-1.1)*1.7)
                    vertices,faces=geom.lathe([(r*.87,.045),(r,.045)],seg=24,close_top=False,close_bottom=False)
                    foam.add(geom.transform(vertices,loc=pos),faces,color=sl.hexc("#DBFFEE"))
    if foam.n:
        foam.build("Aircraft water impacts",[sl.mat_vcol("Crash foam",emis=.26)])
    if smoke.n:
        smoke.build("Damaged aircraft exhaust",[sl.mat_vcol("Dark exhaust")])
    if flashes.n:
        flashes.build("Air group self-destruct",[sl.mat_vcol("Flash",emis=1.6)])


def fleet_effects(frame, recent, scale, geom, sl):
    import numpy as np
    tracer, smoke, rings = geom.MeshBuilder(), geom.MeshBuilder(), geom.MeshBuilder()
    verts, faces = geom.icosphere(1)
    for old in recent:
        for e in old["events"]:
            if e["type"] not in ("aa_tracer","aa_flak"):
                continue
            age=frame["tick"]-e["tick"]
            fuse=max(1,e["burst_tick"]-e["tick"])
            src=np.array([e["x"],e["y"],e["z"]*2],dtype=float)/KM
            dst=np.array([e["target_x"],e["target_y"],e["target_z"]*2],dtype=float)/KM
            if age<fuse or e["type"]=="aa_tracer" and age==fuse:
                delta=dst-src
                head=max(.045,age/fuse)
                tail=max(0,head-.38)
                pos=src+delta*(head+tail)/2
                width=scale*.038
                length=max(width*2,np.linalg.norm(delta)*(head-tail)/2)
                rotation=geom.rot_matrix(ry=-math.atan2(delta[2],math.hypot(*delta[:2])),
                                         rz=math.atan2(delta[1],delta[0]))
                color="#FFE88B" if e["type"]=="aa_tracer" else "#DECEBA"
                tracer.add(geom.transform(verts,scale=(length,width,width),R=rotation,loc=pos),
                           faces,color=sl.hexc(color))
            elif e["type"]=="aa_flak":
                fraction=(age-fuse)/24
                for j in range(5):
                    a=j*2.4+e["target_group"]
                    radius=scale*(.1+.18*fraction)*(1-.6*fraction)
                    offset=scale*np.array([.15*math.cos(a),.15*math.sin(a),fraction*.28+.04*j])
                    smoke.add(geom.transform(verts,scale=(radius,)*3,loc=dst+offset),
                              faces,color=sl.hexc("#323A40" if j%2 else "#22282D"))
    for p in frame["points"]:
        r=p["radius"]/KM
        v,f=geom.lathe([(r-.05,.04),(r+.05,.04)],seg=64,close_top=False,close_bottom=False)
        color="#E2AB57" if p["contested"] or p.get("score_blocked") else "#E5EDDB" if p["owner"]<0 else TEAM_COLORS[p["owner"]]
        rings.add(geom.transform(v,loc=(p["x"]/KM,p["y"]/KM,0)),f,color=sl.hexc(color))
    for mesh,name,emission in [(tracer,"Anti-air tracers",1.4),(smoke,"Timed flak smoke",.03),(rings,"Capture zones",.35)]:
        if mesh.n:
            mesh.build(name,[sl.mat_vcol(name,emis=emission)])


def fleet_hud(replay,frame,cam,width,bpy,sl):
    team_mode=replay["mode"]=="team"
    final=frame["tick"]==replay["result"]["tick"]
    if team_mode:
        title="BLUE   %s    /    ORANGE   %s" % tuple(frame["scores"])
        points=[]
        for p in frame["points"]:
            status={-1:"OPEN",0:"BLUE",1:"ORANGE"}[p["owner"]]
            if p.get("capture_ticks", 0) > 0:
                team=("BLUE", "ORANGE")[p["capturing_team"]]
                status+=f" / {team} {100*p['capture_ticks']//p['capture_required']}%"
            if p["contested"] or p.get("score_blocked"):
                status+=" / CONTESTED"
            points.append(chr(65+p["id"])+"  "+status)
        detail="     ".join(points)
    else:
        alive=sum(frame["alive"])
        title=f"FREE FOR ALL     {alive}/{len(frame['ships'])} AFLOAT"
        order=sorted(range(len(frame["ships"])),key=lambda i:replay["result"]["ranks"][i] if final else -frame["scores"][i])
        detail="     ".join(f"P{i+1}  {frame['scores'][i]:g}" for i in order)
    if final:
        winner=replay["result"]["winner"]
        victor=("BLUE","ORANGE")[winner] if team_mode and winner>=0 else f"P{winner+1}"
        title+="     DRAW" if winner<0 else f"     {victor} WINS"
    def label(text,y,size,material):
        data=bpy.data.curves.new("Score lettering","FONT")
        data.body=text
        data.size=size
        obj=bpy.data.objects.new("Scoreboard",data)
        bpy.context.scene.collection.objects.link(obj)
        obj.parent=cam
        obj.location=(-width*.462,y,-1.1)
        obj.data.materials.append(material)
    ink=sl.mat_emit_alpha("Scoreboard ink","#FFFFFF",use_vcol=False)
    panel=sl.mat_emit_alpha("Scoreboard background","#26434D",use_vcol=False)
    bpy.ops.mesh.primitive_plane_add(size=2)
    bg=bpy.context.object
    bg.name="Scoreboard backing"
    bg.parent=cam
    title_width=len(title)*.012
    detail_width=min(len(detail)*.0078,.9)
    half_width=width*min(.475,max(title_width,detail_width)/2+.025)
    bg.location=(-width*.475+half_width,width*.236,-1.16)
    bg.scale=(half_width,width*.034,1)
    bg.data.materials.append(panel)
    label(title,width*.24,width*.018,ink)
    label(detail,width*.214,min(width*.013,width*1.12/max(1,len(detail))),ink)


def health_overlays(frame, scale, cam, width, formation, bpy, sl):
    """Place screen-sized marks only for contacts already filtered by observed()."""
    from mathutils import Vector
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    view = cam.matrix_world.inverted()
    px = width / scene.render.resolution_x
    palette = ("#243D48", "#64E5BC", "#FFCE75", "#FF8374", "#A6F1CE", "#58727C", "#FFFFFF")
    materials = []
    for color in palette:
        # These panels overlap in depth. Opaque emission keeps the HP fill and
        # lettering ahead of the backing on EEVEE as well as on Cycles.
        mat = bpy.data.materials.new("Status "+color)
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        emission = nodes.new("ShaderNodeEmission")
        emission.inputs["Color"].default_value = sl.hexc(color)
        mat.node_tree.links.new(emission.outputs[0],nodes.get("Material Output").inputs["Surface"])
        materials.append(mat)
    vertices, faces, colors = [], [], []

    def rect(x, y, w, h, color, layer):
        i = len(vertices)
        z = -2 + layer*.01
        vertices.extend(((x,y,z),(x+w*px,y,z),(x+w*px,y+h*px,z),(x,y+h*px,z)))
        faces.append((i,i+1,i+2,i+3))
        colors.append(color)

    for ship in frame["ships"]:
        if not ship or ship["hp"] <= 0 or ship.get("ghost"):
            continue
        ratio = max(0,min(1,ship["hp"]/ship["max_hp"]))
        anchor = view @ Vector((ship["x"]/KM, ship["y"]/KM, scale*1.32))
        x, y = anchor.x-31*px, anchor.y+4*px
        rect(x,y,62,13,0,0)
        rect(x+3*px,y+5*px,31,3,5,1)
        rect(x+3*px,y+5*px,31*ratio,3,1 if ratio>.5 else 2 if ratio>.25 else 3,2)
        data = bpy.data.curves.new("Hull HP", "FONT")
        data.body = f"{math.floor(ratio*100+.5)}%"
        data.size = 12*px
        label = bpy.data.objects.new("Ship %s HP" % ship["seat"],data)
        scene.collection.objects.link(label)
        label.parent, label.location = cam, (x+37*px,y+2*px,-1.96)
        data.materials.append(materials[-1])
    unit = max(.8,scale*.62)
    for g in frame.get("aircraft", ()):
        if g["count"] <= 0:
            continue
        positions = [view @ Vector(plane_location(formation,i,g["x"],g["y"],g["z"],g["heading"],unit))
                     for i in range(g["count"])]
        center = view @ Vector((g["x"]/KM,g["y"]/KM,g["z"]*2/KM))
        x, y = center.x-21*px, max(p.y for p in positions)+unit*.35+3*px
        rect(x,y,43,7,0,0)
        for i in range(6):
            rect(x+(2+7*i)*px,y+2*px,5,3,4 if i<g["count"] else 5,1)
    if faces:
        mesh = bpy.data.meshes.new("Health bars")
        mesh.from_pydata(vertices,[],faces)
        obj = bpy.data.objects.new("Health bars",mesh)
        scene.collection.objects.link(obj)
        obj.parent = cam
        for mat in materials:
            mesh.materials.append(mat)
        for polygon, color in zip(mesh.polygons, colors):
            polygon.material_index = color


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
    air_sight = replay.get("air_sight")
    count=len(frames[0]["ships"])
    indices=[int(value) for value in (args.view,args.camera) if value.isdecimal()]
    if args.camera.startswith("air:"):
        indices.append(int(args.camera.split(":")[1]))
    if any(i>=count for i in indices):
        raise ValueError(f"This replay contains seats 0 through {count-1}.")
    if args.tick is None:
        if args.camera.startswith("air:"):
            _,owner,group=args.camera.split(":")
            index=next((i for i,f in enumerate(frames) if any(
                g["owner"]==int(owner) and g["id"]==int(group) for g in observed(f,args.view,air_sight).get("aircraft",[]))),0)
        else:
            index = next((i for i, f in enumerate(frames) if f["projectiles"]), 0)
    else:
        index = next((i for i, f in enumerate(frames) if f["tick"] == args.tick), None)
        if index is None:
            raise ValueError("Tick %d is absent; recorded range %d..%d" %
                             (args.tick, frames[0]["tick"], frames[-1]["tick"]))
    frame = observed(frames[index], args.view, air_sight)
    chart = replay["map"]
    hz=replay.get("hz",20)
    recent=[observed(f,args.view,air_sight) for f in frames[max(0,index-math.ceil(1.4*hz)-1):index+1]
            if frame["tick"]-f["tick"]<1.4*hz]
    target, yaw, pitch, width, scale = framing(frame,chart,args.camera,recent)
    sl.clear_scene()
    sl.setup_world(strength=0.8)
    sl.add_sun(azimuth_deg=235, elevation_deg=55, energy=2.5, angle_deg=7)
    sl.setup_render(1280, 720, samples=16)
    water(chart, frame, frame["tick"] / replay.get("hz", 20), geom, sl)
    boundary_lights(frame,recent,chart,hz,scale,geom,sl)
    terrain(chart, geom, sl)
    wakes(frame, recent, scale, geom, sl)
    for ship in frame["ships"]:
        if ship:
            sailor(ship, frame["tick"], scale, bpy, chars_voxel, voxel_models, sl)
    teams=replay.get("teams")
    previous=recent[-2] if len(recent)>=2 else frame
    earlier={(g["owner"],g["id"]):g for g in previous.get("aircraft",())}
    wings=[]
    for g in frame.get("aircraft",()):
        last=earlier.get((g["owner"],g["id"]),g)
        turn=((g["heading"]-last["heading"]+180)%360-180)*hz/max(1,frame["tick"]-previous["tick"])
        wings.append(wing_pose(g,frame["tick"]/hz,turn))
    display=dict(frame,aircraft=wings)
    air_wings(display,recent,scale,hz,bpy,chars_voxel,voxel_models,geom,sl,teams)
    ammunition(frame,scale,geom,sl,teams,args.view)
    if teams:
        fleet_effects(frame,recent,scale,geom,sl)
    cam = sl.add_camera(target, yaw_deg=yaw, pitch_deg=pitch, dist=max(25, width*1.3))
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = width
    health_overlays(display,scale,cam,width,voxel_models.AIR_FORMATION,bpy,sl)
    if teams:
        fleet_hud(replay,frame,cam,width,bpy,sl)
        if args.camera in ("map","duel") and frame.get("points"):
            ink=sl.mat_emit_alpha("Capture point labels","#284F58",use_vcol=False)
            for p in frame["points"]:
                data=bpy.data.curves.new("Capture point name","FONT")
                data.body=chr(65+p["id"])
                data.align_x=data.align_y="CENTER"
                data.size=p["radius"]/KM*.65
                marker=bpy.data.objects.new(data.body,data)
                bpy.context.scene.collection.objects.link(marker)
                marker.location=(p["x"]/KM,p["y"]/KM,.1)
                marker.data.materials.append(ink)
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
