"""Export the original battle renderer's static scenes, with portable glTF materials.

blender -b --factory-startup -P boomerang-team/export_battle_scenes.py -- [map IDs]
"""
import json
import math
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

TEAM = Path(__file__).resolve().parent
OUT = TEAM / "web-play/public/battle-scenes"
sys.path[:0] = [str(TEAM.parent / "battle/renderer/src"), str(TEAM)]
from import_battle_maps import MAPS, Projection
from scene import Battle
import builders
import mats
import army
import scene_lib
from geom import MeshBuilder


def select_objects(objects):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objects:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def build_static_scene(source):
    """Keep in-field trees individually addressable for camera occlusion."""
    raw = json.loads(source.read_text(encoding="utf-8"))
    x0, z0, x1, z1 = raw["bounds"]
    trees = []
    original_tree = builders.tree

    def draw_tree(batch, x, z, *args, **kwargs):
        if x0 <= x <= x1 and z0 <= z <= z1:
            batch = MeshBuilder()
            trees.append(batch)
        original_tree(batch, x, z, *args, **kwargs)

    builders.tree = draw_tree
    try:
        battle = Battle(raw, samples=1, tide_t=0)
    finally:
        builders.tree = original_tree
    for i, batch in enumerate(trees):
        batch.build(f"tree_{i:03}", mats.all_mats(battle.L), battle.coll)
    battle.place_props(skip=[i for i, p in enumerate(battle.mp.get("props", [])) if p["type"] == "snowball"])
    battle.finish_decor()
    return battle


def material(name, color=None, image=None, vertex_colors=False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    surface = nodes.get("Principled BSDF")
    surface.inputs["Roughness"].default_value = 0.9
    if image:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        mat.node_tree.links.new(tex.outputs["Color"], surface.inputs["Base Color"])
    elif vertex_colors:
        vertex = nodes.new("ShaderNodeVertexColor")
        vertex.layer_name = "col"
        mat.node_tree.links.new(vertex.outputs["Color"], surface.inputs["Base Color"])
    elif color:
        surface.inputs["Base Color"].default_value = color
    return mat


def bake_albedo(objects, size, bake_size, path):
    select_objects(objects)
    atlas = bpy.data.images.new(path.stem, width=bake_size, height=bake_size, alpha=False)
    for mat in {mat for ob in objects for mat in ob.data.materials}:
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = atlas
        mat.node_tree.nodes.active = node
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.render.bake.margin = 3
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    if bake_size != size:
        atlas.scale(size, size)
    atlas.file_format = "JPEG"
    atlas.filepath_raw = str(path)
    atlas.save()
    # Reload the sRGB file so the GLB can embed the existing compressed image.
    tex = bpy.data.images.load(atlas.filepath_raw, check_existing=False)
    tex.pack()
    return tex


def repeat_quay_paving(faces, source, temp):
    # The source shader repeats every 0.5m across and every two 1/3m rows.
    # One 12m square holds whole courses and supplies the same texel density to
    # the island, both quays and the surrounding city all the way to the horizon.
    period = 12
    mesh = bpy.data.meshes.new("Paving sample")
    mesh.from_pydata([(0, 0, 0), (period, 0, 0), (period, period, 0), (0, period, 0)], [], [(0, 1, 2, 3)])
    mesh.materials.append(source)
    uv = mesh.uv_layers.new().data
    for loop in mesh.loops:
        vertex = mesh.vertices[loop.vertex_index].co
        uv[loop.index].uv = (vertex.x / period, vertex.y / period)
    plane = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.scene.collection.objects.link(plane)
    tile = bake_albedo([plane], 1024, 2048, temp / "paving.jpg")
    bpy.data.objects.remove(plane, do_unlink=True)
    bpy.data.meshes.remove(mesh)
    paved = material("Quay cobbles", image=tile)
    for ob, indices in faces.items():
        mesh = ob.data
        slot = len(mesh.materials)
        mesh.materials.append(paved)
        uv = mesh.uv_layers.active.data
        for idx in indices:
            face = mesh.polygons[idx]
            face.material_index = slot
            for i in face.loop_indices:
                pos = ob.matrix_world @ mesh.vertices[mesh.loops[i].vertex_index].co
                uv[i].uv = (pos.x / period, pos.y / period)


def bake_terrain(objects, size, temp, battle):
    """Bake the actual world-space cliff, path, shore, ice and ground shaders."""
    select_objects(objects)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(65), island_margin=.0025)
    bpy.ops.object.mode_set(mode="OBJECT")
    paving_faces = {}
    if battle.L["name"] == "oldtown":
        source = mats.all_mats(battle.L)[4]
        for ob in objects:
            indices = [p.index for p in ob.data.polygons
                       if ob.data.materials[p.material_index] == source and p.normal.z > .9]
            if indices:
                paving_faces[ob] = indices
    tex = bake_albedo(objects, size, size, temp / "terrain.jpg")
    tex.name = "Terrain albedo"
    painted = material("Terrain", image=tex)
    wet = painted.copy()
    wet.name = "Ice and water"
    wet.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = .27
    for ob in objects:
        for i, mat in enumerate(ob.data.materials):
            ob.data.materials[i] = wet if mat.name.startswith(("M_ice", "M_water")) else painted
        # Collapse unused material slots into one draw call per surface.
        used = np.empty(len(ob.data.polygons), dtype=np.int32)
        ob.data.polygons.foreach_get("material_index", used)
        is_wet = np.isin(used, [i for i, m in enumerate(ob.data.materials) if m == wet])
        ob.data.materials.clear()
        ob.data.materials.append(painted)
        if np.any(is_wet):
            ob.data.materials.append(wet)
            ob.data.polygons.foreach_set("material_index", is_wet.astype(np.int32))
        for attribute in list(ob.data.color_attributes):
            ob.data.color_attributes.remove(attribute)
    if paving_faces:
        repeat_quay_paving(paving_faces, source, temp)


def prepare_materials(battle, temp):
    atlas_objects = []
    vertex = material("Voxel colors", vertex_colors=True)
    outline = material("Voxel outline", color=(.022, .014, .026, 1))
    outline.use_backface_culling = True
    lamp = material("Lantern", color=(1, .66, .15, 1))
    lamp_bsdf = lamp.node_tree.nodes["Principled BSDF"]
    lamp_bsdf.inputs["Emission Color"].default_value = (1, .66, .15, 1)
    lamp_bsdf.inputs["Emission Strength"].default_value = 1
    used_meshes = set()
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH" or ob.data in used_meshes:
            continue
        used_meshes.add(ob.data)
        polys = ob.data.polygons
        indices = np.empty(len(polys), dtype=np.int32)
        polys.foreach_get("material_index", indices)
        names = {ob.data.materials[i].name.split(".")[0] for i in np.unique(indices)}
        if names == {"M_tvcol"}:
            ob.data.materials.clear()
            ob.data.materials.append(vertex)
        elif names <= {"M_unit", "M_unit_outline"}:
            # The original flag shader multiplies team-colored voxels by the
            # per-object team color. Store that result directly for glTF readers.
            col = ob.data.color_attributes["col"]
            rgba = np.empty(len(col.data) * 4, dtype=np.float32)
            col.data.foreach_get("color", rgba)
            kinds = np.empty(len(col.data), dtype=np.float32)
            ob.data.attributes["kind"].data.foreach_get("value", kinds)
            rgba.reshape(-1, 4)[kinds == 1, :3] *= np.array(ob.color[:3])
            col.data.foreach_set("color", rgba)
            ob.data.materials[0] = vertex
            ob.data.materials[1] = outline
        elif names == {"M_lamp"}:
            ob.data.materials[0] = lamp
        else:
            atlas_objects.append(ob)
    if atlas_objects:
        bake_terrain(atlas_objects, 2048, temp, battle)


def write_metadata(battle, projection, dest):
    ground = []
    for p in battle.mp["prims"]:
        mat = p["mat"]
        if "tree" in mat or mat in {"edge", "rock_wall", "city_wall", "stone_wall", "wall", "house", "bell_tower", "reef"}:
            continue
        fields = {
            "box": ("c", "h", "yaw"),
            "ramp": ("from", "to", "width", "h0", "h1"),
            "mound": ("c", "r0", "r1", "y0", "y1"),
            "cyl": ("c", "r", "y0", "y1"),
        }[p["type"]]
        ground.append({k: p[k] for k in ("type", "mat", *fields)})
    data = dict(bounds=battle.mp["bounds"], rotate=projection.rotate, scale=projection.scale,
                width=projection.nx / 2, height=projection.ny / 2,
                ground=ground, sky=battle.L["sky"], sun=battle.L["sun"], ambient=battle.L["ambient"],
                amb_strength=battle.L["amb_strength"])
    dest.write_bytes((json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))


def export(entry):
    source, key, _, rotate, _ = entry
    original = TEAM.parent / "battle/workspace" / (source + ".json")
    battle = build_static_scene(original)
    with tempfile.TemporaryDirectory(prefix="battle-scene-") as temp:
        prepare_materials(battle, Path(temp))
        write_glb(key)
    write_metadata(battle, Projection(battle.mp["bounds"], rotate), OUT / (key + ".json"))


def write_glb(key):
    objects = [ob for ob in bpy.context.scene.objects if ob.type in {"MESH", "EMPTY"} and not ob.hide_render]
    select_objects(objects)
    path = OUT / (key + ".glb")
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True,
                              export_cameras=False, export_lights=False, export_animations=False,
                              export_yup=True, export_image_format="JPEG", export_jpeg_quality=86)
    print(f"Exported {key}: {path.stat().st_size:,} bytes", flush=True)


def export_snowball():
    scene_lib.clear_scene()
    scene_lib._MATS.clear()
    army.KIT = None
    ball = army.Unit("snowball", None, bpy.context.scene.collection, "snowball", ring=False)
    ball.place(0, 0, 0)
    prepare_materials(None, None)
    write_glb("snowball")


if __name__ == "__main__":
    ids = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if unknown := set(ids) - {entry[1] for entry in MAPS} - {"snowball"}:
        raise SystemExit(f"Unknown map IDs: {sorted(unknown)}")
    OUT.mkdir(parents=True, exist_ok=True)
    for entry in MAPS:
        if not ids or entry[1] in ids:
            export(entry)
    if not ids or "snowball" in ids:
        export_snowball()
