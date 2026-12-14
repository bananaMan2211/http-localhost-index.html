#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""崖の洞窟が、1人の手で白い塔の家になっていく早送りアニメ。

外部の動画AIは使わない。Pillow と numpy で1コマずつ絵を描き、音も numpy で
合成して、ffmpeg で MP4(縦 720x1280・30fps・24秒・音つき)にする。

使い方:
  python3 make_video.py out.mp4              # 動画を作る
  python3 make_video.py --stills DIR 1 8 19  # 指定した秒のコマだけ PNG にする
"""
import math
import random
import subprocess
import sys
import wave
from multiprocessing import Pool

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.signal import butter, lfilter

W, H, FPS, DUR = 720, 1280, 30, 24.0
HOOK = 1.0  # 冒頭で完成後の姿を先に見せる秒数(つかみ)
NF = int(FPS * (DUR + HOOK))
HZ = 1000  # 水平線(海の上端)
FONT_PATH = "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"

# 時間割(秒)
T_INTRO = 1.5      # テントの朝
T_BUILD_END = 17.0  # 早送りの建設が終わる
T_OUT = 20.5       # 外の場面が終わり、部屋へ切り替え開始
T_IN = 21.5        # 部屋に切り替え完了


# ---------------------------------------------------------------- 小道具
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def sstep(a, b, x):
    t = clamp((x - a) / (b - a))
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def lerpc(c1, c2, t):
    return tuple(int(round(lerp(a, b, t))) for a, b in zip(c1, c2))


def noise2d(h, w, cell, seed):
    g = np.random.default_rng(seed)
    small = g.random((h // cell + 2, w // cell + 2)).astype(np.float32)
    return np.asarray(Image.fromarray(small).resize((w, h), Image.BICUBIC), np.float32)


def fbm(h, w, seed, cells=(160, 64, 24, 8)):
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for i, c in enumerate(cells):
        out += amp * noise2d(h, w, c, seed + i)
        tot += amp
        amp *= 0.5
    return out / tot


def paste_rgba(base, sprite, x, y):
    x, y = int(round(x)), int(round(y))
    sw, sh = sprite.size
    bw, bh = base.size
    sx0, sy0 = max(0, -x), max(0, -y)
    sx1, sy1 = min(sw, bw - x), min(sh, bh - y)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    base.alpha_composite(sprite.crop((sx0, sy0, sx1, sy1)), dest=(x + sx0, y + sy0))


def arch(d, box, fill):
    """上が半円のアーチ形を塗る。"""
    x0, y0, x1, y1 = box
    r = (x1 - x0) / 2
    d.chord((x0, y0, x1, y0 + 2 * r), 180, 360, fill=fill)
    d.rectangle((x0, y0 + r, x1, y1), fill=fill)


def glow_patch(shape_fn, box, blur, color):
    """光る部分(芯)と、そのまわりのぼんやりした光(にじみ)を作る。"""
    x0, y0, x1, y1 = box
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    shape_fn(ImageDraw.Draw(m), -x0, -y0)
    core = np.asarray(m, np.float32)[..., None] / 255
    halo = np.asarray(m.filter(ImageFilter.GaussianBlur(blur)), np.float32)[..., None] / 255
    col = np.array(color, np.float32)
    return (x0, y0, core * col, halo * col)


def add_glow(arr, patch, k_core, k_halo):
    x0, y0, core, halo = patch
    h, w = core.shape[:2]
    arr[y0:y0 + h, x0:x0 + w] += core * k_core + halo * k_halo


# ---------------------------------------------------------------- 背景
def vgrad(top, bot, h):
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    return np.array(top, np.float32) * (1 - t) + np.array(bot, np.float32) * t


SKY_DAY = vgrad((60, 126, 208), (180, 215, 236), HZ)
SKY_NIGHT = vgrad((5, 9, 28), (26, 38, 78), HZ)
SKY_SET = vgrad((70, 70, 150), (252, 158, 92), HZ)
NIGHT_AMB = np.array((0.20, 0.25, 0.43), np.float32)
SET_TINT = np.array((1.06, 0.80, 0.64), np.float32)


def daylight(clock):
    """clock は日数。小数部 0=真夜中, 0.25=日の出, 0.5=正午, 0.75=日の入り。"""
    p = clock % 1.0
    s = -math.cos(2 * math.pi * p)
    L = sstep(-0.18, 0.3, s)
    sf = math.exp(-(s / 0.22) ** 2)
    return p, L, sf


def build_cliff():
    R = random.Random(11)
    top = []
    for x in range(-24, 606, 22):
        y = 262 - 50 * math.exp(-((x - 110) / 150) ** 2) + 9 * math.sin(x / 31) + R.uniform(-5, 5)
        top.append((x, y))
    right = []
    for y in range(272, 1050, 24):
        x = 574 + 20 * math.sin(y / 83) + 9 * math.sin(y / 21) + R.uniform(-7, 7)
        right.append((x, y))
    poly = [(-24, 1050)] + top + right + [(-24, 1050)]
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    n1 = fbm(H, W, 1)
    n2 = fbm(H, W, 7, (14, 6, 3))
    strata = 0.5 + 0.5 * np.sin(yy * 0.047 + n1 * 10)
    n3 = fbm(H, W, 13, (4, 2))
    shade = 0.8 + 0.5 * (n1 - 0.5) + 0.16 * (strata - 0.5) + 0.3 * (n2 - 0.5) + 0.32 * (n3 - 0.5)
    rock = np.array([134, 113, 92], np.float32) * shade[..., None]
    rock *= (1.06 - 0.3 * np.clip((yy - 650) / 380, 0, 1))[..., None]

    # 洞窟(奥ほど暗い)
    cm = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(cm)
    d.ellipse((205, 420, 515, 660), fill=255)
    d.rectangle((205, 540, 515, 838), fill=255)
    cm = np.asarray(cm.filter(ImageFilter.GaussianBlur(4)), np.float32)[..., None] / 255
    depth = np.clip(1 - ((xx - 360) / 175) ** 2 - ((yy - 640) / 250) ** 2, 0, 1)[..., None]
    rock = rock * (1 - cm) + rock * (0.45 - 0.3 * depth) * cm

    img = Image.fromarray(np.clip(rock, 0, 255).astype(np.uint8)).convert("RGBA")
    d = ImageDraw.Draw(img)
    # 岩のひび割れ(暗い線と、その下の明るい縁)
    for _ in range(70):
        x, y = R.uniform(-20, 600), R.uniform(250, 1000)
        if 200 < x < 520 and 410 < y < 840:
            continue
        pts = [(x, y)]
        ang = R.choice([R.uniform(-0.5, 0.5), math.pi / 2 + R.uniform(-0.4, 0.4)])
        for _k in range(R.randint(3, 9)):
            ang += R.uniform(-0.6, 0.6)
            step = R.uniform(8, 22)
            x, y = x + step * math.cos(ang), y + step * math.sin(ang)
            pts.append((x, y))
        d.line([(a, b + 1.5) for a, b in pts], fill=(168, 146, 120, 255), width=1)
        d.line(pts, fill=(58, 46, 38, 255), width=R.choice([1, 2, 2]))
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    # 岩棚
    d.polygon([(190, 836), (530, 836), (548, 848), (524, 868), (184, 866)], fill=(120, 102, 84))
    d.line([(190, 837), (530, 837)], fill=(172, 152, 128), width=3)
    # 崖の上の草
    d.line(top, fill=(84, 118, 58), width=12, joint="curve")
    for x, y in top:
        for _ in range(3):
            gx = x + R.uniform(-10, 10)
            d.polygon([(gx - 4, y + 2), (gx + 4, y + 2),
                       (gx + R.uniform(-3, 3), y - R.uniform(8, 17))], fill=(98, 140, 64))
    return img


def build_sea():
    h = H - HZ
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    base = np.array((54, 128, 158), np.float32) * (1 - t) + np.array((16, 58, 96), np.float32) * t
    base = np.broadcast_to(base, (h, W, 3)).copy()
    xx = np.arange(W, dtype=np.float32)[None, :, None]
    yy = np.arange(h, dtype=np.float32)[:, None, None]
    shallow = np.exp(-yy / 40) * np.clip((600 - xx) / 60, 0, 1) * 0.7
    base = base * (1 - shallow) + np.array((70, 178, 172), np.float32) * shallow
    return Image.fromarray(base.astype(np.uint8)).convert("RGBA")


def make_cloud(seed):
    R = random.Random(seed)
    w, h = 340, 150
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    for _ in range(9):
        cx, cy, r = R.uniform(60, w - 60), R.uniform(65, 100), R.uniform(22, 48)
        d.ellipse((cx - r * 1.4, cy - r, cx + r * 1.4, cy + r * 0.6), fill=215)
    return m.filter(ImageFilter.GaussianBlur(7))


def make_sun_glow():
    m = Image.new("L", (260, 260), 0)
    ImageDraw.Draw(m).ellipse((70, 70, 190, 190), fill=150)
    return m.filter(ImageFilter.GaussianBlur(34))


# ---------------------------------------------------------------- 塔
TX0, TX1, TCX, TR = 265, 455, 360, 95
TB, ROWH, ROWS = 836, 19, 22
TT = TB - ROWH * ROWS  # 418


def cyl_shade(x):
    c = clamp((x - TCX) / TR, -1, 1)
    return 0.56 + 0.44 * math.sqrt(max(0.0, 1 - c * c)) * (1 - 0.28 * c)


def build_stones():
    R = random.Random(5)
    out = []
    for j in range(ROWS):
        y1 = TB - j * ROWH
        y0 = y1 - ROWH
        x = TX0 - (R.randint(8, 22) if j % 2 else 0)
        while x < TX1:
            w = R.randint(24, 44)
            x0, x1 = max(x, TX0), min(x + w, TX1)
            if x1 - x0 >= 6:
                sh = cyl_shade((x0 + x1) / 2) * R.uniform(0.86, 1.12)
                col = tuple(int(min(255, c * sh)) for c in (172, 160, 142))
                mort = tuple(int(c * sh) for c in (92, 85, 76))
                hl = tuple(int(min(255, c * sh * 1.15)) for c in (172, 160, 142))
                out.append((x0, y0, x1, y1, col, mort, hl))
            x += w
    return out


def build_white_tower():
    """しっくいで白く塗った塔(うっすら石の目地が見える)。"""
    seam = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(seam)
    for (x0, y0, x1, y1, *_r) in STONES:
        d.rectangle((x0, y0, x1, y1), outline=255, width=1)
    seam = np.asarray(seam.filter(ImageFilter.GaussianBlur(0.8)), np.float32) / 255
    tex = fbm(H, W, 41, (20, 7, 3))
    xs = np.arange(W)
    shade = np.array([cyl_shade(x) for x in xs], np.float32)
    col = np.array((244, 240, 232), np.float32)
    arr = col * shade[None, :, None] * (0.965 + 0.06 * tex[..., None]) * (1 - 0.07 * seam[..., None])
    alpha = np.zeros((H, W), np.uint8)
    alpha[TT:TB + 1, TX0:TX1 + 1] = 255
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")
    img.putalpha(Image.fromarray(alpha))
    return img


WINDOWS = [(348, 448, 372, 492), (341, 560, 379, 618), (290, 676, 310, 710)]
DOOR = (334, 754, 386, 836)
STEPS = [(476 + i * 7.5, 848 + i * 15.2) for i in range(11)]
FIRE_X, FIRE_Y = 486, 834
LANTERN = (396, 782, 408, 800)
CHIMNEY = (404, TT - 70, 416, TT - 34)


def build_flowers():
    R = random.Random(77)
    out = []
    for _ in range(95):
        y = TB - 6 - (R.random() ** 1.6) * 210
        x = 262 + R.uniform(-6, 30) * (0.6 + 0.4 * (TB - y) / 210)
        if R.random() < 0.35:
            out.append((x, y, R.uniform(3, 5), (66, 118, 50)))
        else:
            out.append((x, y, R.uniform(2.5, 4.5), R.choice([(222, 58, 140), (238, 96, 166), (200, 40, 120)])))
    return out


def window_glass(box):
    x0, y0, x1, y1 = box
    return (x0 + 3, y0 + 3, x1 - 3, y1)


# ---------------------------------------------------------------- 部屋の中
def build_interior():
    xs = np.linspace(-1, 1, W, dtype=np.float32)
    prof = 0.6 + 0.4 * np.sqrt(np.clip(1 - 0.85 * xs ** 2, 0, 1))
    tex = fbm(H, W, 31, (60, 20, 6))
    wall = np.array((234, 224, 206), np.float32) * prof[None, :, None] * (0.93 + 0.12 * tex[..., None])
    im = Image.fromarray(np.clip(wall, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    R = random.Random(8)
    wood, wood_d = (112, 76, 46), (84, 56, 34)

    # 天井の梁
    for y in (0, 100):
        d.rectangle((0, y, W, y + 30), fill=(92, 62, 38))
        d.line((0, y + 30, W, y + 30), fill=(60, 40, 24), width=3)
    # 床
    d.rectangle((0, 900, W, H), fill=(124, 84, 52))
    prev = 900
    for k in range(1, 14):
        y = 900 + 380 * (k / 13) ** 1.6
        d.line((0, y, W, y), fill=(92, 60, 36), width=2)
        for _ in range(2):
            sx = R.uniform(40, W - 40)
            d.line((sx, prev, sx, y), fill=(98, 64, 40), width=2)
        prev = y
    d.rectangle((0, 892, W, 903), fill=(150, 120, 90))

    # アーチ窓と外の夜景
    WX0, WY0, WX1, WY1 = 250, 290, 470, 640
    d_mask = Image.new("L", (W, H), 0)
    arch(ImageDraw.Draw(d_mask), (WX0 + 12, WY0 + 12, WX1 - 12, WY1), 255)
    vw, vh = WX1 - WX0, WY1 - WY0
    hor = int(vh * 0.64)
    view = np.zeros((vh, vw, 3), np.float32)
    view[:hor] = vgrad((10, 18, 52), (44, 62, 112), hor)[:, None, :]
    view[hor:] = vgrad((24, 46, 86), (10, 22, 46), vh - hor)[:, None, :]
    vimg = Image.fromarray(view.astype(np.uint8))
    vd = ImageDraw.Draw(vimg)
    for _ in range(40):
        sx, sy = R.uniform(0, vw), R.uniform(0, hor - 20)
        b = int(R.uniform(120, 255))
        vd.point((sx, sy), fill=(b, b, b))
    vd.ellipse((140, 70, 176, 106), fill=(240, 238, 218))
    for k in range(30):
        y = hor + 4 + k * 4
        w = (6 + k * 1.1) * R.uniform(0.3, 1.2)
        cx = 158 + R.uniform(-6, 6)
        vd.line((cx - w, y, cx + w, y), fill=(196, 196, 176), width=1)
    for k in range(10):
        y = hor + 10 + k * 11
        x = R.uniform(0, vw)
        vd.line((x, y, x + 20, y), fill=(60, 86, 130), width=1)
    win_layer = Image.new("RGB", (W, H))
    win_layer.paste(vimg, (WX0, WY0))
    arch(d, (WX0, WY0, WX1, WY1), wood)
    im.paste(win_layer, (0, 0), d_mask)
    d.line((360, WY0 + 12, 360, WY1), fill=wood, width=8)
    d.line((WX0 + 12, 470, WX1 - 12, 470), fill=wood, width=8)
    d.rectangle((WX0 - 20, WY1, WX1 + 20, WY1 + 18), fill=wood_d)
    # 窓辺の鉢植え
    d.polygon([(278, WY1), (302, WY1), (298, WY1 - 22), (282, WY1 - 22)], fill=(176, 92, 56))
    for a in range(7):
        ang = -math.pi / 2 + (a - 3) * 0.38
        d.ellipse((290 + 26 * math.cos(ang) - 7, WY1 - 26 + 22 * math.sin(ang) - 5,
                   290 + 26 * math.cos(ang) + 7, WY1 - 26 + 22 * math.sin(ang) + 5), fill=(70, 128, 60))

    # 棚と本
    d.rectangle((36, 610, 226, 622), fill=wood_d)
    x = 46
    while x < 200:
        bw, bh = R.randint(10, 18), R.randint(38, 60)
        d.rectangle((x, 610 - bh, x + bw, 610), fill=R.choice(
            [(150, 52, 44), (52, 88, 132), (196, 156, 60), (70, 112, 70), (120, 80, 140), (210, 200, 180)]))
        x += bw + 2
    # ベッド
    d.rectangle((288, 772, 304, 940), fill=wood_d)
    d.rectangle((30, 836, 296, 900), fill=(232, 226, 214))
    d.rectangle((30, 852, 262, 908), fill=(168, 58, 48))
    for sx in range(44, 262, 34):
        d.line((sx, 852, sx, 908), fill=(196, 92, 70), width=4)
    d.ellipse((222, 812, 292, 852), fill=(242, 240, 232))
    d.rectangle((30, 906, 296, 930), fill=wood)
    for lx in (36, 280):
        d.rectangle((lx, 930, lx + 10, 958), fill=wood_d)
    # 薪ストーブと煙突
    d.rectangle((562, 0, 580, 770), fill=(54, 52, 52))
    d.rounded_rectangle((500, 760, 640, 934), radius=12, fill=(40, 38, 38))
    d.rectangle((508, 934, 520, 958), fill=(30, 30, 30))
    d.rectangle((620, 934, 632, 958), fill=(30, 30, 30))
    d.rounded_rectangle((524, 798, 616, 884), radius=8, fill=(70, 26, 10))
    # 薪の山
    for (lx, ly) in [(652, 904), (684, 904), (668, 878), (700, 878), (652, 852), (684, 852)]:
        d.ellipse((lx - 15, ly - 15, lx + 15, ly + 15), fill=(132, 92, 56))
        d.ellipse((lx - 8, ly - 8, lx + 8, ly + 8), fill=(186, 146, 100))
    # じゅうたん
    d.ellipse((150, 968, 570, 1100), fill=(150, 50, 48))
    d.ellipse((190, 986, 530, 1082), outline=(214, 178, 120), width=6)
    d.ellipse((250, 1006, 470, 1062), outline=(214, 178, 120), width=4)
    # ねこ
    d.ellipse((318, 1000, 404, 1040), fill=(96, 96, 104))
    d.ellipse((386, 984, 426, 1020), fill=(96, 96, 104))
    d.polygon([(390, 992), (396, 970), (404, 988)], fill=(96, 96, 104))
    d.polygon([(410, 988), (420, 968), (424, 992)], fill=(96, 96, 104))
    d.arc((396, 998, 408, 1006), 0, 180, fill=(40, 40, 44), width=2)
    d.arc((410, 998, 422, 1006), 0, 180, fill=(40, 40, 44), width=2)
    d.arc((300, 1010, 344, 1046), 90, 250, fill=(96, 96, 104), width=8)
    # ランプ
    d.line((150, 0, 150, 332), fill=(40, 34, 30), width=3)
    d.polygon([(124, 332), (176, 332), (194, 372), (106, 372)], fill=(196, 150, 84))

    base = np.asarray(im, np.float32)
    wmask = np.asarray(d_mask, np.float32)[..., None] / 255
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)

    def radial(cx, cy, r, col, k):
        f = np.clip(1 - np.hypot(xx - cx, yy - cy) / r, 0, 1) ** 2
        return f[..., None] * (np.array(col, np.float32) / 255) * k

    lamp = radial(150, 380, 560, (255, 206, 140), 1.05)
    stove = radial(570, 840, 600, (255, 150, 70), 1.15)
    return base, wmask, lamp, stove


# ---------------------------------------------------------------- 準備(全コマ共通)
CLIFF = build_cliff()
SEA = build_sea()
STONES = build_stones()
WHITE = build_white_tower()
FLOWERS = build_flowers()
CLOUDS = []
_r = random.Random(4)
for _i in range(5):
    CLOUDS.append((make_cloud(_i), _r.uniform(0, W + 400), _r.uniform(0, 230), _r.uniform(0.7, 1.3)))
SUN_GLOW = make_sun_glow()
_sr = random.Random(3)
STAR_X = np.array([_sr.randrange(W) for _ in range(170)])
STAR_Y = np.array([_sr.randrange(0, HZ - 120) for _ in range(170)])
STAR_B = np.array([_sr.uniform(0.3, 1.0) for _ in range(170)], np.float32)
_wr = random.Random(9)
STREAKS = []
for _k in range(55):
    _f = (_k + _wr.random()) / 55
    STREAKS.append((6 + (H - HZ - 10) * _f ** 1.5, _wr.uniform(0, W + 300), 25 + 130 * _f,
                    1 + int(3 * _f), _wr.uniform(15, 45) * (0.4 + _f), _wr.uniform(0, 6.28),
                    int(40 + 80 * _wr.random())))
WIN_GLOWS = [glow_patch(lambda d, ox, oy, b=b: arch(d, (b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy), 255),
                        (b[0] - 40, b[1] - 40, b[2] + 40, b[3] + 40), 14, (255, 186, 96))
             for b in (window_glass(w) for w in WINDOWS)]
FIRE_GLOW = glow_patch(lambda d, ox, oy: d.ellipse((FIRE_X - 10 + ox, FIRE_Y - 24 + oy, FIRE_X + 10 + ox, FIRE_Y + oy), fill=255),
                       (FIRE_X - 90, FIRE_Y - 110, FIRE_X + 90, FIRE_Y + 40), 30, (255, 140, 50))
LANTERN_GLOW = glow_patch(lambda d, ox, oy: d.rectangle((LANTERN[0] + 2 + ox, LANTERN[1] + 3 + oy, LANTERN[2] - 2 + ox, LANTERN[3] - 3 + oy), fill=255),
                          (LANTERN[0] - 60, LANTERN[1] - 60, LANTERN[2] + 60, LANTERN[3] + 60), 16, (255, 196, 110))
IN_BASE, IN_WMASK, IN_LAMP, IN_STOVE = build_interior()
IN_AMB = np.array((0.30, 0.30, 0.38), np.float32)
BULB_GLOW = glow_patch(lambda d, ox, oy: d.ellipse((140 + ox, 364 + oy, 160 + ox, 384 + oy), fill=255),
                       (60, 290, 240, 460), 24, (255, 236, 190))
FONT_TITLE = ImageFont.truetype(FONT_PATH, 44)
FONT_DAY = ImageFont.truetype(FONT_PATH, 34)
FONT_END = ImageFont.truetype(FONT_PATH, 52)


# ---------------------------------------------------------------- 時間の流れ
def timeline(t):
    if t < T_INTRO:
        u, clock = 0.0, lerp(0.26, 0.33, t / T_INTRO)
    elif t < T_BUILD_END:
        f = (t - T_INTRO) / (T_BUILD_END - T_INTRO)
        u, clock = f, lerp(0.33, 9.55, f)
    else:
        f = clamp((t - T_BUILD_END) / (T_OUT - T_BUILD_END))
        u, clock = 1.0, 9.55 + 0.31 * (1 - (1 - f) ** 2)
    if t >= T_BUILD_END:
        lights = sstep(9.70, 9.74, clock)
    else:
        lights = 1.0 if u >= 0.86 else 0.0
    day = 1 if u <= 0 else min(180, 1 + int(179 * u))
    return {"t": t, "u": u, "clock": clock, "lights": lights, "day": day}


def flicker(t, seed=0.0):
    return 0.84 + 0.09 * math.sin(t * 13.0 + seed) + 0.05 * math.sin(t * 29.3 + 1 + seed) + 0.03 * math.sin(t * 51.7 + seed)


# ---------------------------------------------------------------- 描画パーツ
def draw_waves(scene, t):
    ov = Image.new("RGBA", (W, H - HZ), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for (y, x0, ln, wd, spd, ph, al) in STREAKS:
        x = (x0 + spd * t) % (W + 300) - 150
        yy = y + 2.5 * math.sin(t * 1.7 + ph)
        d.line((x, yy, x + ln, yy + 1), fill=(222, 240, 246, al), width=wd)
    for x in range(0, 592, 13):
        sw = 0.5 + 0.5 * math.sin(t * 2.6 + x / 45)
        rx, ry = 9 + 5 * sw, 3 + 3 * sw
        d.ellipse((x - rx, 3 - ry, x + rx, 3 + ry + 2 * sw), fill=(245, 250, 250, int(150 + 80 * sw)))
    sw = 0.5 + 0.5 * math.sin(t * 2.6 + 3.1)
    d.ellipse((548, -6 - 10 * sw, 604, 12), fill=(250, 252, 252, int(120 + 100 * sw)))
    scene.alpha_composite(ov, dest=(0, HZ))


def person(d, x, y, shirt=(206, 64, 52), carry=None):
    d.line((x - 2, y, x - 1, y - 9), fill=(48, 50, 70), width=3)
    d.line((x + 2, y, x + 1, y - 9), fill=(48, 50, 70), width=3)
    d.rectangle((x - 4, y - 19, x + 4, y - 9), fill=shirt)
    d.ellipse((x - 4, y - 27, x + 4, y - 19), fill=(226, 182, 142))
    d.chord((x - 4, y - 28, x + 4, y - 21), 180, 360, fill=(62, 42, 30))
    if carry == "stone":
        d.rectangle((x - 7, y - 36, x + 7, y - 28), fill=(160, 148, 130))
    elif carry == "brush":
        d.line((x + 4, y - 16, x + 12, y - 26), fill=(120, 90, 60), width=2)
        d.rectangle((x + 10, y - 30, x + 15, y - 25), fill=(240, 240, 235))


def draw_scaffold(d, top):
    wood, plank = (126, 90, 56), (158, 118, 76)
    for x in (TX0 - 20, TX0 - 6, TX1 + 6, TX1 + 20):
        d.line((x, TB, x, top), fill=wood, width=4)
    y = TB - 56
    while y > top + 6:
        d.line((TX0 - 30, y, TX0 - 2, y), fill=plank, width=5)
        d.line((TX1 + 2, y, TX1 + 30, y), fill=plank, width=5)
        d.line((TX0 - 20, y + 56, TX0 - 6, y), fill=wood, width=2)
        d.line((TX1 + 20, y + 56, TX1 + 6, y), fill=wood, width=2)
        y -= 56


def draw_dome(d, rp, wp):
    h = 92 * rp
    dark = lerpc((128, 120, 106), (30, 74, 150), wp)
    light = lerpc((186, 176, 160), (96, 156, 222), wp)
    for i in range(6):
        k = i / 6
        x0 = TX0 - 4 + (TR * 0.55) * k * 0.5
        x1 = TX1 + 4 - (TR * 1.3) * k
        hh = h * (1 - 0.35 * k)
        d.chord((x0, TT - hh, x1, TT + hh), 180, 360, fill=lerpc(dark, light, k))
    d.rectangle((TX0 - 8, TT - 3, TX1 + 8, TT + 7), fill=lerpc((160, 150, 134), (238, 234, 226), wp))
    if rp >= 1:
        d.line((TCX, TT - h, TCX, TT - h - 16), fill=(210, 206, 196), width=3)
        d.ellipse((TCX - 4, TT - h - 22, TCX + 4, TT - h - 14), fill=(222, 196, 90))


def draw_window(d, box, glass_col):
    x0, y0, x1, y1 = box
    w = x1 - x0
    sw = max(6, int(w * 0.45))
    d.rectangle((x0 - sw - 2, y0 + w / 2, x0 - 2, y1), fill=(40, 92, 172))
    d.rectangle((x1 + 2, y0 + w / 2, x1 + sw + 2, y1), fill=(40, 92, 172))
    for yy in range(int(y0 + w / 2 + 5), int(y1), 6):
        d.line((x0 - sw, yy, x0 - 4, yy), fill=(30, 72, 140), width=1)
        d.line((x1 + 4, yy, x1 + sw, yy), fill=(30, 72, 140), width=1)
    arch(d, box, (110, 82, 56))
    arch(d, window_glass(box), glass_col)
    cx = (x0 + x1) / 2
    d.line((cx, y0 + 4, cx, y1), fill=(110, 82, 56), width=2)
    d.line((x0 + 3, (y0 + y1) / 2 + 4, x1 - 3, (y0 + y1) / 2 + 4), fill=(110, 82, 56), width=2)
    d.rectangle((x0 - 4, y1, x1 + 4, y1 + 4), fill=(226, 222, 214))


def draw_door(d):
    x0, y0, x1, y1 = DOOR
    arch(d, (x0 - 5, y0 - 5, x1 + 5, y1), (96, 70, 48))
    arch(d, DOOR, (138, 92, 54))
    for x in range(x0 + 9, x1, 9):
        d.line((x, y0 + 10, x, y1), fill=(112, 74, 42), width=2)
    d.line((x0 + 2, y0 + 44, x1 - 2, y0 + 44), fill=(84, 60, 40), width=3)
    d.ellipse((x1 - 12, y0 + 50, x1 - 6, y0 + 56), fill=(206, 176, 90))


def draw_structure(scene, st):
    u, t = st["u"], st["t"]
    d = ImageDraw.Draw(scene)
    info = {"fire": 0.0, "lantern": False, "glass": []}

    # テント(塔の壁が積み上がると、うしろに隠れる)
    if u < 0.30:
        d.polygon([(288, TB), (392, TB), (340, 776)], fill=(226, 116, 40))
        d.polygon([(340, 776), (392, TB), (352, TB)], fill=(184, 88, 30))
        d.polygon([(326, TB), (346, TB), (338, 806)], fill=(70, 40, 24))
        d.line((340, 776, 396, 828), fill=(200, 200, 200), width=1)
        d.rectangle((236, 812, 256, 836), fill=(60, 96, 70))
    # たき火
    if u < 0.30:
        d.line((FIRE_X - 12, FIRE_Y, FIRE_X + 12, FIRE_Y - 4), fill=(92, 60, 36), width=4)
        d.line((FIRE_X - 12, FIRE_Y - 4, FIRE_X + 12, FIRE_Y), fill=(92, 60, 36), width=4)
        info["fire"] = 1.0

    # 階段と桟橋
    sp = sstep(0.30, 0.50, u)
    nst = int(round(sp * len(STEPS)))
    for (x, y) in STEPS[:nst]:
        d.rectangle((x, y + 6, x + 26, y + 10), fill=(78, 66, 54))
        d.rectangle((x, y, x + 26, y + 6), fill=(170, 152, 128))
    if sp >= 1:
        posts = [STEPS[i] for i in (0, 3, 6, 9)]
        for (x, y) in posts:
            d.line((x + 24, y, x + 24, y - 20), fill=(110, 80, 50), width=3)
        d.line([(x + 24, y - 18) for (x, y) in posts], fill=(200, 184, 150), width=2)
    dp = sstep(0.45, 0.56, u)
    for i in range(int(dp * 13)):
        x = 552 + i * 12
        d.rectangle((x, 988, x + 11, 997), fill=(146, 104, 66) if i % 2 else (134, 96, 60))
    if dp >= 1:
        for x in (560, 620, 680):
            d.rectangle((x, 997, x + 6, 1030), fill=(76, 56, 38))

    # 石積み
    stf = clamp((u - 0.05) / 0.5)
    nv = int(stf * len(STONES))
    for (x0, y0, x1, y1, col, mort, hl) in STONES[:nv]:
        d.rectangle((x0, y0, x1, y1), fill=mort)
        d.rounded_rectangle((x0 + 1.5, y0 + 1.5, x1 - 1.5, y1 - 1.5), radius=4, fill=col)
        d.line((x0 + 4, y0 + 3, x1 - 4, y0 + 3), fill=hl, width=1)
    wall_top = STONES[nv - 1][1] if nv else TB

    # しっくい(上から下へ白く塗る)
    wp = clamp((u - 0.66) / 0.10)
    wash_y = int(TT + (TB - TT) * wp)
    if wash_y > TT:
        scene.alpha_composite(WHITE.crop((TX0, TT, TX1 + 1, wash_y)), dest=(TX0, TT))

    # ドーム屋根
    rp = sstep(0.55, 0.65, u)
    if rp > 0:
        draw_dome(d, rp, wp)

    # 窓とドア
    op = clamp((u - 0.76) / 0.08)
    for i, box in enumerate(WINDOWS):
        if op > 0.2 + 0.22 * i:
            draw_window(d, box, (34, 44, 64))
            info["glass"].append(i)
    if op > 0.86:
        draw_door(d)

    # 飾り(花・鉢植え・ランタン・煙突・ベンチ・小舟)
    dc = clamp((u - 0.84) / 0.10)
    if dc > 0:
        for (x, y, r, c) in FLOWERS[:int(dc * len(FLOWERS))]:
            d.ellipse((x - r, y - r, x + r, y + r), fill=c)
        for px in (316, 404):
            if dc > 0.3:
                d.polygon([(px - 8, TB), (px + 8, TB), (px + 10, TB - 14), (px - 10, TB - 14)], fill=(184, 94, 56))
                rr = 6 + 6 * sstep(0.3, 0.7, dc)
                d.ellipse((px - rr, TB - 14 - 2 * rr, px + rr, TB - 14), fill=(70, 128, 58))
        if dc > 0.5:
            d.rectangle((206, 822, 250, 828), fill=(136, 96, 60))
            d.rectangle((210, 828, 214, 836), fill=(96, 66, 40))
            d.rectangle((242, 828, 246, 836), fill=(96, 66, 40))
        if dc > 0.6:
            d.line((390, LANTERN[1] - 2, 402, LANTERN[1] - 2), fill=(40, 40, 40), width=2)
            d.rectangle(LANTERN, fill=(40, 40, 40))
            d.rectangle((LANTERN[0] + 2, LANTERN[1] + 3, LANTERN[2] - 2, LANTERN[3] - 3), fill=(120, 110, 80))
            info["lantern"] = True
        if dc > 0.7:
            d.rectangle(CHIMNEY, fill=(226, 222, 214))
            d.rectangle((CHIMNEY[0] - 2, CHIMNEY[1] - 4, CHIMNEY[2] + 2, CHIMNEY[1]), fill=(180, 176, 168))
        if dc > 0.8:
            bob = 2 * math.sin(t * 2.2)
            d.polygon([(596, 1010 + bob), (676, 1010 + bob), (664, 1026 + bob), (608, 1026 + bob)], fill=(190, 66, 48))
            d.line((598, 1012 + bob, 674, 1012 + bob), fill=(236, 232, 220), width=3)

    # 煙突の煙
    if dc > 0.7:
        ov = Image.new("RGBA", (160, 200), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        for i in range(9):
            age = (t * 0.45 + i / 9) % 1.0
            x = 70 + 26 * age + 7 * math.sin(age * 7 + i)
            y = 190 - 170 * age
            r = 5 + 18 * age
            od.ellipse((x - r, y - r, x + r, y + r), fill=(206, 206, 212, int(110 * (1 - age))))
        ov = ov.filter(ImageFilter.GaussianBlur(3))
        paste_rgba(scene, ov, (CHIMNEY[0] + CHIMNEY[2]) / 2 - 70, CHIMNEY[1] - 190)

    # 足場
    if 0.07 < u < 0.775:
        top = TT - 70 if u >= 0.55 else max(TT - 20, wall_top - 46)
        draw_scaffold(d, top)

    # 作業する人(早送りなので、数コマごとに場所が飛ぶ)
    fb = int(t * FPS) // 5
    R = random.Random(fb)
    pos, carry = None, None
    if u <= 0.05:
        pos = (FIRE_X - 22, TB)
    elif u < 0.55:
        if 0.30 < u < 0.50 and R.random() < 0.3 and nst > 0:
            x, y = STEPS[R.randrange(nst)]
            pos = (x + 13, y)
        elif wall_top > 790:
            pos = (R.choice([TX1 + 14, TX1 + 26, TX0 - 14]), TB)
            carry = "stone" if R.random() < 0.6 else None
        else:
            pos = (R.uniform(TX0 + 12, TX1 - 12), wall_top)
            carry = "stone" if R.random() < 0.5 else None
    elif u < 0.66:
        pos = (R.choice([TX0 - 16, TX1 + 16]), TT - 70)
    elif u < 0.76:
        pos = (R.choice([TX0 - 16, TX1 + 16]), max(TT + 40, wash_y))
        carry = "brush"
    elif u < 0.95:
        pos = (R.uniform(300, 520), TB)
    else:
        pos = (424, TB)
    if st["lights"] > 0.5 and st["t"] >= T_BUILD_END:
        pos = None  # 明かりがついたら家の中へ
    if pos:
        person(d, pos[0], pos[1], carry=carry)
    return info


def draw_gulls(scene, t, L):
    if L < 0.4:
        return
    d = ImageDraw.Draw(scene)
    for k, (x0, y0, spd, ph) in enumerate([(0, 150, 1.0, 0.0), (300, 210, 0.8, 1.7), (500, 120, 1.2, 3.1)]):
        x = (x0 + 70 * t * spd) % (W + 200) - 100
        y = y0 + 22 * math.sin(t * 0.9 + ph)
        fl = math.sin(t * 9 + ph)
        d.line([(x - 11, y - 5 * fl), (x - 4, y - 2), (x, y), (x + 4, y - 2), (x + 11, y - 5 * fl)],
               fill=(44, 44, 50), width=2)


# ---------------------------------------------------------------- 1コマ(外)
def zoom(img, z, cx, cy):
    if z <= 1.0001:
        return img
    cw, ch = W / z, H / z
    x0 = clamp(cx - cw / 2, 0, W - cw)
    y0 = clamp(cy - ch / 2, 0, H - ch)
    return img.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))


def render_exterior(st):
    t, clock = st["t"], st["clock"]
    p, L, sf = daylight(clock)
    night = 1 - L

    col = SKY_NIGHT * night + SKY_DAY * L
    col = col * (1 - sf * 0.8) + SKY_SET * (sf * 0.8)
    sky = np.zeros((H, W, 3), np.float32)
    sky[:HZ] = col[:, None, :]
    if night > 0.02:
        sky[STAR_Y, STAR_X] += (STAR_B * 230 * night)[:, None]
    sky_img = Image.fromarray(np.clip(sky, 0, 255).astype(np.uint8)).convert("RGBA")
    sd = ImageDraw.Draw(sky_img)

    th = 2 * math.pi * (p - 0.25)
    if math.sin(th) > -0.05:
        sx, sy = 360 - 430 * math.cos(th), HZ - 880 * math.sin(th)
        gc = lerpc((255, 244, 210), (255, 160, 80), sf)
        g = Image.new("RGBA", SUN_GLOW.size, gc)
        g.putalpha(SUN_GLOW)
        paste_rgba(sky_img, g, sx - 130, sy - 130)
        sd.ellipse((sx - 26, sy - 26, sx + 26, sy + 26), fill=lerpc((255, 248, 228), (255, 186, 110), sf))
    thm = 2 * math.pi * (p - 0.75)
    if math.sin(thm) > -0.05:
        mx, my = 360 - 430 * math.cos(thm), HZ - 820 * math.sin(thm)
        sd.ellipse((mx - 18, my - 18, mx + 18, my + 18), fill=(236, 236, 214))

    ccol = np.array((70, 78, 112), np.float32) * night + np.array((255, 255, 255), np.float32) * L
    ccol = ccol * (1 - sf * 0.7) + np.array((255, 178, 150), np.float32) * sf * 0.7
    ccol = tuple(int(c) for c in np.clip(ccol, 0, 255))
    for (alpha, x0, y0, spd) in CLOUDS:
        x = (x0 + 230 * clock * spd) % (W + 400) - 360
        c = Image.new("RGBA", alpha.size, ccol)
        c.putalpha(alpha)
        paste_rgba(sky_img, c, x, y0)

    scene = CLIFF.copy()
    scene.paste(SEA, (0, HZ))
    draw_waves(scene, t)
    info = draw_structure(scene, st)
    draw_gulls(scene, t, L)

    sc = np.asarray(scene, np.float32)
    amb = (NIGHT_AMB * night + L) * (1 + (SET_TINT - 1) * sf * 0.8)
    a = sc[..., 3:4] / 255
    out = np.asarray(sky_img, np.float32)[..., :3] * (1 - a) + sc[..., :3] * amb * a

    # 光るもの(明かり・火)は、暗さに関係なく明るく足す
    wl = st["lights"] * (max(0.25, night) if t >= T_BUILD_END else night)
    for i in info["glass"]:
        add_glow(out, WIN_GLOWS[i], 0.9 * wl, 0.55 * wl)
    fl = flicker(t)
    if info["fire"]:
        add_glow(out, FIRE_GLOW, 0.0, (0.25 + 0.75 * night) * fl)
    if info["lantern"]:
        add_glow(out, LANTERN_GLOW, 0.9 * night, 0.6 * night)
    img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    if info["fire"]:
        d = ImageDraw.Draw(img)
        R = random.Random(int(t * FPS))
        for (dx, hgt, c) in [(-5, 20, (255, 120, 30)), (4, 16, (255, 140, 40)), (0, 12, (255, 222, 120))]:
            h2 = hgt * (0.8 + 0.4 * R.random())
            d.polygon([(FIRE_X + dx - 6, FIRE_Y - 2), (FIRE_X + dx + 6, FIRE_Y - 2),
                       (FIRE_X + dx + R.uniform(-3, 3), FIRE_Y - 2 - h2)], fill=c)

    z = 1 + 0.22 * sstep(T_BUILD_END + 0.2, T_OUT + 0.6, t)
    return zoom(img, z, 372, 690)


# ---------------------------------------------------------------- 1コマ(中)
def render_interior(t):
    fl = flicker(t, 2.0)
    light = IN_AMB + IN_LAMP * (0.96 + 0.04 * math.sin(t * 3)) + IN_STOVE * fl
    out = IN_BASE * (light * (1 - IN_WMASK) + IN_WMASK)
    add_glow(out, BULB_GLOW, 1.0, 0.7)
    img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    R = random.Random(int(t * FPS) + 999)
    d.rounded_rectangle((524, 798, 616, 884), radius=8, fill=(120, 40, 12))
    for (cx, hgt) in [(546, 52), (570, 66), (594, 48)]:
        h2 = hgt * (0.75 + 0.35 * R.random())
        d.polygon([(cx - 14, 882), (cx + 14, 882), (cx + R.uniform(-5, 5), 882 - h2)], fill=(255, 128, 36))
        d.polygon([(cx - 7, 882), (cx + 7, 882), (cx + R.uniform(-3, 3), 882 - h2 * 0.6)], fill=(255, 220, 120))
    d.rectangle((520, 880, 620, 886), fill=(40, 38, 38))
    d.line((570, 798, 570, 884), fill=(40, 38, 38), width=3)
    z = 1 + 0.05 * sstep(T_OUT, DUR, t)
    return zoom(img, z, 360, 700)


# ---------------------------------------------------------------- 文字
def overlay_text(img, t, st, mix):
    img = img.convert("RGBA")
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    def shadow(xy, s, font, alpha, anchor="mm"):
        a = int(255 * alpha)
        for dx, dy in ((2, 3), (0, 3), (3, 1)):
            d.text((xy[0] + dx, xy[1] + dy), s, font=font, fill=(0, 0, 0, int(a * 0.55)), anchor=anchor)
        d.text(xy, s, font=font, fill=(255, 255, 255, a), anchor=anchor)

    ta = sstep(0.2, 0.7, t) * (1 - sstep(2.4, 3.0, t))
    if ta > 0:
        shadow((W / 2, 1150), "海の崖の洞窟を、家にする。", FONT_TITLE, ta)
    da = sstep(0.4, 0.8, t) * (1 - mix)
    if da > 0:
        s = f"{st['day']}日目"
        bw = d.textlength(s, font=FONT_DAY) + 36
        d.rounded_rectangle((24, 28, 24 + bw, 84), radius=14, fill=(0, 0, 0, int(115 * da)))
        d.text((42, 56), s, font=FONT_DAY, fill=(255, 255, 255, int(255 * da)), anchor="lm")
    ea = sstep(21.4, 21.9, t)
    if ea > 0:
        shadow((W / 2, 1160), "180日目、完成。", FONT_END, ea)
    img.alpha_composite(ov)
    return img.convert("RGB")


def render_hook(tg):
    """最初の1秒: 完成した夜の塔を先に見せて「180日後、こうなる。」"""
    img = render_exterior(timeline(19.3 + tg)).convert("RGBA")
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    a = sstep(0.0, 0.25, tg)
    for dx, dy in ((2, 3), (0, 3), (3, 1)):
        d.text((W / 2 + dx, 1150 + dy), "180日後、こうなる。", font=FONT_END, fill=(0, 0, 0, int(140 * a)), anchor="mm")
    d.text((W / 2, 1150), "180日後、こうなる。", font=FONT_END, fill=(255, 255, 255, int(255 * a)), anchor="mm")
    img.alpha_composite(ov)
    return img.convert("RGB")


def render_frame(i):
    tg = i / FPS
    if tg < HOOK:
        return render_hook(tg)
    t = tg - HOOK
    st = timeline(t)
    mix = sstep(T_OUT, T_IN, t)
    if mix <= 0:
        img = render_exterior(st)
    elif mix >= 1:
        img = render_interior(t)
    else:
        img = Image.blend(render_exterior(st), render_interior(t), mix)
    img = overlay_text(img, t, st, mix)
    fade = 1 - sstep(DUR - 0.7, DUR, t)
    if fade < 0.999:
        img = Image.eval(img, lambda v: int(v * fade))
    return img


def render_bytes(i):
    return render_frame(i).tobytes()


# ---------------------------------------------------------------- 音
def make_audio(path):
    sr = 44100
    n = int(sr * (DUR + HOOK))
    tg = np.arange(n) / sr
    tt = tg - HOOK  # 本編の時間(冒頭のつかみの分だけずらす)
    g = np.random.default_rng(3)

    def lp(x, f):
        b, a = butter(2, f / (sr / 2))
        return lfilter(b, a, x)

    def bp(x, f1, f2):
        b, a = butter(2, [f1 / (sr / 2), f2 / (sr / 2)], "band")
        return lfilter(b, a, x)

    def env(t0, t1, t2, t3):
        return np.clip((tt - t0) / max(1e-3, t1 - t0), 0, 1) * np.clip((t3 - tt) / max(1e-3, t3 - t2), 0, 1)

    # 波
    waves = []
    for ch in range(2):
        swell = np.clip(0.5 + 0.5 * np.sin(2 * np.pi * tt / 5.7 + ch * 0.8) * np.sin(2 * np.pi * tt / 3.1 + 1.3 + ch), 0, 1)
        w = lp(g.standard_normal(n), 420) + bp(g.standard_normal(n), 1200, 5000) * 0.35 * swell ** 2
        w = w / np.abs(w).max() * (0.25 + 0.75 * swell)
        waves.append(w)
    waves = np.stack(waves, 1)
    waves *= (1 - 0.72 * env(T_OUT, T_IN, 99, 100))[:, None]

    # 石を置く音・金づちの音
    taps = np.zeros((n, 2))
    t0 = T_INTRO + 0.3
    while t0 < T_BUILD_END - 0.5:
        k = int((t0 + HOOK) * sr)
        m = int(0.09 * sr)
        if k + m < n:
            tl = np.arange(m) / sr
            f = g.uniform(650, 1300)
            s = (np.sin(2 * np.pi * f * tl) + 0.6 * g.standard_normal(m) * np.exp(-tl / 0.004)) * np.exp(-tl / 0.018)
            amp = 0.3 * g.uniform(0.5, 1.0)
            pan = g.uniform(0.2, 0.8)
            taps[k:k + m, 0] += s * amp * (1 - pan)
            taps[k:k + m, 1] += s * amp * pan
        t0 += g.exponential(0.42)

    # やわらかい和音(外=Aメジャー、中=Dメジャー)
    def chord(freqs):
        s = np.zeros(n)
        for f in freqs:
            for det in (-0.25, 0.25):
                s += np.sin(2 * np.pi * (f + det) * tt + g.uniform(0, 6.28))
        return s / (2 * len(freqs))
    pad = chord([110, 164.81, 220, 277.18, 329.63]) * env(0, 3, T_OUT, T_IN + 0.5) \
        + chord([146.83, 220, 293.66, 369.99, 440]) * env(T_OUT, T_IN + 0.5, DUR - 1.5, DUR)
    pad = pad * (0.9 + 0.1 * np.sin(2 * np.pi * tt / 4.0))
    pad = np.stack([pad, pad], 1) * 0.5

    # ストーブのパチパチ音
    crack = np.zeros((n, 2))
    t0 = T_OUT
    while t0 < DUR:
        k = int((t0 + HOOK) * sr)
        m = int(0.006 * sr)
        if k + m < n:
            s = g.standard_normal(m) * np.exp(-np.arange(m) / (0.0015 * sr)) * g.uniform(0.05, 0.3)
            crack[k:k + m, 0] += s
            crack[k:k + m, 1] += s * g.uniform(0.6, 1.0)
        t0 += g.exponential(1 / 16)
    crack = np.stack([bp(crack[:, 0], 900, 6000), bp(crack[:, 1], 900, 6000)], 1)
    crack *= env(T_OUT, T_IN, 99, 100)[:, None]

    mix = waves * 0.42 + taps + pad + crack * 1.6
    mix *= (np.clip(tg / 0.15, 0, 1) * np.clip((DUR - tt) / 1.2, 0, 1))[:, None]
    mix = mix / np.abs(mix).max() * 0.88
    data = (mix * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(data.tobytes())


# ---------------------------------------------------------------- 本体
def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--stills":
        out_dir = sys.argv[2]
        for s in sys.argv[3:]:
            render_frame(int(float(s) * FPS)).save(f"{out_dir}/still_{float(s):05.1f}.png")
        return
    out = sys.argv[1] if len(sys.argv) > 1 else "cliff_house.mp4"
    wav = out.rsplit(".", 1)[0] + "_audio.wav"
    make_audio(wav)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", wav, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    with Pool(4) as pool:
        for i, b in enumerate(pool.imap(render_bytes, range(NF), chunksize=4)):
            proc.stdin.write(b)
            if i % 120 == 0:
                print(f"frame {i}/{NF}", flush=True)
    proc.stdin.close()
    proc.wait()
    print("done", out)


if __name__ == "__main__":
    main()
