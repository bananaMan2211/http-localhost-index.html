#!/usr/bin/env python3
"""
signal_space.py
約30種類の ASCII アートのシーンを、音楽の拍に合わせて次々に切り替えるモンタージュ。
(crimson_eye.py と同じフォルダに置いて使う。目 / ドクロ / 心臓などの絵をそこから借りる)

  python3 signal_space.py                       音なし (内部のメトロノームで切り替え)
  python3 signal_space.py song.mp3 --bpm 174    曲を流して、その BPM で切り替え
  python3 signal_space.py song.mp3 --bpm 174 --drop 12.5 --offset 0.08
      --drop   この秒数まではイントロ (目のまま)。そこから一気に切り替えが始まる
      --offset 曲の最初の拍の位置 (秒)。拍とずれるときに調整

  同じフォルダに soundtrack.mp3 を置けば、引数なしでもそれを流す。

操作:
  T                 タップテンポ (曲の拍に合わせて 4 回くらい押すと BPM と拍の位置が合う)
  [ / ]             BPM を 1 ずつ下げる / 上げる
  → / クリック       次のシーンへ        ←  前のシーンへ
  SPACE             今のシーンで止める / 再開
  H                 シーン名などの表示 ON / OFF
  M                 音楽 ON / OFF        R  最初からやり直す
  + / -  0          拡大 / 縮小 / 元の大きさ      F / F11  全画面
  ESC               全画面なら解除、そうでなければ CODE/ART を出して終了

シーン名や言葉のカードは日本語で出る (LANG = "en" にすると英語)。
"""

import argparse
import math
import os
import sys
import time

import numpy as np
import pygame

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crimson_eye as ce                                            # noqa: E402
from crimson_eye import (COLS, ROWS, CELL_W, CELL_H, W, H,          # noqa: E402
                         smoothstep, value_noise, load_font, Display, make_mouse_reader)

# ------------------------------------------------------------------
# 設定
# ------------------------------------------------------------------
BPM = 191.5                   # 曲のテンポ (--bpm で上書き)
DROP_AT = 2.0                 # この秒数まではイントロ (--drop で上書き)
SOUNDTRACK = "soundtrack.mp3" # 同じフォルダにあれば自動で流す
CUT_BEATS = (1, 1, 1, 2)      # 普段のカットの長さ (拍)。ここから選ぶ
BLITZ_EVERY, BLITZ_LEN = 32, 8  # 32 拍ごとに 8 拍、半拍ずつの高速フラッシュ区間
WORD_INSERT = 0.22            # 普段の区間で、言葉のカードを半拍はさむ確率
COLOR_LEVELS = 8              # 色の段階 (1色あたり)。8 なら 512 色
CHARSET = "".join(chr(c) for c in range(32, 127))
RAMP = " .'`^,:;-~=+*<>!ilrxXoO#%&@"
CHAR_IDX = {c: i for i, c in enumerate(CHARSET)}
RAIN_CHARS = np.array([CHAR_IDX[c] for c in "0123456789ABCDEFabcdef<>/=+*#$%&{}[]"])
NPAL = COLOR_LEVELS ** 3

# ------------------------------------------------------------------
# 表示の言葉 (日本語)
# ------------------------------------------------------------------
LANG = "ja"                   # "en" にすると英語のまま
JA = {
    # シーン名
    "EYE // SPACE": "目 // 宇宙",
    "EYE // CLARITY": "目 // 透明",
    "MORPHO // GLITCH": "モルフォ蝶 // 乱れ",
    "MOL // C8H11NO2": "分子 // C8H11NO2",
    "AUDIO // FFT+WAVE": "音 // 周波数と波形",
    "BH // LENSING": "ブラックホール // 重力レンズ",
    "FLUID // VORTEX": "流体 // 渦",
    "CAD // TORUS": "立体 // ドーナツ",
    "CAD // GEARS": "立体 // 歯車",
    "fMRI // LIVE_SCAN": "脳 // スキャン中",
    "CV // CURSOR": "視線 // カーソル",
    "VHS // 109 BPM": "ビデオ // 109 BPM",
    "CITY // HORIZON": "街 // 地平線",
    "PATCH // SHIPPED": "回路 // 完成",
    "CODE // RAIN": "コード // 雨",
    "COSMIC // NEBULA": "宇宙 // 星雲",
    "CV // STATIC": "映像 // 砂嵐",
    "GLITCH // WIPE": "乱れ // ワイプ",
    "SKULL // CHATTER": "ドクロ // カタカタ",
    "HEART // BPM": "心臓 // 鼓動",
    "MOUTH // TEETH": "口 // 歯",
    "EYES // SWARM": "目 // 群れ",
    "CORAL // SIGNAL": "珊瑚 // 信号",
    "REWARD // DOPAMINE": "報酬 // ドーパミン",
    "REWARD // RED": "報酬 // 赤",
    "REWARD // HIT": "報酬 // 一撃",
    "MOL // FORMULA": "分子 // 化学式",
    "CODE // ART": "コード // アート",
    "BLITZ // CLOCK": "高速 // 時計",
    # 言葉のカード
    "SIGNAL": "シグナル",
    "DOPAMINE": "ドーパミン",
    "REWARD": "報酬",
    "CODE": "コード",
    "CODE/ART": "コード\nアート",
    # 画面の中の文字
    "Signal - Space": "シグナル・スペース",
    "SIGNAL LOST": "信号なし",
    "STATUS: SHIPPED": "状態: 完成",
    ">> BLITZ": ">> 高速",
}

# 日本語の入ったフォント (Mac / Windows / Linux の順に探す)
JP_FONT_FILES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W5.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/meiryob.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
    "C:/Windows/Fonts/msgothic.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]
JP_FONT_NAMES = "hiraginosans,hiraginokakugothicpron,yugothic,meiryo,msgothic,notosanscjkjp,ipagothic"
_jp_fonts = {}


def jp_font(size, bold=False):
    """日本語が書けるフォント。見つからなければ None"""
    key = (size, bold)
    if key not in _jp_fonts:
        found = None
        cands = [lambda f=f: pygame.font.Font(f, size) for f in JP_FONT_FILES if os.path.exists(f)]
        cands.append(lambda: pygame.font.SysFont(JP_FONT_NAMES, size))
        for make in cands:
            try:
                f = make()
            except Exception:
                continue
            if all(m is not None for m in f.metrics("目アあ")):
                found = f
                break
        if found is not None and bold:
            found.set_bold(True)
        _jp_fonts[key] = found
    return _jp_fonts[key]


def tr(text):
    """表示用の言葉 (日本語にできないときは英語のまま)"""
    if LANG != "ja" or jp_font(JP_SIZE) is None:
        return text
    return JA.get(text, text)


# 英字以外の文字は ASCII のマスに入らないので、絵の上に直接書く
JP_SIZE = 14
OVERLAY = []


def text_cells(text):
    if text.isascii():
        return len(text)
    return int(math.ceil(jp_font(JP_SIZE).size(text)[0] / CELL_W))


def draw_overlay(img):
    """stamp() で予約した日本語を、できあがった絵 (W, H, 3) に重ねる"""
    f = jp_font(JP_SIZE)
    for r, c, text, color in OVERLAY:
        s = f.render(text, True, (255, 255, 255))
        a = pygame.surfarray.array_alpha(s).astype(np.float32)[..., None] / 255.0
        x, y = c * CELL_W, r * CELL_H + (CELL_H - s.get_height()) // 2
        w, h = min(a.shape[0], W - x), min(a.shape[1], H - y - max(0, -y))
        y0 = max(0, y)
        if w <= 0 or h <= 0:
            continue
        a = a[:w, y0 - y:y0 - y + h]
        dst = img[x:x + w, y0:y0 + h].astype(np.float32)
        img[x:x + w, y0:y0 + h] = (dst * (1.0 - a) + np.asarray(color) * 255.0 * a).astype(np.uint8)
    OVERLAY.clear()
    return img


# ------------------------------------------------------------------
# 文字 x 色 のタイル
# ------------------------------------------------------------------
def build_tiles(font):
    masks = []
    for ch in CHARSET:
        cell = pygame.Surface((CELL_W, CELL_H))
        cell.fill((0, 0, 0))
        if ch != " ":
            g = font.render(ch, True, (255, 255, 255), (0, 0, 0))
            cell.blit(g, ((CELL_W - g.get_width()) // 2, (CELL_H - g.get_height()) // 2))
        masks.append(pygame.surfarray.array3d(cell)[:, :, 0].copy())
    masks = np.stack(masks).astype(np.float32) / 255.0             # (95, cw, ch)
    lv = np.linspace(0.0, 255.0, COLOR_LEVELS)
    pal = np.stack(np.meshgrid(lv, lv, lv, indexing="ij"), -1).reshape(-1, 3)
    tiles = np.empty((len(CHARSET), NPAL, CELL_W, CELL_H, 3), np.uint8)
    for i, m in enumerate(masks):
        tiles[i] = (m[None, :, :, None] * pal[:, None, None, :]).astype(np.uint8)
    # 明るさ -> 濃さの合う文字
    ramp = np.array([CHAR_IDX[c] for c in RAMP])
    cover = masks[ramp].mean(axis=(1, 2))
    order = np.argsort(cover)
    ramp, cover = ramp[order], cover[order] / cover.max()
    lut = ramp[np.abs(np.linspace(0, 1, 256)[:, None] - cover[None, :]).argmin(axis=1)]
    return tiles.reshape(-1, CELL_W, CELL_H, 3), lut.astype(np.int64)


def dilate(m, r=1):
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-2 * r, 2 * r + 1):
            out |= np.roll(np.roll(m, dy, 0), dx, 1)
    return out


def rgb(*c):
    return np.array(c, np.float32)


def stamp(chars, col, r, c, text, color):
    """マス (r, c) から文字列を書き込む"""
    if not 0 <= r < ROWS:
        return
    if not text.isascii():                       # 日本語: マスを空けて、あとで上に書く
        c0, c1 = max(0, c), min(COLS, c + text_cells(text))
        chars[r, c0:c1] = CHAR_IDX[" "]
        col[r, c0:c1] = 0.0
        OVERLAY.append((r, c, text, tuple(float(v) for v in color)))
        return
    for i, ch in enumerate(text):
        cc = c + i
        if 0 <= cc < COLS:
            chars[r, cc] = CHAR_IDX.get(ch, CHAR_IDX["?"])
            col[r, cc] = color


# ------------------------------------------------------------------
# 毎フレームの状態 (シーンに渡す)
# ------------------------------------------------------------------
class Ctx:
    t = 0.0          # 経過秒
    beat = 0.0       # 何拍目か (小数)
    pulse = 0.0      # 拍の頭で 1、すぐ減衰
    mx = W * 0.5     # マウス (絵の座標)
    my = H * 0.5
    bpm = BPM


# ------------------------------------------------------------------
# シーン
# ------------------------------------------------------------------
class Scenes:
    def __init__(self, font, rng):
        self.rng = rng
        xs = (np.arange(COLS) + 0.5) * CELL_W
        ys = (np.arange(ROWS) + 0.5) * CELL_H
        self.px, self.py = np.meshgrid(xs, ys)
        self.S = H * 0.5
        self.X = (self.px - W * 0.5) / self.S
        self.Y = (self.py - H * 0.5) / self.S
        self.R = np.hypot(self.X, self.Y)
        self.TH = np.arctan2(self.Y, self.X)
        self.rows = np.arange(ROWS)[:, None] * np.ones((1, COLS), int)
        self.cols = np.arange(COLS)[None, :] * np.ones((ROWS, 1), int)

        self.noise = value_noise(256, 256, 24, rng, 4)
        self.noise2 = value_noise(256, 256, 8, rng, 3)
        self.ridge = 1.0 - np.abs(2.0 * value_noise(256, 256, 12, rng, 4) - 1.0)
        self.stars = rng.random((ROWS, COLS))
        self.crimson = ce.Crimson(font)
        self.pixfont = pygame.font.Font(None, 18)
        self.words = {}

        # 音声スペクトル
        self.spec_rows = int(ROWS * 0.58)
        self.spec = np.zeros((self.spec_rows, COLS), np.float32)
        self.wave = np.zeros(COLS, np.float32)
        self.spec_t = 0.0
        # コードの雨
        self.rain_speed = rng.uniform(10, 34, COLS)
        self.rain_off = rng.uniform(0, 200, COLS)
        # 街
        self.city_h = rng.uniform(0.12, 0.6, 64)
        self.city_lit = rng.random((ROWS, 64))
        # トーラスの点
        th, ph = np.meshgrid(np.linspace(0, 2 * np.pi, 170, endpoint=False),
                             np.linspace(0, 2 * np.pi, 96, endpoint=False))
        self.tor = (np.cos(th).ravel(), np.sin(th).ravel(), np.cos(ph).ravel(), np.sin(ph).ravel(),
                    ((np.arange(th.size) % 170) % 17 == 0) | ((np.arange(th.size) // 170) % 12 == 0))
        self._build_molecule()
        self._build_patch()

        # (表示名, 関数, 高速区間に使うか)
        crimson = self.crimson_scene
        self.catalog = [
            ("EYE // SPACE", lambda c: crimson(c, ce.EYE, rgb(0.9, 0.52, 0.22), rgb(0.55, 0.3, 0.12)), True),
            ("EYE // CLARITY", lambda c: crimson(c, ce.EYE, rgb(0.25, 0.62, 1.0), rgb(0.5, 0.55, 0.6)), True),
            ("MORPHO // GLITCH", self.sc_butterfly, False),
            ("MOL // C8H11NO2", self.sc_molecule, False),
            ("AUDIO // FFT+WAVE", self.sc_audio, False),
            ("BH // LENSING", self.sc_blackhole, False),
            ("FLUID // VORTEX", self.sc_vortex, False),
            ("CAD // TORUS", self.sc_torus, False),
            ("CAD // GEARS", self.sc_gears, False),
            ("fMRI // LIVE_SCAN", self.sc_brain, True),
            ("CV // CURSOR", self.sc_cursor, True),
            ("VHS // 109 BPM", self.sc_ring, False),
            ("CITY // HORIZON", self.sc_city, False),
            ("PATCH // SHIPPED", self.sc_patch, False),
            ("CODE // RAIN", self.sc_rain, False),
            ("COSMIC // NEBULA", self.sc_nebula, False),
            ("CV // STATIC", self.sc_static, True),
            ("GLITCH // WIPE", self.sc_wipe, False),
            ("SKULL // CHATTER", lambda c: crimson(c, ce.SKULL, rgb(1.0, 0.1, 0.15)), False),
            ("HEART // BPM", lambda c: crimson(c, ce.HEART, rgb(1.0, 0.1, 0.15)), False),
            ("MOUTH // TEETH", lambda c: crimson(c, ce.MOUTH, rgb(1.0, 0.1, 0.15)), False),
            ("EYES // SWARM", lambda c: crimson(c, ce.EYES, rgb(1.0, 0.1, 0.15)), False),
            ("CORAL // SIGNAL", lambda c: self.sc_word(c, "SIGNAL", "signal"), True),
            ("REWARD // DOPAMINE", lambda c: self.sc_word(c, "DOPAMINE", "green"), True),
            ("REWARD // RED", lambda c: self.sc_word(c, "DOPAMINE", "red"), True),
            ("REWARD // HIT", lambda c: self.sc_word(c, "REWARD", "red"), True),
            ("MOL // FORMULA", lambda c: self.sc_word(c, "C8H11NO2", "red"), True),
            ("CODE // ART", lambda c: self.sc_word(c, "CODE", "code"), True),
            ("BLITZ // CLOCK", self.sc_clock, True),
        ]
        self.word_ids = [i for i, s in enumerate(self.catalog) if s[0].startswith(("CORAL", "REWARD", "MOL // F", "CODE // ART"))]
        self.outro = lambda c: self.sc_word(c, "CODE/ART", "white")

    # ---------------- 道具 ----------------
    def tint(self, L, color, lo=0.45):
        return color[None, None, :] * (lo + (1.0 - lo) * L)[..., None]

    def box(self, x0, x1, y0, y1):
        """X, Y の範囲を囲むマスの範囲 (slice)"""
        c0 = max(0, int((x0 * self.S + W * 0.5) / CELL_W))
        c1 = min(COLS, int((x1 * self.S + W * 0.5) / CELL_W) + 2)
        r0 = max(0, int((y0 * self.S + H * 0.5) / CELL_H))
        r1 = min(ROWS, int((y1 * self.S + H * 0.5) / CELL_H) + 2)
        return slice(r0, max(r0, r1)), slice(c0, max(c0, c1))

    def samp(self, tex, u, v):
        n = tex.shape[0]
        return tex[np.floor(v * n).astype(np.int64) % n, np.floor(u * n).astype(np.int64) % n]

    def starfield(self, c, density=0.994, level=0.55):
        tw = 0.6 + 0.4 * np.sin(self.stars * 90.0 + c.t * 3.0)
        return np.where(self.stars > density, level * tw, 0.0)

    def word(self, text):
        """ドット文字の言葉を、マス単位の濃さ (0..1) にする"""
        if text not in self.words:
            f = self.pixfont if text.isascii() else jp_font(40, bold=True)
            lines = [f.render(t, False, (255, 255, 255), (0, 0, 0)) for t in text.split("\n")]
            sw = max(im.get_width() for im in lines)
            sh = sum(im.get_height() for im in lines)
            s = pygame.Surface((sw, sh))
            s.fill((0, 0, 0))
            yy = 0
            for im in lines:                                  # "\n" で 2 段にできる
                s.blit(im, ((sw - im.get_width()) // 2, yy))
                yy += im.get_height()
            k = min(0.84 * W / sw, (0.42 if len(lines) == 1 else 0.8) * H / sh)
            s = pygame.transform.scale(s, (max(1, int(sw * k)), max(1, int(sh * k))))
            cv = pygame.Surface((W, H))
            cv.fill((0, 0, 0))
            cv.blit(s, ((W - s.get_width()) // 2, (H - s.get_height()) // 2))
            a = pygame.surfarray.array3d(cv)[:, :, 0].T.astype(np.float32) / 255.0
            self.words[text] = a.reshape(ROWS, CELL_H, COLS, CELL_W).mean(axis=(1, 3))
        return self.words[text]

    # ---------------- crimson_eye の絵 (色を付け直す) ----------------
    def crimson_scene(self, c, mode, tint, skin=None):
        cr = self.crimson
        cr.mode = mode
        L, red = cr.shade()
        red = smoothstep(0.25, 0.75, red)[..., None]
        base = rgb(0.93, 0.9, 0.86) * (1.0 - red) + tint * red
        col = base * (0.45 + 0.55 * L[..., None])
        if skin is not None:              # 目のまわりを木目のような色の横縞に
            grain = 0.5 + 0.5 * np.sin(self.Y * 70.0 + 6.0 * self.samp(self.noise, self.X * 0.4, self.Y * 0.1))
            bgL = (0.35 + 0.3 * grain) * (L < 0.08)
            bgL = np.where(cr.eye_layer(self.px, self.py, cr.cx, cr.cy, 1.0, cr.yaw, cr.pitch,
                                        cr.lid_open, cr.pupil)[2], 0.0, bgL)
            L = np.maximum(L, bgL)
            col = np.where((bgL > 0)[..., None], self.tint(bgL, skin, 0.5), col)
        return L, col

    # ---------------- 言葉のカード ----------------
    def sc_word(self, c, text, style):
        m = self.word(tr(text)) > 0.35
        r = self.rows
        if style == "signal":                       # オレンジの横縞に暗い文字
            L = np.where(r % 2 == 0, 0.8, 0.58) * np.ones((ROWS, COLS))
            L = np.where(m, 0.04, L)
            return L, self.tint(L, rgb(0.98, 0.52, 0.3), 0.55)
        if style == "green":                        # 緑のノイズに白い文字 + 黒いふち
            n = self.samp(self.noise2, self.X * 0.5 + c.t * 0.06, self.Y * 0.5 - c.t * 0.04)
            L = 0.25 + 0.55 * n
            col = np.stack([0.3 + 0.5 * n, 0.85 + 0.1 * n, 0.2 + 0.1 * n], -1) * (0.5 + 0.5 * L[..., None])
            ring = dilate(m, 1) & ~m
            L = np.where(m, 1.0, np.where(ring, 0.0, L))
            col = np.where(m[..., None], rgb(1, 1, 1), col)
            return L, col
        if style == "code":                         # 紫に黄色い点、白い文字
            dots = (r % 3 == 0) & (self.cols % 4 == 0)
            L = np.where(dots, 0.75, 0.28)
            col = np.where(dots[..., None], rgb(1.0, 0.85, 0.2), rgb(0.45, 0.2, 0.75))
            ring = dilate(m, 1) & ~m
            L = np.where(m, 1.0, np.where(ring, 0.0, L))
            col = np.where(m[..., None], rgb(1, 1, 1), col)
            return L, col
        # red / white: 黒地に文字、うっすら走査線
        color = rgb(1.0, 0.12, 0.16) if style == "red" else rgb(0.95, 0.95, 0.95)
        L = np.where(r % 3 == 0, 0.07, 0.0)
        L = np.where(m, 0.95 - 0.1 * (r % 2), L)
        return L, self.tint(L, color, 0.5)

    def sc_clock(self, c):
        text = time.strftime("%H:%M") if int(c.beat) % 2 == 0 else time.strftime("%H %M")
        m = self.word(text) > 0.35
        L = np.where(m, 0.97, np.where(self.rows % 3 == 0, 0.05, 0.0))
        return L, self.tint(L, rgb(0.95, 0.95, 0.95), 0.5)

    # ---------------- 蝶 ----------------
    def sc_butterfly(self, c):
        flap = 0.55 + 0.45 * abs(math.cos(c.t * 5.0))
        x = self.X / (0.25 * flap + 1e-3)
        y = -(self.Y - 0.15) / 0.25
        r = np.hypot(x, y)
        th = np.arctan2(y, x)
        rb = np.exp(np.sin(th)) - 2 * np.cos(4 * th) + np.sin((2 * th - math.pi) / 24) ** 5
        wing = r < rb
        k = np.clip(r / np.maximum(rb, 1e-3), 0, 1)
        vein = 0.5 + 0.5 * np.sin(th * 22)
        L = np.where(wing, 0.3 + 0.45 * k + 0.25 * vein * k, self.starfield(c))
        L = np.where(wing & (k > 0.88), 0.95, L)
        body = (np.abs(self.X) < 0.025) & (self.Y > -0.35) & (self.Y < 0.55)
        L = np.where(body, 0.5, L)
        hue = 0.5 + 0.5 * np.sin(th * 2 + c.t * 2)
        col = np.stack([0.15 + 0.6 * k * hue, 0.5 + 0.4 * k, 0.95 - 0.2 * hue * k], -1)
        col = np.where(wing[..., None], col * (0.5 + 0.5 * L[..., None]), rgb(0.8, 0.85, 1.0) * L[..., None])
        return L, col

    # ---------------- 分子 (ドーパミン) ----------------
    def _build_molecule(self):
        a = []
        ring = [(1.4 * math.cos(math.radians(d)), 1.4 * math.sin(math.radians(d)), 0.0) for d in range(0, 360, 60)]
        for p in ring:
            a.append(("C", *p))
        def at(ang, rad, z=0.0):
            return rad * math.cos(math.radians(ang)), rad * math.sin(math.radians(ang)), z
        a += [("O", *at(120, 2.8)), ("O", *at(180, 2.8)),                     # 6, 7
              ("C", 2.9, 0.0, 0.0), ("C", 3.7, 1.25, 0.4), ("N", 5.1, 1.2, 0.0),  # 8, 9, 10
              ("H", *at(60, 2.45)), ("H", *at(240, 2.45)), ("H", *at(300, 2.45)),  # 11-13
              ("H", -1.7, 3.3, 0.0), ("H", -3.7, -0.4, 0.0),                     # 14, 15
              ("H", 2.9, -0.6, 0.85), ("H", 2.9, -0.6, -0.85),                   # 16, 17
              ("H", 3.7, 1.85, -0.45), ("H", 3.5, 1.9, 1.2),                     # 18, 19
              ("H", 5.6, 0.4, 0.3), ("H", 5.5, 2.0, -0.3)]                       # 20, 21
        self.mol_el = [e for e, *_ in a]
        P = np.array([p for _, *p in a])
        self.mol_xyz = P - P.mean(axis=0)
        self.mol_bonds = [(i, (i + 1) % 6) for i in range(6)] + [
            (2, 6), (3, 7), (0, 8), (8, 9), (9, 10), (1, 11), (4, 12), (5, 13),
            (6, 14), (7, 15), (8, 16), (8, 17), (9, 18), (9, 19), (10, 20), (10, 21)]

    def sc_molecule(self, c):
        # 面内でゆっくり回り、少し首を振る (真横にならないので形が読める)
        A, B, Cx = c.t * 0.6, 0.6 * math.sin(c.t * 0.8), 0.3
        rz = np.array([[math.cos(A), -math.sin(A), 0], [math.sin(A), math.cos(A), 0], [0, 0, 1]])
        ry = np.array([[math.cos(B), 0, math.sin(B)], [0, 1, 0], [-math.sin(B), 0, math.cos(B)]])
        rx = np.array([[1, 0, 0], [0, math.cos(Cx), -math.sin(Cx)], [0, math.sin(Cx), math.cos(Cx)]])
        P = self.mol_xyz @ (rx @ ry @ rz).T * 0.2
        L = self.starfield(c)
        col = rgb(0.8, 0.85, 1.0) * L[..., None]
        for i, j in self.mol_bonds:
            ax, ay, bx, by = P[i, 0], P[i, 1], P[j, 0], P[j, 1]
            sl = self.box(min(ax, bx) - 0.03, max(ax, bx) + 0.03, min(ay, by) - 0.03, max(ay, by) + 0.03)
            X, Y = self.X[sl], self.Y[sl]
            vx, vy = bx - ax, by - ay
            tt = np.clip(((X - ax) * vx + (Y - ay) * vy) / max(vx * vx + vy * vy, 1e-6), 0, 1)
            m = np.hypot(X - ax - tt * vx, Y - ay - tt * vy) < 0.018
            L[sl] = np.where(m, 0.45, L[sl])
            col[sl] = np.where(m[..., None], rgb(0.6, 0.6, 0.65), col[sl])
        size = {"C": 0.075, "O": 0.088, "N": 0.082, "H": 0.045}
        color = {"C": rgb(0.92, 0.92, 0.95), "O": rgb(1.0, 0.15, 0.2), "N": rgb(0.3, 0.5, 1.0),
                 "H": rgb(0.95, 0.95, 0.95)}
        for k in np.argsort(P[:, 2]):              # 奥から順に
            el = self.mol_el[k]
            r = size[el] * 1.2 * (1.0 + 0.12 * c.pulse)
            sl = self.box(P[k, 0] - r, P[k, 0] + r, P[k, 1] - r, P[k, 1] + r)
            dx, dy = (self.X[sl] - P[k, 0]) / r, (self.Y[sl] - P[k, 1]) / r
            d2 = dx * dx + dy * dy
            m = d2 < 1.0
            nz = np.sqrt(np.clip(1.0 - d2, 0, 1))
            lam = np.clip(-0.4 * dx - 0.5 * dy + 0.75 * nz, 0, 1)
            Ls = np.clip(0.15 + 0.75 * lam + 0.4 * lam ** 20, 0, 1)
            L[sl] = np.where(m, Ls, L[sl])
            col[sl] = np.where(m[..., None], color[el] * (0.35 + 0.65 * Ls[..., None]), col[sl])
        return L, col

    # ---------------- 音声スペクトル ----------------
    def _spec_step(self, c):
        rng = self.rng
        n = self.spec_rows
        freq = 1.0 - np.linspace(0, 1, n)                          # 上ほど高い音
        base = 0.5 * np.exp(-freq * 3.0) + c.pulse * 0.9 * np.exp(-freq * 9.0)
        for k in range(4):
            pos = 0.15 + 0.18 * k + 0.03 * math.sin(c.t * 0.7 + k)
            base += 0.45 * np.exp(-((freq - pos) / 0.012) ** 2) * (0.5 + 0.5 * math.sin(c.t * 3 + k))
        new = np.clip(base + rng.random(n) * (0.15 + 0.35 * c.pulse), 0, 1)
        self.spec = np.roll(self.spec, -1, axis=1)
        self.spec[:, -1] = new
        self.wave = np.roll(self.wave, -1)
        self.wave[-1] = (0.2 + 0.8 * c.pulse) * rng.uniform(0.2, 1.0)

    def sc_audio(self, c):
        steps = min(COLS, max(1, int((c.t - self.spec_t) * 60)))
        if c.t - self.spec_t > 1.0:
            steps = COLS
        for _ in range(steps):
            self._spec_step(c)
        self.spec_t = c.t
        n = self.spec_rows
        L = np.zeros((ROWS, COLS))
        col = np.zeros((ROWS, COLS, 3), np.float32)
        v = self.spec
        L[:n] = v
        col[:n] = np.stack([np.clip(1.4 * v, 0, 1) ** 0.8, np.clip(1.3 * v - 0.35, 0, 1),
                            np.clip(0.45 + 0.6 * np.sin(np.pi * v * 0.9) - 0.4 * v, 0, 1)], -1)
        cy = n + (ROWS - n) // 2
        half = (ROWS - n) // 2 - 1
        rr = np.abs(np.arange(ROWS) - cy)[:, None]
        bar = (np.arange(ROWS)[:, None] >= n) & (rr <= self.wave[None, :] * half)
        L = np.where(bar, 0.85, L)
        L = np.where((np.arange(ROWS)[:, None] == cy) & (np.arange(COLS)[None, :] % 2 == 0), 0.5, L)
        col = np.where(bar[..., None], rgb(0.55, 0.85, 1.0), col)
        col = np.where((np.arange(ROWS)[:, None] == cy)[..., None] & ~bar[..., None], rgb(0.4, 0.6, 0.8), col)
        return L, col

    # ---------------- ブラックホール ----------------
    def sc_blackhole(self, c):
        X, Y = self.X, self.Y
        L = self.starfield(c, 0.992)
        col = rgb(0.85, 0.85, 1.0) * L[..., None]
        yd = Y / 0.25
        rd = np.hypot(X, yd)
        thd = np.arctan2(yd, X)
        swirl = self.samp(self.noise2, rd * 0.9, thd / (2 * np.pi) + c.t * 0.12)
        dop = 0.5 + 0.5 * (-X / np.maximum(rd, 1e-3))
        Ld = np.clip((0.35 + 0.65 * swirl) * (0.35 + 0.65 * dop) * smoothstep(0.43, 0.56, rd)
                     * (1.0 - smoothstep(0.85, 1.2, rd)) * 1.4, 0, 1)
        disk = (rd > 0.43) & (rd < 1.2)
        rl = np.hypot(X, (Y + 0.02) / 0.95)
        lens = (rl > 0.31) & (rl < 0.55) & (Y < 0.05)
        Ll = (1.0 - smoothstep(0.31, 0.55, rl)) * 1.1 * (0.6 + 0.4 * self.samp(self.noise2, rl, np.arctan2(Y, X) / 6.28 + c.t * 0.12))
        photon = np.abs(rl - 0.31) < 0.013
        shadow = rl < 0.30
        hot = lambda l: np.stack([np.ones_like(l), 0.5 + 0.45 * l, 0.15 + 0.7 * l ** 2], -1) * (0.4 + 0.6 * l[..., None])
        back = disk & (Y <= 0)
        L = np.where(back, Ld, L)
        col = np.where(back[..., None], hot(Ld), col)
        L = np.where(lens, np.maximum(L, Ll), L)
        col = np.where(lens[..., None], hot(L), col)
        L = np.where(shadow, 0.0, L)
        L = np.where(photon, 1.0, L)
        col = np.where(photon[..., None], rgb(1, 0.95, 0.85), col)
        front = disk & (Y > 0)
        L = np.where(front, Ld, L)
        col = np.where(front[..., None], hot(Ld), col)
        return L, col

    # ---------------- 渦 ----------------
    def sc_vortex(self, c):
        r = self.R + 1e-3
        th = self.TH
        v = np.sin(th * 3 + 5 * np.log(r) - c.t * 4.0)
        L = (0.5 + 0.5 * v) ** 3 * smoothstep(0.02, 0.25, r) * (1.0 - smoothstep(0.95, 1.6, r))
        L = np.clip(L + 0.18 * np.sin(th * 40 + 12 * np.log(r) - c.t * 6) * L + 0.1 * c.pulse * L, 0, 1)
        col = rgb(0.3, 0.5, 0.85) * (1 - L[..., None]) + rgb(0.95, 0.97, 1.0) * L[..., None]
        return L, col * (0.45 + 0.55 * L[..., None])

    # ---------------- トーラス ----------------
    def sc_torus(self, c):
        ct, st, cp, sp, wire = self.tor
        A, B = c.t * 1.1, c.t * 0.7
        cA, sA, cB, sB = math.cos(A), math.sin(A), math.cos(B), math.sin(B)
        R1, R2, K2 = 0.33, 0.72, 3.2
        cx = R2 + R1 * ct
        cy = R1 * st
        x = cx * (cB * cp + sA * sB * sp) - cy * cA * sB
        y = cx * (sB * cp - sA * cB * sp) + cy * cA * cB
        z = K2 + cA * cx * sp + cy * sA
        lum = cp * ct * sB - cA * ct * sp - sA * st + cB * (cA * st - ct * sA * sp)
        k = K2 / z * (1.0 + 0.05 * c.pulse)
        col_i = np.clip(((x * k) * self.S + W * 0.5) / CELL_W, 0, COLS - 1).astype(np.int64)
        row_i = np.clip(((-y * k) * self.S + H * 0.5) / CELL_H, 0, ROWS - 1).astype(np.int64)
        order = np.argsort(-z)                     # 手前を最後に書く
        Lg = np.full((ROWS, COLS), -1.0)
        Wg = np.zeros((ROWS, COLS), bool)
        Lg[row_i[order], col_i[order]] = np.clip(0.15 + 0.6 * lum[order], 0, 1)
        Wg[row_i[order], col_i[order]] = wire[order]
        on = Lg >= 0
        L = np.where(on, Lg, self.starfield(c))
        L = np.where(on & Wg, np.maximum(L, 0.8), L)
        col = np.where((on & Wg)[..., None], rgb(0.3, 0.9, 1.0), rgb(0.92, 0.93, 0.96)) * (0.4 + 0.6 * L[..., None])
        return L, col

    # ---------------- 歯車 ----------------
    def sc_gears(self, c):
        X, Y = self.X, self.Y
        L = np.zeros((ROWS, COLS))
        col = np.zeros((ROWS, COLS, 3), np.float32)
        c1 = (-0.5, 0.08, 0.44, 16)
        a2 = math.radians(-28)
        c2 = (c1[0] + 0.76 * math.cos(a2), c1[1] + 0.76 * math.sin(a2), 0.30, 11)
        a3 = math.radians(42)
        c3 = (c2[0] + 0.52 * math.cos(a3), c2[1] + 0.52 * math.sin(a3), 0.20, 7)
        w1 = 0.9
        w2 = -w1 * c1[3] / c2[3]
        w3 = -w2 * c2[3] / c3[3]
        tints = (rgb(0.88, 0.9, 0.95), rgb(0.35, 0.9, 1.0), rgb(0.95, 0.95, 0.95))
        for (gx, gy, R, n), w, tc in zip((c1, c2, c3), (w1, w2, w3), tints):
            dx, dy = X - gx, Y - gy
            r = np.hypot(dx, dy)
            a = np.arctan2(dy, dx) - w * c.t
            tooth = smoothstep(-0.25, 0.25, np.sin(n * a))
            outer = R + 0.055 * tooth - 0.02
            body = (r < outer) & (r > R * 0.16)
            spoke_hole = (r > R * 0.36) & (r < R * 0.72) & (np.sin(5 * a) > 0.35)
            g = body & ~spoke_hole
            Lg = 0.4 + 0.35 * (0.5 - 0.5 * dy / R) + 0.5 * (r > outer - 0.025) + 0.3 * (np.abs(r - R * 0.36) < 0.015)
            Lg = np.clip(Lg, 0, 1)
            L = np.where(g, Lg, L)
            col = np.where(g[..., None], tc * (0.4 + 0.6 * Lg[..., None]), col)
        bar = (self.cols < 3)
        L = np.where(bar, 0.8, L)
        col = np.where(bar[..., None], rgb(1.0, 0.15, 0.2), col)
        return L, col

    # ---------------- 脳 (fMRI) ----------------
    def sc_brain(self, c):
        X, Y = self.X, self.Y
        cer = (((X + 0.02) / 0.8) ** 2 + ((Y + 0.1) / 0.52) ** 2 < 1.0) & (Y < 0.24 - 0.12 * X)
        cbl = ((X - 0.45) / 0.27) ** 2 + ((Y - 0.32) / 0.15) ** 2 < 1.0
        stem = (np.abs(X - 0.18 + 0.15 * (Y - 0.2)) < 0.06) & (Y > 0.18) & (Y < 0.66)
        brain = cer | cbl | stem
        g = self.samp(self.ridge, X * 0.7 + 0.3, Y * 0.7 + 0.3)
        fold = smoothstep(0.72, 0.95, g)
        fine = 0.5 + 0.5 * np.sin((X - 0.45) * 90 + (Y - 0.32) * 10)
        Lb = 0.28 + 0.42 * np.where(cbl & ~cer, fine, fold) + 0.15 * (-Y)
        Lb = np.clip(Lb, 0, 1)
        even = int(c.beat) % 2 == 0
        ay = np.exp(-(((X + 0.38) / 0.28) ** 2 + ((Y + 0.12) / 0.26) ** 2)) * (0.35 + 0.65 * c.pulse * even + 0.25)
        ac = np.exp(-(((X - 0.3) / 0.26) ** 2 + ((Y + 0.16) / 0.24) ** 2)) * (0.35 + 0.65 * c.pulse * (not even) + 0.25)
        act = np.clip(np.maximum(ay, ac) * cer, 0, 1)
        base = rgb(0.55, 0.6, 0.78) * Lb[..., None]
        hot = np.where((ay > ac)[..., None], rgb(1.0, 0.82, 0.2), rgb(0.2, 0.95, 1.0))
        L = np.where(brain, np.maximum(Lb, act * 0.95), 0.0)
        col = np.where(brain[..., None], base * (1 - act[..., None]) + hot * act[..., None], 0.0)
        ys = ((c.t * 0.6) % 1.0) * 2.2 - 1.1
        scan = np.abs(Y - ys) < 0.012
        L = np.where(scan, np.maximum(L, 0.6), L)
        col = np.where(scan[..., None], rgb(0.3, 1.0, 0.5), col)
        return L, col

    # ---------------- 巨大カーソル ----------------
    def sc_cursor(self, c):
        X, Y = self.X, self.Y
        tipx = float(np.clip((c.mx - W * 0.5) / self.S, -1.1, 0.4)) * 0.4 - 0.35
        tipy = float(np.clip((c.my - H * 0.5) / self.S, -1.0, 1.0)) * 0.15 - 0.8
        s = 0.085 * (1.0 + 0.06 * c.pulse)
        pts = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
        px = (X - tipx) / s
        py = (Y - tipy) / s
        inside = np.zeros((ROWS, COLS), bool)
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            cond = ((y1 > py) != (y2 > py)) & (px < (x2 - x1) * (py - y1) / (y2 - y1 + 1e-9) + x1)
            inside ^= cond
        er = inside & np.roll(inside, 1, 0) & np.roll(inside, -1, 0) & np.roll(inside, 1, 1) & np.roll(inside, -1, 1)
        edge = inside & ~er
        dots = (self.rows % 2 == 0) & (self.cols % 2 == 0)
        flick = 0.85 + 0.15 * self.samp(self.noise2, X * 0.3 + c.t * 0.2, Y * 0.3)
        Lbg = np.where(dots, 0.42 * flick, 0.0)
        g = (X + 1.32) / 2.64
        colbg = np.stack([0.2 + 0.2 * g, 0.75 + 0.2 * (1 - g), 0.7 - 0.3 * g], -1)
        L = np.where(edge, 1.0, np.where(inside, Lbg * 0.25, Lbg))
        col = np.where(edge[..., None], rgb(1, 1, 1), colbg * (0.5 + 0.5 * L[..., None]))
        return L, col

    # ---------------- 光る輪 (VHS) ----------------
    def sc_ring(self, c):
        X, Y = self.X, self.Y
        r0 = 0.42 * (1.0 + 0.1 * c.pulse)
        chans = []
        for off in (-0.03, 0.0, 0.03):
            rr = np.hypot(X - off, Y)
            chans.append(np.exp(-((rr - r0) / 0.035) ** 2))
        ch = np.stack(chans, -1)
        L = np.clip(ch.max(-1) * 1.05, 0, 1)
        col = np.clip(ch * rgb(1.0, 0.95, 1.0) + rgb(0.15, 0.0, 0.25) * L[..., None], 0, 1)
        chars = np.full((ROWS, COLS), -1)
        lost = tr("SIGNAL LOST")
        stamp(chars, col, ROWS // 2 - 1, COLS // 2 - text_cells(lost) // 2, lost, rgb(0.9, 0.9, 0.9))
        stamp(chars, col, ROWS // 2 + 1, COLS // 2 - 3, "109 BPM", rgb(1.0, 0.2, 0.25))
        stamp(chars, col, ROWS - 3, 2, "PLAY  >  SP  0:%05.2f" % (c.t % 60), rgb(0.85, 0.85, 0.85))
        return L, col, chars

    # ---------------- 夜の街 ----------------
    def sc_city(self, c):
        X, Y = self.X, self.Y
        hz = 0.05
        L = np.zeros((ROWS, COLS))
        col = np.zeros((ROWS, COLS, 3), np.float32)
        ground = Y > hz + 0.01
        z = 0.35 / np.maximum(Y - hz, 1e-3)
        xw = X * z
        gl = (np.abs(((z + c.t * 3.0) % 1.0) - 0.5) > 0.44) | (np.abs(((xw * 1.5) % 1.0) - 0.5) > 0.45)
        fade = np.clip(1.6 / z, 0, 1)
        Lg = np.where(gl, 0.9 * fade, 0.0)
        L = np.where(ground, Lg, L)
        col = np.where(ground[..., None], rgb(1.0, 0.3, 0.85) * (0.4 + 0.6 * Lg[..., None]), col)
        # 夕日 (横縞が抜ける)
        sun_r = np.hypot(X, (Y - (hz - 0.38)) * 1.0)
        sun = (sun_r < 0.32) & (Y < hz) & ~((np.sin(Y * 70) > 0.5) & (Y > hz - 0.3))
        Ls = 0.55 + 0.4 * smoothstep(hz - 0.7, hz, Y)
        L = np.where(sun, Ls, L)
        col = np.where(sun[..., None], np.stack([np.ones_like(Ls), 0.25 + 0.55 * (1 - smoothstep(hz - 0.7, hz, Y)),
                                                 0.45 * np.ones_like(Ls)], -1), col)
        # ビル
        bid = np.floor((X + 1.4) / 0.11).astype(np.int64)
        hgt = self.city_h[bid % 64] * (0.9 + 0.1 * math.sin(c.t * 0.5))
        bld = (Y < hz) & (Y > hz - hgt)
        lit = ((self.rows % 2 == 0) & (self.cols % 3 == 1)) & (self.city_lit[self.rows, bid % 64] > 0.45)
        Lb = np.where(lit, 0.8, 0.12)
        L = np.where(bld, Lb, L)
        col = np.where(bld[..., None], np.where(lit[..., None], rgb(1.0, 0.9, 0.55), rgb(0.35, 0.2, 0.6)), col)
        return L, col

    # ---------------- ノードのつながった図 ----------------
    def _build_patch(self):
        n = [(8, 8, 18, 5, "noise1"), (8, 26, 18, 5, "audioin"), (40, 16, 18, 5, "feedback"),
             (72, 8, 18, 5, "lookup"), (72, 28, 18, 5, "level1"), (104, 18, 18, 5, "render"),
             (104, 40, 18, 5, "glitch"), (104, 58, 18, 5, "out1")]
        self.patch_nodes = n
        links = [(0, 2), (1, 2), (2, 3), (2, 4), (3, 5), (4, 5), (5, 6), (6, 7)]
        self.patch_paths = []
        for a, b in links:
            ar, ac = n[a][1] + n[a][3] // 2, n[a][0] + n[a][2]
            br, bc = n[b][1] + n[b][3] // 2, n[b][0] - 1
            midc = (ac + bc) // 2
            path = [(ar, cc) for cc in range(ac, midc)]
            step = 1 if br >= ar else -1
            path += [(rr, midc) for rr in range(ar, br, step)]
            path += [(br, cc) for cc in range(midc, bc + 1)]
            self.patch_paths.append(np.array(path))

    def sc_patch(self, c):
        L = np.zeros((ROWS, COLS))
        col = np.zeros((ROWS, COLS, 3), np.float32)
        chars = np.full((ROWS, COLS), -1)
        for k, p in enumerate(self.patch_paths):
            L[p[:, 0], p[:, 1]] = 0.35
            col[p[:, 0], p[:, 1]] = rgb(0.6, 0.6, 0.65)
            i = int(((c.t * 1.5 + k * 0.37) % 1.0) * len(p))
            for j in range(max(0, i - 3), i + 1):
                L[p[j, 0], p[j, 1]] = 1.0
                col[p[j, 0], p[j, 1]] = rgb(0.3, 1.0, 0.9)
        for k, (c0, r0, w, h, name) in enumerate(self.patch_nodes):
            hot = (int(c.beat) + k) % 4 == 0
            edge_c = rgb(1.0, 0.25, 0.3) if hot else rgb(0.9, 0.9, 0.9)
            L[r0, c0:c0 + w] = 0.8
            L[r0 + h - 1, c0:c0 + w] = 0.8
            L[r0:r0 + h, c0] = 0.8
            L[r0:r0 + h, c0 + w - 1] = 0.8
            col[r0:r0 + h, c0:c0 + w] = edge_c
            L[r0 + 1:r0 + h - 1, c0 + 1:c0 + w - 1] = 0.0
            stamp(chars, col, r0 + 2, c0 + 2, name, rgb(0.9, 0.9, 0.9))
        panel_c = 136
        for k, name in enumerate(("noise1", "feedback", "lookup", "level1", "render", "glitch")):
            v = 0.5 + 0.5 * math.sin(c.t * (1.3 + k * 0.4) + k)
            stamp(chars, col, 10 + k * 3, panel_c, "%-9s %4.2f" % (name, v), rgb(0.85, 0.85, 0.85))
            nbar = int(v * 14)
            L[11 + k * 3, panel_c:panel_c + nbar] = 0.7
            col[11 + k * 3, panel_c:panel_c + nbar] = rgb(0.3, 1.0, 0.9)
        stamp(chars, col, ROWS - 3, panel_c, tr("STATUS: SHIPPED"), rgb(1.0, 0.25, 0.3))
        return L, col, chars

    # ---------------- コードの雨 ----------------
    def sc_rain(self, c):
        heads = (c.t * self.rain_speed + self.rain_off) % (ROWS + 30)
        d = heads[None, :] - np.arange(ROWS)[:, None]
        trail = (d >= 0) & (d < 22)
        L = np.where(trail, np.clip(1.0 - d / 22.0, 0, 1) ** 1.4, 0.0)
        head = (d >= 0) & (d < 1)
        h = (self.cols * 31 + self.rows * 17 + np.floor(c.t * 9 + self.cols)).astype(np.int64)
        chars = np.where(trail, RAIN_CHARS[h % len(RAIN_CHARS)], -1)
        col = np.where(head[..., None], rgb(1, 1, 1), rgb(0.25, 1.0, 0.45) * (0.3 + 0.7 * L[..., None]))
        return np.where(head, 1.0, L), col, chars

    # ---------------- 星雲 ----------------
    def sc_nebula(self, c):
        X, Y = self.X, self.Y
        n1 = self.samp(self.noise, X * 0.35 + c.t * 0.02, Y * 0.35)
        n2 = self.samp(self.noise2, X * 0.6 - c.t * 0.03, Y * 0.6 + c.t * 0.01)
        v = np.clip(n1 * 1.5 - 0.4 + 0.35 * n2 + 0.08 * c.pulse, 0, 1)
        L = np.maximum(v ** 1.2, self.starfield(c, 0.993, 0.9))
        c1, c2, c3 = rgb(0.5, 0.15, 0.8), rgb(1.0, 0.35, 0.7), rgb(1.0, 0.9, 0.5)
        t2 = v[..., None]
        col = np.where(t2 < 0.5, c1 * (1 - t2 * 2) + c2 * (t2 * 2), c2 * (2 - t2 * 2) + c3 * (t2 * 2 - 1))
        col = np.where((v < 0.05)[..., None], rgb(0.9, 0.9, 1.0), col) * (0.4 + 0.6 * L[..., None])
        return L, col

    # ---------------- 砂嵐 ----------------
    def sc_static(self, c):
        L = self.rng.random((ROWS, COLS)) ** 1.5
        band = np.abs(((self.Y + c.t * 0.8) % 2.0) - 1.0) < 0.08
        L = np.where(band, np.clip(L + 0.35, 0, 1), L * 0.8)
        tint = self.rng.random((ROWS, 1, 3)) * 0.25 + 0.75
        col = tint * L[..., None]
        return L, col

    # ---------------- 赤い帯が横切るワイプ ----------------
    def sc_wipe(self, c):
        X, Y = self.X, self.Y
        e = -1.45 + ((c.t * 0.9) % 1.0) * 2.9
        left = X < e
        stripes = 0.55 + 0.35 * np.sin(Y * 40 + X * 10 + c.t * 8)
        noise = self.rng.random((ROWS, COLS))
        nearc = np.abs(X - e) < 0.15
        colnoise = self.rng.random(COLS)[None, :] > 0.5
        L = np.where(left, stripes, noise * 0.75)
        L = np.where(nearc & colnoise, 1.0, L)
        col = np.where(left[..., None], rgb(1.0, 0.12, 0.18), rgb(0.85, 0.85, 0.85)) * (0.4 + 0.6 * L[..., None])
        return L, col


# ------------------------------------------------------------------
# モンタージュ (いつ、どのシーンに切り替えるか)
# ------------------------------------------------------------------
class Montage:
    def __init__(self, scenes, bpm, drop_at, offset, rng):
        self.sc = scenes
        self.rng = rng
        self.bpm = bpm
        self.drop_at = drop_at
        self.offset = offset           # 拍の基準 (秒)
        self.cur = 0
        self.history = [0]
        self.next_cut = None
        self.cut_t = -9.0
        self.hold = False
        self.bags = {True: [], False: []}
        self.taps = []

    def beat_at(self, t):
        return (t - self.offset) * self.bpm / 60.0

    def _pick(self, blitz):
        cat = self.sc.catalog
        pool = [i for i, s in enumerate(cat) if (s[2] if blitz else True)]
        bag = self.bags[blitz]
        if not bag:
            bag.extend(self.rng.permutation(pool).tolist())
        nxt = bag.pop()
        if nxt == self.cur and bag:
            nxt = bag.pop()
        return nxt

    def jump(self, idx, t):
        self.cur = idx % len(self.sc.catalog)
        self.history.append(self.cur)
        self.history = self.history[-50:]
        self.cut_t = t

    def next(self, t):
        self.jump(self._pick(False), t)

    def prev(self, t):
        if len(self.history) > 1:
            self.history.pop()
            self.cur = self.history[-1]
            self.cut_t = t

    def tap(self, t):
        self.taps = [x for x in self.taps if t - x < 2.5] + [t]
        if len(self.taps) >= 2:
            d = np.diff(self.taps)
            self.bpm = float(np.clip(60.0 / d.mean(), 40.0, 300.0))
            self.offset = t
            self.next_cut = math.ceil(self.beat_at(t))

    def update(self, t):
        if self.hold or t < self.drop_at:
            return
        b = self.beat_at(t)
        if self.next_cut is None or b - self.next_cut > 4:
            self.next_cut = b
        if b >= self.next_cut:
            in_blitz = (math.floor(self.next_cut) % BLITZ_EVERY) >= BLITZ_EVERY - BLITZ_LEN
            if in_blitz:
                step = 0.5
                self.jump(self._pick(True), t)
            elif self.rng.random() < WORD_INSERT:
                step = 0.5
                words = [i for i in self.sc.word_ids if i != self.cur]
                self.jump(int(self.rng.choice(words)), t)
            else:
                step = float(self.rng.choice(CUT_BEATS))
                self.jump(self._pick(False), t)
            self.next_cut = math.floor(b / step) * step + step

    def in_blitz(self, t):
        return (math.floor(self.beat_at(t)) % BLITZ_EVERY) >= BLITZ_EVERY - BLITZ_LEN and t >= self.drop_at


# ------------------------------------------------------------------
# 描画
# ------------------------------------------------------------------
class Renderer:
    def __init__(self, font, rng):
        self.tiles, self.lut = build_tiles(font)
        self.rng = rng

    def frame(self, L, col, chars, glitch):
        rng = self.rng
        L = np.clip(L, 0.0, 1.0)
        idx = self.lut[(L * 255).astype(np.int64)]
        if chars is not None:
            idx = np.where(chars >= 0, chars, idx)
        q = np.rint(np.clip(col + (rng.random(col.shape) - 0.5) * 0.09, 0, 1) * (COLOR_LEVELS - 1)).astype(np.int64)
        pid = (q[..., 0] * COLOR_LEVELS + q[..., 1]) * COLOR_LEVELS + q[..., 2]
        if glitch > 0.02:
            for _ in range(int(2 + glitch * 10)):
                r0 = int(rng.integers(0, ROWS))
                h = int(rng.integers(1, 4 + int(glitch * 8)))
                s = int(rng.integers(-1, 2) * rng.integers(1, 3 + int(glitch * 24)))
                idx[r0:r0 + h] = np.roll(idx[r0:r0 + h], s, axis=1)
                pid[r0:r0 + h] = np.roll(pid[r0:r0 + h], s, axis=1)
        tid = idx * NPAL + pid
        img = self.tiles[tid.T].transpose(0, 2, 1, 3, 4).reshape(W, H, 3)
        if glitch > 0.15:
            s = int(2 + glitch * 10)
            img[:, :, 0] = np.roll(img[:, :, 0], s, axis=0)
            img[:, :, 1:] = np.roll(img[:, :, 1:], -s // 2, axis=0)
        return img


def hud(L, col, chars, label, c, blitz):
    if chars is None:
        chars = np.full((ROWS, COLS), -1)
    dim = rgb(0.75, 0.8, 0.85)
    stamp(chars, col, 1, 2, f"[{tr(label)}]", dim)
    right = f"t={c.t:7.2f}s  {c.bpm:5.1f} BPM"
    stamp(chars, col, 1, COLS - len(right) - 2, right, dim)
    rec = "* REC" if int(c.t * 2) % 2 == 0 else "  REC"
    stamp(chars, col, ROWS - 2, 2, rec, rgb(1.0, 0.2, 0.25))
    if blitz:
        stamp(chars, col, ROWS - 2, 10, tr(">> BLITZ"), rgb(1.0, 0.85, 0.2))
    sym = f"symbols={COLS * ROWS}"
    stamp(chars, col, ROWS - 2, COLS - len(sym) - 2, sym, dim)
    return chars


# ------------------------------------------------------------------
# メイン
# ------------------------------------------------------------------
RED, YEL, GRN, CYN, DIM, RST = "\033[31m", "\033[33m", "\033[32m", "\033[36m", "\033[90m", "\033[0m"


def main():
    ap = argparse.ArgumentParser(description="ASCII montage synced to a beat")
    ap.add_argument("music", nargs="?", help="流す曲 (mp3 / ogg / wav)。省略すると同じフォルダの soundtrack.mp3")
    ap.add_argument("--bpm", type=float, default=BPM)
    ap.add_argument("--drop", type=float, default=DROP_AT)
    ap.add_argument("--offset", type=float, default=0.0)
    args = ap.parse_args()

    os.system("")
    pygame.init()
    disp = Display()
    pygame.display.set_caption(tr("Signal - Space"))
    rng = np.random.default_rng(11)
    font = load_font()
    scenes = Scenes(font, rng)
    rend = Renderer(font, rng)
    mont = Montage(scenes, args.bpm, args.drop, args.offset, rng)
    read_mouse, _ = make_mouse_reader()

    # 音楽
    here = os.path.dirname(os.path.abspath(__file__))
    music = args.music or os.path.join(here, SOUNDTRACK)
    music_on = False
    if os.path.exists(music):
        try:
            pygame.mixer.init()
            pygame.mixer.music.load(music)
            music_on = True
        except Exception as e:                        # 音が出せない環境でも絵は動かす
            print(f"{DIM}  (music disabled: {e}){RST}")

    print(f"{RED}[ENGINE]{RST} Signal - Space HD ASCII Engine v1.0 ({COLS * ROWS:,} glyphs/frame)")
    if music_on:
        print(f"{YEL}[AUDIO]{RST}  {os.path.basename(music)} :: {mont.bpm:.1f} BPM :: Drop @ {mont.drop_at:.3f}s [LOCKED]")
    else:
        print(f"{YEL}[AUDIO]{RST}  no soundtrack :: {mont.bpm:.1f} BPM metronome :: Drop @ {mont.drop_at:.3f}s")
    print(f"{GRN}[SHADER]{RST} Compiled {len(scenes.catalog)} procedural + glitch art scenes ({COLS}x{ROWS})")
    print(f"{CYN}[WINDOW]{RST} Spawning \"Signal - Space\" @ 60.0 FPS [OK]")
    print(f"{DIM}  T = tap tempo / [ ] = bpm / -> or click = next / <- = prev / space = hold / H = hud{RST}")
    print(f"{DIM}  M = music / R = restart / + - 0 = zoom / F = fullscreen / esc = quit{RST}")

    c = Ctx()
    c.bpm = mont.bpm
    start = time.perf_counter()
    if music_on:
        pygame.mixer.music.play(-1)                     # 曲が終わったら頭からループ
    clock = pygame.time.Clock()
    show_hud = True
    outro_t = None
    status_t = 0.0
    last_label = None

    while True:
        dt = min(clock.tick(60) / 1000.0, 0.05)
        now = time.perf_counter() - start
        if music_on and pygame.mixer.music.get_busy():
            pos = pygame.mixer.music.get_pos() / 1000.0     # 曲の再生位置を時計にする (ずれない)
            if pos > 0:
                now = pos
        clicked = False
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                outro_t = outro_t if outro_t is not None else 0.0
            elif ev.type == pygame.KEYDOWN:
                k = ev.key
                if k == pygame.K_ESCAPE:
                    if disp.fullscreen:
                        disp.toggle_fullscreen()
                    elif outro_t is None:
                        outro_t = 0.0
                elif k in (pygame.K_f, pygame.K_F11):
                    disp.toggle_fullscreen()
                elif k in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS, pygame.K_SEMICOLON):
                    disp.set_zoom(disp.zoom + ce.ZOOM_STEP)
                elif k in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    disp.set_zoom(disp.zoom - ce.ZOOM_STEP)
                elif k in (pygame.K_0, pygame.K_KP0):
                    disp.set_zoom(1.0)
                elif k == pygame.K_t:
                    mont.tap(now)
                elif k == pygame.K_LEFTBRACKET:
                    mont.bpm = max(40.0, mont.bpm - 1.0)
                elif k == pygame.K_RIGHTBRACKET:
                    mont.bpm = min(300.0, mont.bpm + 1.0)
                elif k == pygame.K_RIGHT:
                    mont.next(now)
                elif k == pygame.K_LEFT:
                    mont.prev(now)
                elif k == pygame.K_SPACE:
                    mont.hold = not mont.hold
                    mont.next_cut = None
                elif k == pygame.K_h:
                    show_hud = not show_hud
                elif k == pygame.K_m and music_on:
                    if pygame.mixer.music.get_volume() > 0:
                        pygame.mixer.music.set_volume(0.0)
                    else:
                        pygame.mixer.music.set_volume(1.0)
                elif k == pygame.K_r:
                    start = time.perf_counter()
                    now = 0.0
                    mont.cur, mont.next_cut, mont.history = 0, None, [0]
                    if music_on:
                        pygame.mixer.music.play(-1)
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                clicked = True

        mx, my = disp.to_canvas(*read_mouse())
        c.t, c.mx, c.my, c.bpm = now, mx, my, mont.bpm
        c.beat = mont.beat_at(now)
        c.pulse = math.exp(-(c.beat % 1.0) * 6.0)
        if clicked:
            mont.next(now)
        mont.update(now)
        scenes.crimson.update(dt, mx, my, False)

        if outro_t is not None:
            outro_t += dt
            label = "CODE // ART"
            out = scenes.outro(c)
            glitch = min(1.0, outro_t * 0.7)
            if outro_t > 1.6:
                break
        else:
            label = scenes.catalog[mont.cur][0]
            out = scenes.catalog[mont.cur][1](c)
            since_cut = now - mont.cut_t
            glitch = 0.9 * math.exp(-max(since_cut, 0.0) * 22.0) + 0.05 * c.pulse
        L, col = out[0], out[1].astype(np.float32)
        chars = out[2] if len(out) > 2 else None
        col = np.clip(col * (1.0 + 0.25 * c.pulse), 0, 1)
        if outro_t is not None:
            fade = max(0.0, 1.0 - max(0.0, outro_t - 1.0) / 0.6)
            col = col * fade
        if show_hud:
            chars = hud(L, col, chars, label, c, mont.in_blitz(now))
        disp.present(draw_overlay(rend.frame(L, col, chars, glitch)))

        status_t += dt
        if status_t > 0.1 or label != last_label:
            status_t = 0.0
            last_label = label
            sys.stdout.write(f"\r{CYN}[LIVE]{RST}   t={now:6.2f}s  |  scene={tr(label)}  |  "
                             f"{mont.bpm:5.1f} BPM  |  symbols={COLS * ROWS}  |  {clock.get_fps():4.1f} FPS\033[K")
            sys.stdout.flush()

    print()
    pygame.quit()


if __name__ == "__main__":
    main()
