"""把原版战场的 GLB 放进团战场地，在原材质上显示裁判的塌陷波次。"""
import math

import bpy
from mathutils import Matrix, Quaternion, Vector

import scene_lib as SL


def collapse_material(rp, materials):
    # 红通道存波号+1；零表示场外布景或永不塌。每个像素正对一个裁判格。
    image = bpy.data.images.new("battle_waves", width=rp.W, height=rp.H, float_buffer=True)
    image.colorspace_settings.name = 'Non-Color'
    image.pixels.foreach_set([v for row in rp.wave for w in row for v in ((w + 1)/255, 0, 0, 1)])
    image.update()
    tree = bpy.data.node_groups.new("battle_collapse", 'ShaderNodeTree')
    tree.interface.new_socket(name="Terrain", in_out='INPUT', socket_type='NodeSocketShader')
    tree.interface.new_socket(name="Surface", in_out='OUTPUT', socket_type='NodeSocketShader')
    nodes, link = tree.nodes, tree.links.new
    world = nodes.new('ShaderNodeNewGeometry')
    uv = nodes.new('ShaderNodeVectorMath')
    uv.operation = 'MULTIPLY'
    uv.inputs[1].default_value = (1/rp.Wm, -1/rp.Hm, 0)
    link(world.outputs['Position'], uv.inputs[0])
    texture = nodes.new('ShaderNodeTexImage')
    texture.image, texture.interpolation, texture.extension = image, 'Closest', 'CLIP'
    link(uv.outputs[0], texture.inputs['Vector'])
    channel = nodes.new('ShaderNodeSeparateColor')
    link(texture.outputs['Color'], channel.inputs[0])
    scaled = nodes.new('ShaderNodeMath')
    scaled.operation = 'MULTIPLY'
    link(channel.outputs[0], scaled.inputs[0])
    scaled.inputs[1].default_value = 255.0
    def compare(operation, value):
        node = nodes.new('ShaderNodeMath')
        node.operation = operation
        link(scaled.outputs[0], node.inputs[0])
        node.inputs[1].default_value = value
        return node

    # 使用中心相差半个编号的严格比较，防止颜色精度影响裁判边界。
    active = compare('GREATER_THAN', 0.5)
    fallen = compare('LESS_THAN', 0.5)
    warning = compare('COMPARE', -1)
    warning.inputs[2].default_value = 0.25
    mask = nodes.new('ShaderNodeMath')
    mask.operation = 'MULTIPLY'
    link(active.outputs[0], mask.inputs[0])
    link(fallen.outputs[0], mask.inputs[1])
    warm = nodes.new('ShaderNodeEmission')
    warm.inputs[0].default_value = SL.hexc("#F5B967")
    strength = nodes.new('ShaderNodeMath')
    strength.operation = 'MULTIPLY'
    link(warning.outputs[0], strength.inputs[0])
    strength.inputs[1].default_value = 0.18
    tint = nodes.new('ShaderNodeMixShader')
    link(strength.outputs[0], tint.inputs[0])
    link(nodes.new('NodeGroupInput').outputs[0], tint.inputs[1])
    link(warm.outputs[0], tint.inputs[2])
    final = nodes.new('ShaderNodeMixShader')
    link(mask.outputs[0], final.inputs[0])
    link(tint.outputs[0], final.inputs[1])
    link(nodes.new('ShaderNodeBsdfTransparent').outputs[0], final.inputs[2])
    link(final.outputs[0], nodes.new('NodeGroupOutput').inputs[0])
    for mat in materials:
        nt = mat.node_tree
        out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
        if out is None or not out.inputs['Surface'].is_linked:
            continue
        surface = out.inputs['Surface'].links[0].from_socket
        group = nt.nodes.new('ShaderNodeGroup')
        group.node_tree = tree
        nt.links.new(surface, group.inputs[0])
        nt.links.new(group.outputs[0], out.inputs['Surface'])
    return fallen.inputs[1], warning.inputs[1]


def build(env, rp):
    model = rp.battlefield
    if not model.glb.is_file():
        raise FileNotFoundError(f"缺少纸上谈兵场景模型 {model.glb}")
    previous = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(model.glb))
    objects = set(bpy.data.objects) - previous
    cx, cz = model.center
    placement = (Matrix.Translation((rp.Wm/2, -rp.Hm/2, 0)) @ Matrix.Rotation(model.angle, 4, 'Z')
                 @ Matrix.Scale(model.scale, 4) @ Matrix.Translation((-cx, -cz, 0)))
    materials = set()
    for ob in objects:
        if ob.parent is None:
            ob.matrix_world = placement @ ob.matrix_world
        if ob.type == 'MESH':
            materials.update(mat for mat in ob.data.materials if mat and mat.node_tree)
    env.battle_waves = collapse_material(rp, materials)
    data = model.data
    SL.PAL['sky'], SL.PAL['sky_deep'] = data['sky']
    SL.setup_world(SL.hexc(data['ambient']), strength=data['amb_strength'])
    sun = data['sun']
    SL.add_sun(sun['az'] + math.degrees(model.angle), sun['el'], sun['energy'], sun['color'], 4)
    return env


def collapse(env, rp, gt):
    fallen = sum(s <= min(gt, rp.T) for s in rp.wave_steps)
    warn = rp.cfg.get('COL_WARN', 30)
    upcoming = [i+1 for i, s in enumerate(rp.wave_steps) if gt < s <= gt+warn and gt <= rp.T]
    env.battle_waves[0].default_value = fallen + 0.5
    env.battle_waves[1].default_value = upcoming[0] if upcoming else -1


def align_foot_marks(rig, rp):
    def slope(center, before, after):
        # 排除垂直断面，在崖沿可用另一侧的坡度。
        derivatives = [delta / 0.06 for delta in (center - before, after - center) if abs(delta) <= 0.12]
        return sum(derivatives) / len(derivatives) if derivatives else 0.0

    for ob in (rig.ring, rig.blob, getattr(rig, "blob2", None)):
        if ob is None or ob.hide_render:
            continue
        x, y = ob.location.x, -ob.location.y
        z = rp.ground_z(x, y)
        sx = slope(z, rp.ground_z(x - 0.06, y), rp.ground_z(x + 0.06, y))
        sy = slope(z, rp.ground_z(x, y - 0.06), rp.ground_z(x, y + 0.06))
        up = Vector((0, 0, 1))
        tilt = up.rotation_difference(Vector((-sx, sy, 1)).normalized())
        yaw = ob.rotation_euler.z if ob == rig.ring else 0.0
        ob.rotation_euler = (tilt @ Quaternion(up, yaw)).to_euler()
        ob.location.z = z + (0.016 if ob == rig.ring else 0.012)
