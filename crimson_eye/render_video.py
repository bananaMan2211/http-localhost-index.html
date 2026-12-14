#!/usr/bin/env python3
"""
render_video.py
signal_space.py のモンタージュを、縦長 (1080x1920) の mp4 に書き出す。
画面の上にそのシーンのソースコード、真ん中にアートのウィンドウ、下にターミナルのログを並べる。
音は、曲を渡さなければ 191.5 BPM のブレイクコア風ドラムをその場で合成する (自作の音なので気にせず使える)。

  python3 render_video.py                          -> signal_space.mp4 (約24秒)
  python3 render_video.py --music 曲.mp3 --bpm 174 --drop 12.5 --seconds 30
  python3 render_video.py --raw                    アートだけ (1176x888) の横長版

必要なもの: pygame, numpy (pip)、ffmpeg (Mac なら brew install ffmpeg)
"""

import argparse
import inspect
import math
import os
import re
import subprocess
import sys
import wave

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")   # 画面を開かずに描く
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np                                    # noqa: E402
import pygame                                         # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crimson_eye as ce                              # noqa: E402
import signal_space as ss                             # noqa: E402

VW, VH = 1080, 1920
SR = 44100


# ------------------------------------------------------------------
# 音: ブレイクコア風のドラム + ベース + パッドを合成
# ------------------------------------------------------------------
def synth(seconds, bpm, drop, end, seed=5):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    out = np.zeros((n, 2))
    beat = 60.0 / bpm
    step = beat / 4

    def put(sig, t, pan=0.0, gain=1.0):
        i = int(t * SR)
        if i >= n or i < 0:
            return
        sig = sig[: n - i] * gain
        out[i:i + len(sig), 0] += sig * (1 - max(0, pan))
        out[i:i + len(sig), 1] += sig * (1 + min(0, pan))

    def env(dur, tau):
        k = np.arange(int(dur * SR)) / SR
        return k, np.exp(-k / tau)

    k, e = env(0.35, 0.09)
    f = 45 + 110 * np.exp(-k / 0.03)
    kick = np.sin(2 * np.pi * np.cumsum(f) / SR) * e + 0.3 * rng.standard_normal(len(k)) * np.exp(-k / 0.004)
    k, e = env(0.25, 0.06)
    snare = (0.7 * rng.standard_normal(len(k)) + 0.6 * np.sin(2 * np.pi * 190 * k)) * e
    k, e = env(0.05, 0.012)
    hat = np.diff(rng.standard_normal(len(k) + 1)) * e * 0.5
    k, e = env(1.2, 0.5)
    crash = np.diff(rng.standard_normal(len(k) + 1)) * e * 0.6

    roots = [41.2, 49.0, 36.7, 46.25]                # E1, G1, D1, F#1
    n_beats = int(math.ceil(end / beat))
    for b in range(n_beats):
        t0 = b * beat
        if t0 < drop - 1e-6:
            continue
        bar, pos = divmod(b, 4)
        blitz = (b % ss.BLITZ_EVERY) >= ss.BLITZ_EVERY - ss.BLITZ_LEN
        root = roots[(bar // 2) % 4]
        for s16 in range(4):
            t = t0 + s16 * step
            stp = pos * 4 + s16
            put(hat, t, rng.uniform(-0.4, 0.4), 0.5 + 0.4 * (s16 % 2 == 0))
            if stp in (0, 10) or (stp == 3 and rng.random() < 0.5) or (stp == 7 and rng.random() < 0.3):
                put(kick, t, 0, 1.0)
                kk = np.arange(int(beat * 1.5 * SR)) / SR
                put(np.sin(2 * np.pi * root * kk) * np.exp(-kk / 0.35) * 0.55, t)
            if stp in (4, 12) or (stp in (7, 9, 15) and rng.random() < 0.45):
                put(snare, t, 0.1, 0.9 if stp in (4, 12) else 0.45)
        if blitz:                                    # 高速区間: スネアの連打
            for r in range(8):
                put(snare, t0 + r * step / 2, rng.uniform(-0.6, 0.6), 0.25 + 0.05 * r)
    put(crash, drop, 0, 1.0)
    put(kick, drop, 0, 1.3)

    # パッド (Em) : イントロでフィルターが開いていき、ドロップ以降は薄く鳴る
    tt = np.arange(n) / SR
    pad = np.zeros(n)
    for fr in (82.4, 123.5, 164.8, 196.0, 246.9):
        for det in (-0.6, 0.6):
            pad += ((tt * (fr + det)) % 1.0 - 0.5)
    pad /= 10
    cut = np.clip(tt / max(drop, 0.1), 0, 1) ** 2 * 0.25 + 0.01
    lp = np.zeros(n)
    acc = 0.0
    for i in range(0, n, 64):                        # 1次ローパス (ブロックごと)
        a = cut[i]
        blk = pad[i:i + 64]
        o = np.empty_like(blk)
        for j, x in enumerate(blk):
            acc += a * (x - acc)
            o[j] = acc
        lp[i:i + 64] = o
    pad_gain = np.where(tt < drop, 0.9, 0.35) * np.clip((end + 1.2 - tt) / 1.2, 0, 1)
    out += (lp * pad_gain * 0.6)[:, None]
    # ドロップ直前のライザー (上がっていくノイズ)
    ri = (tt > drop - 1.2) & (tt < drop)
    rise = np.where(ri, rng.standard_normal(n) * ((tt - (drop - 1.2)) / 1.2) ** 3 * 0.35, 0)
    out += np.stack([np.diff(np.concatenate([[0], rise])), np.diff(np.concatenate([[0], rise]))], -1) * 2
    # 最後の一撃
    put(kick, end, 0, 1.4)
    put(crash, end, 0, 1.2)
    k, e = env(1.5, 0.5)
    put(np.sin(2 * np.pi * 41.2 * k) * e * 0.8, end)

    out = np.tanh(out * 1.3)
    out /= max(1e-6, np.abs(out).max()) / 0.89
    return out


def write_wav(path, audio):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((audio * 32767).astype(np.int16).tobytes())


# ------------------------------------------------------------------
# 縦長の画面 (コード + ウィンドウ + ターミナル)
# ------------------------------------------------------------------
KW = re.compile(r"\b(def|return|for|in|if|elif|else|import|from|lambda|while|and|or|not|self|True|False|None)\b")
TOKEN = re.compile(r"(#.*$)|(\"[^\"]*\"|'[^']*')|(\b\d+\.?\d*\b)|(\b[A-Za-z_]\w*\b)|(\s+)|(.)")


class Frame:
    def __init__(self, scenes):
        self.sc = scenes
        names = "dejavusansmono,menlo,consolas,couriernew,monospace"
        self.code_font = pygame.font.SysFont(names, 21)
        self.term_font = pygame.font.SysFont(names, 22)
        self.title_font = pygame.font.SysFont("dejavusans,helvetica,arial", 20)
        self.cap_font = pygame.font.SysFont("dejavusans,helvetica,arial", 44, bold=True)
        self.ja = ss.tr("CODE") != "CODE"           # 日本語フォントが見つかったか
        if self.ja:                                 # 日本語の入る場所は日本語フォントで
            self.title_font = ss.jp_font(20)
            self.cap_font = ss.jp_font(46, bold=True)
            self.term_jp = ss.jp_font(21)
        self.src = {}

    def source_for(self, label, fn):
        if label not in self.src:
            target = fn
            if getattr(fn, "__name__", "") == "<lambda>":
                head = label.split(" //")[0]
                target = {"EYE": ce.Crimson.eye_layer, "SKULL": ce.Crimson.shade_skull,
                          "HEART": ce.Crimson.shade_heart, "MOUTH": ce.Crimson.shade_mouth,
                          "EYES": ce.Crimson.shade_eyes}.get(head, ss.Scenes.sc_word)
            lines, start = inspect.getsourcelines(target)
            self.src[label] = ([ln.rstrip("\n") for ln in lines], start)
        return self.src[label]

    def draw_code(self, surf, label, fn, t, y0, nlines):
        lines, start = self.source_for(label, fn)
        off = int(t * 3) % max(1, len(lines))
        lh = 24
        for i in range(nlines):
            k = (off + i) % len(lines)
            y = y0 + i * lh
            num = self.code_font.render(f"{start + k:4d}", True, (90, 95, 110))
            surf.blit(num, (12, y))
            x = 78
            for m in TOKEN.finditer(lines[k][:80]):
                tok = m.group(0)
                if m.group(1):
                    c = (100, 140, 95)
                elif m.group(2):
                    c = (206, 145, 120)
                elif m.group(3):
                    c = (181, 206, 168)
                elif m.group(4):
                    c = (197, 134, 192) if KW.fullmatch(tok) else ((220, 220, 170) if tok == "np" else (156, 200, 255))
                else:
                    c = (200, 200, 205)
                img = self.code_font.render(tok, True, c)
                surf.blit(img, (x, y))
                x += img.get_width()

    def draw_window(self, surf, art, x, y, w):
        h = int(w * art.get_height() / art.get_width())
        pygame.draw.rect(surf, (236, 236, 238), (x, y, w, 36))
        pygame.draw.rect(surf, (200, 40, 50), (x + 10, y + 10, 16, 16), border_radius=3)
        surf.blit(self.title_font.render(ss.tr("Signal - Space"), True, (40, 40, 45)), (x + 36, y + 7))
        bx = x + w - 120
        pygame.draw.line(surf, (60, 60, 60), (bx, y + 18), (bx + 14, y + 18), 2)
        pygame.draw.rect(surf, (60, 60, 60), (bx + 44, y + 11, 14, 14), 2)
        pygame.draw.line(surf, (60, 60, 60), (bx + 88, y + 11), (bx + 102, y + 25), 2)
        pygame.draw.line(surf, (60, 60, 60), (bx + 102, y + 11), (bx + 88, y + 25), 2)
        surf.blit(pygame.transform.smoothscale(art, (w, h)), (x, y + 36))
        pygame.draw.rect(surf, (70, 70, 80), (x - 1, y - 1, w + 2, h + 38), 1)
        return y + 36 + h

    def draw_terminal(self, surf, y, lines):
        tabs = ["PROBLEMS", "OUTPUT", "DEBUG CONSOLE", "TERMINAL", "PORTS"]
        if self.ja:
            tabs = ["問題", "出力", "デバッグ コンソール", "ターミナル", "ポート"]
        x = 16
        for k, tb in enumerate(tabs):
            img = self.title_font.render(tb, True, (230, 230, 230) if k == 3 else (120, 120, 130))
            surf.blit(img, (x, y))
            if k == 3:
                pygame.draw.line(surf, (220, 60, 70), (x, y + 28), (x + img.get_width(), y + 28), 2)
            x += img.get_width() + 28
        yy = y + 44
        for parts in lines:
            xx = 16
            for text, color in parts:
                f = self.term_font if text.isascii() else self.term_jp
                img = f.render(text, True, color)
                surf.blit(img, (xx, yy))
                xx += img.get_width()
            yy += 30

    def caption(self, surf, text, y):
        img = self.cap_font.render(text, True, (255, 255, 255))
        sh = self.cap_font.render(text, True, (0, 0, 0))
        x = (VW - img.get_width()) // 2
        band = pygame.Surface((img.get_width() + 60, img.get_height() + 24), pygame.SRCALPHA)
        band.fill((10, 10, 14, 200))
        surf.blit(band, (x - 30, y - 12))
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3), (2, 2), (-2, 2), (2, -2), (-2, -2)):
            surf.blit(sh, (x + dx, y + dy))
        surf.blit(img, (x, y))


# ------------------------------------------------------------------
# メイン
# ------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="signal_space.mp4")
    ap.add_argument("--music", help="使う曲。省略するとドラムを合成")
    ap.add_argument("--bpm", type=float, default=ss.BPM)
    ap.add_argument("--drop", type=float, help="イントロの長さ (秒)。省略すると 8 拍")
    ap.add_argument("--seconds", type=float, help="長さ。省略すると 72 拍 + 終わりの 1.6 秒")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--raw", action="store_true", help="アートだけの横長 (1176x888)")
    ap.add_argument("--caption", help="上に出す文字。省略すると「〜 コードで描いたアート 〜」")
    args = ap.parse_args()

    beat = 60.0 / args.bpm
    drop = args.drop if args.drop is not None else 8 * beat
    end = (args.seconds - 1.6) if args.seconds else 72 * beat
    total = end + 1.6
    here = os.path.dirname(os.path.abspath(__file__))
    out_path = os.path.abspath(args.out)

    pygame.init()
    pygame.display.set_mode((ce.W, ce.H))
    rng = np.random.default_rng(11)
    font = ce.load_font()
    scenes = ss.Scenes(font, rng)
    rend = ss.Renderer(font, rng)
    mont = ss.Montage(scenes, args.bpm, drop, 0.0, rng)
    fr = Frame(scenes)
    if args.caption is None:
        args.caption = "〜 コードで描いたアート 〜" if fr.ja else "~ art made with code ~"
    art = pygame.Surface((ce.W, ce.H))
    canvas = pygame.Surface((VW, VH))

    # 音
    wav_path = os.path.splitext(out_path)[0] + "_audio.wav"
    if args.music:
        audio_in = ["-ss", "0", "-t", f"{total:.3f}", "-i", args.music]
        audio_name = os.path.basename(args.music)
    else:
        print("synthesizing soundtrack", flush=True)
        write_wav(wav_path, synth(total, args.bpm, drop, end))
        audio_in = ["-i", wav_path]
        audio_name = "soundtrack.wav"

    size = (ce.W, ce.H) if args.raw else (VW, VH)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-r", str(args.fps), "-i", "-", *audio_in,
           "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out_path]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    c = ss.Ctx()
    n_frames = int(round(total * args.fps))
    dt = 1.0 / args.fps
    head = [
        [("PS ~/crimson_eye> ", (200, 200, 200)), ("python3 signal_space.py", (230, 220, 120))],
        [("[ENGINE] ", (235, 80, 80)), (f"Signal - Space HD ASCII Engine v1.0 ({ce.COLS * ce.ROWS:,} glyphs/frame)", (200, 200, 200))],
        [("[AUDIO]  ", (230, 200, 90)), (f"{audio_name} :: {args.bpm:.1f} BPM :: Drop @ {drop:.3f}s [LOCKED]", (200, 200, 200))],
        [("[SHADER] ", (120, 210, 120)), (f"Compiled {len(scenes.catalog)} procedural + glitch art scenes ({ce.COLS}x{ce.ROWS})", (200, 200, 200))],
        [("[WINDOW] ", (110, 200, 230)), ('Spawning "', (200, 200, 200)), (ss.tr("Signal - Space"), (200, 200, 200)), ('" @ 60.0 FPS [OK]', (200, 200, 200))],
    ]
    for f in range(n_frames):
        t = f * dt
        c.t = t
        c.mx = ce.W * (0.5 + 0.38 * math.sin(t * 1.3))
        c.my = ce.H * (0.5 + 0.28 * math.sin(t * 1.7 + 1.0))
        c.bpm = mont.bpm
        c.beat = mont.beat_at(t)
        c.pulse = math.exp(-(c.beat % 1.0) * 6.0)
        if t < end:
            mont.update(t)
        scenes.crimson.update(dt, c.mx, c.my, False)

        if t >= end:
            ot = t - end
            label, fn = "CODE // ART", ss.Scenes.sc_word
            o = scenes.outro(c)
            glitch = min(1.0, ot * 0.7)
        else:
            label, fn = scenes.catalog[mont.cur][0], scenes.catalog[mont.cur][1]
            o = fn(c)
            glitch = 0.9 * math.exp(-max(t - mont.cut_t, 0.0) * 22.0) + 0.05 * c.pulse
        L, col = o[0], o[1].astype(np.float32)
        chars = o[2] if len(o) > 2 else None
        col = np.clip(col * (1.0 + 0.25 * c.pulse), 0, 1)
        if t >= end:
            col = col * max(0.0, 1.0 - max(0.0, t - end - 1.0) / 0.6)
        chars = ss.hud(L, col, chars, label, c, mont.in_blitz(t) and t < end)
        pygame.surfarray.blit_array(art, ss.draw_overlay(rend.frame(L, col, chars, glitch)))

        if args.raw:
            enc.stdin.write(pygame.image.tostring(art, "RGB"))
        else:
            canvas.fill((14, 14, 18))
            fr.draw_code(canvas, label, fn, t, 150, 19)
            fr.caption(canvas, args.caption, 270)
            bottom = fr.draw_window(canvas, art, 20, 630, VW - 40)
            live = [("[LIVE]   ", (110, 200, 230)),
                    ("t=%6.2fs  |  scene=" % t, (200, 200, 200)), (ss.tr(label), (230, 220, 120)),
                    (f"  |  symbols={ce.COLS * ce.ROWS}", (200, 200, 200))]
            fr.draw_terminal(canvas, bottom + 40, head + [live])
            enc.stdin.write(pygame.image.tostring(canvas, "RGB"))
        if f % args.fps == 0:
            print(f"\r  rendering {f / args.fps:5.1f}s / {total:.1f}s  {label:22s}", end="", flush=True)

    enc.stdin.close()
    enc.wait()
    print(f"\n  done -> {out_path}")
    if not args.music and os.path.exists(wav_path):
        os.remove(wav_path)
    pygame.quit()
    _ = here


if __name__ == "__main__":
    main()
