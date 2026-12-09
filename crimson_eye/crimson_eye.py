#!/usr/bin/env python3
"""
crimson_eye.py
マウスカーソルを目で追う、3D球体の ASCII アートの目 (赤・黒・白の3トーン)

操作:
  マウス移動        目がカーソルを追う (Windows では画面全体のカーソルを追跡)
  クリック          グリッチ
  SPACE             まばたき
  G                 グリッチ常時 ON / OFF
  ESC / ウィンドウ x 目を閉じて崩れながら終了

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

WHITE = np.array([236, 232, 226], np.float32)
CRIMSON = np.array([208, 18, 44], np.float32)

# 濃さ順に自動で並べ替えて使う文字の候補
GLYPHS = " .'`^,:;-~=+*<>!ilrxXoO#%&@"
# 色の段階 (赤さ x 明るさ)。少ないほどコピー機っぽいベタな3トーンになる
RED_LEVELS, BRIGHT_LEVELS = 4, 8
N_COLORS = RED_LEVELS * BRIGHT_LEVELS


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


# ------------------------------------------------------------------
# 目
# ------------------------------------------------------------------
class CrimsonEye:
    def __init__(self, font, seed=7):
        self.rng = np.random.default_rng(seed)
        masks, self.lut = build_atlas(font)
        self.n_glyphs = len(masks)
        self.tiles = build_tiles(masks)

        xs = (np.arange(COLS) + 0.5) * CELL_W
        ys = (np.arange(ROWS) + 0.5) * CELL_H
        self.px, self.py = np.meshgrid(xs, ys)           # (ROWS, COLS)

        # 目の大きさと位置
        self.cx, self.cy = W * 0.5, H * 0.50
        self.R = H * 0.52            # 眼球 (球) の半径 px
        self.Aw = W * 0.47           # まぶたの横幅の半分
        self.up_base = H * 0.33      # 上まぶたの高さ
        self.lo_base = H * 0.26      # 下まぶたの高さ
        self.iris_r = 0.50           # 虹彩の半径 (球の上で)

        # テクスチャ
        rng = self.rng
        self.fiber_hi = ring_noise(1024, 110, rng)
        self.fiber_lo = ring_noise(1024, 14, rng)
        v = value_noise(256, 256, 22, rng, 4)
        self.veins = smoothstep(0.86, 0.97, 1.0 - np.abs(2.0 * v - 1.0))
        self.skin = value_noise(ROWS + 96, COLS + 96, 5, rng, 3)
        self.skin_red = value_noise(ROWS + 96, COLS + 96, 14, rng, 2)
        self.col_rand = rng.random(COLS)

        # 状態
        self.t = 0.0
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

    # ---------------- 状態更新 ----------------
    def blink(self):
        if self.blink_t < 0:
            self.blink_t = 0.0

    def start_outro(self):
        if self.outro_t is None:
            self.outro_t = 0.0

    def update(self, dt, mx, my, clicked=False):
        rng = self.rng
        self.t += dt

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

        # 威嚇度: カーソルが瞳に近い / 速く動かす と上がる
        near = 1.0 - float(smoothstep(0.0, self.R * 0.55, math.hypot(dx, dy)))
        fast = float(smoothstep(1800.0, 6000.0, self.speed))
        target = max(near * 0.85, fast)
        rate = 6.0 if target > self.threat else 1.0
        self.threat += (target - self.threat) * min(1.0, dt * rate)

        # 瞳孔: ゆっくり呼吸 + 威嚇で開く
        p_target = 1.0 + 0.06 * math.sin(self.t * 0.9) + 0.35 * self.threat
        self.pupil += (p_target - self.pupil) * min(1.0, dt * 5)

        # まばたき
        self.next_blink -= dt
        if self.next_blink <= 0:
            self.blink()
            self.next_blink = rng.uniform(2.5, 6.5)
        b = 0.0
        if self.blink_t >= 0:
            self.blink_t += dt
            dur = 0.24
            if self.blink_t >= dur:
                self.blink_t = -1.0
            else:
                b = math.sin(math.pi * self.blink_t / dur)
        base_open = 0.88 - 0.20 * self.threat
        if self.outro_t is not None:
            self.outro_t += dt
            b = max(b, min(1.0, self.outro_t / 0.35))
            if self.outro_t > 1.8:
                self.finished = True
        self.lid_open = float(np.clip(base_open * (1.0 - b), 0.02, 0.88))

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

    # ---------------- 描画 (マス単位) ----------------
    def shade(self):
        """各マスの 明るさ L (0..1) と 赤さ red (0..1) を計算"""
        px, py = self.px, self.py
        dxp, dyp = px - self.cx, py - self.cy
        R = self.R

        # --- まぶた (アーモンド形) ---
        xn = dxp / self.Aw
        prof = np.clip(1.0 - xn * xn, 0.0, 1.0)
        open_n = self.lid_open / 0.88
        mid = H * 0.06
        lo_closed = mid + (self.lo_base - mid) * 0.15
        up = lo_closed - (lo_closed + self.up_base) * open_n
        lo = mid + (self.lo_base - mid) * (0.15 + 0.85 * open_n)
        tilt = -0.035 * H * xn
        y_top = tilt + up * prof ** 0.75
        y_bot = tilt + lo * prof ** 0.9
        inside = (dyp > y_top) & (dyp < y_bot) & (np.abs(xn) < 1.0)
        e_top = dyp - y_top
        e_bot = y_bot - dyp

        # --- 眼球 (球) ---
        u, v = dxp / R, dyp / R
        d2 = u * u + v * v
        over = d2 > 1.0
        inv = np.where(over, 1.0 / np.sqrt(np.maximum(d2, 1e-6)), 1.0)
        u, v = u * inv, v * inv
        z = np.sqrt(np.clip(1.0 - u * u - v * v, 0.0, 1.0))

        # 視線方向に合わせて球の法線を逆回転 (目の座標系へ)
        sy, cy = math.sin(self.yaw), math.cos(self.yaw)
        sp, cp = math.sin(self.pitch), math.cos(self.pitch)
        f = np.array([sy * cp, sp, cy * cp])          # 前
        r = np.array([cy, 0.0, -sy])                   # 右
        d = np.cross(f, r)                             # 下
        lx = u * r[0] + v * r[1] + z * r[2]
        ly = u * d[0] + v * d[1] + z * d[2]
        lz = u * f[0] + v * f[1] + z * f[2]
        rho = np.where(lz > 0, np.sqrt(lx * lx + ly * ly), 2.0 - np.sqrt(lx * lx + ly * ly))
        ang = np.arctan2(ly, lx)

        # --- 虹彩 ---
        iris_r = self.iris_r
        pupil_r = float(np.clip(0.17 * self.pupil, 0.08, 0.36))
        t_ir = (rho - pupil_r) / (iris_r - pupil_r)   # 瞳孔が開くと筋が圧縮される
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
        vx = ((np.clip(lx, -1, 1) + 1) * 127.5).astype(np.int32)
        vy = ((np.clip(ly, -1, 1) + 1) * 127.5).astype(np.int32)
        vein = self.veins[vy, vx] * smoothstep(0.55, 1.15, rho)
        L_s = (0.12 + 0.85 * z ** 0.8) * (1.0 - 0.4 * vein)
        red_s = np.clip(vein * 0.95 + 0.3 * smoothstep(0.8, 1.4, rho), 0, 1)

        is_pupil = rho < pupil_r
        is_iris = (rho < iris_r) & ~is_pupil
        L_eye = np.where(is_iris, L_i, L_s)
        red_eye = np.where(is_iris, red_i, red_s)
        L_eye = np.where(is_pupil, 0.0, L_eye)
        red_eye = np.where(is_pupil, 0.0, red_eye)

        # 瞳のハイライト
        hx = self.cx + R * f[0] - 0.06 * R
        hy = self.cy + R * f[1] - 0.07 * R
        hl = np.exp(-((px - hx) ** 2 + (py - hy) ** 2) / (2 * (0.022 * R) ** 2))
        hl = hl * (rho < iris_r)
        L_eye = np.maximum(L_eye, hl)
        red_eye = red_eye * (1.0 - hl)

        # 上まぶたの影と目頭目尻の暗さ
        L_eye = L_eye * (0.2 + 0.8 * smoothstep(0.0, 0.13 * H, e_top))
        L_eye = L_eye * (0.5 + 0.5 * smoothstep(0.0, 2.0 * CELL_H, e_bot))
        L_eye = L_eye * (0.35 + 0.65 * prof ** 0.35)

        # --- まわりの肌 ---
        ox = int(self.t * 3.0) % 96
        oy = int(self.t * 1.3) % 96
        sk = self.skin[oy:oy + ROWS, ox:ox + COLS]
        skr = self.skin_red[oy:oy + ROWS, ox:ox + COLS]
        L_k = 0.7 * smoothstep(0.64, 0.86, sk)
        red_k = smoothstep(0.35, 0.65, skr)
        vign = 1.0 - smoothstep(0.45, 1.0, np.hypot(dxp / (W * 0.55), dyp / (H * 0.6)))
        L_k = L_k * (0.15 + 0.85 * vign)

        a_top = y_top - dyp          # 上まぶたより上の距離
        b_bot = dyp - y_bot          # 下まぶたより下の距離
        on_lid = np.abs(xn) < 1.0
        rim = on_lid & (a_top > 0) & (a_top < CELL_H * 1.7)
        lash = on_lid & (a_top >= CELL_H * 1.7) & (a_top < CELL_H * 3.2)
        water = on_lid & (b_bot > 0) & (b_bot < CELL_H * 1.3)
        up_full = lo_closed - (lo_closed + self.up_base) * 1.0
        crease_y = tilt + (up_full - 0.10 * H) * prof ** 0.6
        crease = on_lid & (np.abs(dyp - crease_y) < CELL_H * 0.9) & (a_top > CELL_H * 3.2)
        L_k = np.where(rim, 0.92, L_k)
        red_k = np.where(rim, 0.12, red_k)
        L_k = np.where(lash, 0.03, L_k)
        L_k = np.where(water, 0.6, L_k)
        red_k = np.where(water, 0.75, red_k)
        L_k = np.where(crease, np.maximum(L_k, 0.6 * prof ** 0.3), L_k)
        red_k = np.where(crease, 0.25, red_k)

        L = np.where(inside, L_eye, L_k)
        red = np.where(inside, red_eye, red_k)
        return L, red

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

    # ---------------- 描画 (ピクセル) ----------------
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


# ------------------------------------------------------------------
# マウス座標 (Windows ではウィンドウ外のカーソルも追う)
# ------------------------------------------------------------------
def make_mouse_reader():
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            hwnd = pygame.display.get_wm_info()["window"]

            def read():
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
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Eye - Crimson")
    eye = CrimsonEye(load_font())
    read_mouse, hooked = make_mouse_reader()

    print(f"{RED}[ENGINE]{RST} Eye - Crimson :: 3D Spherical Ink ASCII ({COLS * ROWS:,} glyphs)")
    print(f"{RED}[SHADER]{RST} Gothic 3-Tone Xerox Ramp | {FPS} FPS target | "
          f"Cursor Hook: {'ON' if hooked else 'WINDOW'}")
    print(f"{DIM}  click = glitch / space = blink / G = glitch lock / esc = quit{RST}")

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
                    eye.start_outro()
                elif ev.key == pygame.K_SPACE:
                    eye.blink()
                elif ev.key == pygame.K_g:
                    eye.glitch_lock = not eye.glitch_lock
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                clicked = True

        mx, my = read_mouse()
        eye.update(dt, mx, my, clicked)
        pygame.surfarray.blit_array(screen, eye.frame())
        pygame.display.flip()

        status_t += dt
        if status_t > 0.1:
            status_t = 0.0
            od = f" {RED}[OVERDRIVE]{RST}" if eye.threat > 0.5 else ""
            sys.stdout.write(
                f"\r{RED}[MOUSE]{RST} x={int(mx):04d} y={int(my):04d} | "
                f"yaw={eye.yaw:+.2f} pitch={eye.pitch:+.2f} | "
                f"pupil={eye.pupil:.2f} | {clock.get_fps():4.1f} FPS{od}\033[K"
            )
            sys.stdout.flush()

        if eye.finished:
            break

    print()
    pygame.quit()


if __name__ == "__main__":
    main()
