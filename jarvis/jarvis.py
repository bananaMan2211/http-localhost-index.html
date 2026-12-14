#!/usr/bin/env python3
"""
jarvis.py
声で話しかけると、声で答えて、Mac の作業もしてくれる自分専用の AI アシスタント。

  python3 jarvis.py            Enter を押してから話す (文字を打って Enter でも OK)
  python3 jarvis.py --wake     ずっと聞いていて、「ジャービス」と呼ばれたときだけ動く
  python3 jarvis.py --text     マイクを使わず、文字だけでやりとりする

頭脳は Claude (Claude API)。最初に一度だけ、ターミナルで次のどちらかを済ませておく:
  ant auth login                     (ブラウザでログイン)
  export ANTHROPIC_API_KEY=sk-...    (API キーを使う場合)

声:
  - VOICEVOX アプリを開いていれば、その声 (四国めたん) で話す
  - 開いていなければ、Mac に入っている声 (Kyoko) で話す

できること (言い方の例):
  「今何時？」「明日の天気は？」「今日のニュースを3つ教えて」
  「YouTube 開いて」「Spotify を起動して」「音量を30にして」
  「3分たったら教えて」「ショートカットの『電気を消す』を実行して」
  「おはよう」 -> 日付、天気、ニュースをまとめて読み上げる
  「リセット」 -> 会話を忘れる      「終了」「おやすみ」 -> 終わる
"""

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

import anthropic

# ------------------------------------------------------------------
# 設定
# ------------------------------------------------------------------
NAME = "ジャービス"
WAKE_WORDS = ("ジャービス", "じゃーびす", "ジャービズ", "jarvis", "Jarvis")
HOME_CITY = "東京"                 # 天気などを調べるときの場所
MODEL = "claude-opus-5-5"
EFFORT = "low"                     # 会話は速さ優先。じっくり考えさせたいときは "medium" や "high"
VOICEVOX_URL = "http://127.0.0.1:50021"
VOICEVOX_SPEAKER = 2               # 2 = 四国めたん (ノーマル)。VOICEVOX アプリの話者番号
SAY_VOICE = "Kyoko"                # VOICEVOX がないときの Mac の声
SAMPLE_RATE = 16000
ALLOWED_SHORTCUTS = []             # ここに書いたショートカット名は確認なしで実行する
MAX_MESSAGES = 60                  # 会話がこれより長くなったら、新しい会話にする
QUIT_WORDS = ("終了", "おやすみ", "バイバイ", "さようなら", "exit", "quit")
RESET_WORDS = ("リセット", "忘れて")
IS_MAC = platform.system() == "Darwin"

SYSTEM = f"""あなたは「{NAME}」という名前の、持ち主専用の AI アシスタントです。
答えはすべて音声で読み上げられます。そのため次を守ってください。
- 日本語の話し言葉で、ふだんは1〜3文に短くまとめる
- 箇条書き、マークダウン記号、URL、絵文字、括弧書きは使わない
- 数字や時刻は読み上げやすい形で言う (例: 14時30分)

道具を使って、持ち主の Mac で作業できます。
- 時刻や日付は get_datetime で確かめる
- 天気、ニュース、調べものは web_search を使う。場所の指定がなければ{HOME_CITY}
- サイトを開く、アプリを起動する、音量を変える、タイマー、Mac のショートカットの実行ができる
- 家電は、持ち主が作った Mac のショートカット (Apple のホームや SwitchBot) を run_shortcut で動かす
- できないことは、できないと短く伝える。道具でできることは、やってから結果を一言で伝える

「おはよう」と言われたら、日付と曜日、{HOME_CITY}の今日の天気、主なニュースを3つ、全部で6文以内で伝えてください。
お金の支払い、メッセージやメールの送信、ファイルの削除は、道具にないのでしません。"""

TOOLS = [
    {
        "name": "get_datetime",
        "description": "今の日付、曜日、時刻を返す。",
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    },
    {
        "name": "open_url",
        "description": "Mac のブラウザで Web ページを開く。YouTube や地図の検索結果を開くときにも使う。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http または https で始まる URL"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "open_app",
        "description": "Mac のアプリを起動する。名前は Mac の英語名 (例: Safari, Spotify, Calendar, Notes, Music)。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "アプリの名前"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_volume",
        "description": "Mac の音量を 0 から 100 で設定する。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"level": {"type": "integer", "description": "0 から 100"}},
            "required": ["level"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_timer",
        "description": "指定した秒数がたったら、音を鳴らして声で知らせる。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "seconds": {"type": "integer", "description": "何秒後か"},
                "label": {"type": "string", "description": "知らせるときに言う内容 (例: カップ麺ができました)"},
            },
            "required": ["seconds", "label"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_shortcut",
        "description": "Mac の「ショートカット」アプリにあるショートカットを名前で実行する。"
                       "家電の操作 (照明、エアコンなど) は持ち主が作ったショートカットで行う。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "ショートカットの名前 (持ち主が言ったとおり)"},
                "input": {"type": "string", "description": "ショートカットに渡す文字。なければ空文字"},
            },
            "required": ["name", "input"],
            "additionalProperties": False,
        },
    },
    {
        "type": "web_search_20260318",
        "name": "web_search",
        "max_uses": 3,
        "user_location": {"type": "approximate", "country": "JP", "timezone": "Asia/Tokyo"},
    },
]


# ------------------------------------------------------------------
# 声で話す
# ------------------------------------------------------------------
class Voice:
    def __init__(self, mode="auto"):
        self.lock = threading.Lock()
        self.engine = "print"
        if mode in ("auto", "voicevox") and self._voicevox_ok():
            self.engine = "voicevox"
        elif mode in ("auto", "say") and IS_MAC and shutil.which("say"):
            self.engine = "say"
            self.say_args = ["say"]
            try:
                voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
                if SAY_VOICE in voices:
                    self.say_args = ["say", "-v", SAY_VOICE]
            except Exception:
                pass

    @staticmethod
    def _voicevox_ok():
        try:
            urllib.request.urlopen(VOICEVOX_URL + "/version", timeout=0.6).read()
            return True
        except Exception:
            return False

    def say(self, text):
        print(f"\033[36m{NAME}:\033[0m {text}", flush=True)
        text = clean_for_speech(text)
        if not text:
            return
        with self.lock:
            try:
                if self.engine == "voicevox":
                    self._voicevox(text)
                elif self.engine == "say":
                    subprocess.run(self.say_args + [text], check=False)
            except Exception as e:
                print(f"  (読み上げに失敗: {e})")

    def _voicevox(self, text):
        q = urllib.parse.urlencode({"text": text, "speaker": VOICEVOX_SPEAKER})
        req = urllib.request.Request(f"{VOICEVOX_URL}/audio_query?{q}", data=b"", method="POST")
        query = urllib.request.urlopen(req, timeout=30).read()
        req = urllib.request.Request(f"{VOICEVOX_URL}/synthesis?speaker={VOICEVOX_SPEAKER}", data=query,
                                     headers={"Content-Type": "application/json"}, method="POST")
        wav = urllib.request.urlopen(req, timeout=60).read()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
            path = f.name
        try:
            play_sound(path, wait=True)
        finally:
            os.remove(path)


def clean_for_speech(text):
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*#`_>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def play_sound(path, wait=False):
    if IS_MAC and shutil.which("afplay") and os.path.exists(path):
        p = subprocess.Popen(["afplay", path])
        if wait:
            p.wait()


def chime(name="Tink"):
    play_sound(f"/System/Library/Sounds/{name}.aiff")


# ------------------------------------------------------------------
# 耳 (マイク -> 文字)
# ------------------------------------------------------------------
class Ears:
    def __init__(self):
        import numpy as np
        import sounddevice as sd
        import speech_recognition as sr
        self.np, self.sd, self.sr = np, sd, sr
        self.rec = sr.Recognizer()
        self.threshold = None

    def calibrate(self):
        """まわりの静かさを測って、声の始まりを見分ける基準にする"""
        noise = self.sd.rec(int(SAMPLE_RATE * 0.6), samplerate=SAMPLE_RATE, channels=1, dtype="int16")
        self.sd.wait()
        level = float(self.np.sqrt(self.np.mean(noise.astype(self.np.float32) ** 2)))
        self.threshold = max(350.0, level * 3.0)

    def record(self, wait_for_speech=8.0, max_len=15.0, tail=0.9):
        """話し始めを待って録音し、黙ったら止める。何も話さなければ None"""
        np = self.np
        if self.threshold is None:
            self.calibrate()
        block = int(SAMPLE_RATE * 0.03)
        chunks, started, quiet, waited = [], False, 0.0, 0.0
        with self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=block) as stream:
            while True:
                data, _ = stream.read(block)
                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                if not started:
                    chunks = (chunks + [data])[-10:]          # 話し始めの直前も少し残す
                    waited += 0.03
                    if rms > self.threshold:
                        started = True
                    elif wait_for_speech and waited > wait_for_speech:
                        return None
                    continue
                chunks.append(data)
                quiet = quiet + 0.03 if rms < self.threshold * 0.7 else 0.0
                if quiet > tail or len(chunks) * 0.03 > max_len:
                    break
        return np.concatenate(chunks).tobytes()

    def transcribe(self, raw):
        try:
            return self.rec.recognize_google(self.sr.AudioData(raw, SAMPLE_RATE, 2), language="ja-JP")
        except self.sr.UnknownValueError:
            return ""
        except self.sr.RequestError as e:
            print(f"  (音声認識につながりません: {e})")
            return ""


# ------------------------------------------------------------------
# 手 (道具を Mac で実行する)
# ------------------------------------------------------------------
class Hands:
    def __init__(self, voice):
        self.voice = voice

    def run(self, name, args):
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            return f"{name} という道具はありません", True
        if name != "get_datetime" and not IS_MAC:
            return "この道具は Mac でだけ動きます", True
        try:
            return fn(**args), False
        except Exception as e:
            return f"失敗しました: {e}", True

    def t_get_datetime(self):
        now = datetime.datetime.now()
        week = "月火水木金土日"[now.weekday()]
        return now.strftime(f"%Y年%m月%d日 {week}曜日 %H時%M分")

    def t_open_url(self, url):
        if not re.match(r"^https?://", url):
            raise ValueError("http か https で始まる URL だけ開けます")
        subprocess.run(["open", url], check=True)
        return "開きました"

    def t_open_app(self, name):
        r = subprocess.run(["open", "-a", name], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{name} が見つかりません")
        return f"{name} を起動しました"

    def t_set_volume(self, level):
        level = max(0, min(100, int(level)))
        subprocess.run(["osascript", "-e", f"set volume output volume {level}"], check=True)
        return f"音量を {level} にしました"

    def t_set_timer(self, seconds, label):
        seconds = max(1, int(seconds))

        def ring():
            chime("Glass")
            self.voice.say(label or "時間です")

        t = threading.Timer(seconds, ring)
        t.daemon = True
        t.start()
        return f"{seconds} 秒後に知らせます"

    def t_run_shortcut(self, name, input=""):
        if name not in ALLOWED_SHORTCUTS:
            ok = input_line(f"  ショートカット「{name}」を実行していい？ [y/N] ").strip().lower()
            if ok not in ("y", "yes", "はい"):
                return "持ち主が実行を止めました"
        cmd = ["shortcuts", "run", name]
        tmp_in = None
        if input:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
                f.write(input)
                tmp_in = f.name
            cmd += ["-i", tmp_in]
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            tmp_out = f.name
        cmd += ["-o", tmp_out]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip() or f"ショートカット「{name}」が見つかりません")
            out = open(tmp_out, encoding="utf-8", errors="ignore").read().strip()
            return f"実行しました。{out[:500]}" if out else "実行しました"
        finally:
            for p in (tmp_in, tmp_out):
                if p and os.path.exists(p):
                    os.remove(p)


def input_line(prompt):
    try:
        return input(prompt)
    except EOFError:
        return ""


# ------------------------------------------------------------------
# 頭脳 (Claude)
# ------------------------------------------------------------------
class Brain:
    def __init__(self, client, hands):
        self.client = client
        self.hands = hands
        self.messages = []

    def reset(self):
        self.messages = []

    def ask(self, text):
        if len(self.messages) > MAX_MESSAGES:
            self.reset()                                   # 長くなったら新しい会話に
        mark = len(self.messages)
        self.messages.append({"role": "user", "content": text})
        try:
            for _ in range(10):
                resp = self.client.beta.messages.create(
                    model=MODEL,
                    max_tokens=16000,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",                   # 断られたときは別のモデルで答え直す
                    system=SYSTEM,
                    tools=TOOLS,
                    output_config={"effort": EFFORT},
                    cache_control={"type": "ephemeral"},   # 毎回同じ前半部分を安く読ませる
                    messages=self.messages,
                )
                if resp.stop_reason == "refusal":
                    del self.messages[mark:]
                    return "ごめんなさい、それにはお答えできません。"
                self.messages.append({"role": "assistant", "content": resp.content})
                if resp.stop_reason == "pause_turn":       # 検索が長引いたときは続きを頼む
                    continue
                uses = [b for b in resp.content if b.type == "tool_use"]
                if resp.stop_reason == "tool_use" and uses:
                    results = []
                    for u in uses:
                        print(f"  \033[90m[{u.name}] {json.dumps(u.input, ensure_ascii=False)}\033[0m")
                        out, err = self.hands.run(u.name, dict(u.input))
                        results.append({"type": "tool_result", "tool_use_id": u.id,
                                        "content": out, "is_error": err})
                    self.messages.append({"role": "user", "content": results})
                    continue
                return "".join(b.text for b in resp.content if b.type == "text").strip() or "はい。"
            return "少し手間取っています。もう一度お願いします。"
        except Exception:
            del self.messages[mark:]                       # 失敗した回の会話は残さない
            raise


# ------------------------------------------------------------------
# メイン
# ------------------------------------------------------------------
def strip_wake(text):
    for w in WAKE_WORDS:
        i = text.find(w)
        if i >= 0:
            return text[i + len(w):].lstrip(" 、,。!！?？")
    return None


def main():
    ap = argparse.ArgumentParser(description="声で話せる自分専用 AI アシスタント")
    ap.add_argument("--wake", action="store_true", help="ずっと聞いていて「ジャービス」と呼ばれたら動く")
    ap.add_argument("--text", action="store_true", help="マイクを使わず文字だけでやりとりする")
    ap.add_argument("--voice", choices=["auto", "voicevox", "say", "none"], default="auto",
                    help="話す声 (auto = VOICEVOX があればそれ、なければ Mac の声)")
    args = ap.parse_args()

    voice = Voice(args.voice if args.voice != "none" else "print")
    ears = None
    if not args.text:
        try:
            ears = Ears()
        except Exception as e:
            print(f"マイクが使えないので文字だけで動きます ({e})")
    brain = Brain(anthropic.Anthropic(), Hands(voice))

    voice_name = {"voicevox": "VOICEVOX", "say": "Mac の声", "print": "なし (文字だけ)"}[voice.engine]
    print(f"[{NAME}] 声: {voice_name} / 耳: {'マイク' if ears else '文字'} / 頭脳: {MODEL}")
    if ears and args.wake:
        print(f"  「{NAME}、今何時？」のように呼びかけてください。Ctrl+C で終了")
    elif ears:
        print("  Enter を押してから話してください (文字を打って Enter でも OK)。Ctrl+C で終了")
    voice.say(f"{NAME}、起動しました。")

    while True:
        try:
            if ears and args.wake:
                raw = ears.record(wait_for_speech=0)
                heard = ears.transcribe(raw) if raw else ""
                text = strip_wake(heard) if heard else None
                if text is None:
                    continue                               # 呼ばれていないので聞き流す
                if not text:
                    chime()
                    raw = ears.record()
                    text = ears.transcribe(raw) if raw else ""
            else:
                typed = input_line("\n\033[33mあなた >\033[0m ").strip()
                if typed or not ears:
                    text = typed
                else:
                    chime()
                    print("  (聞いています)", flush=True)
                    raw = ears.record()
                    text = ears.transcribe(raw) if raw else ""
            if not text:
                if ears and not args.wake:
                    print("  (聞き取れませんでした)")
                continue
            print(f"\033[33mあなた:\033[0m {text}")

            if any(w in text for w in QUIT_WORDS):
                voice.say("おやすみなさい。")
                break
            if any(w == text.strip("。 ") or text.startswith(w) for w in RESET_WORDS):
                brain.reset()
                voice.say("会話を忘れました。")
                continue

            voice.say(brain.ask(text))
        except KeyboardInterrupt:
            print()
            break
        except anthropic.AuthenticationError:
            print("\nClaude にログインできていません。ターミナルで次のどちらかをしてから、もう一度起動してください。")
            print("  ant auth login")
            print("  export ANTHROPIC_API_KEY=sk-ant-...   (Claude Console で作った API キー)")
            break
        except anthropic.RateLimitError:
            voice.say("少し混み合っています。少し待ってからもう一度お願いします。")
        except anthropic.APIStatusError as e:
            print(f"  (Claude API のエラー {e.status_code}: {e.message})")
            voice.say("うまく答えられませんでした。")
        except anthropic.APIConnectionError:
            voice.say("インターネットにつながりません。")


if __name__ == "__main__":
    main()
