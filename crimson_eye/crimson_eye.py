#!/usr/bin/env python3
"""
crimson_eye.py
カーソルに反応する、3D の ASCII アート (赤・黒・白の3トーン)。5つのモードがある。

  1  目       カーソルを目で追う
  2  ドクロ   あごがカタカタ鳴り、眼窩の奥の赤い光がカーソルを追う
  3  口       歯の並んだ口がぶつぶつ動き、威嚇モードで大きく開いて牙になる
  4  心臓     ドクドク脈打ち、カーソルを速く動かすほど鼓動が速くなる
  5  たくさんの目  画面中の目が一斉にカーソルを見る

操作:
  1-5 / TAB         モード切り替え
  マウス移動        カーソルを追う (Windows では画面全体のカーソルを追跡)
  クリック          グリッチ + モードごとの反応 (笑う / 噛みつく / 鼓動が跳ねる / 一斉まばたき)
  SPACE             まばたき
  G                 グリッチ常時 ON / OFF
  + / -             ウィンドウを拡大 / 縮小 (0 で元の大きさ)
  F / F11           全画面 ON / OFF
  ウィンドウの端をドラッグ  好きな大きさに変える (縦横比は保つ)
  ESC               全画面なら全画面を解除、そうでなければ崩れながら終了

必要なもの:  pip install pygame numpy
"""

import math
import os
import sys

import numpy as np
import pygame

# ------------------------------------------------------------------
# 設定 (ここを変えると見た目が変わる)
# ------------------------------------------------------------------
COLS, ROWS = 168, 74          # 文字のマス数 (168 x 74 = 12,432 文字)
CELL_W, CELL_H = 7, 12        # 1文字のピクセルサイズ
FPS = 60
W, H = COLS * CELL_W, ROWS * CELL_H
WINDOW_ZOOM = 1.0             # 起動時のウィンドウの倍率 (1.5 なら 1.5 倍の大きさで開く)
ZOOM_STEP, ZOOM_MIN, ZOOM_MAX = 0.25, 0.5, 4.0

WHITE = np.array([236, 232, 226], np.float32)
CRIMSON = np.array([208, 18, 44], np.float32)

# 濃さ順に自動で並べ替えて使う文字の候補
GLYPHS = " .'`^,:;-~=+*<>!ilrxXoO#%&@"
# 色の段階 (赤さ x 明るさ)。少ないほどコピー機っぽいベタな3トーンになる
RED_LEVELS, BRIGHT_LEVELS = 4, 8
N_COLORS = RED_LEVELS * BRIGHT_LEVELS

MODES = ["Eye", "Skull", "Mouth", "Heart", "Eyes"]
EYE, SKULL, MOUTH, HEART, EYES = range(5)
N_SMALL_EYES = 16             # 「たくさんの目」モードの目の数 (入りきらなければ減る)


# ------------------------------------------------------------------
# ノイズなどの道具
# ------------------------------------------------------------------
def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def value_noise(h, w, scale, rng, octaves=4):
    """なめらかな 2D ノイズ (0..1)"""
    out = np.zeros((h, w), np.float32)
    amp, total = 1.0, 0.0
    for _ in range(octaves):
        ys = np.arange(h) / scale
        xs = np.arange(w) / scale
        grid = rng.random((int(ys[-1]) + 2, int(xs[-1]) + 2)).astype(np.float32)
        y0, x0 = ys.astype(int), xs.astype(int)
        fy, fx = ys - y0, xs - x0
        fy, fx = fy * fy * (3 - 2 * fy), fx * fx * (3 - 2 * fx)
        a = grid[y0][:, x0]
        b = grid[y0][:, x0 + 1]
        c = grid[y0 + 1][:, x0]
        d = grid[y0 + 1][:, x0 + 1]
        top = a + (b - a) * fx[None, :]
        bot = c + (d - c) * fx[None, :]
        out += amp * (top + (bot - top) * fy[:, None])
        total += amp
        amp *= 0.5
        scale = max(scale / 2.0, 1.0)
    return out / total


def ring_noise(n, smooth, rng):
    """角度方向にループする 1D ノイズ (虹彩の筋に使う)"""
    raw = rng.standard_normal(n)
    k = np.fft.rfftfreq(n) * n
    out = np.fft.irfft(np.fft.rfft(raw) * np.exp(-((k / smooth) ** 2)), n)
    return ((out - out.min()) / (out.max() - out.min())).astype(np.float32)


def tex_lookup(tex, a, b, span=1.0):
    """-span..span の座標 (a=横, b=縦) で 256x256 テクスチャを引く"""
    ix = ((np.clip(a / span, -1, 1) + 1) * 127.5).astype(np.int32)
    iy = ((np.clip(b / span, -1, 1) + 1) * 127.5).astype(np.int32)
    return tex[iy, ix]


def build_atlas(font):
    """各文字を CELL_W x CELL_H の白黒マスクにして、濃さ順に並べる"""
    masks = []
    for ch in GLYPHS:
        cell = pygame.Surface((CELL_W, CELL_H))
        cell.fill((0, 0, 0))
        if ch != " ":
            g = font.render(ch, True, (255, 255, 255), (0, 0, 0))
            gw, gh = g.get_size()
            cell.blit(g, ((CELL_W - gw) // 2, (CELL_H - gh) // 2))
        masks.append(pygame.surfarray.array3d(cell)[:, :, 0].copy())
    masks = np.stack(masks)                              # (n, CELL_W, CELL_H)
    cover = masks.reshape(len(GLYPHS), -1).mean(axis=1)
    order = np.argsort(cover)
    masks, cover = masks[order], cover[order]
    cover = cover / cover.max()
    # 明るさ 0..255 -> 一番近い濃さの文字
    levels = np.linspace(0, 1, 256)
    lut = np.abs(levels[:, None] - cover[None, :]).argmin(axis=1)
    return masks, lut.astype(np.int32)


def build_tiles(masks):
    """文字 x 色 の全組み合わせを先に描いておく (毎フレームはコピーするだけ)"""
    tiles = []
    for m in masks.astype(np.float32) / 255.0:
        for ri in range(RED_LEVELS):
            r = ri / (RED_LEVELS - 1)
            base = WHITE * (1.0 - r) + CRIMSON * r
            for bi in range(BRIGHT_LEVELS):
                b = bi / (BRIGHT_LEVELS - 1)
                tiles.append(m[..., None] * (base * b)[None, None, :])
    return np.clip(np.stack(tiles), 0, 255).astype(np.uint8)   # (n*N_COLORS, cw, ch, 3)


def load_font():
    names = "consolas,cascadiamono,dejavusansmono,menlo,couriernew,monospace"
    for size in range(16, 6, -1):
        f = pygame.font.SysFont(names, size, bold=True)
        if f.get_linesize() <= CELL_H + 4 and f.size("@")[0] <= CELL_W + 1:
            return f
    return pygame.font.SysFont(names, 10, bold=True)


def blink_curve(bt, dur=0.24):
    """まばたきの閉じ具合 0..1 (bt < 0 は開いたまま)"""
    if bt < 0 or bt >= dur:
        return 0.0
    return math.sin(math.pi * bt / dur)


# ------------------------------------------------------------------
# 本体
# ------------------------------------------------------------------
class Crimson:
    def __init__(self, font, seed=7):
        self.rng = np.random.default_rng(seed)
        masks, self.lut = build_atlas(font)
        self.n_glyphs = len(masks)
        self.tiles = build_tiles(masks)

        xs = (np.arange(COLS) + 0.5) * CELL_W
        ys = (np.arange(ROWS) + 0.5) * CELL_H
        self.px, self.py = np.meshgrid(xs, ys)           # (ROWS, COLS) ピクセル座標
        self.S = H * 0.5
        self.X = (self.px - W * 0.5) / self.S            # 中心 0、縦 -1..1 の座標
        self.Y = (self.py - H * 0.5) / self.S
        self.cx, self.cy = W * 0.5, H * 0.50
        self.vign = 1.0 - smoothstep(0.45, 1.0, np.hypot(self.X / 1.3, self.Y / 1.2))

        # テクスチャ
        rng = self.rng
        self.fiber_hi = ring_noise(1024, 110, rng)
        self.fiber_lo = ring_noise(1024, 14, rng)
        v = value_noise(256, 256, 22, rng, 4)
        self.veins = smoothstep(0.86, 0.97, 1.0 - np.abs(2.0 * v - 1.0))
        self.skin = value_noise(ROWS + 96, COLS + 96, 5, rng, 3)
        self.skin_red = value_noise(ROWS + 96, COLS + 96, 14, rng, 2)
        self.col_rand = rng.random(COLS)

        # 共通の状態
        self.mode = EYE
        self.mode_t = 0.0
        self.t = 0.0
        self.mx, self.my = W * 0.5, H * 0.5
        self.yaw = self.pitch = 0.0
        self.jx = self.jy = 0.0
        self.sacc_timer = 0.5
        self.pupil = 1.0
        self.threat = 0.0
        self.lid_open = 0.88
        self.blink_t = -1.0
        self.next_blink = 2.5
        self.glitch = 0.0
        self.burst_t = 0.0
        self.burst_amp = 0.0
        self.next_burst = 3.0
        self.glitch_lock = False
        self.speed = 0.0
        self.last_mouse = None
        self.outro_t = None
        self.finished = False

        # ドクロ
        self.jaw = 0.01
        self.chatter_left = 0.0
        self.next_chatter = 1.5
        # 口
        self.mouth_open = 0.1
        self.snap_t = 0.0
        self.fang = 0.0
        # 心臓
        self.bpm = 64.0
        self.beat_phase = 0.0
        self.pulse = 0.0
        # たくさんの目
        self.eyes = self._place_eyes(N_SMALL_EYES)

    # ---------------- たくさんの目の配置 ----------------
    def _place_eyes(self, n):
        rng = self.rng
        boxes, eyes = [], []
        tries = 0
        while len(eyes) < n and tries < 6000:
            tries += 1
            s = max(0.11, 0.34 - 0.014 * len(eyes)) * rng.uniform(0.85, 1.1)
            aw = W * 0.47 * s * 1.04
            top = H * 0.50 * s + CELL_H
            bot = H * 0.26 * s + CELL_H * 2
            x = rng.uniform(aw, W - aw)
            y = rng.uniform(top, H - bot)
            box = (x - aw, x + aw, y - top, y + bot)
            if any(not (box[1] < b[0] or box[0] > b[1] or box[3] < b[2] or box[2] > b[3])
                   for b in boxes):
                continue
            boxes.append(box)
            eyes.append(dict(
                x=x, y=y, s=s, yaw=0.0, pitch=0.0, open=0.0,
                bt=-10.0, next=rng.uniform(1.0, 6.0), lag=rng.uniform(5.0, 18.0),
                delay=rng.uniform(0.0, 1.2), pscale=rng.uniform(0.8, 1.25),
            ))
        return eyes

    # ---------------- 状態更新 ----------------
    def set_mode(self, m):
        self.mode = m % len(MODES)
        self.mode_t = 0.0
        self.burst_t, self.burst_amp = 0.3, 1.0

    def blink(self):
        if self.blink_t < 0:
            self.blink_t = 0.0
        if self.mode == EYES:
            for e in self.eyes:
                if e["bt"] < -9:
                    e["bt"] = 0.0

    def start_outro(self):
        if self.outro_t is None:
            self.outro_t = 0.0

    def update(self, dt, mx, my, clicked=False):
        rng = self.rng
        self.t += dt
        self.mode_t += dt
        self.mx, self.my = mx, my

        # マウスの速さ
        if self.last_mouse is not None:
            sp = math.hypot(mx - self.last_mouse[0], my - self.last_mouse[1]) / max(dt, 1e-3)
            self.speed += (sp - self.speed) * min(1.0, dt * 10)
        self.last_mouse = (mx, my)

        # 視線 (カーソルの方向) + 細かい眼振
        dx, dy = mx - self.cx, my - self.cy
        ty = float(np.clip(math.atan2(dx, 750.0), -0.62, 0.62))
        tp = float(np.clip(math.atan2(dy, 750.0), -0.42, 0.42))
        self.sacc_timer -= dt
        if self.sacc_timer <= 0:
            self.jx, self.jy = rng.normal(0, 0.018, 2)
            self.sacc_timer = rng.uniform(0.25, 0.9)
        k = 1.0 - math.exp(-dt * 16)
        self.yaw += (ty + self.jx - self.yaw) * k
        self.pitch += (tp + self.jy - self.pitch) * k

        # 威嚇度: カーソルが中心に近い / 速く動かす と上がる
        near = 1.0 - float(smoothstep(0.0, H * 0.29, math.hypot(dx, dy)))
        fast = float(smoothstep(1800.0, 6000.0, self.speed))
        target = max(near * 0.85, fast)
        rate = 6.0 if target > self.threat else 1.0
        self.threat += (target - self.threat) * min(1.0, dt * rate)

        # 瞳孔: ゆっくり呼吸 + 威嚇で開く
        p_target = 1.0 + 0.06 * math.sin(self.t * 0.9) + 0.35 * self.threat
        self.pupil += (p_target - self.pupil) * min(1.0, dt * 5)

        # 終了演出の閉じ具合
        closing = 0.0
        if self.outro_t is not None:
            self.outro_t += dt
            closing = min(1.0, self.outro_t / 0.35)
            if self.outro_t > 1.8:
                self.finished = True

        # まばたき (大きい目)
        self.next_blink -= dt
        if self.next_blink <= 0:
            self.blink()
            self.next_blink = rng.uniform(2.5, 6.5)
        if self.blink_t >= 0:
            self.blink_t += dt
            if self.blink_t >= 0.24:
                self.blink_t = -1.0
        b = max(blink_curve(self.blink_t), closing)
        base_open = 0.88 - 0.20 * self.threat
        self.lid_open = float(np.clip(base_open * (1.0 - b), 0.02, 0.88))

        self._update_skull(dt, clicked, closing)
        self._update_mouth(dt, clicked, closing)
        self._update_heart(dt, clicked, closing)
        self._update_eyes(dt, clicked, closing, base_open)

        # グリッチ: ときどき発作的に + クリック + 威嚇
        self.next_burst -= dt
        if self.next_burst <= 0:
            self.burst_t = rng.uniform(0.08, 0.3)
            self.burst_amp = rng.uniform(0.4, 0.9)
            self.next_burst = rng.uniform(1.5, 4.5)
        if clicked:
            self.burst_t, self.burst_amp = 0.35, 1.0
        self.burst_t -= dt
        burst = self.burst_amp if self.burst_t > 0 else 0.0
        self.glitch = max(burst, 0.35 * self.threat, 0.6 if self.glitch_lock else 0.0)

    def _update_skull(self, dt, clicked, closing):
        """あごのカタカタ: ときどき発作的に + 威嚇 + クリックで笑う"""
        self.next_chatter -= dt
        if self.next_chatter <= 0:
            self.chatter_left = self.rng.uniform(0.5, 1.4)
            self.next_chatter = self.rng.uniform(2.0, 5.0)
        if clicked and self.mode == SKULL:
            self.chatter_left = 1.2
        self.chatter_left -= dt
        amp = 0.065 if self.chatter_left > 0 else 0.0
        amp = max(amp, 0.10 * self.threat)
        target = 0.008 + amp * (0.5 + 0.5 * math.sin(self.t * 36.0))
        target *= 1.0 - closing
        self.jaw += (target - self.jaw) * min(1.0, dt * 35)

    def _update_mouth(self, dt, clicked, closing):
        """口: ぶつぶつ言うように開閉 + 威嚇で大きく開く + クリックで噛みつく"""
        talk = 0.08 + 0.16 * max(0.0, math.sin(self.t * 7.3)) * max(0.0, math.sin(self.t * 1.1))
        if clicked and self.mode == MOUTH:
            self.snap_t = 0.35
        self.snap_t -= dt
        target = 1.0 if self.snap_t > 0.12 else talk + 0.85 * self.threat
        target = min(1.0, target) * (1.0 - closing)
        speed = 22.0 if self.snap_t > 0 else 9.0
        self.mouth_open += (target - self.mouth_open) * min(1.0, dt * speed)
        self.fang += (self.threat - self.fang) * min(1.0, dt * 3)

    def _update_heart(self, dt, clicked, closing):
        """心臓: 威嚇 (カーソルの速さ) で BPM が上がる。ドクン (大) ドクン (小) の2拍"""
        target = (64.0 + 120.0 * self.threat) * (1.0 - closing)
        if clicked and self.mode == HEART:
            self.bpm += 35.0
        self.bpm += (target - self.bpm) * min(1.0, dt * 1.5)
        prev = int(self.beat_phase)
        self.beat_phase += dt * self.bpm / 60.0
        if self.mode == HEART and int(self.beat_phase) != prev and self.threat > 0.35:
            self.burst_t, self.burst_amp = 0.08, 0.5 + 0.4 * self.threat
        ph = self.beat_phase % 1.0
        self.pulse = math.exp(-((ph - 0.05) / 0.035) ** 2) + 0.55 * math.exp(-((ph - 0.20) / 0.04) ** 2)

    def _update_eyes(self, dt, clicked, closing, base_open):
        """たくさんの目: それぞれの位置からカーソルを見る。少しずつ遅れて開く"""
        rng = self.rng
        for e in self.eyes:
            dx, dy = self.mx - e["x"], self.my - e["y"]
            D = 250.0 + 600.0 * e["s"]
            ty = float(np.clip(math.atan2(dx, D), -0.62, 0.62))
            tp = float(np.clip(math.atan2(dy, D), -0.42, 0.42))
            k = min(1.0, dt * e["lag"])
            e["yaw"] += (ty - e["yaw"]) * k
            e["pitch"] += (tp - e["pitch"]) * k
            e["next"] -= dt
            if e["next"] <= 0:
                e["bt"] = 0.0
                e["next"] = rng.uniform(2.0, 7.0)
            if clicked and self.mode == EYES:
                e["bt"] = -e["delay"] * 0.3          # 波のように一斉まばたき
            if e["bt"] > -9:
                e["bt"] += dt
                if e["bt"] >= 0.24:
                    e["bt"] = -10.0
            wake = float(smoothstep(e["delay"], e["delay"] + 0.3, self.mode_t))
            b = max(blink_curve(e["bt"]), closing)
            e["open"] = float(np.clip(base_open * (1.0 - b) * wake, 0.02, 0.88))

    # ---------------- 描画の部品 ----------------
    def background(self, strength=1.0):
        """まわりの肌: まばらに光る文字がゆっくり流れる"""
        ox = int(self.t * 3.0) % 96
        oy = int(self.t * 1.3) % 96
        sk = self.skin[oy:oy + ROWS, ox:ox + COLS]
        skr = self.skin_red[oy:oy + ROWS, ox:ox + COLS]
        L = 0.7 * smoothstep(0.64, 0.86, sk) * (0.15 + 0.85 * self.vign) * strength
        red = smoothstep(0.35, 0.65, skr)
        return L, red

    def eye_layer(self, px, py, cx, cy, s, yaw, pitch, lid_open, pupil):
        """目を1つ描く。s は大きさ (1.0 = 画面いっぱい)。L, red, 描いた範囲 を返す"""
        dxp, dyp = px - cx, py - cy
        R = H * 0.52 * s                     # 眼球 (球) の半径 px
        Aw = W * 0.47 * s                    # まぶたの横幅の半分
        up_base, lo_base, mid = H * 0.33 * s, H * 0.26 * s, H * 0.06 * s

        # --- まぶた (アーモンド形) ---
        xn = dxp / Aw
        prof = np.clip(1.0 - xn * xn, 0.0, 1.0)
        open_n = lid_open / 0.88
        lo_closed = mid + (lo_base - mid) * 0.15
        up = lo_closed - (lo_closed + up_base) * open_n
        lo = mid + (lo_base - mid) * (0.15 + 0.85 * open_n)
        tilt = -0.035 * H * s * xn
        y_top = tilt + up * prof ** 0.75
        y_bot = tilt + lo * prof ** 0.9
        on_lid = np.abs(xn) < 1.0
        inside = (dyp > y_top) & (dyp < y_bot) & on_lid
        e_top = dyp - y_top
        e_bot = y_bot - dyp

        # --- 眼球 (球) ---
        u, v = dxp / R, dyp / R
        d2 = u * u + v * v
        inv = np.where(d2 > 1.0, 1.0 / np.sqrt(np.maximum(d2, 1e-6)), 1.0)
        u, v = u * inv, v * inv
        z = np.sqrt(np.clip(1.0 - u * u - v * v, 0.0, 1.0))

        # 視線方向に合わせて球の法線を逆回転 (目の座標系へ)
        sy, cy_ = math.sin(yaw), math.cos(yaw)
        sp, cp = math.sin(pitch), math.cos(pitch)
        f = np.array([sy * cp, sp, cy_ * cp])          # 前
        r = np.array([cy_, 0.0, -sy])                   # 右
        d = np.cross(f, r)                              # 下
        lx = u * r[0] + v * r[1] + z * r[2]
        ly = u * d[0] + v * d[1] + z * d[2]
        lz = u * f[0] + v * f[1] + z * f[2]
        rho = np.where(lz > 0, np.sqrt(lx * lx + ly * ly), 2.0 - np.sqrt(lx * lx + ly * ly))
        ang = np.arctan2(ly, lx)

        # --- 虹彩 ---
        iris_r = 0.50
        pupil_r = float(np.clip(0.17 * pupil, 0.08, 0.36))
        t_ir = (rho - pupil_r) / (iris_r - pupil_r)    # 瞳孔が開くと筋が圧縮される
        ai = ((ang + math.pi) / (2 * math.pi) * 1024).astype(np.int32) % 1024
        streak = self.fiber_hi[ai] * 0.7 + self.fiber_lo[ai] * 0.3
        streak = streak + 0.12 * np.sin(t_ir * 14.0 + self.fiber_lo[ai] * 9.0)
        red_i = smoothstep(0.34, 0.54, streak)
        L_i = 0.62 + 0.33 * np.clip(streak, 0, 1)
        collar = np.exp(-((t_ir - 0.22) / 0.06) ** 2)
        L_i = L_i + 0.2 * collar
        red_i = red_i * (1.0 - 0.6 * collar)
        L_i = L_i * (1.0 - 0.95 * smoothstep(0.74, 0.92, t_ir))     # 外側の黒い輪
        L_i = L_i * (0.2 + 0.8 * smoothstep(0.0, 0.14, t_ir))       # 瞳孔のふち

        # --- 白目 ---
        vein = tex_lookup(self.veins, lx, ly) * smoothstep(0.55, 1.15, rho)
        L_s = (0.12 + 0.85 * z ** 0.8) * (1.0 - 0.4 * vein)
        red_s = np.clip(vein * 0.95 + 0.3 * smoothstep(0.8, 1.4, rho), 0, 1)

        is_pupil = rho < pupil_r
        is_iris = (rho < iris_r) & ~is_pupil
        L_eye = np.where(is_iris, L_i, L_s)
        red_eye = np.where(is_iris, red_i, red_s)
        L_eye = np.where(is_pupil, 0.0, L_eye)
        red_eye = np.where(is_pupil, 0.0, red_eye)

        # 瞳のハイライト
        hx = cx + R * f[0] - 0.06 * R
        hy = cy + R * f[1] - 0.07 * R
        sig = max(0.022 * R, CELL_W * 0.6)
        hl = np.exp(-((px - hx) ** 2 + (py - hy) ** 2) / (2 * sig ** 2)) * (rho < iris_r)
        L_eye = np.maximum(L_eye, hl)
        red_eye = red_eye * (1.0 - hl)

        # 上まぶたの影と目頭目尻の暗さ
        L_eye = L_eye * (0.2 + 0.8 * smoothstep(0.0, 0.13 * H * s, e_top))
        L_eye = L_eye * (0.5 + 0.5 * smoothstep(0.0, max(CELL_H, 2.0 * CELL_H * s), e_bot))
        L_eye = L_eye * (0.35 + 0.65 * prof ** 0.35)

        # --- まぶたのふち、まつげ、涙のふち、二重の線 ---
        k = max(0.6, s)
        rim_h, lash_h, water_h = CELL_H * 1.7 * k, CELL_H * 3.2 * k, CELL_H * 1.3 * k
        a_top = y_top - dyp
        b_bot = dyp - y_bot
        rim = on_lid & (a_top > 0) & (a_top < rim_h)
        lash = on_lid & (a_top >= rim_h) & (a_top < lash_h)
        water = on_lid & (b_bot > 0) & (b_bot < water_h)
        up_full = lo_closed - (lo_closed + up_base)
        crease_y = tilt + (up_full - 0.10 * H * s) * prof ** 0.6
        crease = on_lid & (np.abs(dyp - crease_y) < CELL_H * 0.9 * k) & (a_top > lash_h)

        L = np.zeros_like(px)
        red = np.zeros_like(px)
        L = np.where(rim, 0.92, L)
        red = np.where(rim, 0.12, red)
        L = np.where(lash, 0.03, L)
        L = np.where(water, 0.6, L)
        red = np.where(water, 0.75, red)
        L = np.where(crease, 0.6 * prof ** 0.3, L)
        red = np.where(crease, 0.25, red)
        L = np.where(inside, L_eye, L)
        red = np.where(inside, red_eye, red)
        return L, red, inside | rim | lash | water | crease

    # ---------------- モードごとの絵 ----------------
    def shade_eye(self):
        L, red = self.background()
        Le, re, cov = self.eye_layer(self.px, self.py, self.cx, self.cy, 1.0,
                                     self.yaw, self.pitch, self.lid_open, self.pupil)
        return np.where(cov, Le, L), np.where(cov, re, red)

    def shade_eyes(self):
        L, red = self.background(0.55)
        for e in self.eyes:
            s = e["s"]
            aw = W * 0.47 * s * 1.04
            c0 = max(0, int((e["x"] - aw) / CELL_W))
            c1 = min(COLS, int((e["x"] + aw) / CELL_W) + 1)
            r0 = max(0, int((e["y"] - H * 0.50 * s - CELL_H) / CELL_H))
            r1 = min(ROWS, int((e["y"] + H * 0.26 * s + CELL_H * 2) / CELL_H) + 1)
            sl = (slice(r0, r1), slice(c0, c1))
            Le, re, cov = self.eye_layer(self.px[sl], self.py[sl], e["x"], e["y"], s,
                                         e["yaw"], e["pitch"], e["open"], self.pupil * e["pscale"])
            L[sl] = np.where(cov, Le, L[sl])
            red[sl] = np.where(cov, re, red[sl])
        return L, red

    def shade_skull(self):
        X = self.X - self.yaw * 0.07                 # カーソルの方へ少し傾く
        Y = self.Y - self.pitch * 0.05 + 0.04
        L, red = self.background(0.6)
        jaw = self.jaw

        # 頭蓋 (楕円の球)
        cxr, cyr, rx, ry = 0.0, -0.30, 0.66, 0.60
        nx, ny = (X - cxr) / rx, (Y - cyr) / ry
        e1 = nx * nx + ny * ny
        cran = e1 < 1.0
        z1 = np.sqrt(np.clip(1.0 - e1, 0.0, 1.0))
        lam = np.clip(-0.45 * nx - 0.55 * ny + 0.70 * z1, 0.0, 1.0)
        L_cran = 0.18 + 0.75 * lam

        # 顔 (頬骨から上あごへ細くなる)
        taper = np.clip((Y - 0.02) / 0.36, 0.0, 1.0)
        face = (np.abs(X) < 0.56 - 0.20 * taper) & (Y > -0.2) & (Y < 0.37)
        cheek = np.exp(-(((np.abs(X) - 0.36) / 0.10) ** 2 + ((Y - 0.12) / 0.06) ** 2))
        L_face = 0.62 - 0.30 * smoothstep(0.2, 0.55, np.abs(X)) - 0.1 * taper + 0.25 * cheek

        bone = cran | face
        L_bone = np.where(cran & face, np.maximum(L_cran, L_face), np.where(cran, L_cran, L_face))
        temple = np.exp(-(((np.abs(X) - 0.56) / 0.08) ** 2 + ((Y - 0.02) / 0.16) ** 2))
        L_bone = L_bone * (1.0 - 0.55 * temple)
        crack = tex_lookup(self.veins, X, Y, 1.25) * smoothstep(0.3, 0.9, e1) * cran
        L_bone = L_bone * (1.0 - 0.6 * crack)
        L = np.where(bone, L_bone, L)
        red = np.where(bone, 0.06 + 0.7 * crack, red)

        # 下あご (カタカタ動く)
        Yj = Y - jaw
        jt = np.clip((Yj - 0.40) / 0.32, 0.0, 1.0)
        jw = 0.46 - 0.14 * jt ** 1.3
        jaw_m = ((np.abs(X) / jw) ** 4 + ((Yj - 0.53) / 0.20) ** 4 < 1.0) & (Yj > 0.38)
        L_jaw = 0.62 - 0.30 * smoothstep(0.15, 0.45, np.abs(X)) - 0.25 * smoothstep(0.6, 0.73, Yj)
        L = np.where(jaw_m, L_jaw, L)
        red = np.where(jaw_m, 0.06, red)

        # 歯のあいだの暗がり
        gap = (np.abs(X) < 0.34) & (Y > 0.36) & (Yj < 0.40)
        L = np.where(gap, 0.0, L)

        # 歯 (中央が大きく、端ほど細い)
        st = np.arcsin(np.clip(X / 0.36, -1, 1)) * 5.2
        ti = np.floor(st + 0.5)
        edge = np.abs(2.0 * (st + 0.5 - ti) - 1.0)
        rows_up = (Y > 0.27) & (Y < 0.395 - 0.03 * edge ** 2)
        rows_lo = (Yj > 0.405 + 0.03 * edge ** 2) & (Yj < 0.50)
        in_x = np.abs(X) < 0.32
        teeth = in_x & (edge < 0.82) & (rows_up | rows_lo)
        tgap = in_x & (edge >= 0.82) & (rows_up | rows_lo)
        L = np.where(teeth, 0.95 - 0.4 * edge ** 2 - 0.05 * np.abs(ti), L)
        red = np.where(teeth, 0.04, red)
        L = np.where(tgap, 0.05, L)

        # 鼻の穴 (洋ナシ形)
        nt = (Y - 0.06) / 0.21
        nw = (0.025 + 0.07 * np.clip(nt, 0, 1) ** 0.7) * (1.0 - 0.6 * smoothstep(0.85, 1.0, nt))
        nose = (nt > 0) & (nt < 1) & (np.abs(X) < nw)
        nose_rim = (nt > -0.1) & (nt < 1.1) & (np.abs(X) < nw + 0.05) & ~nose
        L = np.where(nose_rim, L * 0.6, L)
        L = np.where(nose, 0.02, L)
        red = np.where(nose, 0.0, red)

        # 眼窩と、奥の赤い光
        flick = 0.85 + 0.15 * math.sin(self.t * 13.0)
        size = 0.042 * (1.0 + 0.6 * self.threat)
        for side in (-1, 1):
            sx, sy = 0.25 * side, -0.03
            dxs = X - sx
            dys = (Y - sy) - 0.15 * side * dxs
            dd = (dxs / 0.19) ** 2 + (dys / 0.165) ** 2
            sock = dd < 1.0
            ring = (dd >= 1.0) & (dd < 1.7)
            L = np.where(ring, L * (0.35 + 0.65 * smoothstep(1.0, 1.7, dd)), L)
            gx = sx + self.yaw / 0.62 * 0.10
            gy = sy + self.pitch / 0.42 * 0.09
            g2 = (X - gx) ** 2 + (Y - gy) ** 2
            core = np.exp(-g2 / (2 * size ** 2)) * flick
            halo = np.exp(-g2 / (2 * (size * 2.6) ** 2)) * 0.35 * flick
            L = np.where(sock, np.clip(core + halo, 0, 1), L)
            red = np.where(sock, 1.0 - 0.7 * smoothstep(0.8, 1.0, core), red)
        return L, red

    def shade_mouth(self):
        X = self.X - self.yaw * 0.05
        Y = self.Y - self.pitch * 0.04
        L, red = self.background(0.6)
        op = self.mouth_open

        # 口の開き (左右の端で閉じる)
        hw = 0.95
        prof = np.clip(1.0 - (X / hw) ** 2, 0.0, 1.0)
        top = -(0.02 + 0.30 * op) * prof ** 0.55
        bot = (0.02 + 0.42 * op) * prof ** 0.6
        opening = (Y > top) & (Y < bot) & (np.abs(X) < hw)

        # 唇 (上唇は真ん中がへこんだ弓形)
        xl = X / (hw * 1.08)
        profl = np.clip(1.0 - xl * xl, 0.0, 1.0)
        bow = 1.0 - 0.45 * np.exp(-(X / 0.09) ** 2) + 0.12 * np.exp(-((np.abs(X) - 0.2) / 0.12) ** 2)
        up_out = top - 0.20 * bow * profl ** 0.5
        lo_out = bot + 0.24 * profl ** 0.55
        on = np.abs(xl) < 1.0
        upper = on & (Y <= top) & (Y > up_out)
        lower = on & (Y >= bot) & (Y < lo_out)
        wr = 0.5 + 0.5 * np.sin(X * 85.0 + 3.0 * tex_lookup(self.veins, X, Y))
        tu = (top - Y) / np.maximum(top - up_out, 1e-3)
        tl = (Y - bot) / np.maximum(lo_out - bot, 1e-3)
        L_up = (0.40 + 0.35 * (1.0 - tu)) * (0.75 + 0.25 * wr)
        L_lo = (0.45 + 0.35 * np.sin(np.clip(tl, 0, 1) * math.pi)) * (0.75 + 0.25 * wr)
        gloss = np.exp(-((tl - 0.35) / 0.12) ** 2) * np.exp(-(X / 0.35) ** 2)
        L_lo = np.maximum(L_lo, gloss)
        L = np.where(upper, L_up, L)
        red = np.where(upper, 0.95, red)
        L = np.where(lower, L_lo, L)
        red = np.where(lower, 0.95 - 0.8 * gloss, red)
        border = on & (((tu > 0.86) & upper) | ((tl > 0.86) & lower))
        L = np.where(border, 0.9, L)
        red = np.where(border, 0.2, red)

        # 口の中 (暗がりと舌)
        tongue_y = bot - 0.04 - 0.22 * op
        tongue = opening & ((X / 0.5) ** 2 + ((Y - tongue_y) / (0.05 + 0.14 * op)) ** 2 < 1.0)
        L = np.where(opening, 0.0, L)
        L = np.where(tongue, 0.25 + 0.25 * smoothstep(tongue_y + 0.1, tongue_y - 0.1, Y), L)
        red = np.where(tongue, 1.0, red)

        # 歯 (威嚇で牙になる)
        st = np.arcsin(np.clip(X / (hw * 0.92), -1, 1)) * 5.0
        ti = np.floor(st + 0.5)
        edge = np.abs(2.0 * (st + 0.5 - ti) - 1.0)
        sharp = self.fang
        shape = (1.0 - 0.5 * edge ** 2) * (1.0 - sharp * edge)
        len_up = (0.15 - 0.012 * np.abs(ti)) * shape * (1.0 + 0.5 * sharp)
        len_lo = (0.12 - 0.010 * np.abs(ti)) * shape * (1.0 + 0.5 * sharp)
        up_t = opening & (Y < top + len_up) & (edge < 0.9)
        lo_t = opening & (Y > bot - len_lo) & (edge < 0.9)
        teeth = up_t | lo_t
        L = np.where(teeth, 0.95 - 0.35 * edge ** 2 - 0.04 * np.abs(ti), L)
        red = np.where(teeth, 0.04, red)

        # 人中 (鼻の下の2本線)
        philtrum = (np.abs(np.abs(X) - 0.07) < 0.012) & (Y < up_out - 0.02) & (Y > -0.55)
        L = np.where(philtrum, np.maximum(L, 0.35 * smoothstep(-0.55, -0.25, Y)), L)
        return L, red

    def shade_heart(self):
        p = self.pulse
        shake = (self.rng.random(2) - 0.5) * 0.012 * p
        X = self.X - self.yaw * 0.05 + shake[0]
        Y = self.Y - self.pitch * 0.04 + shake[1]
        L, red = self.background(0.6)

        sc = 0.56 * (1.0 + 0.07 * p)
        hx, hy = X / sc, -(Y - 0.10) / sc
        a = hx * hx + hy * hy - 1.0
        F = np.cbrt(a ** 3 - hx * hx * hy ** 3)          # < 0 がハートの内側
        inside = F < 0

        # 鼓動に合わせて周りが赤く光る
        halo = np.exp(-np.maximum(F, 0) * 5.0) * (0.15 + 0.5 * p) * 0.55
        L = np.where(~inside, np.maximum(L, halo), L)
        red = np.where(~inside & (halo > 0.1), 1.0, red)

        # 上に伸びる血管 (大動脈など)
        for xc, w, top, rv in ((0.24, 0.11, -0.97, 0.9), (-0.26, 0.085, -0.88, 0.55),
                               (0.46, 0.06, -0.80, 0.25)):
            w2 = w * (1.0 + 0.06 * p)
            c = (X - xc) / w2
            cap_d = c * c + ((Y - top) / (w2 * 0.45)) ** 2
            tube = ((np.abs(c) < 1.0) & (Y > top) & (Y < -0.2)) | (cap_d < 1.0)
            Lt = 0.2 + 0.7 * np.sqrt(np.clip(1.0 - c * c, 0, 1)) * (1.0 - 0.35 * c)
            L = np.where(tube, Lt, L)
            red = np.where(tube, rv, red)
            L = np.where(cap_d < 0.55, 0.03, L)

        # ハートの面の立体感 (深さから法線を作って光を当てる)
        depth = np.clip(-F, 0.0, 1.0)
        z = np.sqrt(depth)
        gy, gx = np.gradient(z)
        nx = -gx / (CELL_W / self.S) * 0.35
        ny = -gy / (CELL_H / self.S) * 0.35
        nn = np.sqrt(nx * nx + ny * ny + 1.0)
        lam = np.clip((-0.5 * nx - 0.6 * ny + 0.62) / nn / 0.95, 0.0, 1.0)
        spec = lam ** 14
        L_h = (0.32 + 0.52 * lam + 0.5 * spec) * (0.4 + 0.6 * smoothstep(0.0, 0.25, depth))
        red_h = 0.95 - 0.8 * np.clip(spec * 1.5, 0, 1)

        # 冠動脈 (白っぽい枝) と、左右を分ける溝
        cor = tex_lookup(self.veins, hx, hy, 1.3)
        L_h = np.maximum(L_h * (1.0 - 0.4 * cor), 0.75 * cor * (0.4 + 0.6 * lam))
        red_h = red_h * (1.0 - 0.65 * cor)
        gpos = 0.15 + 0.18 * hy
        groove = np.exp(-((hx - gpos) / 0.06) ** 2) * (hy > -0.9)
        L_h = L_h * (1.0 - 0.55 * groove)
        gv = np.exp(-((hx - gpos) / 0.02) ** 2) * (hy > -0.9)
        L_h = np.maximum(L_h, 0.8 * gv)
        red_h = np.where(gv > 0.5, 0.3, red_h)

        L = np.where(inside, L_h, L)
        red = np.where(inside, red_h, red)
        return L, red

    def shade(self):
        """各マスの 明るさ L (0..1) と 赤さ red (0..1)"""
        return (self.shade_eye, self.shade_skull, self.shade_mouth,
                self.shade_heart, self.shade_eyes)[self.mode]()

    # ---------------- 文字と色に変換 ----------------
    def cells(self):
        """マスごとの タイル番号 (文字 x 色) を作る (グリッチ込み)"""
        rng = self.rng
        L, red = self.shade()
        L = np.clip(L + (rng.random(L.shape) - 0.5) * 0.04, 0.0, 1.0)
        L = np.where(L < 0.07, 0.0, L)
        idx = self.lut[(L * 255).astype(np.int32)]
        red = smoothstep(0.25, 0.75, red)
        bright = 0.5 + 0.5 * L

        g = self.glitch
        if g > 0.01:
            # 横ずれの帯
            for _ in range(int(2 + g * 8)):
                r0 = rng.integers(0, ROWS)
                h = rng.integers(1, 4 + int(g * 8))
                s = int(rng.integers(-1, 2) * rng.integers(1, 3 + int(g * 22)))
                for a in (idx, red, bright):
                    a[r0:r0 + h] = np.roll(a[r0:r0 + h], s, axis=1)
            # 文字化け
            m = rng.random(idx.shape) < g * 0.03
            idx[m] = rng.integers(1, self.n_glyphs, m.sum())

        # 終了演出: 縦に崩れていく
        if self.outro_t is not None and self.outro_t > 0.35:
            p = (self.outro_t - 0.35) / 1.45
            rows = np.arange(ROWS)[:, None]
            head = (p * 1.8 - self.col_rand[None, :] * 0.8) * ROWS
            fall = rows < head
            noise = rng.random(idx.shape)
            idx = np.where(fall & (noise < 0.55), rng.integers(1, self.n_glyphs, idx.shape), idx)
            idx = np.where(fall & (noise >= 0.55), 0, idx)
            red = np.where(fall, 1.0, red)
            bright = np.where(fall, (0.25 + 0.6 * noise) * max(0.0, 1.0 - p * 0.9), bright)
            bright = bright * max(0.0, min(1.0, (1.0 - p) * 2.5))

        ri = np.rint(np.clip(red, 0, 1) * (RED_LEVELS - 1)).astype(np.int32)
        bi = np.rint(np.clip(bright, 0, 1) * (BRIGHT_LEVELS - 1)).astype(np.int32)
        return idx * N_COLORS + ri * BRIGHT_LEVELS + bi

    def frame(self):
        """(W, H, 3) の uint8 画像 (pygame.surfarray 用の x, y 順)"""
        tid = self.cells()
        img = self.tiles[tid.T]                                 # (COLS, ROWS, cw, ch, 3)
        img = img.transpose(0, 2, 1, 3, 4).reshape(W, H, 3)

        g = self.glitch
        if g > 0.15:
            # 赤とシアンのズレ (色収差)
            s = int(2 + g * 9)
            img[:, :, 0] = np.roll(img[:, :, 0], s, axis=0)
            img[:, :, 1:] = np.roll(img[:, :, 1:], -s // 2, axis=0)
            # ピクセル単位の細い横ずれ
            for _ in range(int(g * 6)):
                y0 = int(self.rng.integers(0, H - 4))
                hh = int(self.rng.integers(2, 10))
                img[:, y0:y0 + hh] = np.roll(img[:, y0:y0 + hh], int(self.rng.integers(-40, 40)), axis=0)
        return img

    def status(self):
        """ターミナルに出すモードごとの数値"""
        return [f"pupil={self.pupil:.2f}", f"jaw={self.jaw:.2f}", f"mouth={self.mouth_open:.2f}",
                f"bpm={self.bpm:5.1f}", f"eyes={len(self.eyes)}"][self.mode]


# ------------------------------------------------------------------
# 画面: 絵はいつも W x H で描き、ウィンドウの大きさに合わせて拡大して出す
# ------------------------------------------------------------------
class Display:
    def __init__(self, zoom=WINDOW_ZOOM):
        self.canvas = pygame.Surface((W, H))
        self.zoom = zoom
        self.fullscreen = False
        self.screen = None
        self.restore_frames = 0
        self.apply()

    def apply(self):
        """今の倍率 / 全画面の設定でウィンドウを作り直す"""
        if self.fullscreen:
            self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            self.screen = pygame.display.set_mode(self.window_size(), pygame.RESIZABLE)

    def set_zoom(self, z):
        self.zoom = min(ZOOM_MAX, max(ZOOM_MIN, z))
        if not self.fullscreen:
            self.apply()

    def window_size(self):
        return round(W * self.zoom), round(H * self.zoom)

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.apply()
        # 全画面を抜けた直後は OS がサイズを戻しきれないことがあるので、少しのあいだ確かめ直す
        self.restore_frames = 0 if self.fullscreen else 45

    def layout(self):
        """拡大率と、上下左右の黒帯の幅"""
        self.screen = pygame.display.get_surface()
        sw, sh = self.screen.get_size()
        k = min(sw / W, sh / H)
        dw, dh = max(1, int(W * k)), max(1, int(H * k))
        return k, dw, dh, (sw - dw) // 2, (sh - dh) // 2

    def to_canvas(self, x, y):
        """ウィンドウ上の座標 -> 絵の上の座標"""
        k, _, _, ox, oy = self.layout()
        return (x - ox) / k, (y - oy) / k

    def present(self, img):
        if self.restore_frames > 0:
            self.restore_frames -= 1
            if self.restore_frames % 5 == 0 and pygame.display.get_surface().get_size() != self.window_size():
                self.apply()
        pygame.surfarray.blit_array(self.canvas, img)
        k, dw, dh, ox, oy = self.layout()
        if (dw, dh) == (W, H):
            self.screen.blit(self.canvas, (ox, oy))
        else:
            # 拡大はくっきり (文字がぼやけない)、縮小はなめらかに
            scale = pygame.transform.scale if k >= 1.0 else pygame.transform.smoothscale
            self.screen.fill((0, 0, 0))
            self.screen.blit(scale(self.canvas, (dw, dh)), (ox, oy))
        pygame.display.flip()

    def info(self):
        sw, sh = self.screen.get_size()
        return f"FULL {sw}x{sh}" if self.fullscreen else f"{sw}x{sh}"


# ------------------------------------------------------------------
# マウス座標 (Windows ではウィンドウ外のカーソルも追う)
# ------------------------------------------------------------------
def make_mouse_reader():
    """ウィンドウ上のカーソル座標を返す関数"""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32

            def read():
                hwnd = pygame.display.get_wm_info()["window"]   # 全画面切り替え後も追えるよう毎回取る
                cur = wintypes.POINT()
                org = wintypes.POINT(0, 0)
                user32.GetCursorPos(ctypes.byref(cur))
                user32.ClientToScreen(hwnd, ctypes.byref(org))
                return cur.x - org.x, cur.y - org.y

            read()
            return read, True
        except Exception:
            pass
    return pygame.mouse.get_pos, False


# ------------------------------------------------------------------
# メイン
# ------------------------------------------------------------------
RED, DIM, RST = "\033[31m", "\033[90m", "\033[0m"


def main():
    os.system("")                      # Windows のターミナルで色を有効化
    pygame.init()
    disp = Display()
    eye = Crimson(load_font())
    pygame.display.set_caption(f"Crimson :: {MODES[eye.mode]}")
    read_mouse, hooked = make_mouse_reader()

    print(f"{RED}[ENGINE]{RST} Crimson :: 3D Spherical Ink ASCII ({COLS * ROWS:,} glyphs)")
    print(f"{RED}[SHADER]{RST} Gothic 3-Tone Xerox Ramp | {FPS} FPS target | "
          f"Cursor Hook: {'ON' if hooked else 'WINDOW'}")
    print(f"{DIM}  1 eye / 2 skull / 3 mouth / 4 heart / 5 eyes / tab = next{RST}")
    print(f"{DIM}  click = react / space = blink / G = glitch lock / esc = quit{RST}")
    print(f"{DIM}  + / - = zoom / 0 = reset / F = fullscreen / drag the window edge to resize{RST}")

    mode_keys = {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2, pygame.K_4: 3, pygame.K_5: 4}
    zoom_in = {pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS, pygame.K_SEMICOLON}
    zoom_out = {pygame.K_MINUS, pygame.K_KP_MINUS}
    zoom_reset = {pygame.K_0, pygame.K_KP0}
    clock = pygame.time.Clock()
    status_t = 0.0
    while True:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)
        clicked = False
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                eye.start_outro()
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    if disp.fullscreen:
                        disp.toggle_fullscreen()
                    else:
                        eye.start_outro()
                elif ev.key in (pygame.K_f, pygame.K_F11):
                    disp.toggle_fullscreen()
                elif ev.key in zoom_in:
                    disp.set_zoom(disp.zoom + ZOOM_STEP)
                elif ev.key in zoom_out:
                    disp.set_zoom(disp.zoom - ZOOM_STEP)
                elif ev.key in zoom_reset:
                    disp.set_zoom(1.0)
                elif ev.key == pygame.K_SPACE:
                    eye.blink()
                elif ev.key == pygame.K_g:
                    eye.glitch_lock = not eye.glitch_lock
                elif ev.key in mode_keys or ev.key == pygame.K_TAB:
                    eye.set_mode(mode_keys.get(ev.key, eye.mode + 1))
                    pygame.display.set_caption(f"Crimson :: {MODES[eye.mode]}")
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                clicked = True

        mx, my = disp.to_canvas(*read_mouse())
        eye.update(dt, mx, my, clicked)
        disp.present(eye.frame())

        status_t += dt
        if status_t > 0.1:
            status_t = 0.0
            od = f" {RED}[OVERDRIVE]{RST}" if eye.threat > 0.5 else ""
            sys.stdout.write(
                f"\r{RED}[{MODES[eye.mode].upper():5s}]{RST} x={int(mx):+05d} y={int(my):+05d} | "
                f"yaw={eye.yaw:+.2f} pitch={eye.pitch:+.2f} | "
                f"{eye.status()} | {disp.info()} | {clock.get_fps():4.1f} FPS{od}\033[K"
            )
            sys.stdout.flush()

        if eye.finished:
            break

    print()
    pygame.quit()


if __name__ == "__main__":
    main()
