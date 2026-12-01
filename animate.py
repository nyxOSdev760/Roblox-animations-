"""3D Roblox-style animated short, rendered with Blender (bpy) + synced to the voiceover.

    python3 animate.py            # full render -> animation.mp4
    python3 animate.py preview    # one still per shot -> build/preview/*.png

Needs: pip install bpy pillow ; ffmpeg. Inputs: voiceover.mp3, music/bg_music.mp3,
timings.json (word timestamps of the voiceover, made with faster-whisper).
"""
import json, math, os, random, subprocess, sys

import bpy  # noqa: must come before bmesh
import bmesh
import bpy
from PIL import Image, ImageDraw, ImageFont

OUT_W, OUT_H, FPS = 1080, 1920, 24
RW, RH = 540, 960  # 3D render size (upscaled for output)
VOICE, MUSIC, OUT = "voiceover.mp3", "music/bg_music.mp3", "animation.mp4"
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"
BUILD = "build"
WORDS = json.load(open("timings.json"))

# Shot start times (seconds), taken from the word timestamps in timings.json.
SHOT_STARTS = [0.0, 3.6, 7.04, 11.16, 14.42, 15.34, 20.14, 23.68, 27.62, 31.46, 33.94, 37.6, 40.32,
               42.1, 45.24, 47.66]
PI = math.pi


# ---------------------------------------------------------------- utilities
def lin(c):
    return tuple(((v / 255 + 0.055) / 1.055) ** 2.4 for v in c)


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def ramp(T, a, b):
    return ease((T - a) / (b - a))


def link(o, parent=None):
    bpy.context.scene.collection.objects.link(o)
    o.parent = parent
    return o


_mats = {}


def M(col, rough=0.4, emit=0.0):
    key = ("p", col, rough, emit)
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(str(key))
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*lin(col), 1)
    b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*lin(col), 1)
        b.inputs["Emission Strength"].default_value = emit
    _mats[key] = m
    return m


def GLOW(col, strength=3.0, alpha=1.0):
    key = ("g", col, strength, alpha)
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(str(key))
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*lin(col), 1)
    em.inputs["Strength"].default_value = strength
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = alpha
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    _mats[key] = m
    return m


def GRID(col, scale=0.25, mortar=0.03, offset=0.0, lit=None, emit=0.0, row=1.0, width=1.0, flat=False):
    """Brick-texture material: grid baseplate, brick walls, or window grids (lit=window colour)."""
    key = ("grid", col, scale, mortar, offset, lit, emit, row, width, flat)
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(str(key))
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = 0.6
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.offset = offset
    c1 = lit or col
    c2 = lit and (40, 45, 60) or tuple(int(v * 0.93) for v in col)
    br.inputs["Color1"].default_value = (*lin(c1), 1)
    br.inputs["Color2"].default_value = (*lin(c2), 1)
    mc = col if lit else tuple(int(v * 0.72) for v in col)
    br.inputs["Mortar"].default_value = (*lin(mc), 1)
    br.inputs["Scale"].default_value = scale
    br.inputs["Mortar Size"].default_value = mortar
    br.inputs["Brick Width"].default_value = width
    br.inputs["Row Height"].default_value = row
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    com = nt.nodes.new("ShaderNodeCombineXYZ")
    add = nt.nodes.new("ShaderNodeMath")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    nt.links.new(sep.outputs["X"], add.inputs[0])
    nt.links.new(sep.outputs["Y"], add.inputs[1])
    nt.links.new(add.outputs[0], com.inputs["X"])
    nt.links.new(sep.outputs["Z" if not flat else "Y"], com.inputs["Y"])
    nt.links.new(com.outputs[0], br.inputs["Vector"])
    nt.links.new(br.outputs["Color"], b.inputs["Base Color"])
    if emit:
        nt.links.new(br.outputs["Color"], b.inputs["Emission Color"])
        b.inputs["Emission Strength"].default_value = emit
    _mats[key] = m
    return m


def mesh_obj(bm, mat, loc, parent, smooth=False, name="m"):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    me.materials.append(mat)
    o = link(bpy.data.objects.new(name, me), parent)
    o.location = loc
    return o


def box(size, loc=(0, 0, 0), mat=None, parent=None, bevel=0.06):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co.x *= size[0]; v.co.y *= size[1]; v.co.z *= size[2]
    o = mesh_obj(bm, mat or M((200, 200, 200)), loc, parent, name="box")
    if bevel:
        md = o.modifiers.new("bv", "BEVEL")
        md.width, md.segments, md.limit_method = bevel, 3, "NONE"
    return o


def sphere(r, loc=(0, 0, 0), mat=None, parent=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=14, radius=r)
    return mesh_obj(bm, mat, loc, parent, smooth=True, name="sph")


def cyl(r, depth, loc=(0, 0, 0), mat=None, parent=None, r2=None):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=r, radius2=r if r2 is None else r2, depth=depth)
    return mesh_obj(bm, mat, loc, parent, smooth=True, name="cyl")


def empty(loc=(0, 0, 0), parent=None):
    o = link(bpy.data.objects.new("e", None), parent)
    o.location = loc
    return o


def beam(o, a, b):
    """Stretch a unit-depth cylinder object o between points a and b."""
    from mathutils import Vector
    a, b = Vector(a), Vector(b)
    d = b - a
    o.location = (a + b) / 2
    o.scale = (1, 1, max(d.length, 0.001))
    o.rotation_mode = "QUATERNION"
    o.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(d.normalized() if d.length else Vector((0, 0, 1)))


_font = None


def text3d(body, loc, size, mat, extrude=0.25, parent=None):
    global _font
    if _font is None:
        _font = bpy.data.fonts.load(FONT)
    cu = bpy.data.curves.new("t", "FONT")
    cu.body, cu.font, cu.size, cu.extrude = body, _font, size, extrude
    cu.bevel_depth, cu.align_x, cu.align_y = 0.04, "CENTER", "CENTER"
    cu.materials.append(mat)
    o = link(bpy.data.objects.new("txt", cu), parent)
    o.location = loc
    o.rotation_euler.x = PI / 2
    return o


# ---------------------------------------------------------------- faces
FACE_MATS = {}


def make_faces():
    os.makedirs(f"{BUILD}/faces", exist_ok=True)
    S = 256
    for name in ["smile", "grin", "laugh", "sad", "shock", "angry", "scream", "neutral", "evil", "determined"]:
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        k = (20, 20, 20, 255)
        ey = 95
        if name in ("evil",):
            for x in (80, 176):
                d.polygon([(x - 28, ey - 10), (x + 28, ey + 6), (x - 20, ey + 22)], fill=(255, 30, 30, 255))
        elif name == "laugh":
            for x in (88, 168):
                d.arc([x - 22, ey - 10, x + 22, ey + 25], 200, 340, fill=k, width=10)
        elif name in ("shock", "scream"):
            for x in (88, 168):
                d.ellipse([x - 24, ey - 28, x + 24, ey + 28], fill=(255, 255, 255, 255), outline=k, width=7)
                d.ellipse([x - 9, ey - 9, x + 9, ey + 9], fill=k)
        else:
            for x in (90, 166):
                d.ellipse([x - 13, ey - 22, x + 13, ey + 22], fill=k)
        if name in ("angry", "evil", "determined"):
            d.line([60, 55, 115, 75], fill=k, width=12)
            d.line([196, 55, 141, 75], fill=k, width=12)
        if name == "sad":
            d.line([62, 72, 112, 58], fill=k, width=9)
            d.line([194, 72, 144, 58], fill=k, width=9)
        my = 170
        if name in ("smile", "determined"):
            d.arc([78, my - 45, 178, my + 25], 25, 155, fill=k, width=11)
        elif name in ("grin", "evil"):
            d.chord([70, my - 40, 186, my + 40], 0, 180, fill=k)
            d.rectangle([84, my, 172, my + 12], fill=(255, 255, 255, 255))
        elif name == "laugh":
            d.chord([68, my - 45, 188, my + 50], 0, 180, fill=k)
            d.chord([100, my + 10, 156, my + 48], 180, 360, fill=(220, 60, 70, 255))
        elif name == "sad" or name == "angry":
            d.arc([88, my - 5, 168, my + 45], 205, 335, fill=k, width=11)
        elif name == "shock":
            d.ellipse([110, my - 20, 146, my + 25], fill=k)
        elif name == "scream":
            d.ellipse([88, my - 40, 168, my + 50], fill=k)
            d.ellipse([105, my + 15, 151, my + 45], fill=(220, 60, 70, 255))
        else:
            d.line([95, my, 161, my], fill=k, width=10)
        im.save(f"{BUILD}/faces/{name}.png")


def face_mat(name):
    if name in FACE_MATS:
        return FACE_MATS[name]
    m = bpy.data.materials.new("face_" + name)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(os.path.abspath(f"{BUILD}/faces/{name}.png"))
    nt.links.new(tex.outputs["Color"], b.inputs["Base Color"])
    nt.links.new(tex.outputs["Alpha"], b.inputs["Alpha"])
    b.inputs["Roughness"].default_value = 0.5
    FACE_MATS[name] = m
    return m


# ---------------------------------------------------------------- R6 avatar
YEL = (245, 205, 48)


class Avatar:
    def __init__(s, loc, shirt, pants=(35, 45, 70), skin=YEL, face="smile", hair=None, scale=1.0, rot=0.0,
                 cape=None, aura=None):
        s.root = empty(loc)
        s.base = tuple(loc)
        s.root.scale = (scale,) * 3
        s.root.rotation_euler.z = rot
        s.scale = scale
        s.body = empty((0, 0, 0), s.root)
        box((2, 1, 2), (0, 0, 3), M(shirt), s.body)
        s.legs = []
        for x in (-0.5, 0.5):
            p = empty((x, 0, 2), s.body)
            box((0.98, 1, 2), (0, 0, -1), M(pants), p, 0.05)
            s.legs.append(p)
        s.arms = []
        for x in (-1.5, 1.5):
            p = empty((x, 0, 3.8), s.body)
            box((1, 1, 2), (0, 0, -0.8), M(skin), p, 0.05)
            s.arms.append(p)
        s.head = empty((0, 0, 4.0), s.body)
        box((1.25, 1.2, 1.25), (0, 0, 0.66), M(skin), s.head, 0.28)
        bm = bmesh.new()
        uv = bm.loops.layers.uv.new()
        vs = [bm.verts.new(c) for c in ((-0.6, -0.615, 0.05), (0.6, -0.615, 0.05), (0.6, -0.615, 1.25),
                                       (-0.6, -0.615, 1.25))]
        f = bm.faces.new(vs)
        for lp, c in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
            lp[uv].uv = c
        s.face = mesh_obj(bm, face_mat(face), (0, 0, 0), s.head, name="face")
        if hair:
            box((1.38, 1.32, 0.45), (0, 0.04, 1.25), M(hair), s.head, 0.12)
            box((1.38, 0.35, 0.9), (0, 0.52, 0.95), M(hair), s.head, 0.1)
        if cape:
            box((2.1, 0.15, 3.2), (0, 0.6, 2.5), M(cape), s.body, 0.04)
        s.aura = sphere(3.4, (0, 0, 2.8), GLOW(aura, 2.0, 0.12), s.root) if aura else None
        s.pose(0)

    def set_face(s, name):
        s.face.data.materials[0] = face_mat(name)

    def pose(s, T, armL=(0, 0), armR=(0, 0), walk=0.0, kneel=0.0, bob=1.0, lie=0.0, lift=0.0, shake=0.0,
             head=(0, 0)):
        x, y, z = s.base
        b = 0.06 * math.sin(T * 3) * bob
        sw = math.sin(walk * 9) * 0.7 if walk else 0
        for i, (p, a) in enumerate(zip(s.arms, (armL, armR))):
            side = 1 if i == 0 else -1
            p.rotation_euler = (-a[0] + (sw if i else -sw), side * a[1] + side * 0.05, 0)
        for i, p in enumerate(s.legs):
            p.rotation_euler = ((sw if i == 0 else -sw) + kneel * PI / 2, 0, 0)
        s.root.location = (x + random.uniform(-shake, shake), y,
                           z + b * s.scale + lift - kneel * 1.6 * s.scale)
        s.body.rotation_euler.x = lie * PI / 2 - kneel * 0.1
        s.body.location.z = -lie * 1.0
        s.head.rotation_euler = (head[0], 0, head[1])


# ---------------------------------------------------------------- scene pieces
def reset():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras):
        for d in list(coll):
            if d.users == 0:
                coll.remove(d)


def world(col, strength=1.0, sun=3.5, sun_col=(255, 245, 230), sun_rot=(50, 10, 30)):
    w = bpy.context.scene.world
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (*lin(col), 1)
    bg.inputs["Strength"].default_value = strength
    L = bpy.data.lights.new("sun", "SUN")
    L.energy, L.angle = sun, 0.15
    L.color = lin(sun_col)
    o = link(bpy.data.objects.new("sun", L))
    o.rotation_euler = tuple(math.radians(a) for a in sun_rot)


def baseplate(col=(90, 170, 80)):
    box((400, 400, 1), (0, 0, -0.5), GRID(col, scale=0.25, mortar=0.025, flat=True), bevel=0)


class Cam:
    def __init__(s, lens=30):
        c = bpy.data.cameras.new("cam")
        c.lens = lens
        s.o = link(bpy.data.objects.new("cam", c))
        s.t = empty()
        con = s.o.constraints.new("TRACK_TO")
        con.target, con.track_axis, con.up_axis = s.t, "TRACK_NEGATIVE_Z", "UP_Y"
        bpy.context.scene.camera = s.o

    def at(s, pos, target, shake=0.0):
        s.o.location = tuple(p + random.uniform(-shake, shake) for p in pos)
        s.t.location = target


def lerp(a, b, k):
    return tuple(x + (y - x) * k for x, y in zip(a, b))


def school(x0=0, y0=12):
    box((34, 9, 16), (x0, y0, 8), GRID((170, 70, 55), scale=1.6, mortar=0.04, offset=0.5, row=0.5, width=1.4), bevel=0.1)
    box((36, 10.5, 1.2), (x0, y0, 16.6), M((80, 45, 40)))
    for r in range(2):
        for c in range(6):
            box((3.4, 0.4, 3.6), (x0 - 13.5 + c * 5.4, y0 - 4.6, 5 + r * 6), M((150, 210, 255), 0.1), bevel=0.05)
    box((5, 0.6, 6), (x0, y0 - 4.6, 3), M((110, 70, 40)))
    text3d("SCHOOL", (x0, y0 - 5, 14.3), 2.0, M((255, 255, 255)), 0.2)
    for x in (-24, 22, 30):  # trees
        cyl(0.6, 4, (x, y0 - 6, 2), M((110, 75, 45)))
        box((5, 5, 5), (x, y0 - 6, 6), M((60, 150, 60)), bevel=0.3)


def city(night=True):
    rnd = random.Random(7)
    lit = (255, 210, 110) if night else (170, 205, 240)
    for row, (yb, n) in enumerate(((14, 9), (34, 11))):
        x = -45
        for _ in range(n):
            w, h = rnd.uniform(7, 11), rnd.uniform(14, 40) * (1 + row * 0.5)
            col = rnd.choice([(70, 70, 90), (90, 85, 100), (60, 70, 85)]) if night else \
                rnd.choice([(150, 160, 180), (190, 185, 170), (130, 150, 170)])
            box((w, 8, h), (x + w / 2, yb + rnd.uniform(0, 4), h / 2),
                GRID(col, scale=0.5, mortar=0.35, lit=lit, emit=1.2 if night else 0.0, row=1.5, width=1.0), bevel=0.1)
            x += w + rnd.uniform(1.5, 3)
    for x in range(-40, 41, 10):  # road stripes
        box((4, 0.6, 0.05), (x, -3, 0.03), M((240, 220, 80)), bevel=0)
    for x in (-14, 14):  # street lamps
        cyl(0.2, 8, (x, 4, 4), M((60, 60, 60)))
        sphere(0.6, (x, 4, 8.2), M((255, 240, 180), emit=6 if night else 0.5))


def flame_burst(n, parent=None):
    mats = [GLOW((255, 220, 60), 6), GLOW((255, 140, 20), 6), GLOW((240, 60, 10), 5)]
    return [box((0.6, 0.6, 0.6), (0, 0, -50), mats[i % 3], parent, 0.1) for i in range(n)]


def orb(col, r=0.7):
    o = sphere(r, (0, 0, -50), GLOW(col, 8))
    sphere(r * 1.8, (0, 0, 0), GLOW(col, 2, 0.25), o)
    return o


FIRE, FLY, JAKE, LEO, VIL = (220, 50, 30), (70, 170, 235), (25, 25, 30), (40, 170, 90), (95, 25, 130)
PCOL = {"fire": (255, 120, 20), "fly": (110, 220, 255), "web": (240, 240, 255)}
OTHERS = [(230, 180, 40), (200, 80, 200), (80, 80, 220), (240, 130, 160)]


def kids(spots, faces="smile"):
    cols = [FIRE, FLY, JAKE] + OTHERS
    hairs = [(180, 30, 0), (240, 230, 200), (40, 25, 10), (90, 50, 20), (20, 20, 20), (200, 150, 60), (60, 30, 10)]
    return [Avatar(p, cols[i % 7], hair=hairs[i % 7], face=faces, rot=r, scale=0.85)
            for i, (p, r) in enumerate(spots)]


def leo(loc, face="smile", rot=0.0, scale=1.0):
    return Avatar(loc, LEO, pants=(40, 40, 50), hair=(95, 55, 25), face=face, rot=rot, scale=scale)


def jake(loc, face="smile", rot=0.0, scale=1.0):
    return Avatar(loc, JAKE, pants=(150, 20, 25), hair=(30, 20, 10), face=face, rot=rot, scale=scale)


def villain(loc, face="evil", scale=1.25, rot=0.0, aura=True):
    return Avatar(loc, VIL, pants=(25, 10, 35), skin=(185, 175, 200), face=face, hair=(15, 10, 20),
                  cape=(150, 20, 40), aura=(190, 60, 255) if aura else None, scale=scale, rot=rot)


# ---------------------------------------------------------------- shots
# each shot: build() -> state dict, update(st, T) where T is absolute voiceover time

def b0():
    world((40, 25, 90), 0.8, 2.5, (255, 200, 230))
    baseplate((70, 55, 110))
    cyl(2.6, 2.2, (0, 0, 1.1), M((250, 235, 245)))
    cyl(2.7, 0.5, (0, 0, 2.0), M((240, 110, 170)))
    fl = []
    for i in range(5):
        a = i / 5 * 2 * PI
        cyl(0.12, 1.2, (math.cos(a) * 1.6, math.sin(a) * 1.6, 2.8), M((120, 200, 255)))
        fl.append(sphere(0.2, (math.cos(a) * 1.6, math.sin(a) * 1.6, 3.6), GLOW((255, 200, 60), 10)))
    t13 = text3d("13", (0, 6, 9), 9, M((255, 210, 40), 0.25, emit=0.4), 0.8)
    fear = text3d("FEAR", (0, 2, 16.5), 3, M((255, 70, 70), emit=1.5), 0.4)
    power = text3d("= POWER", (0, 2, 13.7), 2.6, M((120, 230, 255), emit=1.5), 0.4)
    return dict(cam=Cam(28), t13=t13, fear=fear, power=power, fl=fl)


def u0(s, T):
    s["cam"].at(lerp((0, -26, 5), (0, -19, 7), ramp(T, 0, 3.6)), (0, 0, 8))
    s["t13"].rotation_euler.z = 0.3 * math.sin(T * 1.5)
    s["fear"].scale = (ramp(T, 2.2, 2.5),) * 3
    s["power"].scale = (ramp(T, 3.0, 3.3),) * 3
    for i, f in enumerate(s["fl"]):
        f.scale = (1, 1, 1 + 0.3 * math.sin(T * 20 + i))


def b1():
    world((150, 200, 255), 1.0)
    baseplate()
    school()
    fk = kids([((-3, 0, 0), 0.5)])[0]
    fk.root.scale = (1,) * 3; fk.scale = 1
    fly = Avatar((4, 2, 0), FLY, hair=(240, 230, 200))
    wings = [box((3.5, 0.2, 1.6), (x * 2.6, 0.7, 3.6), M((255, 255, 255)), fly.body, 0.2) for x in (-1, 1)]
    for w, x in zip(wings, (-1, 1)):
        w.rotation_euler.y = x * 0.4
    return dict(cam=Cam(30), fk=fk, fly=fly, wings=wings, fire=flame_burst(26))


def u1(s, T):
    fk, fly = s["fk"], s["fly"]
    firing = T < 5.6
    fk.pose(T, armR=(PI / 2, 0) if T > 4.0 else (0, 0))
    fk.set_face("grin" if T > 4.0 else "smile")
    for i, c in enumerate(s["fire"]):
        k = (T * 2.2 + i / len(s["fire"])) % 1
        if T > 4.0 and firing:
            ang = 0.5
            c.location = (-3 + 1.2 + math.sin(ang) * (1.5 + k * 9) + math.sin(i * 3 + T * 9) * 0.5 * k,
                          -math.cos(ang) * (1.5 + k * 9), 3.6 + math.sin(i * 5) * k)
            c.scale = (0.6 + 2.2 * k,) * 3
            c.rotation_euler = (i, T * 5 + i, 0)
        else:
            c.location = (0, 0, -50)
    lift = 9 * ramp(T, 5.5, 7.0)
    fly.pose(T, armL=(0.2, 2.6 * ramp(T, 5.4, 6)), armR=(0.2, 2.6 * ramp(T, 5.4, 6)), lift=lift,
             kneel=0)
    for w, x in zip(s["wings"], (-1, 1)):
        w.rotation_euler.y = x * (0.3 + 0.35 * math.sin(T * 14))
    if T < 5.44:
        s["cam"].at((-1, -14, 4.5), (-1, 0, 3.8))
    else:
        s["cam"].at((3, -16, 3), (4, 2, 4.5 + lift * 0.8))


def b2():
    world((150, 200, 255), 1.0)
    baseplate()
    school()
    bg = kids([((-6, 6, 0), 0.3), ((6, 7, 0), -0.4)], "smile")
    j = jake((-2.5, 0, 0), rot=0.4)
    web = [cyl(0.05, 1, (0, 0, -50), M((250, 250, 255))) for _ in range(9)]
    spiders = []
    for i in range(3):
        sp = sphere(0.45, (2 + i * 1.6, -2.5, 0.45), M((20, 20, 20), 0.3))
        for l in range(4):
            for sd in (-1, 1):
                leg = box((0.9, 0.12, 0.12), (sd * 0.55, -0.3 + l * 0.2, -0.1), M((20, 20, 20)), sp, 0)
                leg.rotation_euler.y = sd * 0.6
        spiders.append(sp)
    return dict(cam=Cam(32), bg=bg, j=j, web=web, sp=spiders)


def u2(s, T):
    for i, k in enumerate(s["bg"]):
        k.pose(T + i)
    s["bg"][1].pose(T, lift=3 + 0.4 * math.sin(T * 3), armL=(0, 2.4), armR=(0, 2.4))
    j = s["j"]
    shoot = T > 9.95
    j.pose(T, armR=(PI / 2, 0.3) if shoot else (0, 0))
    j.set_face("grin" if shoot else "shock" if T > 9.2 else "smile")
    tip = (-2.5 + 1.2 + 9 * ramp(T, 10, 10.5), -4 - 3 * ramp(T, 10, 10.5), 3.6 + 3 * ramp(T, 10, 10.5))
    hand = (-1.1, -1.8, 3.6)
    for i, w in enumerate(s["web"]):
        if not shoot:
            w.location = (0, 0, -50); continue
        if i == 0:
            beam(w, hand, tip)
        else:
            a = i / 8 * 2 * PI
            beam(w, tip, (tip[0] + math.cos(a) * 1.6, tip[1], tip[2] + math.sin(a) * 1.6))
    for i, sp in enumerate(s["sp"]):
        sp.location.x = 2 + i * 1.6 + 1.5 * ramp(T, 9.2, 10.5)
        sp.location.z = 0.45 + 0.15 * abs(math.sin(T * 12 + i))
    s["cam"].at(lerp((-1, -15, 4), (1, -13, 5), ramp(T, 7, 11)), (0, 0, 4))


def ring_spots(n, r, cx=0, cy=0, start=0.3, end=PI - 0.3):
    out = []
    for i in range(n):
        a = start + (end - start) * i / (n - 1)
        x, y = cx + math.cos(a) * r, cy + math.sin(a) * r
        out.append(((x, y, 0), math.atan2(cx - x, -(cy - y))))
    return out


def b3():
    world((150, 200, 255), 1.0)
    baseplate()
    school()
    cr = kids(ring_spots(7, 6.5, 0, 0.5), "shock")
    l = leo((0, -0.5, 0))
    conf = [box((0.3, 0.05, 0.45), (0, 0, -50), M(c), None, 0)
            for c in [(255, 80, 80), (80, 200, 255), (255, 220, 60), (120, 230, 120)] * 10]
    return dict(cam=Cam(28), cr=cr, l=l, conf=conf)


def u3(s, T):
    for i, k in enumerate(s["cr"]):
        k.pose(T + i)
    s["l"].pose(T, armL=(0, 2.7 * ramp(T, 11.6, 12)), armR=(0, 2.7 * ramp(T, 11.6, 12)))
    s["l"].set_face("grin" if T > 11.6 else "smile")
    rnd = random.Random(1)
    for c in s["conf"]:
        x, y, sp = rnd.uniform(-8, 8), rnd.uniform(-6, 6), rnd.uniform(2, 4)
        c.location = (x + math.sin(T * 2 + x), y, 14 - ((T - 11.16) * sp + rnd.uniform(0, 14)) % 14)
        c.rotation_euler = (T * sp, T * 2, x)
    a = -PI / 2 + 0.5 * math.sin((T - 11.16) * 0.35)
    s["cam"].at((math.cos(a) * 18, math.sin(a) * 18, 7), (0, 0, 3.5))


def b4():
    d = b3()
    d["cr"] = d["cr"]
    return d


def u4(s, T):
    for i, k in enumerate(s["cr"]):
        k.pose(T + i, bob=0.2)
        k.set_face("neutral")
    s["l"].pose(T, armL=(0, 0.4), armR=(0, 0.4), bob=0)
    s["l"].set_face("neutral")
    for c in s["conf"]:
        c.location = (0, 0, -50)
    s["cam"].at(lerp((0, -9, 5), (0, -6.5, 5.2), ramp(T, 14.4, 15.3)), (0, 0, 4.6))


def b5():
    world((150, 200, 255), 1.0)
    baseplate()
    school()
    cr = kids(ring_spots(7, 6.5, 0, 0.5), "laugh")
    l = leo((0, -0.5, 0), face="sad")
    stamp = text3d("POWERLESS", (0, -4.5, 7.5), 1.3, M((230, 30, 30), emit=1.2), 0.5)
    stamp.rotation_euler.y = -0.12
    return dict(cam=Cam(28), cr=cr, l=l, stamp=stamp)


def u5(s, T):
    for i, k in enumerate(s["cr"]):
        k.pose(T, armR=(1.4 + 0.2 * math.sin(T * 10 + i), 0), bob=0)
        k.root.location.z = abs(math.sin(T * 9 + i)) * 0.5
        k.body.rotation_euler.x = 0.15 * math.sin(T * 9 + i)
    s["l"].pose(T, head=(-0.3, 0), bob=0.3)
    k = ramp(T, 18.0, 18.25)
    s["stamp"].scale = ((4 - 3 * k) if T > 18.0 else 0,) * 3
    shake = 0.25 if 18.25 < T < 18.5 else 0
    s["cam"].at(lerp((0, -18, 7), (0, -14, 6), ramp(T, 15.3, 20)), (0, 0, 4), shake)


def b6():
    world((200, 200, 190), 1.0, 2.0)
    box((40, 1, 18), (0, 8, 9), M((215, 210, 195)), bevel=0)
    box((40, 40, 1), (0, 0, -0.5), GRID((150, 110, 70), scale=0.5, mortar=0.02, row=0.3, width=3, flat=True), bevel=0)
    box((12, 0.4, 5.5), (0, 7.4, 7), M((40, 80, 55), 0.8))
    box((12.6, 0.3, 6.1), (0, 7.55, 7), M((130, 90, 50)))
    text3d("NORMAL CLASS", (0, 7.1, 7.5), 1.1, M((240, 240, 240), emit=0.3), 0.05)
    for x in (-6, 6):
        for y in (-3, 2):
            box((3, 2, 0.3), (x, y, 2.4), M((170, 120, 70)))
            for dx in (-1.2, 1.2):
                box((0.25, 0.25, 2.4), (x + dx, y, 1.2), M((90, 90, 90)), bevel=0.02)
    l = leo((0, 0, 0), face="sad")
    qs = [text3d("?", (x, 0.5, 9), 2.0, M((255, 220, 60), emit=1.2), 0.3) for x in (-3, 0, 3)]
    return dict(cam=Cam(30), l=l, qs=qs)


def u6(s, T):
    s["l"].pose(T, armR=(2.4, -0.4) if T > 21.0 else (0, 0), head=(0, 0.3 * math.sin(T * 1.5)))
    s["l"].set_face("shock" if T > 22.38 else "sad")
    for i, q in enumerate(s["qs"]):
        q.scale = (ramp(T, 22.3 + i * 0.15, 22.6 + i * 0.15),) * 3
        q.location.z = 8 + 0.4 * math.sin(T * 3 + i)
        q.rotation_euler.z = 0.3 * math.sin(T * 2 + i)
    s["cam"].at(lerp((5, -13, 6), (0, -11, 5.5), ramp(T, 20.1, 23.6)), (0, 0, 5))


def b7():
    world((120, 25, 40), 0.7, 1.5, (255, 120, 120))
    baseplate((60, 60, 70))
    city(True)
    v = villain((0, 0, 0))
    ring = cyl(4, 0.2, (0, 0, 0.1), GLOW((200, 60, 255), 4, 0.8), None, 4)
    return dict(cam=Cam(24), v=v, ring=ring)


def u7(s, T):
    land = ramp(T, 24.4, 24.75)
    v = s["v"]
    v.pose(T, lift=(1 - land) * 25, armL=(0.6, 1.2 * ramp(T, 25.7, 26)), armR=(0.6, 1.2 * ramp(T, 25.7, 26)),
           kneel=0.5 * (1 - ramp(T, 24.75, 25.3)) if T > 24.7 else 0)
    s["ring"].scale = ((ramp(T, 24.75, 25.3) * 1.1),) * 2 + (1,)
    shake = 0.5 * (1 - ramp(T, 24.75, 25.4)) if T > 24.75 else 0
    s["cam"].at(lerp((0, -16, 1.5), (0, -13, 2), ramp(T, 23.6, 27.6)), (0, 0, 6), shake)


def b8():
    world((120, 25, 40), 0.7, 1.5, (255, 120, 120))
    baseplate((60, 60, 70))
    city(True)
    v = villain((0, 3, 0), scale=1.15)
    hs = [Avatar((-5, -2, 0), FIRE, hair=(180, 30, 0), scale=0.85, rot=-0.4),
          Avatar((0, -3.5, 0), FLY, hair=(240, 230, 200), scale=0.85),
          jake((5, -2, 0), scale=0.85, rot=0.4)]
    orbs = [orb(PCOL[k]) for k in ("fire", "fly", "web")]
    return dict(cam=Cam(26), v=v, hs=hs, orbs=orbs)


DRAIN_T = (28.12, 28.82, 29.74)


def u8(s, T):
    s["v"].pose(T, armL=(1.2, 0.8), armR=(1.2, 0.8))
    for h, o, t0 in zip(s["hs"], s["orbs"], DRAIN_T):
        k = ramp(T, t0, t0 + 0.7)
        h.set_face("shock" if T < t0 + 0.7 else "sad")
        h.pose(T, lie=ramp(T, t0 + 0.5, t0 + 1.0) * -1, bob=0 if T > t0 else 1, shake=0.08 if t0 < T < t0 + .6 else 0)
        hx, hy, _ = h.base
        if 0 < k < 1:
            o.location = (hx + (0 - hx) * k, hy + (3 - hy) * k, 3 + 3 * math.sin(PI * k))
        else:
            o.location = (0, 0, -50)
    s["cam"].at(lerp((0, -20, 9), (0, -17, 7), ramp(T, 27.6, 31.4)), (0, 0, 3))


def b9():
    world((120, 25, 40), 0.7, 1.5, (255, 120, 120))
    baseplate((60, 60, 70))
    city(True)
    v = villain((2.6, 0, 0), scale=1.15, rot=-PI / 2 + 0.25, aura=False)
    l = leo((-2.6, 0, 0), face="determined", rot=PI / 2 - 0.25)
    glow = sphere(3.0, (-2.6, 0, 3), GLOW((120, 230, 255), 2.5, 0.2))
    return dict(cam=Cam(30), v=v, l=l, glow=glow)


def u9(s, T):
    grab = T > 32.4
    scream = T > 33.2
    v = s["v"]
    v.base = (2.6 - 0.6 * ramp(T, 31.5, 32.4), 0, 0)
    v.pose(T, armR=(PI / 2, 0) if grab else (0.3, 0), shake=0.15 if scream else 0, walk=T if T < 32.4 else 0)
    v.set_face("scream" if scream else "evil")
    s["l"].pose(T, armL=(PI / 2 * 0.8, 0) if grab else (0, 0), shake=0.05 if scream else 0)
    s["l"].set_face("determined" if not scream else "angry")
    s["glow"].scale = ((ramp(T, 33.2, 33.6) * (1 + 0.1 * math.sin(T * 30))) or 0.001,) * 3
    s["cam"].at((0, -17, 5) if not scream else (0, -14, 5), (0, 0, 4), 0.25 if scream else 0)


def b10():
    world((120, 25, 40), 0.7, 1.5, (255, 120, 120))
    baseplate((60, 60, 70))
    city(True)
    v = villain((0, 3, 0), face="scream", scale=1.15)
    hs = [Avatar((-6, -3, 0), FIRE, hair=(180, 30, 0), scale=0.85, rot=-0.5),
          Avatar((0, -5, 0), FLY, hair=(240, 230, 200), scale=0.85),
          jake((6, -3, 0), scale=0.85, rot=0.5)]
    orbs = [orb(PCOL[k], 0.5) for k in ("fire", "fly", "web") for _ in range(4)]
    return dict(cam=Cam(26), v=v, hs=hs, orbs=orbs)


def u10(s, T):
    s["v"].pose(T, armL=(0.4, 2.4), armR=(0.4, 2.4), shake=0.25)
    for i, o in enumerate(s["orbs"]):
        h = s["hs"][i // 4]
        k = ramp(T, 34.2 + (i % 4) * 0.35 + (i // 4) * 0.2, 35.5 + (i % 4) * 0.35 + (i // 4) * 0.2)
        hx, hy, _ = h.base
        if 0 < k < 1:
            o.location = (hx * k + math.sin(i + T * 6) * 0.6 * (1 - k), 3 + (hy - 3) * k,
                          4 + 6 * math.sin(PI * k))
        else:
            o.location = (0, 0, -50)
    for i, h in enumerate(s["hs"]):
        up = ramp(T, 35.8 + i * 0.2, 36.5 + i * 0.2)
        h.pose(T, lie=-(1 - up), bob=up)
        h.set_face("grin" if up > 0.9 else "sad")
    s["cam"].at(lerp((0, -22, 8), (0, -18, 6), ramp(T, 33.9, 37.6)), (0, 0, 4), 0.12)


def b11():
    world((255, 170, 130), 1.0, 3.0, (255, 190, 140), (70, 0, 60))
    baseplate()
    city(False)
    l = leo((0, 0, 0), face="smile")
    fr = kids([((-5, 2, 0), 0.3), ((5, 2, 0), -0.3), ((-2.8, 4, 0), 0.1), ((2.8, 4, 0), -0.1)])
    heart = empty((0, 0, 10.5))
    hm = M((235, 30, 70), 0.25, emit=1.0)
    sphere(1.3, (-0.9, 0, 0.5), hm, heart)
    sphere(1.3, (0.9, 0, 0.5), hm, heart)
    c = box((2.2, 1.6, 2.2), (0, 0, -0.7), hm, heart, 0.3)
    c.rotation_euler.y = PI / 4
    return dict(cam=Cam(28), l=l, fr=fr, heart=heart)


def u11(s, T):
    s["l"].pose(T)
    for i, k in enumerate(s["fr"]):
        k.pose(T + i)
    p = 1 + 0.12 * abs(math.sin(T * 5))
    s["heart"].scale = (p * ramp(T, 38.2, 38.6),) * 3
    s["heart"].rotation_euler.z = 0.3 * math.sin(T)
    s["cam"].at(lerp((0, -20, 5), (0, -15, 6), ramp(T, 37.6, 40.3)), (0, 0, 6))


def b12():
    world((150, 200, 255), 1.0)
    baseplate()
    city(False)
    l = leo((0, 0, 0), face="determined")
    fr = kids([((-4.5, 1, 0), 0.2), ((4.5, 1, 0), -0.2), ((-2.5, 3, 0), 0), ((2.5, 3, 0), 0)])
    dome = sphere(1, (0, 1, 0), GLOW((110, 220, 255), 1.5, 0.18))
    return dict(cam=Cam(26), l=l, fr=fr, dome=dome)


def u12(s, T):
    s["l"].pose(T, armL=(0, 2.8), armR=(0, 2.8))
    for i, k in enumerate(s["fr"]):
        k.pose(T + i)
        k.set_face("shock" if T < 41.2 else "grin")
    r = 0.01 + 9 * ramp(T, 40.6, 41.3) + 0.15 * math.sin(T * 8)
    s["dome"].scale = (r, r, r)
    s["cam"].at(lerp((0, -22, 6), (0, -26, 10), ramp(T, 40.3, 42.1)), (0, 0, 4))


def b13():
    world((170, 190, 215), 1.0, 2.5)
    baseplate((80, 80, 90))
    city(False)
    v = villain((0, 0, 0), face="evil", aura=True)
    grey = villain((0, 0, -100), face="sad", aura=False)
    for o in grey.root.children_recursive:
        if o.type == "MESH" and o.name.startswith("box"):
            o.data.materials[0] = M((120, 120, 125))
    grey.base = (0, 0, 0)
    return dict(cam=Cam(30), v=v, g=grey)


def u13(s, T):
    down = T > 42.3
    s["v"].root.location.z = -100 if down else 0
    if not down:
        s["v"].pose(T, shake=0.1)
    else:
        s["g"].pose(T, kneel=ramp(T, 42.3, 42.8), head=(-0.4, 0), bob=0)
    s["cam"].at(lerp((0, -12, 5), (0, -20, 8), ramp(T, 42.1, 45.2)), (0, 0, 3))


def b14():
    world((255, 180, 130), 1.0, 3.0, (255, 200, 150), (70, 0, 60))
    baseplate((80, 80, 90))
    city(False)
    l = leo((2.5, 0, 0), rot=-0.5)
    j = jake((-12, 0, 0), rot=PI / 2)
    return dict(cam=Cam(30), l=l, j=j)


def u14(s, T):
    k = ramp(T, 45.24, 45.95)
    j = s["j"]
    j.base = (-12 + 10.5 * k, 0, 0)
    j.root.rotation_euler.z = PI / 2 * (1 - ramp(T, 45.8, 46.1)) + 0.5 * ramp(T, 45.8, 46.1)
    j.pose(T, walk=T if k < 1 else 0)
    j.set_face("smile")
    s["l"].pose(T)
    s["l"].set_face("smile" if T < 47 else "grin")
    s["cam"].at((0, -13, 5), (-0.5 + j.base[0] * 0.15, 0, 4.5))


def b15():
    world((255, 150, 90), 1.0, 3.5, (255, 180, 120), (80, 0, 200))
    baseplate((80, 80, 90))
    city(False)
    sphere(6, (0, 60, 12), GLOW((255, 220, 150), 4))
    l = leo((0, 0, 0), face="determined")
    j = jake((-4, 1.5, 0), rot=0.3)
    txt = text3d("NEVER\nPOWERLESS", (0, 2, 10.5), 1.0, M((120, 230, 255), emit=2.0), 0.3)
    return dict(cam=Cam(32), l=l, j=j, txt=txt)


def u15(s, T):
    s["l"].pose(T)
    s["l"].set_face("smile" if T > 49.2 else "determined")
    s["j"].pose(T)
    s["txt"].scale = (ramp(T, 49.2, 49.6),) * 3
    a = -PI / 2 + 0.35 * ramp(T, 47.6, 51.5)
    r = 9 + 6 * ramp(T, 48.8, 51.5)
    s["cam"].at((math.cos(a) * r, math.sin(a) * r, 4.5 + ramp(T, 48.8, 51.5) * 3), (0, 0, 4.8 + ramp(T, 48.8, 51) * 2))


SHOTS = [(b0, u0), (b1, u1), (b2, u2), (b3, u3), (b4, u4), (b5, u5), (b6, u6), (b7, u7), (b8, u8), (b9, u9),
         (b10, u10), (b11, u11), (b12, u12), (b13, u13), (b14, u14), (b15, u15)]


# ---------------------------------------------------------------- render + compose
def setup_render():
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 12
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 4
    sc.render.resolution_x, sc.render.resolution_y = RW, RH
    sc.render.use_persistent_data = True
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.render.image_settings.file_format = "PNG"


def shot_at(T, total):
    i = max(k for k, s in enumerate(SHOT_STARTS) if s <= T)
    return i


def caption_chunks():
    chunks, cur = [], []
    for w in WORDS:
        cur.append(w)
        if len(cur) == 3 or w["w"][-1] in ".,?!":
            chunks.append(cur); cur = []
    if cur:
        chunks.append(cur)
    return chunks


def draw_caption(img, T, chunks):
    cur = None
    for i, c in enumerate(chunks):
        end = chunks[i + 1][0]["s"] if i + 1 < len(chunks) else c[-1]["e"] + 1
        if c[0]["s"] <= T < end:
            cur = c
    if not cur:
        return
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 96)
    words = [w["w"].upper() for w in cur]
    widths = [d.textlength(w + " ", font=f) for w in words]
    x = (OUT_W - sum(widths)) / 2
    for w, wd, info in zip(words, widths, cur):
        active = info["s"] <= T
        d.text((x, 1440), w, font=f, fill=(255, 225, 40) if active and T < info["e"] + 0.15 else (255, 255, 255),
               stroke_width=12, stroke_fill=(0, 0, 0))
        x += wd


def run(preview=False):
    os.makedirs(BUILD, exist_ok=True)
    make_faces()
    setup_render()
    voice = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                           "-of", "csv=p=0", VOICE]))
    total = voice + 2.0
    n = int(total * FPS)
    ends = SHOT_STARTS[1:] + [total]
    if preview:
        frames = [int((a + (b - a) * 0.75) * FPS) for a, b in zip(SHOT_STARTS, ends)]
        fdir = f"{BUILD}/preview"
    else:
        frames = range(n)
        fdir = f"{BUILD}/frames"
    os.makedirs(fdir, exist_ok=True)
    cur, st = None, None
    sc = bpy.context.scene
    for fr in frames:
        path = f"{fdir}/{fr:05d}.png"
        if os.path.exists(path) and not preview:
            continue
        T = fr / FPS
        i = shot_at(T, total)
        if i != cur:
            reset()
            random.seed(i)
            st = SHOTS[i][0]()
            cur = i
        random.seed(fr)
        SHOTS[i][1](st, T)
        sc.render.filepath = os.path.abspath(path)
        bpy.ops.render.render(write_still=True)
        print(f"frame {fr}/{n} shot {i}", flush=True)
    if preview:
        return
    chunks = caption_chunks()
    ff = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}",
         "-r", str(FPS), "-i", "-", "-i", VOICE, "-i", MUSIC, "-filter_complex",
         f"[2:a]volume=0.15,afade=t=out:st={voice}:d=2[m];[1:a]apad[v];"
         f"[v][m]amix=inputs=2:duration=longest:normalize=0,atrim=0:{total}[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-shortest", OUT], stdin=subprocess.PIPE)
    for fr in range(n):
        img = Image.open(f"{fdir}/{fr:05d}.png").convert("RGB").resize((OUT_W, OUT_H), Image.LANCZOS)
        draw_caption(img, fr / FPS, chunks)
        ff.stdin.write(img.tobytes())
    ff.stdin.close()
    ff.wait()
    print("Saved", OUT)


if __name__ == "__main__":
    run(preview="preview" in sys.argv)
