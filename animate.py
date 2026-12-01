"""Render a Roblox-style animated short for the voiceover story.

Usage: python3 animate.py   ->  animation.mp4 (1080x1920, voice + bg music)
Needs: Pillow, ffmpeg. Uses voiceover.mp3 and music/bg_music.mp3.
"""
import math, random, subprocess, re

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 24
VOICE, MUSIC, OUT = "voiceover.mp3", "music/bg_music.mp3", "animation.mp4"
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"

LINES = [
    "In this world, on your 13th birthday, your biggest fear becomes your power.",
    "Kids afraid of fire can shoot flames. Kids afraid of heights can fly.",
    "Everyone at school gets cool powers. Jake was afraid of spiders, so now he shoots webs.",
    "Then it was Leo's birthday. The whole class gathered around to watch...",
    "...and nothing happened.",
    "\"Bro has NO power!\" Everyone laughed. The teacher marked him as Powerless and moved him to the normal class.",
    "Leo didn't get it. He was scared of lots of things. Why didn't anything happen?",
    "A month later, a villain attacked the city. He could steal powers just by touching people.",
    "He drained the fire kid. The flying kid. Even Jake. Every hero went down.",
    "Then he got to Leo. He grabbed his arm... and screamed.",
    "His stolen powers started ripping out of him, flying back to their owners.",
    "Because Leo's biggest fear was losing the people he cares about.",
    "His power was protecting everyone else's.",
    "The villain dropped to his knees, powerless. The whole city went silent.",
    "Jake walked up to him. \"So... you were never powerless.\"",
    "\"No. I just never needed it until now.\"",
]


def probe(path):
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]))


def pauses(path):
    err = subprocess.run(["ffmpeg", "-i", path, "-af", "silencedetect=n=-35dB:d=0.25", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]


def line_times(dur):
    """Estimate start time of each line: proportional to text length, snapped to detected pauses."""
    w = [len(l) for l in LINES]
    total = sum(w)
    starts = [dur * sum(w[:i]) / total for i in range(len(LINES))]
    anchors = {0: 0.0, len(LINES): dur}
    for p in pauses(VOICE):
        i = min(range(1, len(LINES)), key=lambda k: abs(starts[k] - p))
        if abs(starts[i] - p) < 4:
            anchors[i] = p
    keys = sorted(anchors)
    out = [0.0] * (len(LINES) + 1)
    for a, b in zip(keys, keys[1:]):
        seg = sum(w[a:b])
        for i in range(a, b + 1):
            out[i] = anchors[a] + (anchors[b] - anchors[a]) * sum(w[a:i]) / seg
    return out


# ---------- drawing helpers ----------
SKIN = (245, 205, 60)  # classic blocky yellow


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def sky(d, top, bot):
    for y in range(0, H, 8):
        t = y / H
        d.rectangle([0, y, W, y + 8], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))


def ground(d, col, y=1450):
    d.rectangle([0, y, W, H], fill=col)
    for x in range(0, W, 120):
        d.line([x, y, x, H], fill=tuple(max(0, c - 18) for c in col), width=3)


def school(d):
    sky(d, (120, 190, 255), (200, 230, 255))
    d.rectangle([90, 700, 990, 1450], fill=(190, 80, 60))
    d.polygon([(60, 700), (540, 470), (1020, 700)], fill=(110, 50, 40))
    for r in range(2):
        for c in range(4):
            x, y = 160 + c * 210, 780 + r * 260
            d.rectangle([x, y, x + 140, y + 170], fill=(170, 220, 255), outline=(240, 240, 240), width=8)
    d.rectangle([460, 1250, 620, 1450], fill=(90, 50, 30))
    ground(d, (90, 180, 80))


def city(d, t, dark=False):
    top, bot = ((60, 10, 40), (200, 50, 40)) if dark else ((120, 190, 255), (255, 210, 160))
    sky(d, top, bot)
    rnd = random.Random(3)
    x = -40
    while x < W:
        bw, bh = rnd.randint(130, 220), rnd.randint(350, 900)
        col = (40, 30, 50) if dark else (110, 120, 150)
        d.rectangle([x, 1450 - bh, x + bw, 1450], fill=col)
        for wy in range(1450 - bh + 30, 1420, 70):
            for wx in range(x + 20, x + bw - 30, 50):
                lit = rnd.random() < 0.5
                d.rectangle([wx, wy, wx + 26, wy + 36],
                            fill=((255, 200, 80) if lit else (30, 30, 40)) if dark else (200, 225, 255))
        x += bw + 10
    ground(d, (70, 70, 80))


def char(d, x, y, s=1.0, shirt=(40, 120, 220), pants=(40, 50, 70), skin=SKIN, face="smile",
         arm_l=0.0, arm_r=0.0, walk=0.0, hair=None, kneel=False):
    """Blocky avatar. (x, y) = feet centre. Arm angles in radians (0 = down, pi = up)."""
    u = 60 * s
    leg_h = 0 if kneel else 2 * u
    sw = math.sin(walk) * 0.35 * u
    # legs
    if not kneel:
        d.rectangle([x - u + sw, y - leg_h, x - 2, y], fill=pants)
        d.rectangle([x + 2 - sw, y - leg_h, x + u - sw, y], fill=pants)
    else:
        d.rectangle([x - u, y - 0.6 * u, x + u, y], fill=pants)
    ty = y - leg_h - (0.6 * u if kneel else 0)
    d.rectangle([x - u, ty - 2 * u, x + u, ty], fill=shirt)
    # arms
    for side, ang in ((-1, arm_l), (1, arm_r)):
        sx, sy = x + side * 1.5 * u, ty - 1.85 * u
        ln = 1.9 * u
        ex, ey = sx + side * math.sin(ang) * ln, sy + math.cos(ang) * ln
        d.line([sx, sy, ex, ey], fill=skin, width=int(u * 0.95))
    # head
    hy = ty - 2 * u
    d.rounded_rectangle([x - 0.75 * u, hy - 1.4 * u, x + 0.75 * u, hy], radius=int(u * 0.25), fill=skin)
    if hair:
        d.rectangle([x - 0.8 * u, hy - 1.5 * u, x + 0.8 * u, hy - 1.05 * u], fill=hair)
    ex, ey, er = 0.28 * u, hy - 0.85 * u, 0.1 * u
    if face == "angry":
        d.line([x - ex - er * 2, ey - er * 3, x - ex + er * 2, ey - er], fill=(0, 0, 0), width=int(u * .08))
        d.line([x + ex + er * 2, ey - er * 3, x + ex - er * 2, ey - er], fill=(0, 0, 0), width=int(u * .08))
    for sx in (-ex, ex):
        if face == "shock":
            d.ellipse([x + sx - er * 1.6, ey - er * 1.6, x + sx + er * 1.6, ey + er * 1.6], fill=(255, 255, 255),
                      outline=(0, 0, 0), width=3)
        elif face == "laugh":
            d.arc([x + sx - er * 1.5, ey - er, x + sx + er * 1.5, ey + er * 1.5], 180, 360, fill=(0, 0, 0), width=4)
        else:
            d.ellipse([x + sx - er, ey - er * 1.4, x + sx + er, ey + er * 1.4], fill=(0, 0, 0))
    my = hy - 0.4 * u
    if face in ("smile", "angry"):
        d.arc([x - 0.3 * u, my - 0.25 * u, x + 0.3 * u, my + 0.1 * u], 20 if face == "smile" else 200,
              160 if face == "smile" else 340, fill=(0, 0, 0), width=int(u * .07))
    elif face in ("laugh", "scream", "shock"):
        r = 0.22 * u if face != "shock" else 0.12 * u
        d.ellipse([x - r, my - r, x + r, my + r * 1.3], fill=(60, 0, 0))
    elif face == "sad":
        d.arc([x - 0.25 * u, my - 0.05 * u, x + 0.25 * u, my + 0.25 * u], 200, 340, fill=(0, 0, 0), width=int(u * .07))
    else:  # neutral
        d.line([x - 0.2 * u, my, x + 0.2 * u, my], fill=(0, 0, 0), width=int(u * .07))
    return hy - 1.4 * u  # top of head


def text_c(d, xy, txt, size, fill=(255, 255, 255), stroke=8):
    f = ImageFont.truetype(FONT, size)
    d.text(xy, txt, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=(0, 0, 0))


def flames(d, x, y, t, dx=1, length=420):
    for i in range(14):
        k = (t * 3 + i / 14) % 1
        px, py = x + dx * k * length, y + math.sin(i * 7 + t * 20) * 40 * k
        r = 20 + 50 * k
        d.ellipse([px - r, py - r, px + r, py + r], fill=(255, int(220 - 160 * k), 0))


def web(d, x0, y0, x1, y1):
    d.line([x0, y0, x1, y1], fill=(240, 240, 240), width=6)
    for a in range(8):
        ang = a * math.pi / 4
        d.line([x1, y1, x1 + math.cos(ang) * 90, y1 + math.sin(ang) * 90], fill=(240, 240, 240), width=4)
    for r in (35, 70):
        d.ellipse([x1 - r, y1 - r, x1 + r, y1 + r], outline=(240, 240, 240), width=4)


def orb(d, x, y, r, col):
    for k in range(4, 0, -1):
        rr = r * k / 2.5
        c = tuple(int(col[i] * (0.4 + 0.15 * k)) for i in range(3))
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=c if k > 1 else (255, 255, 255))


FIRE, FLY, JAKE, LEO, VILLAIN = (230, 60, 30), (90, 200, 240), (30, 30, 30), (40, 160, 90), (90, 20, 120)
POWER_COL = {"fire": (255, 120, 0), "fly": (120, 220, 255), "web": (230, 230, 230)}


# ---------- scenes: f(d, t, p) where t = seconds into scene, p = 0..1 progress ----------
def s_intro(d, t, p):
    sky(d, (40, 20, 80), (230, 120, 170))
    ground(d, (60, 40, 90))
    d.rectangle([340, 1150, 740, 1450], fill=(250, 230, 240))
    d.rectangle([340, 1150, 740, 1200], fill=(240, 120, 170))
    for i in range(5):
        cx = 400 + i * 70
        d.rectangle([cx, 1060, cx + 18, 1150], fill=(120, 200, 255))
        fl = 12 + 6 * math.sin(t * 15 + i)
        d.ellipse([cx - 6, 1035 - fl, cx + 24, 1060], fill=(255, 200, 40))
    text_c(d, (540, 820), "13", int(380 + 30 * math.sin(t * 4)), fill=(255, 220, 60), stroke=14)
    text_c(d, (540, 480), "FEAR = POWER", 110, fill=(255, 80, 80))


def s_fire_fly(d, t, p):
    school(d)
    char(d, 300, 1600, 1.1, shirt=FIRE, face="smile", arm_r=math.pi / 2, hair=(200, 30, 0))
    flames(d, 470, 1110, t, 1, 560)
    fy = 1500 - 500 * ease(p * 1.5) + 20 * math.sin(t * 5)
    top = char(d, 820, fy, 0.8, shirt=FLY, face="smile", arm_l=math.pi * 0.85, arm_r=math.pi * 0.85)
    for side in (-1, 1):
        d.polygon([(820, fy - 280), (820 + side * 240, fy - 420 + 30 * math.sin(t * 12)), (820 + side * 80, fy - 160)],
                  fill=(255, 255, 255))


def s_jake(d, t, p):
    school(d)
    char(d, 260, 1650, 1.2, shirt=JAKE, pants=(150, 20, 20), face="smile", arm_r=math.pi / 2, hair=(40, 20, 0))
    k = ease(p * 2)
    web(d, 460, 1140, 460 + 450 * k, 1140 - 500 * k)
    for i in range(3):
        sx, sy = 700 + i * 120, 1580 + 10 * math.sin(t * 9 + i)
        d.ellipse([sx - 25, sy - 18, sx + 25, sy + 18], fill=(20, 20, 20))
        for l in range(4):
            d.line([sx - 20, sy, sx - 50, sy - 20 + l * 14], fill=(20, 20, 20), width=4)
            d.line([sx + 20, sy, sx + 50, sy - 20 + l * 14], fill=(20, 20, 20), width=4)
    text_c(d, (540, 560), "JAKE", 120, fill=(255, 255, 255))


def crowd(d, t, face="smile", laugh=False):
    cols = [FIRE, FLY, JAKE, (220, 180, 40), (200, 90, 200), (90, 90, 220)]
    for i, (x, y) in enumerate([(120, 1560), (300, 1520), (780, 1520), (960, 1560), (200, 1700), (880, 1700)]):
        bob = 12 * math.sin(t * (14 if laugh else 3) + i) if laugh else 0
        char(d, x, y + bob, 0.75, shirt=cols[i], face=face, arm_l=0.3 if laugh else 0, arm_r=0.3 if laugh else 0)


def s_gather(d, t, p):
    school(d)
    crowd(d, t, face="shock")
    char(d, 540, 1620, 1.1, shirt=LEO, face="smile", hair=(90, 50, 20))
    text_c(d, (540, 560), "LEO TURNS 13", 100, fill=(255, 230, 80))
    for i in range(20):
        cx = (i * 97 + t * 200 * (1 + i % 3)) % W
        cy = (i * 211 + t * 300) % 1400
        d.rectangle([cx, cy, cx + 18, cy + 30], fill=[(255, 80, 80), (80, 200, 255), (255, 220, 60)][i % 3])


def s_nothing(d, t, p):
    school(d)
    crowd(d, t, face="neutral")
    char(d, 540, 1620, 1.1, shirt=LEO, face="neutral", hair=(90, 50, 20))
    dots = "." * (1 + int(t * 3) % 3)
    text_c(d, (540, 600), dots, 260)


def s_laugh(d, t, p):
    school(d)
    crowd(d, t, face="laugh", laugh=True)
    char(d, 540, 1620, 1.1, shirt=LEO, face="sad", hair=(90, 50, 20))
    text_c(d, (540, 560), "BRO HAS NO POWER!", 90, fill=(255, 255, 255))
    for i in range(4):
        text_c(d, (180 + i * 240, 760 + 40 * math.sin(t * 8 + i)), "HA", 90, fill=(255, 220, 60))
    if p > 0.45:
        k = ease((p - 0.45) * 5)
        img_scale = 1.8 - 0.8 * k
        text_c(d, (540, 1000), "POWERLESS", int(150 * img_scale), fill=(230, 30, 30), stroke=12)


def s_confused(d, t, p):
    sky(d, (90, 100, 130), (150, 160, 180))
    d.rectangle([0, 0, W, 1450], fill=(200, 200, 190))
    d.rectangle([150, 450, 930, 900], fill=(40, 80, 50), outline=(130, 90, 50), width=20)
    text_c(d, (540, 600), "NORMAL CLASS", 80, fill=(240, 240, 240), stroke=0)
    ground(d, (150, 110, 70))
    char(d, 540, 1650, 1.2, shirt=LEO, face="sad", arm_r=math.pi * 0.85, hair=(90, 50, 20))
    for i in range(3):
        text_c(d, (300 + i * 240, 1000 - 30 * math.sin(t * 3 + i)), "?", 160, fill=(255, 230, 80))


def villain(d, x, y, t, face="angry", s=1.4, arm_r=0.0, arm_l=0.0, kneel=False, grey=False):
    col = (110, 110, 110) if grey else VILLAIN
    if not grey:
        r = 330 + 20 * math.sin(t * 6)
        d.ellipse([x - r, y - 2 * r + 100, x + r, y + 60], outline=(200, 60, 255), width=10)
    char(d, x, y, s, shirt=col, pants=(20, 10, 30), skin=(160, 160, 170) if grey else (200, 190, 210),
         face=face, arm_l=arm_l, arm_r=arm_r, kneel=kneel, hair=(0, 0, 0))


def s_villain(d, t, p):
    city(d, t, dark=True)
    shake = 8 * math.sin(t * 40)
    villain(d, 540 + shake, 1650, t, arm_r=math.pi * 0.6)
    text_c(d, (540, 560), "POWER THIEF", 120, fill=(220, 120, 255))


def s_drain(d, t, p):
    city(d, t, dark=True)
    villain(d, 540, 1450, t, s=1.1)
    heroes = [(170, FIRE, "fire"), (540, FLY, "fly"), (910, JAKE, "web")]
    for i, (x, col, pw) in enumerate(heroes):
        k = ease((p - i / 3) * 3)
        down = k > 0.95
        char(d, x, 1800, 0.75, shirt=col, face="shock" if not down else "sad", kneel=down)
        if 0 < k < 1:
            ox, oy = x + (540 - x) * k, 1650 + (1150 - 1650) * k
            orb(d, ox, oy, 40, POWER_COL[pw])


def s_grab(d, t, p):
    city(d, t, dark=True)
    shake = 14 * math.sin(t * 50) if p > 0.5 else 0
    villain(d, 720 + shake, 1650, t, face="scream" if p > 0.5 else "angry", arm_l=math.pi * 0.45, s=1.2)
    char(d, 300, 1650, 1.0, shirt=LEO, face="angry", arm_r=math.pi * 0.45, hair=(90, 50, 20))
    if p > 0.5:
        text_c(d, (540, 450), "AAAHHH!", 170, fill=(255, 60, 60), stroke=12)


def s_rip(d, t, p):
    city(d, t, dark=True)
    villain(d, 540 + 12 * math.sin(t * 60), 1450, t, face="scream", s=1.1)
    for i, (tx, pw) in enumerate([(120, "fire"), (540, "fly"), (960, "web")] * 3):
        k = ease((p * 1.4 - i * 0.05))
        ox = 540 + (tx - 540) * k + 40 * math.sin(t * 7 + i)
        oy = 1150 + (1750 - 1150) * k - 500 * math.sin(math.pi * k)
        orb(d, ox, oy, 45, POWER_COL[pw])
    for x, col in ((120, FIRE), (540, FLY), (960, JAKE)):
        char(d, x, 1880, 0.6, shirt=col, face="shock")


def s_heart(d, t, p):
    sky(d, (255, 180, 120), (255, 120, 150))
    ground(d, (90, 160, 90))
    for x, col in ((180, FIRE), (900, JAKE), (320, FLY), (760, (200, 90, 200))):
        char(d, x, 1700, 0.75, shirt=col, face="smile")
    char(d, 540, 1650, 1.2, shirt=LEO, face="smile", hair=(90, 50, 20))
    s = 1 + 0.12 * math.sin(t * 6)
    cx, cy, r = 540, 650, 110 * s
    d.ellipse([cx - 2 * r, cy - r, cx, cy + r], fill=(240, 40, 70))
    d.ellipse([cx, cy - r, cx + 2 * r, cy + r], fill=(240, 40, 70))
    d.polygon([(cx - 2 * r + 8, cy + 20), (cx + 2 * r - 8, cy + 20), (cx, cy + 2.4 * r)], fill=(240, 40, 70))


def s_shield(d, t, p):
    city(d, t)
    for x, col in ((200, FIRE), (380, FLY), (700, JAKE), (880, (200, 90, 200))):
        char(d, x, 1700, 0.75, shirt=col, face="smile")
    char(d, 540, 1680, 1.0, shirt=LEO, face="smile", arm_l=math.pi * 0.9, arm_r=math.pi * 0.9, hair=(90, 50, 20))
    r = 200 + 600 * ease(p * 1.5)
    for w in range(3):
        d.ellipse([540 - r - w * 12, 1600 - r - w * 12, 540 + r + w * 12, 1600 + r + w * 12],
                  outline=(120, 230, 255), width=8)
    text_c(d, (540, 560), "PROTECTOR", 130, fill=(120, 230, 255))


def s_kneel(d, t, p):
    city(d, t)
    villain(d, 540, 1650, t, face="sad", kneel=True, grey=True, s=1.2)
    text_c(d, (540, 450), "POWERLESS", 140, fill=(200, 200, 200))


def s_jake_walk(d, t, p):
    city(d, t)
    char(d, 760, 1650, 1.1, shirt=LEO, face="smile", hair=(90, 50, 20))
    jx = 100 + 300 * ease(p * 1.6)
    char(d, jx, 1650, 1.1, shirt=JAKE, pants=(150, 20, 20), face="smile", walk=t * 8 if p < 0.6 else 0,
         hair=(40, 20, 0))


def s_end(d, t, p):
    sky(d, (255, 140, 80), (255, 220, 140))
    d.ellipse([340, 900, 740, 1300], fill=(255, 240, 180))
    ground(d, (70, 70, 80))
    char(d, 540, 1700, 1.4, shirt=LEO, face="smile", hair=(90, 50, 20))
    if p > 0.6:
        text_c(d, (540, 400), "NEVER POWERLESS", 100, fill=(255, 255, 255))


SCENES = [s_intro, s_fire_fly, s_jake, s_gather, s_nothing, s_laugh, s_confused, s_villain,
          s_drain, s_grab, s_rip, s_heart, s_shield, s_kneel, s_jake_walk, s_end]


def caption(d, txt):
    f = ImageFont.truetype(FONT, 64)
    words, rows, cur = txt.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=f) > W - 140:
            rows.append(cur)
            cur = w
        else:
            cur = trial
    rows.append(cur)
    box_h = len(rows) * 80 + 40
    d.rounded_rectangle([40, 60, W - 40, 60 + box_h], radius=30, fill=(0, 0, 0, 160))
    for i, r in enumerate(rows):
        d.text((W / 2, 100 + i * 80 + 20), r, font=f, fill=(255, 255, 255), anchor="mm")


def main():
    voice = probe(VOICE)
    total = voice + 2.0
    times = line_times(voice)
    times[-1] = total
    n = int(total * FPS)
    ff = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-i", VOICE, "-i", MUSIC, "-filter_complex",
         f"[2:a]volume=0.15,afade=t=out:st={voice}:d=2[m];[1:a]apad[v];[v][m]amix=inputs=2:duration=longest:normalize=0,atrim=0:{total}[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-shortest", OUT], stdin=subprocess.PIPE)
    for fr in range(n):
        tt = fr / FPS
        i = max(k for k in range(len(LINES)) if times[k] <= tt)
        st, en = times[i], times[i + 1]
        img = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(img, "RGBA")
        SCENES[i](d, tt - st, (tt - st) / max(en - st, 0.01))
        caption(d, LINES[i])
        fade = min(1, (tt - st) * 6)  # quick fade-in from black per scene
        if fade < 1:
            d.rectangle([0, 0, W, H], fill=(0, 0, 0, int(255 * (1 - fade))))
        ff.stdin.write(img.tobytes())
    ff.stdin.close()
    ff.wait()
    print(f"Saved {OUT} ({total:.1f}s)")


if __name__ == "__main__":
    main()
