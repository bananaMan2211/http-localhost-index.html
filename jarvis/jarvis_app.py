#!/usr/bin/env python3
"""
jarvis_app.py
ジャービスとアイリスの二人を、ターミナルではなく「光る球のウィンドウ」で動かす。文字は打たなくていい。

  python3 jarvis_app.py              ウィンドウが開く。「ジャービス、今何時？」と呼びかけるだけ
  python3 jarvis_app.py --fullscreen 全画面で開く

話しかけ方:
  - 「ジャービス、明日の天気は？」「アイリス、何か面白い話して」のように、名前を呼んでから話す
  - 球をクリックすると、その人が聞いてくれる (Tab キーでも切り替えられる)
  - 「二人で〇〇について話して」と言うと、二人が会話する (クリックかスペースで止まる)
  - 「二人とも〇〇」と言うと、二人とも答える
  - 手を「パンパン」と2回たたくと返事して、そのまま聞いてくれる
  - 右の「できること」は、番号を言う (「1番」) か、数字キーかクリックで選べる
  - H キーか「何ができる？」で、できること一覧が出る
  - 名前を呼ばなくても、スペースキーを押せば、そのまま聞いてくれる
  - 答えたあと 8 秒間は、名前を呼ばずに続けて話せる (最後に答えた人が聞く)
  - 話している途中で「終了」「ストップ」「止めて」と言うと、すぐ黙る (スペース、クリック、ESC でも)
  - 静かなときに「終了」「おやすみ」と言うとウィンドウが閉じる
  - plugins フォルダの拡張機能で、できることが増える (H を2回押すと一覧)

二人の名前、話し方、声、色は jarvis.py の ASSISTANTS で変えられる。

キー: 1〜9 = できること / Tab = 話す相手を切り替え / H = 一覧 (2回で拡張機能) / スペース = 話す・止める /
      F = 全画面の切り替え / ESC = 終了
同じフォルダに jarvis.py が必要 (頭脳、耳、声、Mac の操作はそちらを使う)。
"""

import argparse
import datetime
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
A = J.ASSISTANTS            # アシスタントたち (jarvis.py で決める)
TWO = len(A) >= 2
DIALOG_TURNS = 6            # 「二人で話して」のとき、何回やりとりするか
STOP_LOUDNESS = 2.2         # 話している最中の「ストップ」は、ふだんの何倍の大きさの声から聞くか
CLAP_REPLIES = ["はい、お呼びですか？", "はーい、なになに？"]
BYES = ["おやすみなさい。", "またね！"]

# できること (番号で選べる)。(見出し, 説明, ジャービスに言うこと)。自由に書きかえてよい
MENU = [
    ("おはよう", "天気とニュースをまとめて", "おはよう"),
    ("今日の天気", "今日と明日の天気", "今日と明日の天気を教えて"),
    ("ニュース", "今日の主なニュースを3つ", "今日のニュースを3つ教えて"),
    ("3分タイマー", "カップ麺に", "3分たったら教えて"),
    ("YouTube", "YouTube を開く", "YouTube開いて"),
    ("音楽", "Spotify かミュージックを再生", "音楽かけて"),
    ("スクショ", "画面を撮ってデスクトップへ", "スクショ撮って"),
    ("メモを読む", "メモしたことを読み上げ", "メモ読んで"),
]
if TWO:
    MENU.append(("二人の雑談", "二人が好きな話をする", "二人で好きなことについて話して"))

# 状態ごとの色 (R, G, B) と、画面に出す言葉
STATES = {
    "starting": ((70, 90, 140), "起動しています"),
    "idle":     ((40, 120, 255), "「" + "」か「".join(a["name"] for a in A) + "」と呼ぶか、手をパンパン"),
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
        self.voice = None
        self.you = ""             # あなたが言ったこと
        self.reply = ""           # ジャービスの答え
        self.notice = ""          # 困ったときのお知らせ
        self.push = False         # クリック / スペースで「今から話す」
        self.pick = None          # 数字キーやクリックで選んだ「できること」の番号
        self.quit = False
        self.follow_until = 0.0
        self.weather = ""         # 左の天気の欄
        self.ticker = ""          # 下に流れるニュース
        self.help = 0             # 一覧を出しているか (0 なし / 1 できること / 2 拡張機能)
        self.active = 0           # 今、話を聞く人 (A の何番目か)
        self.speaker = 0          # 今、話している人
        self.reply_who = 0        # 字幕の答えを言った人
        self.busy = False         # 答えている途中 (考え中か、話し中)
        self.cut = False          # 「終了」「ストップ」で止められた
        self.mic = threading.Lock()   # マイクを使うのは一度に一人だけ
        self.confirming = False   # 「実行していいですか？」の返事を待っている

    def stop_talking(self, why="話すのをやめました"):
        """話している途中でも止める"""
        if not (self.busy or self.speaking):
            return False
        self.cut = True
        self.push = False
        if self.voice:
            self.voice.stop()
        self.notice = why
        print(f"  ({why})")
        return True

    def set_level(self, v):
        self.level = max(v, self.level * 0.6)

    @property
    def speaking(self):
        return bool(self.voice and self.voice.pending > 0 and not self.cut)


class ScreenVoice(J.Voice):
    """話した言葉を画面にも出す"""

    def __init__(self, shared, mode):
        super().__init__(mode)
        self.shared = shared

    def _who(self, who):
        """誰が話すか。指定がなければ、今の相手"""
        who = who or A[self.shared.active]
        return who, next((i for i, a in enumerate(A) if a is who), 0)

    def say(self, text, who=None):
        """ひとまとまりの返事"""
        who, k = self._who(who)
        if self.shared.cut:                      # 止められたあとは話さない
            return
        self.shared.reply = J.clean_for_speech(text)
        self.shared.reply_who = self.shared.speaker = k
        self.say_async(text, who)
        self.wait()

    def say_part(self, text, who=None):
        """流れてくる返事の一文。画面には続けて足していく"""
        who, k = self._who(who)
        if self.shared.cut:
            return
        if self.shared.reply_who != k:
            self.shared.reply = ""
        self.shared.reply += J.clean_for_speech(text)
        self.shared.reply_who = self.shared.speaker = k
        self.say_async(text, who)


_NUM = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9,
        "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
        "いち": 1, "に": 2, "さん": 3, "よん": 4, "し": 4, "ご": 5, "ろく": 6, "なな": 7, "しち": 7,
        "はち": 8, "きゅう": 9}


def menu_number(text):
    """「1番」「いちばん」「3番をお願い」なら番号を返す"""
    t = J._normalize(text).replace(" ", "")
    m = re.fullmatch(r"(\d|[一二三四五六七八九]|いち|に|さん|よん|し|ご|ろく|なな|しち|はち|きゅう)"
                     r"(番目?|ばんめ?)?(を|で)?(お願い(します)?|して|ください|にして)?", t)
    if not m or (m.group(1) in ("に", "し", "ご") and not m.group(2)):
        return None
    n = _NUM.get(m.group(1))
    return n if n and n <= len(MENU) else None


TALK_RE = re.compile(r"(二人|ふたり|2人|みんな)(だけ)?で(一緒に)?(.*?)(について|のこと|の話)?(を)?"
                     r"(話して|話し合って|しゃべって|喋って|会話して|雑談して|おしゃべりして|相談して|議論して|トークして)")


def talk_topic(text):
    """「二人で〇〇について話して」なら〇〇 (話題がなければ「好きなこと」)。違えば None"""
    m = TALK_RE.search(J._core(J.without_names(text)))
    if not m:
        return None
    return m.group(4).strip("、, を") or "好きなこと"


def _names_re():
    return "|".join(re.escape(w) for a in A for w in sorted(a["wake"], key=len, reverse=True))


def both_question(text):
    """「二人とも〇〇」「ジャービスとアイリス、〇〇」なら〇〇。違えば None"""
    t = J._normalize(text).strip()
    t = re.sub(r"^(ねえ|ねぇ|あのさ|あの|えっと|ちょっと)[、,\s]*", "", t)
    m = re.match(r"(二人とも|ふたりとも|2人とも|みんな|両方)(は|に|、|,|\s)*(.+)", t)
    if m:
        return J.without_names(m.group(3)) or None
    n = _names_re()
    if re.match(rf"({n})(さん|くん|ちゃん)?(と|も)[、,\s]*({n})", t):
        return J.without_names(t) or None
    return None


# ------------------------------------------------------------------
# 聞いて、考えて、答える (画面とは別のスレッドで動く)
# ------------------------------------------------------------------
def worker(shared, ears, brains, voice, hands, brain_kind):
    """brains は A と同じ順に並んだ頭脳 (一人に一つ)"""
    def cancel_any():
        return shared.quit

    def cancel_idle():
        return shared.quit or shared.push or shared.pick is not None

    def interrupted():
        return shared.quit or shared.push or shared.pick is not None

    def confirm_by_voice(prompt):
        """ショートカットを動かす前の確認を、声でする"""
        name = re.search(r"「(.+?)」", prompt)
        shared.confirming = True
        voice.say(f"ショートカットの「{name.group(1) if name else ''}」を実行していいですか？")
        shared.state = "listening"
        with shared.mic:
            raw = ears.record(wait_for_speech=6, level_cb=shared.set_level, cancel=cancel_any)
        heard = ears.transcribe(raw) if raw else ""
        shared.you = heard
        shared.state = "thinking"
        shared.confirming = False
        return "y" if re.search(r"はい|いいよ|お願い|オッケー|OK|うん|実行", heard, re.I) else "n"

    J.input_line = confirm_by_voice

    def others(k):
        return [i for i in range(len(A)) if i != k]

    def ask_as(k, prompt):
        """k 番目の人に聞いて、その人の声で答える。答えの文を返す"""
        who = A[k]
        shared.active = k
        shared.state = "thinking"
        shared.reply, shared.reply_who = "", k
        brain = brains[k]
        if shared.cut:
            return ""
        if brain.streams:
            reply = brain.ask(prompt, on_sentence=lambda part: voice.say_part(part, who),   # できた文から話す
                              cancel=lambda: shared.cut)
            voice.wait()
        else:
            reply = brain.ask(prompt)
            voice.say(reply, who)
        return reply

    def converse(topic, first):
        """二人で話す。クリックかスペースで止まる"""
        order = [first] + others(first)
        partner = A[order[1]]["name"]
        prompt = (f"(持ち主が、あなたと{partner}が「{topic}」について話すのを聞きたいそうです。"
                  f"{partner}に話しかけて、話を始めてください。1〜2文で。)")
        for i in range(DIALOG_TURNS):
            if interrupted() or shared.cut:
                break
            k = order[i % len(order)]
            if i == DIALOG_TURNS - 1:
                prompt += " これで最後なので、話を締めくくってください。"
            reply = ask_as(k, prompt)
            prompt = (f"({A[k]['name']}があなたに話しかけました: 「{J.clean_for_speech(reply)}」) "
                      f"1〜2文で返事をしてください。")

    def ask_both(question, first):
        """二人とも答える。あとの人は、前の人の答えを知っている"""
        said = ask_as(first, question)
        for k in others(first):
            if interrupted() or shared.cut:
                break
            said = ask_as(k, f"{question}\n({A[first]['name']}はこう答えました: 「{J.clean_for_speech(said)}」。"
                             f"同じことは言わずに、あなたらしく短く答えてください。)")

    def handle(text, k=None, shown=None, heard=None):
        """聞いたことに答える。終わるなら False"""
        shared.cut = False
        shared.busy = True
        try:
            return answer(text, k, shown, heard)
        finally:
            shared.busy = False
            if shared.cut:                                  # 止められたら、すぐ次を聞く
                voice.stop()
                shared.follow_until = time.time() + FOLLOW_UP_SECONDS
            shared.cut = False

    def answer(text, k=None, shown=None, heard=None):
        """聞いたことに答える。終わるなら False。heard は名前を外す前の言葉"""
        k = shared.active if k is None else k
        shared.active = k
        who = A[k]
        heard = heard or text
        shared.notice = ""
        shared.you = shown or heard
        shared.reply = ""
        print(f"\033[33mあなた:\033[0m {shared.you}")
        if J.is_quit(text):
            for i in [k] + others(k):
                voice.say(BYES[i % len(BYES)], A[i])
            return False
        shared.help = 2 if J.is_plugin_help(text) else (1 if J.is_help(text) else 0)   # 一覧を出す
        topic = talk_topic(heard) if TWO else None
        both = both_question(heard) if TWO and topic is None else None
        if J.is_reset(text):
            for b in brains:
                b.reset()
            voice.say("会話を忘れました。", who)
        elif topic:
            converse(topic, k)
        elif both:
            ask_both(both, k)
        else:
            quick = J.quick_answer(text, hands)            # 時刻やタイマーなどは、その場で答える
            if quick:
                voice.say(quick, who)
            else:
                reply = ask_as(k, text)
                if reply and not shared.cut:
                    J.learner().observe(text, reply)        # 会話から、持ち主のことを学ぶ
        shared.follow_until = time.time() + FOLLOW_UP_SECONDS
        return True

    def handle_pick(n):
        title, _, command = MENU[n - 1]
        return handle(command, shown=f"{n}. {title}")

    voice.say(f"{A[0]['name']}、起動しました。", A[0])
    for i in others(0):
        voice.say(f"{A[i]['name']}も、準備オッケーです！", A[i])
    shared.active = 0
    shared.follow_until = time.time() + FOLLOW_UP_SECONDS

    while not shared.quit:
        try:
            if shared.pick is not None:
                n, shared.pick = shared.pick, None
                if not handle_pick(n):
                    break
                continue

            push = shared.push
            shared.push = False
            follow_left = shared.follow_until - time.time()
            direct = push or follow_left > 0          # 名前を呼ばなくても聞く時間
            if push:
                J.chime()
            shared.state = "listening" if direct else "idle"
            wait = PUSH_WAIT_SECONDS if push else (follow_left if direct else 0)
            with shared.mic:
                raw = ears.record(wait_for_speech=wait, level_cb=shared.set_level,
                                  cancel=cancel_any if push else cancel_idle)
            shared.level = 0.0
            if raw is None:
                if not shared.push and shared.pick is None:
                    shared.follow_until = 0.0
                continue

            if J.detect_claps(raw, ears.threshold or 350.0):   # パンパン
                print("  (拍手を聞きました)")
                J.chime()
                shared.you = "(パンパン)"
                voice.say(CLAP_REPLIES[shared.active % len(CLAP_REPLIES)], A[shared.active])
                shared.follow_until = time.time() + FOLLOW_UP_SECONDS
                continue

            if direct:
                shared.state = "thinking"
            heard = ears.transcribe(raw)
            if not heard:
                if push:
                    shared.notice = "聞き取れませんでした。もう一度どうぞ"
                continue
            k, called = J.who_called(heard)            # 誰が呼ばれたか
            if k is None:
                if not direct:
                    continue                          # 名前を呼ばれていないので聞き流す
                k, text = shared.active, heard        # 今の相手が聞く
            else:
                text = called
                if not text:                          # 名前だけ呼ばれた
                    shared.active = k
                    J.chime()
                    shared.follow_until = time.time() + FOLLOW_UP_SECONDS
                    continue
            shared.active = k

            n = menu_number(text)
            if not (handle_pick(n) if n else handle(text, k, heard=heard)):
                break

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
    shared.quit = True


def barge_in_loop(shared, ears):
    """答えている最中も耳をすませて、「終了」「ストップ」「止めて」と言われたら、すぐ黙る"""
    while not shared.quit:
        if not (shared.busy or shared.speaking) or shared.cut or shared.confirming \
                or not shared.mic.acquire(blocking=False):
            time.sleep(0.05)
            continue
        try:
            raw = ears.record(wait_for_speech=0.6, max_len=3.5, tail=0.35, loud=STOP_LOUDNESS,
                              cancel=lambda: shared.quit or shared.cut or shared.confirming
                              or not (shared.busy or shared.speaking))
        except Exception as e:
            print(f"  (止める言葉の聞き取りでエラー: {e!r})")
            raw = None
            time.sleep(1)
        finally:
            shared.mic.release()
        if not raw or shared.cut:
            continue
        heard = ears.transcribe(raw)
        if heard and J.is_stop(heard, said=shared.reply):
            shared.you = heard
            shared.stop_talking()


def weather_loop(shared):
    """左の天気の欄を 10 分ごとに新しくする"""
    while not shared.quit:
        try:
            now = J.weather_now()
            titles = J.news(12)
            if titles:
                shared.ticker = "      ／      ".join(titles)
            today = J.weather_day(0) or ""
            today = re.sub(rf"^今日の{J.HOME_CITY}は", "", today).rstrip("。")
            shared.weather = f"{J.HOME_CITY}  {now}\n{today}" if now else (f"{J.HOME_CITY}  {today}" if today else "")
        except Exception as e:
            print(f"  (天気の欄: {e})")
        for _ in range(600):
            if shared.quit:
                return
            time.sleep(1)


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
    out = pygame.Surface((size, size), 0, 24)          # 透明度なし (Mac で光が消えないように)
    out.fill((0, 0, 0))
    ablit(out, surf, (0, 0))
    return out


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(max(0, min(255, int(a[i] + (b[i] - a[i]) * t))) for i in range(3))


class Orb:
    def __init__(self, tint=None):
        self.glow = make_glow(512)
        self.tint = tint                      # その人の色 (なければ状態の色だけ)
        self.color = STATES["starting"][0]
        self.scale = 1.0                      # 話していない人は少し小さく
        self.spin = 0.0
        self.energy = 0.0
        self.parts = [(random.uniform(0, math.tau), random.uniform(1.15, 1.9),
                       random.uniform(0.15, 0.6) * random.choice((-1, 1)), random.uniform(1, 2.6))
                      for _ in range(70)]

    def target(self, state):
        c = STATES[state][0]
        return mix(c, self.tint, 0.62) if self.tint and state not in ("error", "starting") else c

    def draw(self, screen, center, radius, state, level, t, dt, dim=0.0):
        target = mix(self.target(state), (0, 0, 0), dim * 0.45)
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
        tint = pygame.Surface((gsize, gsize), 0, 24)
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

        ablit(screen, layer, (0, 0))

        # 球の本体 (外から中へ明るく)
        core_r = radius * (0.9 + e * 0.12)
        for i in range(24, 0, -1):
            f = i / 24
            c = mix(mix((0, 0, 0), col, 0.35), (255, 255, 255), (1 - f) ** 1.8 * (0.55 + e * 0.4))
            pygame.draw.circle(screen, mix(c, col, 0.25 * f), center, core_r * f)


# ------------------------------------------------------------------
# 半透明の重ね方。Mac によっては、ふつうの重ね方だと半透明が塗りつぶしになるので、
# 起動したときに小さな絵で試して、正しく重なる方法を選ぶ
# ------------------------------------------------------------------
BLIT_MODE = 0


def ablit(dst, src, pos, mode=None):
    """半透明の絵 src を dst に重ねる"""
    mode = BLIT_MODE if mode is None else mode
    if mode == "numpy":
        _numpy_blit(dst, src, pos)
    else:
        dst.blit(src, pos, special_flags=mode)


def _numpy_blit(dst, src, pos):
    """最後の手段: 色の混ぜ方を自分で計算する (少し重いが確実)"""
    import numpy as np
    box = src.get_bounding_rect()                         # 透明でないところだけ計算する
    if box.width == 0 or box.height == 0:
        return
    x, y = int(pos[0]) + box.x, int(pos[1]) + box.y
    dw, dh = dst.get_size()
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + box.width, dw), min(y + box.height, dh)
    if x0 >= x1 or y0 >= y1:
        return
    sx, sy = box.x + x0 - x, box.y + y0 - y
    a = pygame.surfarray.pixels_alpha(src)[sx:sx + x1 - x0, sy:sy + y1 - y0].astype(np.uint16)[..., None]
    rgb = pygame.surfarray.pixels3d(src)[sx:sx + x1 - x0, sy:sy + y1 - y0].astype(np.uint16)
    out = pygame.surfarray.pixels3d(dst)
    region = out[x0:x1, y0:y1].astype(np.uint16)
    out[x0:x1, y0:y1] = ((rgb * a + region * (255 - a) + 127) // 255).astype(np.uint8)
    del out


def _blend_ok(mode, fonts):
    """半透明の四角と、いろいろな大きさの文字を重ねて、計算どおりの色になるか確かめる"""
    import numpy as np
    try:
        tests = []
        sq = pygame.Surface((97, 23), pygame.SRCALPHA)
        sq.fill((255, 255, 255, 64))
        pygame.draw.line(sq, (255, 0, 0, 0), (0, 11), (96, 11))         # 完全に透明な線
        tests.append(sq)
        for font in fonts:
            tests.append(font.render("「ジャービス」と呼ぶ 12:34", True, (255, 240, 200)))
        for src in tests:
            dst = pygame.Surface(src.get_size(), 0, 24)
            dst.fill((0, 0, 128))
            ablit(dst, src, (0, 0), mode)
            a = pygame.surfarray.array_alpha(src).astype(np.float32)[..., None] / 255.0
            want = pygame.surfarray.array3d(src).astype(np.float32) * a + np.array([0, 0, 128], np.float32) * (1 - a)
            got = pygame.surfarray.array3d(dst).astype(np.float32)
            if float(np.abs(got - want).mean()) > 6.0:
                return False
        return True
    except Exception as e:
        print(f"  (重ね方の確認でエラー: {e!r})")
        return False


def choose_blit_mode(fonts):
    global BLIT_MODE
    modes = [("ふつう", 0)]
    if hasattr(pygame, "BLEND_ALPHA_SDL2"):
        modes.append(("SDL", pygame.BLEND_ALPHA_SDL2))
    modes.append(("自分で計算", "numpy"))
    for name, mode in modes:
        if _blend_ok(mode, fonts):
            BLIT_MODE = mode
            return name
    BLIT_MODE = 0
    return "どれもうまくいかない"


CYAN = (60, 200, 255)

# H キーで出す「できること一覧」。(見出し, 言い方の例)
HELP = [
    ("呼び方", ["「ジャービス、〜」と呼ぶ", "手をパンパン (2回)", "クリックかスペースキー", "「1番」など番号を言う"]),
    ("時間", ["今何時？ / 何曜日だっけ", "3分測って / 1分半タイマー", "7時半に起こして", "タイマーあと何分？ / 止めて"]),
    ("天気とニュース", ["今日の天気は？", "明日傘いる？", "ニュースを3つ教えて", "おはよう (まとめて)"]),
    ("音楽", ["音楽かけて / BGM 流して", "曲変えて / 前の曲 / ストップ", "〇〇の曲かけて", "〇〇の動画見せて"]),
    ("アプリと場所", ["YouTube 開いて", "Safari 立ち上げて", "Spotify 落として", "Zoom / LINE 開いて", "ダウンロード開いて"]),
    ("Mac の操作", ["音量30 / 音量上げて", "うるさい / 聞こえない", "スクショ撮って / 画面消して", "ダークモード", "充電どれくらい？"]),
    ("メモ", ["牛乳を買うってメモして", "メモ読んで", "メモ消して", "歯医者をリマインダーに追加"]),
    ("調べる", ["〇〇をググって", "東京駅に行きたい", "近くのコンビニ", "〇〇ってなに？", "コピーした文を要約して"]),
    ("遊びと家電", ["サイコロ / コイン", "じゃんけん / なぞなぞ", "ショートカットの〇〇を実行", "(家電はホームや SwitchBot)"]),
    ("二人", ["「アイリス、〜」で交代", "二人で〇〇について話して", "二人とも〇〇 (両方答える)", "球クリック / Tab で交代"]),
    ("会話", ["何でも質問や相談", "話の途中で「ストップ」「終了」", "リセット (会話を忘れる)", "おやすみ (閉じる)", "拡張機能 (一覧)"]),
    ("キー", ["H  一覧 (2回で拡張機能)", f"1〜{len(MENU)}  できること", "スペース 話す / Tab 相手", "F 全画面 / ESC 閉じる"]),
]
if not TWO:
    HELP[9] = ("家電", ["ショートカットの〇〇を実行して", "Mac のショートカットで動かす", "(ホームや SwitchBot)", ""])
    HELP[8] = ("遊び", ["サイコロ振って", "コイン投げて", "じゃんけん", "なぞなぞ出して"])


PLUGIN_HOWTO = ("自分で作る", ["見本は plugins の _tehon.py", "コピーして名前を変える", "名前が下線 (_) で始まると休み",
                                 "起動しなおすと増える"])


def plugin_pages():
    """拡張機能の一覧は、1ページに12枚"""
    return max(1, -(-(len(J.PLUGINS) + 1) // 12))


def hexagon(cx, cy, r):
    return [(cx + r * math.cos(math.pi / 3 * k + math.pi / 6), cy + r * math.sin(math.pi / 3 * k + math.pi / 6))
            for k in range(6)]


def make_backdrop(size):
    """動かない背景: 暗い青のグラデーション、六角形の格子、四隅の枠"""
    w, h = size
    bg = pygame.Surface(size, 0, 24)
    for y in range(0, h, 4):
        f = y / h
        c = mix((3, 6, 16), (8, 18, 40), 1 - abs(f - 0.42) * 2.2)
        pygame.draw.rect(bg, c, (0, y, w, 4))
    hexes = pygame.Surface(size, pygame.SRCALPHA)
    r = 26
    dx, dy = r * math.sqrt(3), r * 1.5
    centers = []
    row, y = 0, 0.0
    while y < h * 0.66:
        x = dx / 2 if row % 2 else 0.0
        while x < w + dx:
            pygame.draw.polygon(hexes, (60, 120, 200, 20), hexagon(x, y, r - 1), 1)
            centers.append((x, y))
            x += dx
        y += dy
        row += 1
    ablit(bg, hexes, (0, 0))
    L, m = 34, 12
    for cx, cy, sx, sy in ((m, m, 1, 1), (w - m, m, -1, 1), (m, h - m, 1, -1), (w - m, h - m, -1, -1)):
        pygame.draw.line(bg, (50, 120, 180), (cx, cy), (cx + L * sx, cy), 2)
        pygame.draw.line(bg, (50, 120, 180), (cx, cy), (cx, cy + L * sy), 2)
    return bg, centers


def draw_hex_pulses(layer, centers, t, col):
    """ところどころの六角形が、ふわっと光る"""
    if not centers:
        return
    for k in range(8):
        phase = t * 0.35 + k / 8
        cycle = int(phase)
        cx, cy = centers[(cycle * 7919 + k * 104729) % len(centers)]
        a = int(110 * math.sin((phase - cycle) * math.pi))
        pygame.draw.polygon(layer, (*col, a // 4), hexagon(cx, cy, 24))
        pygame.draw.polygon(layer, (*col, a), hexagon(cx, cy, 24), 1)


def draw_floor(layer, w, h, t, col):
    """奥へ流れていく光の格子 (床)"""
    horizon = int(h * 0.66)
    vx = w // 2
    for k in range(-14, 15):
        x = vx + k * w * 0.11
        a = max(0, 70 - abs(k) * 4)
        pygame.draw.line(layer, (*col, a), (vx + k * 6, horizon), (x, h), 1)
    for k in range(10):
        f = ((k + (t * 0.35) % 1.0) / 10) ** 2.2
        y = horizon + (h - horizon) * f
        pygame.draw.line(layer, (*col, int(25 + 80 * f)), (0, y), (w, y), 1)
    for i in range(16):                       # 地平線の光
        pygame.draw.line(layer, (*col, max(0, 60 - i * 4)), (0, horizon - i), (w, horizon - i), 1)


def draw_globe(layer, center, r, t, col, energy):
    """球のまわりを回る、立体の網"""
    cx, cy = center
    yaw, tilt = t * 0.45, 0.42
    ct, st = math.cos(tilt), math.sin(tilt)

    def proj(lat, lon):
        x = math.cos(lat) * math.cos(lon + yaw)
        z = math.cos(lat) * math.sin(lon + yaw)
        y = math.sin(lat)
        y2, z2 = y * ct - z * st, y * st + z * ct
        return (cx + x * r, cy - y2 * r), z2

    curves = []
    for i in range(8):
        lon = i * math.pi / 8
        curves.append([proj(-math.pi / 2 + math.pi * k / 24, lon) for k in range(25)])
        curves.append([proj(-math.pi / 2 + math.pi * k / 24, lon + math.pi) for k in range(25)])
    for lat in (-60, -30, 0, 30, 60):
        curves.append([proj(math.radians(lat), math.tau * k / 36) for k in range(37)])
    light = mix(col, (255, 255, 255), 0.35)
    for pts in curves:
        for (p1, z1), (p2, z2) in zip(pts, pts[1:]):
            depth = (z1 + z2) / 2
            a = int((25 + 95 * (depth + 1) / 2) * (0.6 + energy * 0.7))
            pygame.draw.line(layer, (*light, max(0, min(255, a))), p1, p2, 1)


def draw_spectrum(layer, center, r, t, col, state, level):
    """声に合わせて伸び縮みする光の棒"""
    cx, cy = center
    n = 72
    r0 = r * 2.32
    for i in range(n):
        a = i / n * math.tau - math.pi / 2
        v = 0.5 + 0.5 * math.sin(i * 0.9 + t * 7) * math.sin(i * 0.37 - t * 3.1)
        if state == "speaking":
            amp = 0.35 + 0.65 * v
        elif state == "listening":
            amp = 0.06 + level * 1.8 * v
        elif state == "thinking":
            amp = 0.2 + 0.18 * math.sin(t * 6 + i * 0.5)
        else:
            amp = 0.05 + 0.04 * v
        length = r * 0.36 * max(0.04, min(1.2, amp))
        c, s_ = math.cos(a), math.sin(a)
        pygame.draw.line(layer, (*mix(col, (255, 255, 255), 0.2), 150),
                         (cx + c * r0, cy + s_ * r0), (cx + c * (r0 + length), cy + s_ * (r0 + length)), 3)


def draw_hud_ring(layer, center, radius, t, col):
    """球のまわりの目盛り"""
    cx, cy = center
    r1 = radius * 2.05
    for i in range(72):
        a = i / 72 * math.tau + t * 0.08
        long = i % 6 == 0
        r0 = r1 - (14 if long else 6)
        pygame.draw.line(layer, (*col, 150 if long else 70),
                         (cx + math.cos(a) * r0, cy + math.sin(a) * r0),
                         (cx + math.cos(a) * r1, cy + math.sin(a) * r1), 2 if long else 1)
    r2 = radius * 2.22
    rect = pygame.Rect(0, 0, r2 * 2, r2 * 2)
    rect.center = center
    for i in range(3):
        a0 = -t * 0.25 + i * math.tau / 3
        pygame.draw.arc(layer, (*col, 110), rect, a0, a0 + 0.9, 2)
    a = t * 0.9                                # ぐるっと回る光の線 (レーダー)
    pygame.draw.line(layer, (*col, 60), center, (cx + math.cos(a) * r1, cy + math.sin(a) * r1), 1)


def panel(layer, rect, title, font, col, glow=0.0, titles=None):
    pygame.draw.rect(layer, (10, 24, 48, 170), rect, border_radius=8)
    pygame.draw.rect(layer, (*mix(col, (255, 255, 255), glow * 0.5), int(90 + 140 * glow)), rect, 1, border_radius=8)
    pygame.draw.line(layer, (*col, 200), (rect.x + 10, rect.y), (rect.x + 46, rect.y), 3)
    pygame.draw.line(layer, (*col, 140), (rect.right - 4, rect.bottom - 16), (rect.right - 4, rect.bottom - 4), 2)
    pygame.draw.line(layer, (*col, 140), (rect.right - 16, rect.bottom - 4), (rect.right - 4, rect.bottom - 4), 2)
    if title and titles is not None:
        titles.append((font.render(title, True, mix(col, (255, 255, 255), 0.3)), (rect.x + 12, rect.y + 8)))


BOOT_LINES = ["SYSTEM BOOT", "音声モジュール ........ OK", "頭脳 Claude .......... OK",
              "天気 / ニュース ....... OK"] + \
             [f"{a['name']} ........ ONLINE" for a in A[1:]] + ["ALL SYSTEMS ONLINE"]


def orb_layout(w, h, unit, grow):
    """球の場所と大きさ。一人なら真ん中に大きく、二人なら左右に並べる"""
    cy = int(h * 0.37)
    if not TWO:
        return [(w // 2, cy)], max(8, int(unit * 0.11 * (0.25 + 0.75 * grow)))
    d = w * 0.115
    r = min(unit * 0.075, d * 0.37)
    return [(int(w / 2 + d * (2 * i / (len(A) - 1) - 1)), cy) for i in range(len(A))], \
        max(8, int(r * (0.25 + 0.75 * grow)))


def run_window(shared, fullscreen, brain_label, voice_labels):
    pygame.init()
    pygame.display.set_caption(" & ".join(a["name"] for a in A))
    flags = pygame.RESIZABLE
    size = (1180, 760)
    screen = pygame.display.set_mode((0, 0) if fullscreen else size,
                                     pygame.FULLSCREEN if fullscreen else flags)
    clock = pygame.time.Clock()
    fonts = {}
    backdrop = None
    menu_rects = []
    orb_hits = []                    # 球の場所 (クリックで相手を選ぶ)
    hover = None
    ticker_img, ticker_text = None, None

    def font(px):
        px = int(px)
        if px not in fonts:
            fonts[px] = find_font(px)
        return fonts[px]

    def text(surf, s, px, color, pos, anchor="topleft"):
        img = font(px).render(s, True, color)
        r = img.get_rect(**{anchor: pos})
        ablit(surf, img, r)
        return r

    titles = []

    def flush_titles():
        for img, pos in titles:
            ablit(canvas, img, pos)
        titles.clear()

    mode = choose_blit_mode([font(px) for px in (13, 16, 23, 31)])
    print(f"  (画面: pygame {pygame.version.ver} / SDL {'.'.join(map(str, pygame.get_sdl_version()))} / "
          f"{screen.get_bitsize()} ビット / 透明度 {'あり' if screen.get_masks()[3] else 'なし'} / 重ね方 {mode})")
    orbs = [Orb(a.get("color") if TWO else None) for a in A]     # 重ね方を決めてから光を作る

    t0 = time.time()
    drew_error = False
    while not shared.quit:
        dt = clock.tick(40) / 1000.0       # 1 秒に 40 回描く (Mac が熱くならないように)
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                shared.quit = True
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    if shared.help:
                        shared.help = 0
                    elif shared.stop_talking():                # 話している途中なら、まず黙らせる
                        pass
                    elif fullscreen:
                        fullscreen = False
                        screen = pygame.display.set_mode(size, flags)
                    else:
                        shared.quit = True
                elif ev.key == pygame.K_h:
                    shared.help = (shared.help + 1) % (2 + plugin_pages())   # できること -> 拡張機能 -> 閉じる
                elif ev.key == pygame.K_f:
                    fullscreen = not fullscreen
                    screen = pygame.display.set_mode((0, 0) if fullscreen else size,
                                                     pygame.FULLSCREEN if fullscreen else flags)
                elif ev.key in (pygame.K_SPACE, pygame.K_RETURN):
                    shared.help = 0
                    if not shared.stop_talking():
                        shared.push = True
                elif ev.key == pygame.K_TAB and TWO:
                    shared.active = (shared.active + 1) % len(A)
                elif pygame.K_1 <= ev.key <= pygame.K_9 and ev.key - pygame.K_0 <= len(MENU):
                    shared.help = 0
                    shared.pick = ev.key - pygame.K_0
            elif ev.type == pygame.MOUSEMOTION:
                hover = next((i for i, r in enumerate(menu_rects) if r.collidepoint(ev.pos)), None)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if shared.help:
                    shared.help = 0
                    continue
                hit = next((i for i, r in enumerate(menu_rects) if r.collidepoint(ev.pos)), None)
                if hit is not None:
                    shared.pick = hit + 1
                else:
                    near = [(math.dist(ev.pos, c), k) for k, (c, rr) in enumerate(orb_hits)
                            if math.dist(ev.pos, c) < rr * 2.3]
                    if shared.stop_talking():                 # 話している途中なら黙らせる
                        pass
                    else:
                        if near:
                            shared.active = min(near)[1]      # クリックした球の人が聞く
                        shared.push = True
            elif ev.type == pygame.VIDEORESIZE and not fullscreen:
                size = (max(960, ev.w), max(640, ev.h))
                screen = pygame.display.set_mode(size, flags)

        w, h = screen.get_size()
        if backdrop is None or backdrop.get_size() != (w, h):
            backdrop, hex_centers = make_backdrop((w, h))
            canvas = pygame.Surface((w, h), 0, 24)      # ここに全部描いてから、最後に画面へ写す
            layer = pygame.Surface((w, h), pygame.SRCALPHA)
        unit = min(w, h)
        t = time.time() - t0
        boot = min(1.0, t / 2.6)                       # 起動の演出 (0 から 1)
        grow = 1 - (1 - boot) ** 3
        speaking = shared.speaking
        state = "speaking" if speaking else shared.state
        if state == "idle" and (shared.push or shared.pick):
            state = "listening"
        focus = shared.speaker if speaking else shared.active          # 今、主役の人
        focus = max(0, min(len(A) - 1, focus))
        col = mix(STATES[state][0], CYAN, 0.55)
        centers, radius = orb_layout(w, h, unit, grow)
        center = centers[focus]
        orb_hits = [(c, radius) for c in centers]
        small = max(12, unit // 58)

        def orb_state(k):
            if k == focus:
                return state
            return "starting" if state == "starting" else "idle"

        def orb_col(k):
            return mix(orbs[k].target(orb_state(k)), CYAN, 0.22 if TWO else 0.55)

        canvas.blit(backdrop, (0, 0))
        layer.fill((0, 0, 0, 0))
        draw_hex_pulses(layer, hex_centers, t, CYAN)
        draw_floor(layer, w, h, t, (40, 120, 220))
        if boot > 0.25:
            for k, c in enumerate(centers):
                r_k = radius * orbs[k].scale
                draw_hud_ring(layer, c, r_k, t + k * 1.7, orb_col(k) if k == focus else mix(orb_col(k), (0, 0, 0), 0.4))
            draw_spectrum(layer, center, radius * orbs[focus].scale, t, orb_col(focus), state, shared.level)
        y = (t * 0.16 % 1.0) * h                                   # 上から下へ走る光の線
        for i in range(10):
            pygame.draw.line(layer, (120, 200, 255, max(0, 26 - i * 3)), (0, y - i * 2), (w, y - i * 2), 1)
        ablit(canvas, layer, (0, 0))

        try:
            layer.fill((0, 0, 0, 0))
            for k, c in enumerate(centers):
                o = orbs[k]
                o.scale += ((1.0 if k == focus or not TWO else 0.8) - o.scale) * min(1.0, dt * 5)
                o.draw(canvas, c, radius * o.scale, orb_state(k), shared.level if k == focus else 0.0,
                       t + k * 2.3, dt, dim=0.0 if k == focus or not TWO else 0.6)
                draw_globe(layer, c, radius * o.scale * 1.18, t + k * 3.1, orb_col(k), o.energy)
            ablit(canvas, layer, (0, 0))
        except Exception as e:                 # 絵がうまく描けなくても、ジャービスは止めない
            if not drew_error:
                print(f"  (球の描画でエラー: {e!r})")
                drew_error = True

        if TWO and boot > 0.6:                          # 球の下に名前
            for k, c in enumerate(centers):
                on = k == focus
                name_col = mix(A[k]["color"], (255, 255, 255), 0.55 if on else 0.15)
                if not on:
                    name_col = mix(name_col, (0, 0, 0), 0.35)
                text(canvas, ("▶ " if on else "") + A[k]["name"], max(15, unit // 40) + (2 if on else 0),
                     name_col, (c[0], c[1] + int(radius * 2.45)), "midtop")

        # ---- 左: 時計、天気、システム (起動のとき左から滑りこむ)
        layer.fill((0, 0, 0, 0))
        pw = int(w * 0.22)
        x0, y0 = 26 - int((1 - grow) * (pw + 40)), 26
        now = datetime.datetime.now()
        r = pygame.Rect(x0, y0, pw, int(h * 0.19))
        panel(layer, r, "TIME", font(small), CYAN, titles=titles)
        r2 = pygame.Rect(x0, r.bottom + 14, pw, int(h * 0.17))
        panel(layer, r2, "WEATHER", font(small), CYAN, titles=titles)
        r3 = pygame.Rect(x0, r2.bottom + 14, pw, int(h * 0.16))
        panel(layer, r3, "SYSTEM", font(small), CYAN, titles=titles)

        # ---- 右: できること (起動のとき右から滑りこむ)
        mw = int(w * 0.24)
        mx = w - mw - 26 + int((1 - grow) * (mw + 40))
        head = pygame.Rect(mx, 26, mw, 34)
        panel(layer, head, None, font(small), CYAN)
        bottom = int(h * 0.66)
        ih = max(34, (bottom - head.bottom - 10) // len(MENU) - 6)
        menu_rects = []
        for i in range(len(MENU)):
            rr = pygame.Rect(mx, head.bottom + 8 + i * (ih + 6), mw, ih)
            menu_rects.append(rr)
            panel(layer, rr, None, font(small), CYAN, 1.0 if hover == i else 0.0)
        ablit(canvas, layer, (0, 0))
        flush_titles()

        big = text(canvas, now.strftime("%H:%M"), max(30, unit // 13), (225, 240, 255), (r.x + 14, r.y + 26))
        text(canvas, now.strftime(":%S"), max(16, unit // 30), (110, 170, 220), (big.right + 4, big.y + 6))
        text(canvas, f"{now.year}年{now.month}月{now.day}日 {'月火水木金土日'[now.weekday()]}曜日",
             small + 1, (140, 180, 220), (r.x + 14, big.bottom + 8))
        yy = r2.y + 30
        for line in (shared.weather or "天気を取得しています").split("\n"):
            for part in wrap(font(small + 1), line, pw - 28, 3):
                text(canvas, part, small + 1, (190, 215, 240), (r2.x + 14, yy))
                yy += font(small + 1).get_linesize()
        yy = r3.y + 30
        rows = [("頭脳", f"{brain_label}   拡張 {len(J.PLUGINS)}個")] + \
            ([(a["name"], v) for a, v in zip(A, voice_labels)] if TWO else [("声", voice_labels[0])])
        for k, v in rows:
            text(canvas, f"{k}  {v}", small, (150, 185, 220), (r3.x + 14, yy))
            yy += font(small).get_linesize() + 2
        text(canvas, "マイク", small, (150, 185, 220), (r3.x + 14, yy + 2))
        bar = pygame.Rect(r3.x + 70, yy + 6, pw - 90, 8)
        pygame.draw.rect(canvas, (20, 45, 80), bar, border_radius=4)
        fill = bar.copy()
        fill.width = int(bar.width * min(1.0, shared.level * 1.5))
        if fill.width > 0:
            pygame.draw.rect(canvas, mix(CYAN, (255, 255, 255), shared.level), fill, border_radius=4)

        text(canvas, "できること   番号を言うか数字キー", small, (170, 215, 255), (head.x + 14, head.centery), "midleft")
        bs = min(36, ih - 10)
        for i, (title, sub, _) in enumerate(MENU):
            rr = menu_rects[i]
            box = pygame.Rect(rr.x + 10, rr.y + (rr.height - bs) // 2, bs, bs)
            pygame.draw.rect(canvas, (14, 40, 76), box, border_radius=6)
            pygame.draw.rect(canvas, mix(CYAN, (255, 255, 255), 0.4 if hover == i else 0.0), box, 2, border_radius=6)
            text(canvas, str(i + 1), max(15, bs // 2 + 2), (230, 245, 255), box.center, "center")
            text(canvas, title, max(14, unit // 50), (230, 240, 255), (box.right + 10, rr.y + rr.height * 0.12))
            text(canvas, sub, max(11, small - 1), (120, 160, 200), (box.right + 10, rr.y + rr.height * 0.56))

        # ---- 真ん中の下: 状態と字幕 (起動中は起動の記録)
        tw = w - 2 * (max(pw, mw) + 60)
        fs = font(max(15, unit // 40))
        lh = fs.get_linesize()
        y = int(h * 0.37 + unit * 0.11 * 2.85)
        if t < 3.4:
            for k, line in enumerate(BOOT_LINES):
                shown = int((t - 0.5 * k) * 40)
                if shown > 0:
                    text(canvas, line[:shown], max(14, unit // 46), (120, 210, 255) if k < len(BOOT_LINES) - 1 else (180, 255, 220),
                         (w // 2, y + k * (lh - 2)), "midtop")
        else:
            label = STATES[state][1]
            if state == "listening" and shared.follow_until > time.time():
                label = "聞いています (続けてどうぞ)"
            text(canvas, label, max(16, unit // 34), mix(STATES[state][0], (255, 255, 255), 0.55), (w // 2, y), "center")
            y += int(lh * 1.1)
            if shared.you:
                for line in wrap(fs, "あなた: " + shared.you, tw, 2):
                    text(canvas, line, max(15, unit // 40), (150, 170, 200), (w // 2, y), "midtop")
                    y += lh
                y += lh // 3
            if shared.reply:
                room = max(1, (h - 70 - y) // lh)
                k = max(0, min(len(A) - 1, shared.reply_who))
                said = f"{A[k]['name']}: {shared.reply}" if TWO else shared.reply
                rc = mix(A[k]["color"], (255, 255, 255), 0.72) if TWO else (240, 245, 255)
                for line in wrap(fs, said, tw, min(6, room)):
                    text(canvas, line, max(15, unit // 40), rc, (w // 2, y), "midtop")
                    y += lh
            if shared.notice:
                text(canvas, shared.notice, max(15, unit // 40), (255, 130, 140),
                     (w // 2, min(y + lh // 2, h - 90)), "midtop")

        # ---- ニュースが流れる帯
        band = pygame.Rect(0, h - 56, w, 24)
        layer.fill((0, 0, 0, 0))
        pygame.draw.rect(layer, (8, 22, 46, 190), band)
        pygame.draw.line(layer, (*CYAN, 90), band.topleft, band.topright, 1)
        pygame.draw.line(layer, (*CYAN, 90), band.bottomleft, band.bottomright, 1)
        ablit(canvas, layer, (0, 0))
        if shared.ticker != ticker_text:
            ticker_text = shared.ticker
            ticker_img = font(small).render(ticker_text, True, (170, 205, 240)) if ticker_text else None
        if ticker_img:
            span = ticker_img.get_width() + w
            x = w - int(t * 70) % span
            canvas.set_clip(pygame.Rect(70, band.y, w - 70, band.height))
            ablit(canvas, ticker_img, ticker_img.get_rect(midleft=(x, band.centery)))
            canvas.set_clip(None)
        pygame.draw.rect(canvas, (20, 70, 120), (8, band.y + 3, 54, band.height - 6), border_radius=4)
        text(canvas, "NEWS", small, (220, 240, 255), (35, band.centery), "center")

        if TWO:
            hint = ("「" + "」「".join(a["name"] for a in A) + "」と呼ぶ / 球をクリック / パンパン / スペースで話す"
                    "     Tab 相手   H 一覧   F 全画面   ESC 終了")
        else:
            hint = f"「{J.NAME}」と呼ぶ / 手をパンパン / クリックかスペースで話す     H できること一覧   F 全画面   ESC 終了"
        text(canvas, hint, max(12, unit // 60), (90, 120, 160), (w // 2, h - 10), "midbottom")

        # ---- H キー: できること一覧
        if shared.help:
            dim = pygame.Surface((w, h), pygame.SRCALPHA)
            dim.fill((2, 6, 16, 225))
            ablit(canvas, dim, (0, 0))
            if shared.help >= 2:
                page = min(shared.help - 2, plugin_pages() - 1)
                cards_all = [(p.NAME, p.HELP[:5]) for p in J.PLUGINS] + [PLUGIN_HOWTO]
                pages = cards_all[page * 12:(page + 1) * 12]
                n_pages = plugin_pages()
                head = f"拡張機能 ({len(J.PLUGINS)}個)" + (f"   {page + 1} / {n_pages}" if n_pages > 1 else "")
                text(canvas, head, max(22, unit // 26), (220, 240, 255), (w // 2, 30), "midtop")
                nxt = "H で次のページ" if page + 1 < n_pages else "H で閉じる"
                text(canvas, f"plugins フォルダに入れるだけで増えます。{nxt} / ESC で閉じる", small + 1,
                     (120, 170, 220), (w // 2, 30 + unit // 20), "midtop")
            else:
                pages = HELP
                text(canvas, "できること一覧", max(22, unit // 26), (220, 240, 255), (w // 2, 30), "midtop")
                text(canvas, "こう話しかけてください。H でもう一度押すと拡張機能 / ESC で閉じる", small + 1,
                     (120, 170, 220), (w // 2, 30 + unit // 20), "midtop")
            cols, rows = 4, 3
            gx, gy, gap = 40, 30 + unit // 20 + 40, 14
            cw = (w - 2 * gx - gap * (cols - 1)) // cols
            ch = (h - gy - 30 - gap * (rows - 1)) // rows
            layer.fill((0, 0, 0, 0))
            cards = []
            for i in range(len(pages)):
                cr = pygame.Rect(gx + (i % cols) * (cw + gap), gy + (i // cols) * (ch + gap), cw, ch)
                cards.append(cr)
                panel(layer, cr, None, font(small), CYAN)
            ablit(canvas, layer, (0, 0))
            hs = max(16, unit // 36)
            es = max(13, unit // 46)
            for cr, (title, examples) in zip(cards, pages):
                text(canvas, title, hs, (120, 220, 255), (cr.x + 14, cr.y + 10))
                yy = cr.y + 16 + font(hs).get_linesize()
                for ex in examples:
                    if ex:
                        for part in wrap(font(es), ex, cw - 28, 2):
                            text(canvas, part, es, (220, 232, 250), (cr.x + 14, yy))
                            yy += font(es).get_linesize()
                    yy += 6

        # Mac の画面は透明度も持っているので、写したあと全部を「不透明」にそろえる
        screen.blit(canvas, (0, 0))
        screen.fill((0, 0, 0, 255), special_flags=pygame.BLEND_RGBA_MAX)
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
    shared.voice = voice
    hands = J.Hands(voice)

    problem = None
    ears = None
    brains = []
    try:
        ears = J.Ears()
    except Exception as e:
        problem = f"マイクが使えません ({e})"
    for k, a in enumerate(A):                     # 一人に一つずつ頭脳を用意する
        partner = "」と「".join(b["name"] for b in A if b is not a) or None
        system = J.make_system(a["name"], a.get("style", ""), partner, code=args.brain != "api")
        if args.brain == "api":
            import anthropic
            brains.append(J.Brain(anthropic.Anthropic(), hands, system=system))
        else:
            try:
                brains.append(J.CodeBrain(hands, system=system))
            except J.BrainError:
                problem = "Claude Code が入っていません。README の手順で入れて、claude でログインしてください"
                break
    brain_label = "Claude API" if args.brain == "api" else "Claude (Pro)"
    voice_labels = [voice.voice_name(a) for a in A]
    print(f"[{' & '.join(a['name'] for a in A)}] 頭脳: {brain_label} / 声: {' / '.join(voice_labels)}")

    if getattr(voice, "missing", None):
        shared.notice = f"{'、'.join(voice.missing)}の声がありません。Mac の設定で Otoya を入れてください (README)"
    J.start_prefetch()
    J.load_plugins()                     # 拡張機能 (plugins フォルダ)
    threading.Thread(target=weather_loop, args=(shared,), daemon=True).start()
    if problem:
        print(problem)
        shared.state = "error"
        shared.notice = problem
    else:
        threading.Thread(target=worker, args=(shared, ears, brains, voice, hands, args.brain), daemon=True).start()
        threading.Thread(target=barge_in_loop, args=(shared, ears), daemon=True).start()

    try:
        run_window(shared, args.fullscreen, brain_label, voice_labels)
    except KeyboardInterrupt:
        pass
    shared.quit = True
    for b in brains:
        J.brain_stop(b)                  # 起動したままの Claude Code も止める
    os._exit(0)     # マイクや Claude Code の待ち時間に引っかからず、すぐ閉じる


if __name__ == "__main__":
    main()
