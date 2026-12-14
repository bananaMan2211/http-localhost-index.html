#!/usr/bin/env python3
"""
jarvis_app.py
ジャービスを、ターミナルではなく「光る球のウィンドウ」で動かす。文字は打たなくていい。

  python3 jarvis_app.py              ウィンドウが開く。「ジャービス、今何時？」と呼びかけるだけ
  python3 jarvis_app.py --fullscreen 全画面で開く

話しかけ方:
  - 「ジャービス、明日の天気は？」のように、名前を呼んでから話す
  - 名前を呼ばなくても、ウィンドウをクリックするかスペースキーを押せば、そのまま聞いてくれる
  - ジャービスが答えたあと 8 秒間は、名前を呼ばずに続けて話せる
  - 「終了」「おやすみ」と言うとウィンドウが閉じる

キー: F = 全画面の切り替え / ESC = 終了
同じフォルダに jarvis.py が必要 (頭脳、耳、声、Mac の操作はそちらを使う)。
"""

import argparse
import math
import os
import random
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jarvis as J  # noqa: E402

try:
    import pygame
except ImportError:
    print("pygame が入っていません。ターミナルで次を実行してから、もう一度起動してください。")
    print("  python3 -m pip install pygame")
    sys.exit(1)

FOLLOW_UP_SECONDS = 8.0      # 答えたあと、名前を呼ばずに話せる時間
PUSH_WAIT_SECONDS = 8.0      # クリックしてから話し始めるまで待つ時間

# 状態ごとの色 (R, G, B) と、画面に出す言葉
STATES = {
    "starting": ((70, 90, 140), "起動しています"),
    "idle":     ((40, 120, 255), f"「{J.NAME}」と呼んでください"),
    "listening": ((0, 230, 255), "聞いています"),
    "thinking": ((170, 80, 255), "考えています"),
    "speaking": ((255, 150, 60), "話しています"),
    "error":    ((255, 60, 80), "うまくいきませんでした"),
}


# ------------------------------------------------------------------
# 画面と頭脳の間で共有する情報
# ------------------------------------------------------------------
class Shared:
    def __init__(self):
        self.state = "starting"
        self.level = 0.0          # マイクの音の大きさ 0..1
        self.speaking = 0         # 話している最中なら 1 以上
        self.you = ""             # あなたが言ったこと
        self.reply = ""           # ジャービスの答え
        self.notice = ""          # 困ったときのお知らせ
        self.push = False         # クリック / スペースで「今から話す」
        self.quit = False
        self.follow_until = 0.0

    def set_level(self, v):
        self.level = max(v, self.level * 0.6)


class ScreenVoice(J.Voice):
    """話している間、球をオレンジにして、答えを画面にも出す"""

    def __init__(self, shared, mode):
        super().__init__(mode)
        self.shared = shared

    def say(self, text):
        self.shared.reply = J.clean_for_speech(text)
        self.shared.speaking += 1
        try:
            super().say(text)
        finally:
            self.shared.speaking -= 1


# ------------------------------------------------------------------
# 聞いて、考えて、答える (画面とは別のスレッドで動く)
# ------------------------------------------------------------------
def worker(shared, ears, brain, voice, brain_kind):
    def cancel_idle():
        return shared.quit or shared.push

    def cancel_any():
        return shared.quit

    def confirm_by_voice(prompt):
        """ショートカットを動かす前の確認を、声でする"""
        name = re.search(r"「(.+?)」", prompt)
        voice.say(f"ショートカットの「{name.group(1) if name else ''}」を実行していいですか？")
        shared.state = "listening"
        raw = ears.record(wait_for_speech=6, level_cb=shared.set_level, cancel=cancel_any)
        heard = ears.transcribe(raw) if raw else ""
        shared.you = heard
        shared.state = "thinking"
        return "y" if re.search(r"はい|いいよ|お願い|オッケー|OK|うん|実行", heard, re.I) else "n"

    J.input_line = confirm_by_voice

    voice.say(f"{J.NAME}、起動しました。")
    shared.follow_until = time.time() + FOLLOW_UP_SECONDS

    while not shared.quit:
        try:
            push = shared.push
            shared.push = False
            follow_left = shared.follow_until - time.time()
            direct = push or follow_left > 0          # 名前を呼ばなくても聞く時間
            if push:
                J.chime()
            shared.state = "listening" if direct else "idle"
            wait = PUSH_WAIT_SECONDS if push else (follow_left if direct else 0)
            raw = ears.record(wait_for_speech=wait, level_cb=shared.set_level,
                              cancel=cancel_any if push else cancel_idle)
            shared.level = 0.0
            if raw is None:
                if not shared.push:
                    shared.follow_until = 0.0
                continue

            if direct:
                shared.state = "thinking"
            heard = ears.transcribe(raw)
            if not heard:
                if push:
                    shared.notice = "聞き取れませんでした。もう一度どうぞ"
                continue
            called = J.strip_wake(heard)
            if direct:
                text = heard if called is None else called
            else:
                if called is None:
                    continue                          # 名前を呼ばれていないので聞き流す
                text = called
                if not text:                          # 「ジャービス」だけ呼ばれた
                    J.chime()
                    shared.follow_until = time.time() + FOLLOW_UP_SECONDS
                    continue
            if not text:
                continue

            shared.notice = ""
            shared.you = text
            shared.reply = ""
            print(f"\033[33mあなた:\033[0m {text}")

            if any(w in text for w in J.QUIT_WORDS):
                voice.say("おやすみなさい。")
                shared.quit = True
                break
            if any(w == text.strip("。 ") or text.startswith(w) for w in J.RESET_WORDS):
                brain.reset()
                voice.say("会話を忘れました。")
                shared.follow_until = time.time() + FOLLOW_UP_SECONDS
                continue

            shared.state = "thinking"
            reply = brain.ask(text)
            voice.say(reply)
            shared.follow_until = time.time() + FOLLOW_UP_SECONDS

        except J.BrainError as e:
            msg = str(e)
            print(f"  (Claude Code のエラー: {msg})")
            shared.state = "error"
            if re.search(r"login|log in|/login|auth|credential|API key", msg, re.I):
                shared.notice = "Claude Code にログインしてください (ターミナルで claude と打ち、/login)"
                voice.say("Claude Code にログインできていません。")
                time.sleep(3)
            else:
                shared.notice = msg[:80]
                voice.say("うまく答えられませんでした。")
        except Exception as e:
            print(f"  (エラー: {e!r})")
            shared.state = "error"
            if brain_kind == "api":
                try:
                    J.handle_api_error(e, voice)
                    continue
                except SystemExit:
                    shared.notice = "API キーが設定されていません"
                except Exception:
                    pass
            shared.notice = str(e)[:80] or e.__class__.__name__
            time.sleep(2)


# ------------------------------------------------------------------
# 画面
# ------------------------------------------------------------------
FONT_PATHS = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/meiryo.ttc",
    "C:/Windows/Fonts/msgothic.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
]


def find_font(size):
    for p in FONT_PATHS:
        if os.path.exists(p):
            try:
                return pygame.font.Font(p, size)
            except Exception:
                pass
    return pygame.font.SysFont("hiraginosans,hiraginokakugothicpron,notosanscjkjp,meiryo,arialunicodems", size)


def wrap(font, text, width, max_lines):
    """日本語は単語の区切りがないので、1文字ずつ測って折り返す"""
    lines, cur = [], ""
    for ch in text:
        if font.size(cur + ch)[0] > width and cur:
            lines.append(cur)
            cur = ""
        cur += ch
    if cur:
        lines.append(cur)
    return lines[-max_lines:]          # 長いときは最後のほうを出す


def make_glow(size):
    """真ん中が明るく、外に向かって消えていく白い光"""
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    c = size / 2
    for i in range(int(c), 0, -2):
        t = i / c
        a = int(255 * (1 - t) ** 1.5)
        pygame.draw.circle(surf, (255, 255, 255, a), (c, c), i)
    out = pygame.Surface((size, size))
    out.fill((0, 0, 0))
    out.blit(surf, (0, 0))
    return out


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(max(0, min(255, int(a[i] + (b[i] - a[i]) * t))) for i in range(3))


class Orb:
    def __init__(self):
        self.glow = make_glow(512)
        self.color = STATES["starting"][0]
        self.spin = 0.0
        self.energy = 0.0
        self.parts = [(random.uniform(0, math.tau), random.uniform(1.15, 1.9),
                       random.uniform(0.15, 0.6) * random.choice((-1, 1)), random.uniform(1, 2.6))
                      for _ in range(70)]

    def draw(self, screen, center, radius, state, level, t, dt):
        target = STATES[state][0]
        self.color = mix(self.color, target, min(1.0, dt * 4))
        speed = {"thinking": 3.2, "listening": 1.2, "speaking": 1.6}.get(state, 0.45)
        self.spin += dt * speed
        if state == "speaking":
            want = 0.45 + 0.35 * abs(math.sin(t * 7.3)) * abs(math.sin(t * 2.1 + 1))
        elif state == "listening":
            want = 0.25 + level * 1.4
        elif state == "thinking":
            want = 0.35 + 0.15 * math.sin(t * 5)
        else:
            want = 0.12 + 0.06 * math.sin(t * 1.4)
        self.energy += (min(want, 1.0) - self.energy) * min(1.0, dt * 10)
        e = self.energy
        cx, cy = center
        col = self.color

        # 外側の光 (加算で重ねて光らせる)
        gsize = int(radius * (3.2 + e * 1.2))
        g = pygame.transform.smoothscale(self.glow, (gsize, gsize))
        tint = pygame.Surface((gsize, gsize))
        tint.fill(mix((0, 0, 0), col, 0.55 + e * 0.35))
        g.blit(tint, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        screen.blit(g, (cx - gsize // 2, cy - gsize // 2), special_flags=pygame.BLEND_RGB_ADD)

        layer = pygame.Surface(screen.get_size(), pygame.SRCALPHA)

        # 回る輪
        for k, (rr, w, gap, sp) in enumerate(((1.28, 3, 0.9, 1.0), (1.45, 2, 1.6, -0.7),
                                               (1.62, 2, 2.4, 0.45), (1.12, 2, 0.5, -1.4))):
            r = radius * (rr + e * 0.08)
            rect = pygame.Rect(0, 0, r * 2, r * 2)
            rect.center = center
            a0 = self.spin * sp + k
            seg = (math.tau - gap * 2) / 2
            alpha = int(90 + 120 * min(1, e + 0.2))
            for s in range(2):
                start = a0 + s * (seg + gap)
                pygame.draw.arc(layer, (*mix(col, (255, 255, 255), 0.3), alpha), rect, start, start + seg, w)

        # 声に合わせて揺れる線
        pts = []
        n = 120
        amp = radius * (0.04 + e * 0.22)
        for i in range(n + 1):
            th = math.tau * i / n
            wob = math.sin(th * 6 + t * 4) * 0.6 + math.sin(th * 11 - t * 6.5) * 0.4
            r = radius * 1.03 + amp * wob * (0.4 + level if state == "listening" else 0.5)
            pts.append((cx + math.cos(th) * r, cy + math.sin(th) * r))
        pygame.draw.lines(layer, (*mix(col, (255, 255, 255), 0.5), 200), False, pts, 2)

        # まわりを飛ぶ光の粒
        for i, (a, d, sp, sz) in enumerate(self.parts):
            ang = a + self.spin * sp
            dist = radius * (d + 0.08 * math.sin(t * 1.3 + i))
            px, py = cx + math.cos(ang) * dist, cy + math.sin(ang) * dist
            al = int(80 + 150 * (0.5 + 0.5 * math.sin(t * 2 + i)))
            pygame.draw.circle(layer, (*mix(col, (255, 255, 255), 0.6), al), (px, py), sz * (1 + e * 0.6))

        screen.blit(layer, (0, 0))

        # 球の本体 (外から中へ明るく)
        core_r = radius * (0.9 + e * 0.12)
        for i in range(24, 0, -1):
            f = i / 24
            c = mix(mix((0, 0, 0), col, 0.35), (255, 255, 255), (1 - f) ** 1.8 * (0.55 + e * 0.4))
            pygame.draw.circle(screen, mix(c, col, 0.25 * f), center, core_r * f)


def run_window(shared, fullscreen, brain_label):
    pygame.init()
    pygame.display.set_caption(J.NAME)
    flags = pygame.RESIZABLE
    size = (760, 760)
    screen = pygame.display.set_mode((0, 0) if fullscreen else size,
                                     pygame.FULLSCREEN if fullscreen else flags)
    clock = pygame.time.Clock()
    orb = Orb()
    fonts = {}

    def font(px):
        if px not in fonts:
            fonts[px] = find_font(px)
        return fonts[px]

    t0 = time.time()
    drew_error = False
    while not shared.quit:
        dt = clock.tick(60) / 1000.0
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                shared.quit = True
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    if fullscreen:
                        fullscreen = False
                        screen = pygame.display.set_mode(size, flags)
                    else:
                        shared.quit = True
                elif ev.key == pygame.K_f:
                    fullscreen = not fullscreen
                    screen = pygame.display.set_mode((0, 0) if fullscreen else size,
                                                     pygame.FULLSCREEN if fullscreen else flags)
                elif ev.key in (pygame.K_SPACE, pygame.K_RETURN):
                    shared.push = True
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                shared.push = True
            elif ev.type == pygame.VIDEORESIZE and not fullscreen:
                size = (max(420, ev.w), max(420, ev.h))
                screen = pygame.display.set_mode(size, flags)

        w, h = screen.get_size()
        unit = min(w, h)
        t = time.time() - t0
        state = "speaking" if shared.speaking > 0 else shared.state
        if state == "idle" and shared.push:
            state = "listening"

        screen.fill((4, 6, 14))
        try:
            orb.draw(screen, (w // 2, int(h * 0.42)), int(unit * 0.15), state, shared.level, t, dt)
        except Exception as e:                 # 絵がうまく描けなくても、ジャービスは止めない
            if not drew_error:
                print(f"  (球の描画でエラー: {e!r})")
                drew_error = True

        # 状態
        label = STATES[state][1]
        if state == "listening" and shared.follow_until > time.time():
            label = "聞いています (続けてどうぞ)"
        f = font(max(16, unit // 34))
        img = f.render(label, True, mix(STATES[state][0], (255, 255, 255), 0.55))
        screen.blit(img, img.get_rect(center=(w // 2, int(h * 0.42 + unit * 0.31))))

        # 字幕
        y = int(h * 0.42 + unit * 0.37)
        fs = font(max(15, unit // 38))
        lh = fs.get_linesize()
        if shared.you:
            for line in wrap(fs, "あなた: " + shared.you, w * 0.84, 2):
                img = fs.render(line, True, (150, 165, 190))
                screen.blit(img, img.get_rect(midtop=(w // 2, y)))
                y += lh
            y += lh // 3
        if shared.reply:
            room = max(1, (h - y - lh * 2) // lh)
            for line in wrap(fs, shared.reply, w * 0.84, min(5, room)):
                img = fs.render(line, True, (235, 240, 250))
                screen.blit(img, img.get_rect(midtop=(w // 2, y)))
                y += lh
        if shared.notice:
            img = fs.render(shared.notice, True, (255, 130, 140))
            screen.blit(img, img.get_rect(midtop=(w // 2, min(y + lh // 2, h - lh * 2 - 6))))

        # 使い方 (下の端)
        fh = font(max(12, unit // 58))
        hint = f"「{J.NAME}」と呼ぶか、クリック / スペースで話す   F 全画面   ESC 終了"
        img = fh.render(hint, True, (80, 95, 125))
        screen.blit(img, img.get_rect(midbottom=(w // 2, h - 12)))
        img = fh.render(brain_label, True, (60, 72, 100))
        screen.blit(img, (12, 10))

        pygame.display.flip()
    pygame.quit()


def main():
    ap = argparse.ArgumentParser(description="光る球のウィンドウで動くジャービス")
    ap.add_argument("--brain", choices=["code", "api"], default="code",
                    help="code = Claude Code (Pro プランで動く) / api = Claude API (API キーが必要)")
    ap.add_argument("--voice", choices=["auto", "voicevox", "say", "none"], default="auto")
    ap.add_argument("--fullscreen", action="store_true", help="全画面で開く")
    args = ap.parse_args()

    shared = Shared()
    voice = ScreenVoice(shared, args.voice if args.voice != "none" else "print")
    hands = J.Hands(voice)

    problem = None
    ears = brain = None
    try:
        ears = J.Ears()
    except Exception as e:
        problem = f"マイクが使えません ({e})"
    if args.brain == "api":
        import anthropic
        brain = J.Brain(anthropic.Anthropic(), hands)
        label = f"頭脳: Claude API ({J.MODEL})"
    else:
        try:
            brain = J.CodeBrain(hands)
        except J.BrainError:
            problem = "Claude Code が入っていません。README の手順で入れて、claude でログインしてください"
        label = "頭脳: Claude Code (Pro プラン)"
    voice_name = {"voicevox": "VOICEVOX", "say": "Mac の声", "print": "なし"}[voice.engine]
    label += f"   声: {voice_name}"
    print(f"[{J.NAME}] {label}")

    if problem:
        print(problem)
        shared.state = "error"
        shared.notice = problem
    else:
        threading.Thread(target=worker, args=(shared, ears, brain, voice, args.brain), daemon=True).start()

    try:
        run_window(shared, args.fullscreen, label)
    except KeyboardInterrupt:
        pass
    shared.quit = True
    os._exit(0)     # マイクや Claude Code の待ち時間に引っかからず、すぐ閉じる


if __name__ == "__main__":
    main()
