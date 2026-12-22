"""
KEYTYR Level-2 Cinematic Render Engine (Blender 5.2+ Cycles GPU / RTX OptiX)
Renders photorealistic piano + Natural6 hands from any KEYTYR .motion.json take
with true Random-Walk Subsurface Scattering, raytraced ebony lacquer reflections,
soft area-light inter-finger shadows, physical f/2.8 Depth of Field, and AgX filmic tone mapping.

Usage (still frame):
  blender --background --factory-startup --python render_cycles_cinematic.py -- \
      --motion path/to/take.motion.json --output out.png --time 25.0 \
      --camera pianistPov --width 1920 --height 1080 --samples 96

Usage (clip / MP4):
  blender --background --factory-startup --python render_cycles_cinematic.py -- \
      --motion path/to/take.motion.json --output out.mp4 --start 24.0 --end 28.0 \
      --fps 30 --camera pianistPov --width 1920 --height 1080 --samples 48
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector


ROOT = Path(__file__).resolve().parent.parent
LAYOUT_PATH = ROOT / "hand-workshop" / "keyboard-layout-v2.json"
DEFAULT_GLB = ROOT / "hand-workshop" / "blender-v8" / "hands-natural6.glb"
C_GLTF_TO_BL = Matrix.Rotation(math.pi / 2.0, 3, "X")


def gltf_to_bl(v):
    return Vector((float(v[0]), -float(v[2]), float(v[1])))


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(description="KEYTYR Blender Cycles GPU Cinematic Renderer")
    ap.add_argument("--motion", required=True, help="Path to .motion.json")
    ap.add_argument("--output", required=True, help="Output .png (still) or .mp4 (video)")
    ap.add_argument("--glb", default=str(DEFAULT_GLB), help="Path to hands-natural6.glb")
    ap.add_argument("--layout", default=str(LAYOUT_PATH), help="Path to keyboard-layout-v2.json")
    ap.add_argument("--time", type=float, default=None, help="Single timestamp in seconds (still PNG)")
    ap.add_argument("--start", type=float, default=None, help="Clip start time in seconds")
    ap.add_argument("--end", type=float, default=None, help="Clip end time in seconds")
    ap.add_argument("--fps", type=int, default=24, help="Frames per second for video clip")
    ap.add_argument("--width", type=int, default=1920, help="Output width in px")
    ap.add_argument("--height", type=int, default=1080, help="Output height in px")
    ap.add_argument("--engine", choices=["eevee", "cycles"], default="cycles", help="Render engine: eevee (fast ~1.5s/f) or cycles (path traced)")
    ap.add_argument("--samples", type=int, default=None, help="Samples per pixel (default: 16 for eevee, 96 still / 20 video for cycles)")
    ap.add_argument("--audio", default=None, help="Optional WAV/audio file path to mux into output MP4")
    ap.add_argument("--camera", default="pianistPov", choices=["pianistPov", "concert45", "grand", "closeup", "custom"])
    ap.add_argument("--cam-json", default=None, help="Optional JSON string with exact Studio camera state {target,distance,yaw,pitch,fov,roll}")
    ap.add_argument("--mood", default="concert-noir", choices=["concert-noir", "recital", "warm-recital", "studio-clean"])
    ap.add_argument("--dof", type=float, default=2.8, help="Camera f-stop (0 disables DoF)")
    ap.add_argument("--fov", type=float, default=56.0, help="Vertical FOV for pianistPov")
    ap.add_argument("--pov-motion", type=float, default=1.0, help="Pianist POV head motion scale")
    ap.add_argument("--glow-keys", action="store_true", default=True, help="Subtle warm/cool emissive glow on pressed keys")
    ap.add_argument("--no-glow-keys", action="store_false", dest="glow_keys")
    ap.add_argument("--piano", choices=["minimal","frame","grand"], default="grand")
    ap.add_argument("--closed-lid", action="store_true")
    ap.add_argument("--save-blend", default=None, help="Optional path to save .blend project file")
    return ap.parse_args(argv)


def configure_cycles_gpu(scene, width, height, samples, engine="cycles", is_video=False):
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 0 if is_video else 15
    scene.render.use_persistent_data = True

    if engine == "eevee":
        eevee_ids = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
        eevee_id = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in eevee_ids else "BLENDER_EEVEE"
        scene.render.engine = eevee_id
        try:
            scene.eevee.taa_render_samples = max(4, int(samples))
            scene.eevee.use_raytracing = True
            scene.eevee.use_shadows = True
            scene.eevee.ray_tracing_options.resolution_scale = "2" if is_video else "1"
        except Exception:
            pass
        chosen_backend = "EEVEE_RT"
    else:
        scene.render.engine = "CYCLES"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        chosen_backend = "CPU"
        for backend in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                gpu_devs = [d for d in prefs.devices if d.type == backend]
                if gpu_devs:
                    for d in prefs.devices:
                        d.use = (d.type == backend)
                    chosen_backend = backend
                    break
            except Exception:
                continue

        scene.cycles.device = "GPU" if chosen_backend != "CPU" else "CPU"
        scene.cycles.samples = samples
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.035 if is_video else 0.015
        scene.cycles.use_denoising = True
        if chosen_backend == "OPTIX":
            try:
                scene.cycles.denoiser = "OPTIX"
            except Exception:
                scene.cycles.denoiser = "OPENIMAGEDENOISE"
        else:
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
        scene.cycles.max_bounces = 3 if is_video else 8
        scene.cycles.diffuse_bounces = 2 if is_video else 4
        scene.cycles.glossy_bounces = 2 if is_video else 4
        scene.cycles.transmission_bounces = 0 if is_video else 4
        scene.cycles.transparent_max_bounces = 2 if is_video else 6
        scene.cycles.sample_clamp_indirect = 8.0

    # AgX Filmic color management (Blender 5.2 cinema curve)
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - High Contrast"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
        scene.view_settings.look = "High Contrast"
    scene.view_settings.exposure = -0.35
    print(f"[CINEMA] Engine={engine} Backend={chosen_backend} Res={width}x{height} Samples={samples} Video={is_video}", flush=True)
    return chosen_backend


def set_input(node, names, value):
    for nm in (names if isinstance(names, (list, tuple)) else [names]):
        if nm in node.inputs:
            node.inputs[nm].default_value = value
            return True
    return False


def make_ebony_lacquer_mat(name="Piano_Ebony_Lacquer", roughness=0.038, coat_rough=0.016):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.005, 0.006, 0.009, 1.0))
    set_input(bsdf, "Metallic", 0.02)
    set_input(bsdf, "Roughness", roughness)
    set_input(bsdf, "IOR", 1.56)
    set_input(bsdf, "Specular IOR Level", 0.62)
    set_input(bsdf, "Coat Weight", 1.0)
    set_input(bsdf, "Coat Roughness", coat_rough)
    set_input(bsdf, "Coat IOR", 1.58)
    return mat


def make_ivory_key_mat():
    mat = bpy.data.materials.new("Piano_Ivory_White")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.86, 0.84, 0.79, 1.0))
    set_input(bsdf, "Roughness", 0.14)
    set_input(bsdf, "IOR", 1.54)
    set_input(bsdf, "Specular IOR Level", 0.56)
    set_input(bsdf, "Coat Weight", 0.88)
    set_input(bsdf, "Coat Roughness", 0.055)
    # Subtle organic ivory sheen variation
    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 90.0
    noise.inputs["Detail"].default_value = 4.0
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.2
    mr.inputs["From Max"].default_value = 0.8
    mr.inputs["To Min"].default_value = 0.11
    mr.inputs["To Max"].default_value = 0.17
    nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
    return mat


def make_ebony_key_mat():
    mat = bpy.data.materials.new("Piano_Ebony_Black")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.012, 0.011, 0.014, 1.0))
    set_input(bsdf, "Roughness", 0.17)
    set_input(bsdf, "IOR", 1.54)
    set_input(bsdf, "Specular IOR Level", 0.52)
    set_input(bsdf, "Coat Weight", 0.65)
    set_input(bsdf, "Coat Roughness", 0.085)
    # Subtle fine ebony wood-grain bump along key depth
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (180.0, 22.0, 180.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 4.0
    noise.inputs["Detail"].default_value = 6.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.00018
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_felt_mat():
    mat = bpy.data.materials.new("Piano_Crimson_Felt")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.34, 0.035, 0.075, 1.0))
    set_input(bsdf, "Roughness", 0.96)
    set_input(bsdf, "Sheen Weight", 0.90)
    set_input(bsdf, "Sheen Roughness", 0.65)
    set_input(bsdf, "Sheen Tint", (0.95, 0.35, 0.42, 1.0))
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 650.0
    noise.inputs["Detail"].default_value = 8.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.00025
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_brass_mat():
    mat = bpy.data.materials.new("Piano_Brass_Trim")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.78, 0.58, 0.24, 1.0))
    set_input(bsdf, "Metallic", 0.96)
    set_input(bsdf, "Roughness", 0.18)
    return mat


def make_lit_key_mat(name, color_rgb, base_white=True):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if base_white:
        set_input(bsdf, "Base Color", (0.92, 0.92, 0.90, 1.0))
    else:
        set_input(bsdf, "Base Color", (0.04, 0.04, 0.05, 1.0))
    set_input(bsdf, "Roughness", 0.14)
    set_input(bsdf, "Coat Weight", 0.90)
    set_input(bsdf, "Coat Roughness", 0.05)
    set_input(bsdf, "Emission Color", (*color_rgb, 1.0))
    set_input(bsdf, "Emission Strength", 0.55 if base_white else 0.45)
    return mat


def upgrade_natural6_skin_material(mat):
    """Upgrade Natural6 glTF skin Principled BSDF to Cycles Random-Walk Subsurface Scattering + skin micro-pore detail."""
    if not mat or not mat.use_nodes:
        return
    nt = mat.node_tree
    bsdf = None
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            bsdf = n
            break
    if not bsdf:
        return

    # Rest-space attribute follows skinning; the cut end also fades out of reflections.
    fade = nt.nodes.new("ShaderNodeAttribute")
    fade.attribute_name = "concert_fade"
    mask = nt.nodes.new("ShaderNodeMapRange")
    mask.interpolation_type = "SMOOTHSTEP"
    mask.inputs["From Min"].default_value = .31
    mask.inputs["From Max"].default_value = .93
    mask.inputs["To Min"].default_value = 1.
    mask.inputs["To Max"].default_value = 0.
    nt.links.new(fade.outputs["Fac"], mask.inputs["Value"])
    nt.links.new(mask.outputs["Result"], bsdf.inputs["Alpha"])
    # True physical Cycles Random-Walk Subsurface Scattering
    try:
        bsdf.subsurface_method = "RANDOM_WALK"
    except Exception:
        pass
    set_input(bsdf, ["Subsurface Weight", "Subsurface"], 0.34)
    set_input(bsdf, "Subsurface Scale", 0.0085)
    set_input(bsdf, "Subsurface Radius", (1.0, 0.28, 0.13))
    set_input(bsdf, "Subsurface Anisotropy", 0.25)
    set_input(bsdf, "IOR", 1.42)
    set_input(bsdf, "Specular IOR Level", 0.52)
    # Keep skin roughness map if linked; otherwise set realistic skin roughness + micro-pore bump
    if not bsdf.inputs["Roughness"].is_linked:
        set_input(bsdf, "Roughness", 0.42)
    set_input(bsdf, "Coat Weight", 0.14)
    set_input(bsdf, "Coat Roughness", 0.28)
    set_input(bsdf, "Sheen Weight", 0.16)
    set_input(bsdf, "Sheen Roughness", 0.55)
    set_input(bsdf, "Sheen Tint", (1.0, 0.86, 0.78, 1.0))

    # Add fine micro-pore skin bump chained onto existing normal map (if any)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 520.0
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.65
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.055
    bump.inputs["Distance"].default_value = 0.00014
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    norm_in = bsdf.inputs["Normal"]
    if norm_in.is_linked:
        prev_out = norm_in.links[0].from_socket
        nt.links.remove(norm_in.links[0])
        nt.links.new(prev_out, bump.inputs["Normal"])
    nt.links.new(bump.outputs["Normal"], norm_in)


def build_curved_grand_piano(layout, piano, closed_lid):
    """Build exact 88-key beveled piano + crimson felt + curved grand rim & glossy mirror-lacquer lid."""
    whites = [k for k in layout["keys"] if k["white"]]
    half_span = max(abs(k["restPositionM"][0]) + k["geometry"]["sizeM"][0] / 2.0 for k in whites)
    rear_z_gltf = min(k["restPositionM"][2] - k["geometry"]["sizeM"][2] / 2.0 for k in whites)
    front_z_gltf = max(k["restPositionM"][2] + k["geometry"]["sizeM"][2] / 2.0 for k in whites)
    inner = half_span + 0.0014
    outer = inner + 0.032
    felt_back_gltf = rear_z_gltf - 0.008
    nose_gltf = front_z_gltf + 0.010

    case_col = bpy.data.collections.new("Piano_Case")
    bpy.context.scene.collection.children.link(case_col)

    lacquer_mat = make_ebony_lacquer_mat("Piano_Ebony_Lacquer", roughness=0.065, coat_rough=0.032)
    lid_mat = make_ebony_lacquer_mat("Piano_Gloss_Lid", roughness=0.055, coat_rough=0.028)
    fallboard_mat = make_ebony_lacquer_mat("Piano_Mirror_Fallboard", roughness=0.018, coat_rough=0.008)
    felt_mat = make_felt_mat()
    brass_mat = make_brass_mat()
    ivory_mat = make_ivory_key_mat()
    ebony_mat = make_ebony_key_mat()
    lit_left_w = make_lit_key_mat("Key_Lit_L_White", (0.28, 0.72, 1.0), True)
    lit_right_w = make_lit_key_mat("Key_Lit_R_White", (1.0, 0.68, 0.25), True)
    lit_left_b = make_lit_key_mat("Key_Lit_L_Black", (0.28, 0.72, 1.0), False)
    lit_right_b = make_lit_key_mat("Key_Lit_R_Black", (1.0, 0.68, 0.25), False)

    def add_box(name, size_bl, center_bl, mat, bevel_w=0.0018, segs=4):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=center_bl)
        obj = bpy.context.active_object
        obj.name = name
        obj.scale = size_bl
        bpy.ops.object.transform_apply(scale=True)
        if bevel_w > 0:
            bev = obj.modifiers.new("Bevel", "BEVEL")
            bev.width = bevel_w
            bev.segments = segs
            bev.limit_method = "ANGLE"
        bpy.ops.object.shade_smooth()
        obj.data.materials.append(mat)
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        case_col.objects.link(obj)
        return obj

    # Append only the static body. PreviewKeys must never double the animated keys.
    if piano != "minimal":
        groups = {"Frame"}
        if piano == "grand":
            groups.update(["Lid", "Grand", "Stand"])
            if not closed_lid:
                groups.add("Prop")
        with bpy.data.libraries.load(str(ROOT / "concert-grand.blend"), link=False) as (src, dst):
            dst.objects = [name for name in src.objects if name.split(" ")[0] in groups]
        for obj in dst.objects:
            case_col.objects.link(obj)
            if obj.name == "Lid" and closed_lid:
                obj.matrix_world = Matrix.Translation((0, 0, .157))
            if obj.type == "MESH" and obj.active_material and obj.active_material.name == "Ebony":
                obj.material_slots[0].material = lid_mat if obj.parent.name == "Lid" else lacquer_mat
    else:
        add_box("Piano_Keybed_Backer", (2 * inner, abs(rear_z_gltf-front_z_gltf), .007),
                (0, -(rear_z_gltf+front_z_gltf)/2, -.024), lacquer_mat)
    add_box("Piano_Crimson_Felt", (2 * inner, 0.0075, 0.010), (0.0, -(rear_z_gltf - 0.0038), 0.0055), felt_mat, 0.0008, 2)

    # Dark matte concert stage floor far underneath (no bright floor glare)
    bpy.ops.mesh.primitive_plane_add(size=100.0, location=(0.0, 0.4, -0.710 if piano == "grand" else -0.22))
    floor = bpy.context.active_object
    floor.name = "Stage_Floor"
    floor_mat = bpy.data.materials.new("Stage_Floor_Mat")
    floor_mat.use_nodes = True
    fbsdf = floor_mat.node_tree.nodes.get("Principled BSDF")
    set_input(fbsdf, "Base Color", (0.055, 0.066, 0.090, 1.0))
    set_input(fbsdf, "Roughness", 0.85)
    set_input(fbsdf, "Specular IOR Level", 0.15)
    floor.data.materials.append(floor_mat)

    # Build 88 individual physical keys pivoted at exact layout pivots
    key_pivots = {}
    key_objs = {}
    key_is_white = {}
    keys_col = bpy.data.collections.new("Piano_Keys")
    bpy.context.scene.collection.children.link(keys_col)

    for k in layout["keys"]:
        kid = k["id"]
        is_w = bool(k["white"])
        w, h, d = k["geometry"]["sizeM"]
        rp = k["restPositionM"]
        piv_loc = k["motion"]["pivotLocalM"]
        pivot_gltf = [rp[0] + piv_loc[0], rp[1] + piv_loc[1], rp[2] + piv_loc[2]]
        pivot_bl = gltf_to_bl(pivot_gltf)

        piv = bpy.data.objects.new(f"Pivot_{kid}", None)
        piv.location = pivot_bl
        keys_col.objects.link(piv)

        # Build key mesh around origin in Blender coords (w along X, d along Y, h along Z)
        if is_w:
            # Trace one continuous notched crown. Full rectangular keys intersect depressed sharps.
            points = k["geometry"]["verticesLocalM"]
            a,b,c,d0 = points[:4]
            outline = [c,d0,a]
            if len(points)>8:
                e,f,g,h0 = points[8:12]
                if abs(h0[0]-a[0])>1e-6: outline.append(h0)
                outline.extend([e,f])
                if abs(g[0]-b[0])>1e-6: outline.append(g)
            outline.append(b)
            n = len(outline)
            verts = [(pt[0],-pt[2],z) for z in (-h/2,h/2) for pt in outline]
            faces = [tuple(range(n)),tuple(reversed(range(n,2*n)))]
            for i in range(n):
                j = (i+1)%n
                faces.append((j,i,n+i,n+j))
            mesh = bpy.data.meshes.new(kid)
            mesh.from_pydata(verts,[],faces)
            mesh.update()
            kobj = bpy.data.objects.new(kid,mesh)
            bpy.context.scene.collection.objects.link(kobj)
            bev = kobj.modifiers.new("Bevel", "BEVEL")
            bev.width = 0.00055
            bev.segments = 3
            bev.limit_method = "ANGLE"
            bev.harden_normals = True
            kobj.modifiers.new("Crown normals","WEIGHTED_NORMAL")
            kobj.data.materials.append(ivory_mat)
        else:
            # Tapered rolled ebony black key
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.0))
            kobj = bpy.context.active_object
            kobj.scale = (w, d, h)
            bpy.ops.object.transform_apply(scale=True)
            # Slightly taper top face inward & slant front nose like a real Steinway ebony key
            for v in kobj.data.vertices:
                if v.co.z < 0:
                    v.co.z -= .011  # extend the ebony skirt inside the white-key notch
                if v.co.z > 0:
                    v.co.x *= 0.84
                    if v.co.y < 0:
                        v.co.y += 0.0024
            kobj.data.update()
            bev = kobj.modifiers.new("Bevel", "BEVEL")
            bev.width = 0.0014
            bev.segments = 6
            bev.limit_method = "ANGLE"
            bev.harden_normals = True
            kobj.modifiers.new("Crown normals","WEIGHTED_NORMAL")
            kobj.data.materials.append(ebony_mat)

        kobj.name = kid
        kobj.parent = piv
        # Offset key center relative to pivot: -piv_loc in glTF -> gltf_to_bl(-piv_loc)
        kobj.location = gltf_to_bl([-piv_loc[0], -piv_loc[1], -piv_loc[2]])
        for c in list(kobj.users_collection):
            c.objects.unlink(kobj)
        keys_col.objects.link(kobj)

        key_pivots[kid] = piv
        key_objs[kid] = kobj
        key_is_white[kid] = is_w

    mats = {
        "ivory": ivory_mat, "ebony": ebony_mat,
        "lit_lw": lit_left_w, "lit_rw": lit_right_w,
        "lit_lb": lit_left_b, "lit_rb": lit_right_b,
    }
    return key_pivots, key_objs, key_is_white, mats


def setup_cinema_lighting_and_world(scene, mood="concert-noir", grand=False):
    """True Cinema 4D / Concert Hall area-light rig + moody architectural World shader."""
    world = bpy.data.worlds.new("Concert_Hall_World")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.015, 0.011, 0.009, 1.0)
    ramp.color_ramp.elements[1].position = 0.55
    ramp.color_ramp.elements[1].color = (0.010, 0.016, 0.028, 1.0)
    e2 = ramp.color_ramp.elements.new(0.24)
    e2.color = (0.032, 0.024, 0.018, 1.0)

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = -0.4
    mr.inputs["From Max"].default_value = 0.85
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 0.14 if mood != "recital" else 0.08
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    def add_area(name, pos_gltf, look_gltf, energy, color, sx, sy, spread_deg=85, glossy_vis=True, shape="ELLIPSE"):
        ld = bpy.data.lights.new(name, type="AREA")
        ld.shape = shape
        ld.size = sx
        ld.size_y = sy
        ld.energy = energy
        ld.color = color
        ld.spread = math.radians(spread_deg)
        # Feathered radial gradient on area light emission so reflections roll off softly like cinema softboxes
        ld.use_nodes = True
        lnt = ld.node_tree
        em = lnt.nodes.get("Emission")
        if em:
            geom = lnt.nodes.new("ShaderNodeNewGeometry")
            grad = lnt.nodes.new("ShaderNodeTexGradient")
            grad.gradient_type = "QUADRATIC_SPHERE"
            mp = lnt.nodes.new("ShaderNodeMapping")
            mp.inputs["Location"].default_value = (-1.0, -1.0, 0.0)
            mp.inputs["Scale"].default_value = (2.0, 2.0, 1.0)
            lnt.links.new(geom.outputs["Parametric"], mp.inputs["Vector"])
            lnt.links.new(mp.outputs["Vector"], grad.inputs["Vector"])
            mul = lnt.nodes.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            mul.inputs[1].default_value = 1.0
            lnt.links.new(grad.outputs["Fac"], mul.inputs[0])
            lnt.links.new(mul.outputs["Value"], em.inputs["Strength"])
        obj = bpy.data.objects.new(name, ld)
        obj.visible_glossy = glossy_vis
        bpy.context.scene.collection.objects.link(obj)
        p = gltf_to_bl(pos_gltf)
        tgt = gltf_to_bl(look_gltf)
        obj.location = p
        obj.rotation_euler = (tgt - p).to_track_quat("-Z", "Y").to_euler()
        return obj

    # Long low-power softbox gives dark keys a continuous, readable shoulder.
    add_area("Key_strip", (-.38,.69,-.88), (0,0,-.07), 3.8, (.86,.92,1), 2.35,.18, 98)
    if grand:
        # Separate the silhouette from the floor without lighting the playing surface twice.
        bg.inputs["Strength"].default_value = 1.2
        add_area("Body_Strip", (1.9,1.35,-1.6), (0,0,-.88), 75, (1,.87,.69), 1.6,.55, 76)
        add_area("Rim_Strip", (-1.1,1.7,-2.25), (0,.18,-.88), 98, (.65,.79,1), 2.4,.42, 92)
        add_area("Floor_Wash", (0,2.8,-1.35), (0,-.71,-1), 240, (.75,.83,1), 3.8,2.6, 115, glossy_vis=False)
        add_area("Skirt", (1.4,.2,1.1), (0,-.45,-.48), 23, (.84,.91,1), 1.2,.9, 85)
    if mood == "warm-recital":
        add_area("Key_Softbox", (-0.62, 1.18, 0.42), (0.0, 0.02, -0.06), 34.0, (1.0, 0.82, 0.60), 1.05, 0.65, 78, glossy_vis=False)
        add_area("Cool_Window_Rim", (-1.55, 0.92, -1.15), (0.0, 0.02, -0.10), 16.0, (0.68, 0.82, 1.0), 1.90, 0.80, 95, glossy_vis=False)
        add_area("Warm_Hall_Accent", (1.45, 0.85, -1.05), (0.0, 0.02, -0.10), 20.0, (1.0, 0.68, 0.40), 1.65, 0.72, 95, glossy_vis=False)
        add_area("Hall_Ceiling_Canopy", (0.0, 2.55, -0.45), (0.0, 0.0, -0.30), 22.0, (1.0, 0.88, 0.72), 6.2, 3.6, 120, glossy_vis=True)
        add_area("Front_Fill_Card", (0.0, 0.78, 1.15), (0.0, 0.02, -0.05), 3.8, (0.95, 0.94, 1.0), 1.5, 0.7, 110, glossy_vis=False)
    elif mood == "studio-clean":
        add_area("Key_Softbox", (-0.52, 1.24, 0.46), (0.0, 0.02, -0.06), 38.0, (1.0, 0.96, 0.90), 1.25, 0.80, 82, glossy_vis=False)
        add_area("Cool_Window_Rim", (-1.55, 0.96, -1.10), (0.0, 0.02, -0.10), 20.0, (0.76, 0.88, 1.0), 2.10, 0.90, 95, glossy_vis=False)
        add_area("Warm_Hall_Accent", (1.45, 0.88, -1.05), (0.0, 0.02, -0.10), 14.0, (1.0, 0.86, 0.70), 1.60, 0.70, 95, glossy_vis=False)
        add_area("Hall_Ceiling_Canopy", (0.0, 2.65, -0.45), (0.0, 0.0, -0.30), 28.0, (0.92, 0.95, 1.0), 6.5, 3.8, 120, glossy_vis=True)
        add_area("Front_Fill_Card", (0.0, 0.80, 1.15), (0.0, 0.02, -0.05), 5.5, (0.96, 0.98, 1.0), 1.7, 0.8, 110, glossy_vis=False)
    else:  # concert-noir (default cinema) & recital
        add_area("Key_Softbox", (-0.58, 1.15, 0.38), (0.0, 0.02, -0.06), 34.0, (1.0, 0.88, 0.74), 0.96, 0.62, 74, glossy_vis=False)
        add_area("Cool_Window_Rim", (-1.55, 0.88, -1.20), (-0.15, 0.02, -0.18), 20.0, (0.56, 0.78, 1.0), 2.20, 0.95, 92, glossy_vis=False)
        add_area("Warm_Hall_Accent", (1.50, 0.80, -1.15), (0.15, 0.02, -0.18), 14.0, (1.0, 0.76, 0.50), 1.85, 0.82, 92, glossy_vis=False)
        # Wide, subtle dark-hall overhead canopy gives a continuous silky lacquer sheen across the grand lid with ZERO bright blobs
        add_area("Hall_Ceiling_Canopy", (0.0, 2.55, -0.42), (0.0, 0.0, -0.32), 20.0, (0.86, 0.91, 1.0), 6.4, 3.6, 125, glossy_vis=True)
        add_area("Front_Fill_Card", (0.0, 0.74, 1.12), (0.0, 0.02, -0.04), 3.4, (0.88, 0.93, 1.0), 1.5, 0.65, 110, glossy_vis=False)


def import_natural6_hands(glb_path, root_translation_m):
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    # Clean stray helper icospheres if present in workshop GLB
    for obj in list(bpy.data.objects):
        if obj.name.startswith("Icosphere"):
            bpy.data.objects.remove(obj, do_unlink=True)

    arms = {"L": bpy.data.objects["Piano_L_Rig"], "R": bpy.data.objects["Piano_R_Rig"]}
    root_bl = gltf_to_bl(root_translation_m or [0.0, 0.0, 0.0])
    rest_rel_q = {"L": {}, "R": {}}
    rest_root_mat = {}
    for s, arm in arms.items():
        arm.location = root_bl
        for pb in arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            bn = pb.bone
            if bn.parent:
                m_rel = bn.parent.matrix_local.to_3x3().inverted() @ bn.matrix_local.to_3x3()
                rest_rel_q[s][pb.name] = m_rel.to_quaternion()
            else:
                rest_root_mat[s] = bn.matrix_local.to_3x3().copy()
                rest_rel_q[s][pb.name] = bn.matrix_local.to_3x3().to_quaternion()
    # Upgrade skin materials to Cycles Random-Walk SSS + micro-pore bump
    upgraded = set()
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.parent in arms.values():
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)
            bpy.ops.object.shade_smooth()
            obj.select_set(False)
            side = next(s for s, rig in arms.items() if rig == obj.parent)
            bones = obj.parent.data.bones
            wrist = bones[f"Piano_{side}_Wrist"].head_local
            axis = (bones[f"Piano_{side}_Forearm"].head_local - wrist).normalized()
            along = [(obj.matrix_local @ v.co - wrist).dot(axis) for v in obj.data.vertices]
            length = max(along, default=0.)
            if length > .075:
                attr = obj.data.attributes.new("concert_fade", "FLOAT", "POINT")
                attr.data.foreach_set("value", [max(0., x/length) for x in along])
            for mat in obj.data.materials:
                if mat and mat.name not in upgraded:
                    upgrade_natural6_skin_material(mat)
                    upgraded.add(mat.name)
    return arms, rest_rel_q, rest_root_mat


def sample_motion_pose(motion, t):
    t0 = float(motion.get("t0", 0.0))
    step = float(motion.get("step", 1.0 / 60.0))
    n = int(motion["frameCount"])
    u = max(0.0, min(n - 1.0, (t - t0) / step))
    i = int(math.floor(u))
    j = min(n - 1, i + 1)
    a = u - i

    out = {"hands": {}, "keys": {}}
    for s in ("L", "R"):
        h = motion["hands"][s]
        ta = h["forearmTranslationM"][i]
        tb = h["forearmTranslationM"][j]
        trans = [(1 - a) * ta[k] + a * tb[k] for k in range(3)]
        qa = h["localRotations"][i]
        qb = h["localRotations"][j]
        nb = len(h["bones"])
        quats = []
        for b in range(nb):
            off = 4 * b
            dot = sum(qa[off + c] * qb[off + c] for c in range(4))
            sgn = -1.0 if dot < 0.0 else 1.0
            vals = [(1 - a) * qa[off + c] + a * sgn * qb[off + c] for c in range(4)]
            ln = math.sqrt(sum(v * v for v in vals)) or 1.0
            # glTF order [x, y, z, w] -> Blender Quaternion((w, x, y, z))
            quats.append(Quaternion((vals[3] / ln, vals[0] / ln, vals[1] / ln, vals[2] / ln)))
        out["hands"][s] = {"bones": h["bones"], "t": trans, "q": quats}

    ka = motion["keys"]["anglesRad"][i]
    kb = motion["keys"]["anglesRad"][j]
    for idx, kid in enumerate(motion["keys"]["ids"]):
        out["keys"][kid] = (1 - a) * ka[idx] + a * kb[idx]
    return out


def bake_static_modifiers_and_led_pool(scene, pool_size=10):
    """Apply all static bevel/geometry modifiers once and pre-allocate fixed LED pool so persistent_data stays hot."""
    for obj in list(bpy.data.objects):
        if obj.type == "MESH" and obj.modifiers and not any(m.type == "ARMATURE" for m in obj.modifiers):
            bpy.context.view_layer.objects.active = obj
            for mod in list(obj.modifiers):
                try:
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                except Exception:
                    pass
    led_pool = []
    for idx in range(pool_size):
        ld = bpy.data.lights.new(f"KeyRootLED_{idx}", type="POINT")
        ld.energy = 0.0
        ld.shadow_soft_size = 0.012
        lobj = bpy.data.objects.new(f"KeyRootLED_{idx}", ld)
        lobj.location = (0.0, 0.0, -5.0)
        scene.collection.objects.link(lobj)
        led_pool.append(lobj)
    return led_pool


def apply_pose(motion, t, arms, rest_rel_q, rest_root_mat, key_pivots, key_objs, key_is_white, key_mats, glow_keys=True, led_pool=None):
    pose = sample_motion_pose(motion, t)
    for s in ("L", "R"):
        arm = arms[s]
        hp = pose["hands"][s]
        for idx, bname in enumerate(hp["bones"]):
            pb = arm.pose.bones.get(bname)
            if not pb:
                continue
            q_tgt = hp["q"][idx]
            if idx == 0 and pb.bone.parent is None:
                # Root forearm bone: convert target glTF translation & rotation into Blender armature space
                r_tgt = C_GLTF_TO_BL @ q_tgt.to_matrix()
                p_tgt = gltf_to_bl(hp["t"])
                r_rest = rest_root_mat[s]
                pb.rotation_quaternion = (r_rest.inverted() @ r_tgt).to_quaternion()
                pb.location = r_rest.inverted() @ (p_tgt - pb.bone.head_local)
            else:
                pb.rotation_quaternion = rest_rel_q[s][bname].inverted() @ q_tgt

    # Determine which hand pressed each active key for subtle concert glow tint
    active_hand = {}
    if glow_keys:
        for c in motion.get("contacts", []):
            pr = c.get("phases", {}).get("press")
            rl = c.get("phases", {}).get("release")
            if pr and rl and pr[0] <= t <= rl[1]:
                active_hand[c["keyId"]] = c["hand"]

    for kid, ang in pose["keys"].items():
        piv = key_pivots.get(kid)
        if piv:
            piv.rotation_euler = Euler((ang, 0.0, 0.0), "XYZ")
        kobj = key_objs.get(kid)
        if kobj:
            is_w = key_is_white[kid]
            if glow_keys and ang > 0.008 and kid in active_hand:
                hand = active_hand[kid]
                mat = (key_mats["lit_lw"] if hand == "L" else key_mats["lit_rw"]) if is_w else (key_mats["lit_lb"] if hand == "L" else key_mats["lit_rb"])
            else:
                mat = key_mats["ivory"] if is_w else key_mats["ebony"]
            if kobj.data.materials[0] != mat:
                kobj.data.materials[0] = mat

    # Update pre-allocated LED pool in-place (ZERO object creation/deletion -> persistent BVH stays hot!)
    if led_pool is not None:
        led_idx = 0
        if glow_keys:
            for kid, ang in pose["keys"].items():
                if led_idx >= len(led_pool):
                    break
                if ang > 0.008 and kid in active_hand and kid in key_pivots:
                    hand = active_hand[kid]
                    piv = key_pivots[kid]
                    lobj = led_pool[led_idx]
                    lobj.location = (piv.location.x, piv.location.y - 0.012, 0.011)
                    lobj.data.color = (0.30, 0.74, 1.0) if hand == "L" else (1.0, 0.68, 0.28)
                    lobj.data.energy = 0.065
                    led_idx += 1
        for k in range(led_idx, len(led_pool)):
            led_pool[k].data.energy = 0.0
    bpy.context.view_layer.update()


def compute_camera_state(motion, t, camera_mode, fov_deg=56.0, pov_motion=1.0, cam_json=None):
    """Return exact Studio camera dict {target, distance, yaw, pitch, fov, roll} matching Three.js."""
    if cam_json:
        c = json.loads(cam_json) if isinstance(cam_json, str) else cam_json
        return {
            "target": [float(v) for v in c["target"]],
            "distance": float(c["distance"]),
            "yaw": float(c["yaw"]),
            "pitch": float(c["pitch"]),
            "fov": float(c.get("fov", 40.0)),
            "roll": float(c.get("roll", 0.0)),
        }
    presets = {
        "concert45": {"target": [0.0, 0.01, -0.09], "distance": 1.12, "yaw": 0.0, "pitch": 0.72, "fov": 36.0, "roll": 0.0},
        "grand": {"target": [0.0, -0.075, -0.65], "distance": 3.32, "yaw": 1.01, "pitch": 0.46, "fov": 40.0, "roll": 0.0},
        "closeup": {"target": [0.04, 0.015, -0.05], "distance": 0.42, "yaw": 0.32, "pitch": 0.62, "fov": 34.0, "roll": 0.0},
    }
    if camera_mode in presets:
        return presets[camera_mode]

    # Pianist POV matching keytyr-camera.mjs smooth wrist/torso look-ahead at timestamp t
    t0 = float(motion.get("t0", 0.0))
    step = float(motion.get("step", 1.0 / 60.0))
    n = int(motion["frameCount"])
    dL = motion["hands"]["L"]["dofs"]
    dR = motion["hands"]["R"]["dofs"]

    def smooth_wrist(win_s):
        r = max(1, int(round(win_s / step)))
        ic = max(0, min(n - 1, int(round((t - t0) / step))))
        sx = sy = sz = wsum = 0.0
        for k in range(max(0, ic - r), min(n, ic + r + 1)):
            w = math.exp(-0.5 * ((k - ic) / max(1.0, r * 0.45)) ** 2)
            mx = 0.5 * (dL[k][0] + dR[k][0])
            my = 0.5 * (dL[k][1] + dR[k][1])
            mz = min(dL[k][2], dR[k][2])
            sx += mx * w
            sy += my * w
            sz += mz * w
            wsum += w
        return sx / wsum, sy / wsum, sz / wsum

    tx_body, _, wz_min = smooth_wrist(0.85)
    gx, _, _ = smooth_wrist(0.32)
    m = max(0.0, min(1.5, pov_motion))
    eye_x = max(-0.22, min(0.22, tx_body * 0.44 * m))
    eye_y = 0.445 - 0.014 * m
    eye_z = 0.255 - 0.015 * m
    look_x = eye_x + max(-0.15, min(0.15, (gx - eye_x) * 0.46 * m))
    look_y = 0.016
    look_z = -0.140
    roll = max(-0.052, min(0.052, (-tx_body * 0.16 - (look_x - eye_x) * 0.09) * m))

    # Forearm stump guard (Natural6 ends ~0.217 m behind wrist)
    pitch_est = math.atan2(eye_y - look_y, max(1e-4, math.hypot(eye_x - look_x, eye_z - look_z)))
    bot_ang = max(0.25, min(1.52, pitch_est + math.radians(fov_deg * 0.5)))
    z_bot = eye_z - max(0.05, eye_y - 0.042) / math.tan(bot_ang)
    safe_z = wz_min + 0.162
    if z_bot > safe_z:
        shift = min(0.16, z_bot - safe_z)
        eye_z -= shift
        look_z -= shift * 0.45

    dx, dy, dz = eye_x - look_x, eye_y - look_y, eye_z - look_z
    dist = max(0.16, math.sqrt(dx * dx + dy * dy + dz * dz))
    pitch = math.asin(max(-0.98, min(0.98, dy / dist)))
    yaw = math.atan2(dx, dz)
    return {"target": [look_x, look_y, look_z], "distance": dist, "yaw": yaw, "pitch": pitch, "fov": fov_deg, "roll": roll}


def setup_camera(scene, width, height, dof_fstop=2.8):
    cam_data = bpy.data.cameras.new("Cinema_Camera")
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    cam_data.clip_start = 0.01
    cam_data.clip_end = 50.0
    if dof_fstop and dof_fstop > 0:
        cam_data.dof.use_dof = True
        cam_data.dof.aperture_fstop = float(dof_fstop)
        cam_data.dof.aperture_blades = 7
    cam_obj = bpy.data.objects.new("Cinema_Camera", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    return cam_obj


def place_camera(cam_obj, cam_state):
    tx, ty, tz = cam_state["target"]
    dist = cam_state["distance"]
    yaw = cam_state["yaw"]
    pitch = cam_state["pitch"]
    fov_deg = cam_state["fov"]
    roll = cam_state.get("roll", 0.0)

    ex = tx + dist * math.sin(yaw) * math.cos(pitch)
    ey = ty + dist * math.sin(pitch)
    ez = tz + dist * math.cos(yaw) * math.cos(pitch)

    eye_bl = gltf_to_bl([ex, ey, ez])
    tgt_bl = gltf_to_bl([tx, ty, tz])
    cam_obj.location = eye_bl
    q_look = (tgt_bl - eye_bl).to_track_quat("-Z", "Y")
    if abs(roll) > 1e-6:
        q_look = q_look @ Quaternion((0.0, 0.0, 1.0), roll)
    cam_obj.rotation_mode = "QUATERNION"
    cam_obj.rotation_quaternion = q_look

    # Vertical FOV -> exact focal length for 24mm vertical sensor
    cam_obj.data.lens = 12.0 / math.tan(math.radians(fov_deg * 0.5))
    if cam_obj.data.dof.use_dof:
        cam_obj.data.dof.focus_distance = (tgt_bl - eye_bl).length


def main():
    args = parse_args()
    t_begin = time.perf_counter()

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    is_video = (args.start is not None and args.end is not None) or out_path.suffix.lower() in (".mp4", ".mov", ".mkv")
    samples = args.samples if args.samples is not None else (16 if args.engine == "eevee" else (20 if is_video else 96))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    backend = configure_cycles_gpu(scene, args.width, args.height, samples, args.engine, is_video)

    motion = json.loads(Path(args.motion).read_text(encoding="utf-8"))
    layout = json.loads(Path(args.layout).read_text(encoding="utf-8"))

    key_pivots, key_objs, key_is_white, key_mats = build_curved_grand_piano(layout, args.piano, args.closed_lid)
    setup_cinema_lighting_and_world(scene, args.mood, args.piano == "grand")
    arms, rest_rel_q, rest_root_mat = import_natural6_hands(args.glb, motion.get("rootTranslationM"))
    cam_obj = setup_camera(scene, args.width, args.height, args.dof)
    led_pool = bake_static_modifiers_and_led_pool(scene, 10)

    if not is_video:
        t_val = args.time if args.time is not None else max(0.0, float(motion.get("t0", 0.0)) + 2.0)
        apply_pose(motion, t_val, arms, rest_rel_q, rest_root_mat, key_pivots, key_objs, key_is_white, key_mats, args.glow_keys, led_pool)
        cam_state = compute_camera_state(motion, t_val, args.camera, args.fov, args.pov_motion, args.cam_json)
        place_camera(cam_obj, cam_state)
        if args.save_blend:
            bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.save_blend).resolve()))
        scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True)
        elapsed = time.perf_counter() - t_begin
        print(json.dumps({
            "ok": True, "mode": "still", "engine": args.engine, "backend": backend, "output": str(out_path),
            "timeS": t_val, "width": args.width, "height": args.height, "samples": samples,
            "elapsedSec": round(elapsed, 2),
        }), flush=True)
        return

    # Video clip export: render numbered PNGs (fast uncompressed) then encode H.264 MP4 + optional Salamander audio via ffmpeg
    t_start = float(args.start if args.start is not None else 0.0)
    t_end = float(args.end if args.end is not None else t_start + 5.0)
    fps = max(1, int(args.fps))
    n_frames = max(1, int(round(max(0.1, t_end - t_start) * fps)))
    tmp_dir = Path(tempfile.mkdtemp(prefix="keytyr_cinema_"))
    t_loop0 = time.perf_counter()
    try:
        for fi in range(n_frames):
            t_cur = t_start + fi / fps
            apply_pose(motion, t_cur, arms, rest_rel_q, rest_root_mat, key_pivots, key_objs, key_is_white, key_mats, args.glow_keys, led_pool)
            cam_state = compute_camera_state(motion, t_cur, args.camera, args.fov, args.pov_motion, args.cam_json)
            place_camera(cam_obj, cam_state)
            scene.render.filepath = str(tmp_dir / f"frame_{fi:05d}.png")
            bpy.ops.render.render(write_still=True)
            done_n = fi + 1
            loop_elapsed = time.perf_counter() - t_loop0
            eta = (loop_elapsed / done_n) * (n_frames - done_n)
            print("[CINEMA_PROGRESS] " + json.dumps({
                "frame": done_n, "total": n_frames, "t": round(t_cur, 3),
                "elapsedSec": round(loop_elapsed, 2), "etaSec": round(eta, 1),
            }), flush=True)

        print("[CINEMA_ENCODING]", flush=True)
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg not found on PATH for MP4 encoding")
        cmd = [
            ffmpeg, "-y", "-framerate", str(fps),
            "-i", str(tmp_dir / "frame_%05d.png"),
        ]
        has_audio = bool(args.audio and Path(args.audio).is_file())
        if has_audio:
            cmd.extend(["-i", str(Path(args.audio).resolve())])
        cmd.extend([
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-preset", "medium",
            "-movflags", "+faststart",
        ])
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "256k", "-shortest"])
        cmd.append(str(out_path))
        subprocess.run(cmd, check=True)
        elapsed = time.perf_counter() - t_begin
        print(json.dumps({
            "ok": True, "mode": "video", "engine": args.engine, "backend": backend, "output": str(out_path),
            "frames": n_frames, "fps": fps, "width": args.width, "height": args.height,
            "samples": samples, "hasAudio": has_audio, "elapsedSec": round(elapsed, 2),
        }), flush=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
