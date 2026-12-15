"""Run inside Blender after build-natural3.py to author the editable pose-driven material."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "hand-solver"))
from rig import WORKSHOP, read_glb

ROOT = WORKSHOP / "blender-v8"


def add_driver(shape, bone, axis, limits):
    # The imported rest rotations live in the bind matrices. Pose quaternions are local deltas.
    bone["flex_degrees"] = 0.0
    driver = bone.driver_add('["flex_degrees"]').driver
    for index in range(4):
        var = driver.variables.new()
        var.name = f"q{index}"
        var.type = "SINGLE_PROP"
        var.targets[0].id = bone.id_data
        var.targets[0].data_path = (
            bone.path_from_id("rotation_quaternion") + f"[{index}]"
        )
    dot = "+".join(f"q{i + 1}*({v:.10g})" for i, v in enumerate(axis))
    driver.expression = f"2*atan2(({dot})*(1 if q0>=0 else -1),abs(q0))*180/pi"
    driver = shape.driver_add("value").driver
    var = driver.variables.new()
    var.name = "angle"
    var.type = "SINGLE_PROP"
    var.targets[0].id = bone.id_data
    var.targets[0].data_path = bone.path_from_id() + '["flex_degrees"]'
    low, high = limits
    t = f"min(1,max(0,(angle-{low})/{high - low}))"
    driver.expression = f"({t})*({t})*(3-2*({t}))"


def image_node(tree, filename, location):
    node = tree.nodes.new("ShaderNodeTexImage")
    node.location = location
    node.image = bpy.data.images.load(str(ROOT / filename))
    node.image.colorspace_settings.name = "Non-Color"
    node.image.pack()
    return node


def material_drivers(mesh, spec):
    tree = mesh.data.materials[0].node_tree
    create = tree.nodes.new
    connect = tree.links.new
    normal = next(node for node in tree.nodes if node.type == "NORMAL_MAP")
    neutral = normal.inputs["Color"].links[0].from_socket
    flex = image_node(tree, spec["wrinkle"]["flexedNormal"], (-420, -700))
    mix = create("ShaderNodeMixRGB")
    mix.label = "Relaxed skin to stretched skin"
    mix.location = (-150, -460)
    connect(neutral, mix.inputs[1])
    connect(flex.outputs["Color"], mix.inputs[2])
    connect(mix.outputs[0], normal.inputs["Color"])

    total = None
    channels = []
    for group, filename in enumerate(spec["wrinkle"]["maskTextures"]):
        y = -group * 520
        mask = image_node(tree, filename, (-1600, y))
        angles = create("ShaderNodeCombineXYZ")
        angles.location = (-1600, y - 330)
        dot = create("ShaderNodeVectorMath")
        dot.operation = "DOT_PRODUCT"
        dot.location = (-1300, y)
        for channel, target in enumerate(spec["targets"][group * 3 : group * 3 + 3]):
            socket = angles.inputs[channel]
            driver = socket.driver_add("default_value").driver
            var = driver.variables.new()
            var.name = "weight"
            var.type = "SINGLE_PROP"
            var.targets[0].id_type = "KEY"
            var.targets[0].id = mesh.data.shape_keys
            var.targets[0].data_path = mesh.data.shape_keys.key_blocks[
                target["name"]
            ].path_from_id("value")
            driver.expression = "weight"
            channels.append(socket)
        connect(angles.outputs[0], dot.inputs[0])
        connect(mask.outputs["Color"], dot.inputs[1])
        if total is None:
            total = dot.outputs["Value"]
        else:
            add = create("ShaderNodeMath")
            add.operation = "ADD"
            add.location = (-1120 + 90 * group, y + 240)
            connect(total, add.inputs[0])
            connect(dot.outputs["Value"], add.inputs[1])
            total = add.outputs[0]
    clamp = create("ShaderNodeClamp")
    clamp.location = (-550, -350)
    connect(total, clamp.inputs[0])
    connect(clamp.outputs[0], mix.inputs[0])
    return channels


def main():
    src = ROOT / "hands-natural3.glb"
    manifest = json.loads((ROOT / "hands-natural3.rig.json").read_text())
    doc, access = read_glb(src)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src))
    change_basis = Matrix.Rotation(math.pi / 2, 3, "X")
    for skin in doc["skins"]:
        names = [doc["nodes"][index]["name"] for index in skin["joints"]]
        side = names[0].split("_")[1]
        spec = manifest["surfaceCorrectives"]["hands"][side]
        mesh = bpy.data.objects[spec["meshName"]]
        arm = mesh.find_armature()
        channels = material_drivers(mesh, spec)
        inverse_bind = (
            access(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        )
        bind = dict(zip(names, np.linalg.inv(inverse_bind)))
        tests = []
        for target, socket in zip(spec["targets"], channels, strict=True):
            bone = arm.pose.bones[target["jointName"]]
            world_axis = (
                change_basis
                @ Matrix(bind[bone.name]).to_3x3()
                @ Vector(target["axisLocal"])
            )
            axis = (
                (arm.matrix_world @ bone.bone.matrix_local).to_3x3().inverted()
                @ world_axis
            ).normalized()
            key = mesh.data.shape_keys.key_blocks[target["name"]]
            limits = target["angleRangeDeg"]
            add_driver(key, bone, axis, limits)
            tests.append((bone, axis, limits, key, socket))

        for bone, axis, (low, high), shape, socket in tests:
            rest = bone.rotation_quaternion.copy()
            for angle, expected in [(low, 0), ((low + high) / 2, 0.5), (high, 1)]:
                bone.rotation_quaternion = Quaternion(axis, math.radians(angle))
                bpy.context.view_layer.update()
                assert abs(shape.value - expected) < 0.001, (
                    bone.name,
                    angle,
                    shape.value,
                )
                assert abs(socket.default_value - expected) < 0.001, (
                    bone.name,
                    angle,
                    socket.default_value,
                )
                assert all(
                    other.value < 0.001 for *_, other, _ in tests if other != shape
                )
            bone.rotation_quaternion = rest
            bpy.context.view_layer.update()
        print(f"{side}: verified {len(tests)} bone, shape and shader channels")

    bpy.ops.object.select_all(action="DESELECT")
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.overlay.show_overlays = False
                view.shading.type = "MATERIAL"
                view.region_3d.view_perspective = "ORTHO"
                view.region_3d.view_rotation = Quaternion((1, 0, 0), math.radians(18))
                view.region_3d.view_location = (0, 0.072, 0)
                view.region_3d.view_distance = 0.42
                view.clip_start = 0.001
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(
        filepath=str(ROOT / "hands-natural3.blend"), compress=True
    )


if __name__ == "__main__":
    main()
