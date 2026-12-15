#!/usr/bin/env python3
"""
jarvis.py
声で話しかけると、声で答えて、Mac の作業もしてくれる自分専用の AI アシスタント。

  python3 jarvis.py            Enter を押してから話す (文字を打って Enter でも OK)
  python3 jarvis.py --wake     ずっと聞いていて、「ジャービス」と呼ばれたときだけ動く
  python3 jarvis.py --text     マイクを使わず、文字だけでやりとりする

頭脳は Claude。ふつうは Claude Code を使うので、Claude の Pro プランだけで動く (API キー不要)。
  最初に一度だけ、ターミナルで Claude Code を入れて、claude と打ってログインしておく。
  python3 jarvis.py --brain api   にすると、Claude API (API キー、使った分だけ料金) で動く。

声:
  - VOICEVOX アプリを開いていれば、その声 (四国めたん) で話す
  - 開いていなければ、Mac に入っている声で話す (ジャービスは男の声、アイリスは女の声)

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
import queue
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# ------------------------------------------------------------------
# 設定
# ------------------------------------------------------------------
NAME = "ジャービス"
WAKE_WORDS = ("ジャービス", "じゃーびす", "ジャービズ", "jarvis", "Jarvis")
HOME_CITY = "東京"                 # 天気などを調べるときの場所
HOME_LAT, HOME_LON = 35.6895, 139.6917   # その場所の緯度と経度 (天気予報に使う)
JMA_AREA = "130000"                # 気象庁の地域番号 (予備に使う)。東京 130000、大阪 270000、愛知 230000、福岡 400000
MODEL = "claude-opus-5-5"
EFFORT = "low"                     # 会話は速さ優先。じっくり考えさせたいときは "medium" や "high"
VOICEVOX_URL = "http://127.0.0.1:50021"
VOICEVOX_SPEAKER = 13              # 13 = 青山龍星 (ノーマル、落ち着いた男の声)。VOICEVOX アプリの話者番号
SAY_VOICE = "Otoya"                # VOICEVOX がないときの Mac の声 (男の声)
SAMPLE_RATE = 16000
ALLOWED_SHORTCUTS = []             # ここに書いたショートカット名は確認なしで実行する
MAX_MESSAGES = 60                  # 会話がこれより長くなったら、新しい会話にする
QUIT_WORDS = ("終了", "おやすみ", "バイバイ", "さようなら", "exit", "quit")
RESET_WORDS = ("リセット", "忘れて")
IS_MAC = platform.system() == "Darwin"
WORK_DIR = os.path.join(os.path.expanduser("~"), ".jarvis")   # Claude Code の会話の置き場所
MEMO_FILE = os.path.join(os.path.expanduser("~"), "Desktop", "ジャービスのメモ.txt")
CODE_MODEL = None                  # Claude Code のモデル。None はいつもの。"sonnet" にすると少し速い

# アシスタントたち (ウィンドウ版では二人並ぶ)。名前、呼び名、性格、声、色は自由に書きかえてよい。
# 一人でいいときは、二人目の { } を消す。
#   voicevox: VOICEVOX の話者番号 (2 四国めたん、3 ずんだもん、8 春日部つむぎ、13 青山龍星 など)
#   voicevox_name: VOICEVOX の話者の名前 (番号がバージョンで変わっても、名前で探す)
#   say: VOICEVOX がないときに使う Mac の声 (前から順に、Mac に入っているものを使う)
#   speed: 話す速さ (1.0 がふつう)
ASSISTANTS = [
    {"name": NAME, "wake": WAKE_WORDS, "color": (40, 120, 255),
     "style": "落ち着いていて丁寧な、男性の執事のような話し方をする。一人称は「私」。",
     "voicevox": VOICEVOX_SPEAKER, "voicevox_name": "青山龍星", "speed": 1.05,
     "say": [SAY_VOICE, "Hattori", "Reed", "Eddy", "Rocko", "Grandpa"]},
    {"name": "アイリス", "wake": ("アイリス", "あいりす", "アイリズ", "iris", "Iris"), "color": (255, 90, 190),
     "style": "明るく元気な女の子で、親しみやすい話し方をする。ときどき軽い冗談も言う。一人称は「私」。",
     "voicevox": 8, "voicevox_name": "春日部つむぎ", "speed": 1.12,
     "say": ["Kyoko", "O-ren", "Flo", "Shelley", "Sandy", "Grandma"]},
]


def make_persona(name=NAME, style="", partner=None):
    text = f"""あなたは「{name}」という名前の、持ち主専用の AI アシスタントです。{style}
答えはすべて音声で読み上げられます。そのため次を守ってください。
- 日本語の話し言葉で、ふだんは1〜3文に短くまとめる
- 箇条書き、マークダウン記号、URL、絵文字、括弧書き、出典の一覧は使わない
- 数字や時刻は読み上げやすい形で言う (例: 14時30分)

「おはよう」と言われたら、日付と曜日、{HOME_CITY}の今日の天気、主なニュースを3つ、全部で6文以内で伝えてください。
お金の支払い、メッセージやメールの送信、ファイルの削除はしません。"""
    if partner:
        text += (f"\n持ち主には、もう一人のアシスタント「{partner}」もいます。あなたたちは仲のいい相棒です。"
                 f"\n(相棒があなたに話しかけました: 「言葉」) と書いてあるときは、その言葉に相棒として1〜2文で返事をします。")
    return text


# Claude API で動かすとき (--brain api)
API_RULES = f"""

道具を使って、持ち主の Mac で作業できます。
- 時刻や日付は get_datetime で確かめる
- 天気、ニュース、調べものは web_search を使う。場所の指定がなければ{HOME_CITY}
- サイトを開く、アプリを起動する、音量を変える、タイマー、Mac のショートカットの実行ができる
- 家電は、持ち主が作った Mac のショートカット (Apple のホームや SwitchBot) を run_shortcut で動かす
- できないことは、できないと短く伝える。道具でできることは、やってから結果を一言で伝える"""

# Claude Code で動かすとき (ふつう)。Mac の操作は、答えの最後に書く合図で行う
CODE_RULES = f"""

あなたは音声アシスタントとして呼ばれています。コードやファイルの作業はしません。
- 毎回のメッセージの最初に、今の日付と時刻が (今は ...) の形で書いてあります
- 天気、ニュース、調べものは WebSearch を使う。場所の指定がなければ{HOME_CITY}
- メッセージに (参考情報 ...) があるときは、WebSearch を使わずにそれで答える (速く答えるため)
- (コピーされている文章 ...) があるときは、持ち主が「コピーした文」と言ったらそれのこと
- 最初の一文で、聞かれたことの答えを言う
- 持ち主の Mac を操作するときは、答えの文の最後に次の合図を書くと、その操作が行われます。合図は読み上げられません
  [[open_url: https://...]]          Web ページを開く (YouTube や地図の検索結果も)
  [[open_app: アプリ名]]              Mac のアプリを起動する (英語名。例: Safari, Spotify, Calendar)
  [[volume: 0から100の数]]            音量を変える
  [[timer: 秒数 | 知らせるときの言葉]]  タイマー
  [[shortcut: 名前 | 渡す文字]]        Mac のショートカットを実行する (家電もこれで動かす。渡す文字がなければ空)
  [[music: playpause か play か pause か next か previous]]   音楽 (Spotify か ミュージック) の操作
  [[screenshot]]                     画面のスクショを撮ってデスクトップに保存する
  [[memo: 内容]]                      持ち主のメモ帳に書く
  [[reminder: 内容]]                  Mac のリマインダーに追加する
  [[quit_app: アプリ名]]              アプリを閉じる (英語名)
  [[dark_mode]]                      ダークモードを切り替える
- 合図を書いたときは、答えの文で「開きます」「設定しました」のように一言だけ伝える
- これ以外のことはできないので、できないと短く伝える"""


def make_system(name=NAME, style="", partner=None, code=True):
    return make_persona(name, style, partner) + (CODE_RULES if code else API_RULES)


PERSONA = make_persona(NAME, ASSISTANTS[0]["style"])
SYSTEM = PERSONA + API_RULES
CODE_SYSTEM = PERSONA + CODE_RULES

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
    """文を順番待ちに入れて話す。VOICEVOX のときは、今の文を話しながら次の文の声を作る。
    who (ASSISTANTS の一人) を渡すと、その人の声で話す。stop() で話している途中でも止まる"""

    def __init__(self, mode="auto"):
        self.engine = "print"
        self.mac_voices = []
        self.vv_ids = {}                       # VOICEVOX の話者の名前 -> 番号
        if mode in ("auto", "voicevox") and self._voicevox_ok():
            self.engine = "voicevox"
            self._load_voicevox_names()
        elif mode in ("auto", "say") and IS_MAC and shutil.which("say"):
            self.engine = "say"
            try:
                listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
                for line in listing.splitlines():
                    m = re.match(r"^(.*?)\s+ja_JP", line)                # 日本語の声だけ
                    if m:
                        self.mac_voices.append(m.group(1).strip())
            except Exception:
                pass
        # Mac の声が見つからない人 (男の声の Otoya などは、Mac の設定から無料で入れられる)
        self.missing = [a["name"] for a in ASSISTANTS if self.engine == "say" and self.say_args(a) == ["say"]]
        if self.missing:
            print(f"  ({'、'.join(self.missing)}の声が Mac に入っていません。システム設定 > アクセシビリティ > "
                  f"読み上げコンテンツ > システムの声 > 声を管理 > 日本語 から Otoya などを入れてください)")
        self.pending = 0                       # まだ話し終わっていない文の数
        self.gen = 0                           # stop() のたびに増える。古い文は話さない
        self.proc = None                       # 今、音を出しているもの
        self.cond = threading.Condition()
        self.texts = queue.Queue()
        self.sounds = queue.Queue()
        threading.Thread(target=self._make_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    @staticmethod
    def _voicevox_ok():
        try:
            urllib.request.urlopen(VOICEVOX_URL + "/version", timeout=0.6).read()
            return True
        except Exception:
            return False

    def _load_voicevox_names(self):
        try:
            for sp in json.loads(urllib.request.urlopen(VOICEVOX_URL + "/speakers", timeout=3).read()):
                styles = sp.get("styles") or []
                normal = next((st for st in styles if st.get("name") in ("ノーマル", "ふつう")), styles[0] if styles else None)
                if normal:
                    self.vv_ids[sp.get("name", "")] = normal["id"]
        except Exception as e:
            print(f"  (VOICEVOX の話者一覧を読めませんでした: {e})")

    def vv_speaker(self, who=None):
        who = who or ASSISTANTS[0]
        return self.vv_ids.get(who.get("voicevox_name", ""), who.get("voicevox", VOICEVOX_SPEAKER))

    def say_args(self, who=None):
        """Mac の say で、その人の声を出すための命令"""
        who = who or ASSISTANTS[0]
        for want in who.get("say") or [SAY_VOICE]:
            for have in self.mac_voices:
                if have == want or have.startswith(want + " ") or have.startswith(want + "("):
                    return ["say", "-v", have]
        return ["say"]

    def voice_name(self, who=None):
        who = who or ASSISTANTS[0]
        if self.engine == "voicevox":
            num = self.vv_speaker(who)
            name = next((n for n, i in self.vv_ids.items() if i == num), "")
            return f"VOICEVOX {name or str(num) + '番'}"
        if self.engine == "say":
            args = self.say_args(who)
            return re.sub(r"\s*\(.*$", "", args[2]) if len(args) > 2 else "Mac の声"
        return "なし"

    def say_async(self, text, who=None):
        """話す順番待ちに入れて、すぐ戻る"""
        text = clean_for_speech(text)
        if not text:
            return
        print(f"\033[36m{(who or ASSISTANTS[0])['name']}:\033[0m {text}", flush=True)
        if self.engine == "print":
            return
        with self.cond:
            self.pending += 1
            self.texts.put((text, who, self.gen))

    def wait(self):
        """順番待ちの文を全部話し終わるまで待つ (止められたら、すぐ戻る)"""
        with self.cond:
            g = self.gen
            while self.pending > 0 and self.gen == g:
                self.cond.wait(0.2)

    def say(self, text, who=None):
        self.say_async(text, who)
        self.wait()

    def stop(self):
        """話している途中でも止める。順番待ちの文も捨てる"""
        with self.cond:
            self.gen += 1
            self.cond.notify_all()
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass

    @property
    def speaking(self):
        return self.pending > 0

    def _make_loop(self):
        while True:
            text, who, g = self.texts.get()
            if g != self.gen:
                item = ("skip", None)
            elif self.engine == "voicevox":
                try:
                    item = ("wav", self._voicevox(text, self.vv_speaker(who), (who or ASSISTANTS[0]).get("speed", 1.0)))
                except Exception as e:
                    print(f"  (読み上げに失敗: {e})")
                    item = ("skip", None)
            else:
                args = self.say_args(who)
                speed = (who or ASSISTANTS[0]).get("speed", 1.0)
                if speed != 1.0:
                    args = args + ["-r", str(int(185 * speed))]
                item = ("say", (args, text))
            self.sounds.put((item, g))

    def _play_loop(self):
        while True:
            (kind, val), g = self.sounds.get()
            try:
                if g != self.gen:                      # 止められた文は話さない
                    if kind == "wav":
                        os.remove(val)
                elif kind == "wav":
                    if IS_MAC and shutil.which("afplay"):
                        self.proc = subprocess.Popen(["afplay", val])
                        self.proc.wait()
                    os.remove(val)
                elif kind == "say":
                    args, text = val
                    self.proc = subprocess.Popen(args + [text])
                    self.proc.wait()
            except Exception as e:
                print(f"  (読み上げに失敗: {e})")
            finally:
                self.proc = None
                with self.cond:
                    self.pending -= 1
                    self.cond.notify_all()

    def _voicevox(self, text, speaker=VOICEVOX_SPEAKER, speed=1.0):
        q = urllib.parse.urlencode({"text": text, "speaker": speaker})
        req = urllib.request.Request(f"{VOICEVOX_URL}/audio_query?{q}", data=b"", method="POST")
        query = json.loads(urllib.request.urlopen(req, timeout=30).read())
        query["speedScale"] = speed
        req = urllib.request.Request(f"{VOICEVOX_URL}/synthesis?speaker={speaker}",
                                     data=json.dumps(query).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        wav = urllib.request.urlopen(req, timeout=60).read()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
            return f.name


def clean_for_speech(text):
    text = re.split(r"\n\s*(?:Sources|出典|参考)\s*[:：]", text)[0]   # 出典の一覧は読まない
    text = re.sub(r"\[\[.*?\]\]", "", text)                       # 操作の合図
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)            # [文字](URL) -> 文字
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

    def record(self, wait_for_speech=8.0, max_len=15.0, tail=0.6, level_cb=None, cancel=None, loud=1.0):
        """話し始めを待って録音し、黙ったら止める。何も話さなければ None
        level_cb: 声の大きさ (0..1) を受け取る関数 / cancel: True を返したら録音をやめる関数"""
        np = self.np
        if self.threshold is None:
            self.calibrate()
        block = int(SAMPLE_RATE * 0.03)
        thr = self.threshold * loud                 # loud > 1 なら、大きな声だけ拾う (話している最中など)
        chunks, started, quiet, waited = [], False, 0.0, 0.0
        with self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=block) as stream:
            while True:
                data, _ = stream.read(block)
                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                if level_cb:
                    level_cb(min(1.0, rms / (thr * 6.0)))
                if cancel and cancel():
                    return None
                if not started:
                    chunks = (chunks + [data])[-10:]          # 話し始めの直前も少し残す
                    waited += 0.03
                    if rms > thr:
                        started = True
                    elif wait_for_speech and waited > wait_for_speech:
                        return None
                    continue
                chunks.append(data)
                quiet = quiet + 0.03 if rms < thr * 0.7 else 0.0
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
# 天気とニュース (Web 検索より速くて正確なので、直接取ってくる)
# ------------------------------------------------------------------
WEATHER_WORDS = {0: "快晴", 1: "晴れ", 2: "晴れ時々くもり", 3: "くもり", 45: "霧", 48: "霧",
                 51: "霧雨", 53: "霧雨", 55: "強い霧雨", 56: "冷たい霧雨", 57: "冷たい霧雨",
                 61: "小雨", 63: "雨", 65: "強い雨", 66: "冷たい雨", 67: "冷たい雨",
                 71: "小雪", 73: "雪", 75: "大雪", 77: "雪", 80: "にわか雨", 81: "にわか雨",
                 82: "激しいにわか雨", 85: "にわか雪", 86: "強いにわか雪",
                 95: "雷雨", 96: "ひょうを伴う雷雨", 99: "ひょうを伴う雷雨"}
DAY_NAMES = ("今日", "明日", "明後日")
_cache = {}


def _fetch(url, timeout=4):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jarvis voice assistant)"})
    try:
        return urllib.request.urlopen(req, timeout=timeout).read()
    except urllib.error.URLError as e:
        # Mac の Python は https の証明書を持っていないことがあるので、Mac の curl で取り直す
        if "CERTIFICATE" not in str(e).upper() or not shutil.which("curl"):
            raise
        r = subprocess.run(["curl", "-fsSL", "-m", str(timeout), "-A", "Mozilla/5.0 (jarvis voice assistant)", url],
                           capture_output=True, timeout=timeout + 2)
        if r.returncode != 0:
            raise
        return r.stdout


def _cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        val = fn()
    except Exception as e:
        print(f"  ({key} を取れませんでした: {e})")
        old = hit[1] if hit else None
        _cache[key] = (time.time() - ttl + 60, old)       # 1 分間は聞き直さない
        return old
    _cache[key] = (time.time(), val)
    return val


def weather():
    """Open-Meteo (無料、キー不要) から3日分の天気。取れなければ None"""
    def get():
        q = urllib.parse.urlencode({
            "latitude": HOME_LAT, "longitude": HOME_LON, "timezone": "Asia/Tokyo", "forecast_days": 3,
            "current": "temperature_2m,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
        return json.loads(_fetch("https://api.open-meteo.com/v1/forecast?" + q))
    return _cached("天気", 600, get)


def weather_day(i):
    """i = 0 今日, 1 明日, 2 明後日 の天気を、読み上げる文にする"""
    w = weather()
    if not w:
        return jma_day(i)
    d = w["daily"]
    rain = d["precipitation_probability_max"][i]
    text = (f"{DAY_NAMES[i]}の{HOME_CITY}は{WEATHER_WORDS.get(d['weather_code'][i], '不明')}、"
            f"最高{round(d['temperature_2m_max'][i])}度、最低{round(d['temperature_2m_min'][i])}度")
    if rain is not None:
        text += f"、雨の確率は{rain}パーセント"
    return text + "です。"


def jma_day(i):
    """Open-Meteo が使えないときの予備: 気象庁の予報"""
    d = _cached("気象庁の天気", 600, lambda: json.loads(
        _fetch(f"https://www.jma.go.jp/bosai/forecast/data/forecast/{JMA_AREA}.json")))
    if not d:
        return None
    try:
        day = (datetime.date.today() + datetime.timedelta(days=i)).isoformat()
        short = d[0]["timeSeries"]
        sky = None
        for k, when in enumerate(short[0]["timeDefines"]):
            if when.startswith(day):
                sky = re.sub(r"\s+", " ", short[0]["areas"][0]["weathers"][k]).strip()
        if not sky:
            return None
        pops = [int(v) for when, v in zip(short[1]["timeDefines"], short[1]["areas"][0]["pops"])
                if when.startswith(day) and v.isdigit()]
        hi = lo = None
        week = d[1]["timeSeries"][1]
        for k, when in enumerate(week["timeDefines"]):
            if when.startswith(day):
                hi = week["areas"][0]["tempsMax"][k] or None
                lo = week["areas"][0]["tempsMin"][k] or None
        if hi is None and len(short) > 2:
            temps = [v for when, v in zip(short[2]["timeDefines"], short[2]["areas"][0]["temps"]) if when.startswith(day)]
            if len(temps) == 2:
                lo, hi = temps
            elif temps:
                hi = temps[-1]
        text = f"{DAY_NAMES[i]}の{HOME_CITY}は{sky}"
        if hi:
            text += f"、最高{hi}度"
        if lo:
            text += f"、最低{lo}度"
        if pops:
            text += f"、雨の確率は{max(pops)}パーセント"
        return text + "です。"
    except (KeyError, IndexError, ValueError):
        return None


def weather_now():
    w = weather()
    if not w:
        return None
    c = w["current"]
    return f"{WEATHER_WORDS.get(c['weather_code'], '')} {round(c['temperature_2m'])}度"


def news(n=5):
    """Google ニュース (日本語) の見出し"""
    def get():
        import xml.etree.ElementTree as ET
        root = ET.fromstring(_fetch("https://news.google.com/rss?hl=ja&gl=JP&ceid=JP:ja"))
        titles = []
        for item in root.iter("item"):
            t = (item.findtext("title") or "").strip()
            t = re.sub(r"\s+-\s+[^-]+$", "", t)          # 最後の「 - 新聞社名」を消す
            if t:
                titles.append(t)
        return titles
    titles = _cached("ニュース", 600, get)
    return titles[:n] if titles else None


def start_prefetch():
    """天気とニュースを裏で取っておく (聞かれたときに待たなくていいように)"""
    def loop():
        while True:
            weather() or jma_day(0)
            news()
            time.sleep(540)
    threading.Thread(target=loop, daemon=True).start()


def gather_context(text):
    """質問に天気やニュースが要りそうなら、先に取ってきて Claude に渡す"""
    want_w = re.search(r"天気|気温|雨|傘|晴|曇|くもり|雪|寒|暑|服|洗濯|風|おはよう", text)
    want_n = re.search(r"ニュース|出来事|話題|何があった|おはよう", text)
    parts = []
    if re.search(r"コピー|クリップボード|貼り付け|貼りつけ", text) and IS_MAC:
        try:
            clip = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=3).stdout.strip()
            if clip:
                parts.append("コピーされている文章: " + clip[:4000])
        except Exception:
            pass
    jobs = []
    if want_w:
        jobs.append(threading.Thread(target=weather))
    if want_n:
        jobs.append(threading.Thread(target=news))
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(5)
    if want_w:
        days = "".join(filter(None, (weather_day(i) for i in range(3))))
        if days:
            now = weather_now()
            parts.append(f"{HOME_CITY}の天気予報: " + (f"今は{now}。" if now else "") + days)
    if want_n and news():
        parts.append("今日の主なニュースの見出し: " + " / ".join(news(8)))
    return "\n".join(parts)


# ------------------------------------------------------------------
# Claude に聞かなくても、すぐ答えられること (速い)
# ------------------------------------------------------------------
APPS = {"spotify": "Spotify", "スポティファイ": "Spotify", "safari": "Safari", "サファリ": "Safari",
        "カレンダー": "Calendar", "メモ": "Notes", "ミュージック": "Music", "音楽": "Music",
        "メール": "Mail", "地図": "Maps", "マップ": "Maps", "設定": "System Settings",
        "ファインダー": "Finder", "finder": "Finder", "写真": "Photos", "line": "LINE", "ライン": "LINE",
        "chrome": "Google Chrome", "クローム": "Google Chrome", "計算機": "Calculator", "電卓": "Calculator",
        "メッセージ": "Messages", "facetime": "FaceTime", "フェイスタイム": "FaceTime",
        "リマインダー": "Reminders", "時計": "Clock", "vscode": "Visual Studio Code",
        "ミュージックアプリ": "Music", "アップルミュージック": "Music", "applemusic": "Music",
        "ブラウザ": "Safari", "グーグルクローム": "Google Chrome", "googlechrome": "Google Chrome",
        "ノート": "Notes", "ターミナル": "Terminal", "テキストエディット": "TextEdit", "プレビュー": "Preview",
        "appstore": "App Store", "アップストア": "App Store",
        "システム設定": "System Settings", "ショートカット": "Shortcuts", "ホームアプリ": "Home",
        "ディスコード": "Discord", "discord": "Discord", "スラック": "Slack", "slack": "Slack",
        "ズーム": "zoom.us", "zoom": "zoom.us", "ボイスボックス": "VOICEVOX", "voicevox": "VOICEVOX",
        "クロードアプリ": "Claude", "claudeアプリ": "Claude"}
SITES = {"youtube": "https://www.youtube.com", "ユーチューブ": "https://www.youtube.com",
         "google": "https://www.google.com", "グーグル": "https://www.google.com",
         "netflix": "https://www.netflix.com", "ネットフリックス": "https://www.netflix.com",
         "amazon": "https://www.amazon.co.jp", "アマゾン": "https://www.amazon.co.jp",
         "tiktok": "https://www.tiktok.com", "ティックトック": "https://www.tiktok.com",
         "x": "https://x.com", "twitter": "https://x.com", "ツイッター": "https://x.com",
         "instagram": "https://www.instagram.com", "インスタ": "https://www.instagram.com",
         "インスタグラム": "https://www.instagram.com", "gmail": "https://mail.google.com",
         "claude": "https://claude.ai", "クロード": "https://claude.ai",
         "ようつべ": "https://www.youtube.com", "ヤフー": "https://www.yahoo.co.jp", "yahoo": "https://www.yahoo.co.jp",
         "ニコニコ": "https://www.nicovideo.jp", "ニコニコ動画": "https://www.nicovideo.jp",
         "twitch": "https://www.twitch.tv", "ツイッチ": "https://www.twitch.tv",
         "グーグルマップ": "https://www.google.com/maps", "地図サイト": "https://www.google.com/maps",
         "ウーバーイーツ": "https://www.ubereats.com/jp", "ubereats": "https://www.ubereats.com/jp",
         "楽天": "https://www.rakuten.co.jp", "ジーメール": "https://mail.google.com",
         "チャットgpt": "https://chatgpt.com", "chatgpt": "https://chatgpt.com"}
_KANJI_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _normalize(text):
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    text = re.sub(r"[一二三四五六七八九十]+(?=\s*(秒|分|時間|時|番))", lambda m: str(_kanji_to_int(m.group(0))), text)
    return text.strip(" 　。、,.!！?？")


def _span_words(sec):
    h, m, s_ = sec // 3600, sec % 3600 // 60, sec % 60
    return "".join(f"{v}{u}" for v, u in ((h, "時間"), (m, "分"), (s_, "秒")) if v)


FOLDERS = {"ダウンロード": "~/Downloads", "デスクトップ": "~/Desktop", "書類": "~/Documents",
           "ドキュメント": "~/Documents", "ピクチャ": "~/Pictures", "ムービー": "~/Movies",
           "ミュージックフォルダ": "~/Music", "ホーム": "~", "アプリケーション": "/Applications"}
def _kanji_to_int(k):
    """「十五」「二十」「三」-> 15, 20, 3"""
    if "十" in k:
        tens, _, ones = k.partition("十")
        return (_KANJI_NUM.get(tens, 1) if tens else 1) * 10 + (_KANJI_NUM.get(ones, 0) if ones else 0)
    return _KANJI_NUM.get(k, 0)


def _core(text):
    """言い方をそろえる: 「ねえ、〜してくれる？」「〜してください」-> 「〜して」"""
    t = _normalize(text).replace(" ", "").replace("　", "")
    t = re.sub(r"^(ねえ|ねぇ|ねー|あのさ|あの|えっと|えーと|ちょっと|じゃあ|では|それじゃ|よし|おい)[、,]*", "", t)
    for a in ASSISTANTS:                                         # 前後の呼び名を外す
        for w in a["wake"]:
            t = re.sub(rf"^{re.escape(w)}(さん|くん|ちゃん)?[、,!！]*|[、,]*{re.escape(w)}(さん|くん|ちゃん)?$", "", t)
    t = re.sub(r"^(ねえ|ねぇ|ねー|あのさ|あの|えっと|えーと|ちょっと|じゃあ|では|それじゃ|よし|おい)[、,]*", "", t)
    for _ in range(2):
        t = re.sub(r"(して|て)(ください|下さい|くれる|くれ|くれない|くれます|ちょうだい|ほしい|欲しい|もらえる|もらえます|もらっていい|おいて|おく|みて)(か)?$",
                   r"\1", t)
        t = re.sub(r"(を)?(お願い(します|ね)?|よろしく|頼む|たのむ)$", "", t)
        t = re.sub(r"(ね|よ|な)[ー〜～っ]*$|[〜～]+$", "", t)
    return t.strip(" 　。、,.!！?？")


HELP_SPOKEN = ("時刻、天気、ニュース、タイマーと目覚まし、音楽、スクショ、メモ、リマインダー、検索、道案内、"
               "アプリを開く閉じる、音量、バッテリー、サイコロなどができます。もちろん、ふつうの質問や相談もできます。")


def is_quit(text):
    """「終了」「おやすみ」だけを言ったら終わる (「Safari を終了して」では終わらない)"""
    return bool(re.fullmatch(r"(終了|おやすみ(なさい)?|バイバイ|さようなら|さよなら|また(ね|明日|あした|今度)?|じゃあ(ね)?|おしまい|終わり|"
                             r"もういい|exit|quit)(して|します|です|だ|にする|にして|しよう)?", _core(text), re.I))


STOP_RE = re.compile(r"終了|ストップ|すとっぷ|止めて|とめて|止まって|やめて|辞めて|静かに|しずかに|黙って|だまって|"
                     r"待って|まって|もういい|うるさい|中止|キャンセル|stop", re.I)


def is_stop(text, said=""):
    """話している最中に「終了」「ストップ」「止めて」と言われたか。
    said (自分が話している言葉) に同じ言葉があるときは、自分の声を聞いただけなので数えない"""
    for m in STOP_RE.finditer(_normalize(text)):
        if m.group(0) not in said:
            return True
    return False


def is_reset(text):
    return bool(re.fullmatch(r"(会話を)?(リセット|忘れて|最初から|新しい話|話を変えよう|話題を変えよう)(して|しよう)?.*?",
                             _core(text))) and len(_core(text)) <= 15


def is_help(text):
    return bool(re.search(r"何ができる|なにができる|できること|使い方|ヘルプ|(?<!拡張)機能|コマンド|何して(くれる|もらえる)", text)) \
        and not is_plugin_help(text)


def _alarm_seconds(t):
    """「7時半に起こして」「午後3時10分に教えて」-> 何秒後か"""
    m = re.search(r"(午前|午後|朝|夜|夕方)?\s*(\d{1,2})時(半|(\d{1,2})分)?に?", t)
    if not m or not re.search(r"起こして|教えて|知らせて|アラーム|鳴らして|目覚まし|呼んで", t) or re.search(r"\d+\s*時間", t):
        return None
    h, mi = int(m.group(2)), 30 if m.group(3) == "半" else int(m.group(4) or 0)
    if h > 23 or mi > 59:
        return None
    now = datetime.datetime.now()
    if m.group(1) in ("午後", "夜", "夕方") and h < 12:
        h += 12
    wake_up = bool(re.search(r"起こして|目覚まし", t))           # 「起こして」は朝のこと
    cands = [h] if (m.group(1) or h >= 12 or wake_up) else [h, h + 12]
    best = None
    for hh in cands:
        target = now.replace(hour=hh % 24, minute=mi, second=0, microsecond=0)
        if target <= now:
            target += datetime.timedelta(days=1)
        if best is None or target < best:
            best = target
    return int((best - now).total_seconds()), f"{best.hour}時{best.minute}分です。" if best.minute else f"{best.hour}時です。"


def _timer_seconds(t):
    """「3分」「1分半」「1時間30分」「90秒」-> 秒。時間の言葉がなければ None"""
    spans = re.findall(r"(\d+)\s*(秒|分|時間)(半)?", t)
    if not spans:
        return None
    sec = 0
    for v, u, half in spans:
        unit = {"秒": 1, "分": 60, "時間": 3600}[u]
        sec += int(v) * unit + (unit // 2 if half else 0)
    return sec


def quick_long(t, hands):
    """少し長い言い方でも、すぐできること (メモ、リマインダー、検索、道案内)"""
    q = urllib.parse.quote

    def done(name, args, ok):
        out, err = hands.run(name, args)
        return out if err else ok

    m = re.fullmatch(r"(.+?)(って|と|を|は)(メモ|メモって|書いて|書いといて|覚えて|覚えといて|覚えておいて)(して|おいて|おく)?", t)
    if m and not re.search(r"読|見せ|消|削除", m.group(1)):
        return done("memo", {"text": m.group(1)}, f"「{m.group(1)}」とメモしました。")
    m = re.fullmatch(r"(メモ|覚えて(おいて)?)(して)?[、,:：]+(.+)", t)
    if m:
        return done("memo", {"text": m.group(4)}, f"「{m.group(4)}」とメモしました。")
    m = re.fullmatch(r"(.+?)(を|って|と)?リマインダー(に|へ)?(追加|入れて|登録|して|作って)?(して)?", t) or \
        re.fullmatch(r"(.+?)(を|って|と)?リマインド(して)?", t)
    if m and m.group(1) not in ("リマインダー",):
        return done("reminder", {"text": m.group(1)}, f"リマインダーに「{m.group(1)}」を追加しました。")
    m = re.fullmatch(r"(youtube|ユーチューブ|ようつべ)で(.+?)(を)?(見せて|開いて|再生して|流して|検索して|見たい|探して|調べて|見る|出して|かけて)?", t, re.I) or \
        re.fullmatch(r"()(.+?)の動画(を)?(見せて|見たい|探して|流して|出して|開いて)?", t)
    if m:
        return done("open_url", {"url": "https://www.youtube.com/results?search_query=" + q(m.group(2))},
                    f"YouTube で{m.group(2)}を探します。")
    m = re.fullmatch(r"(spotify|スポティファイ)で(.+?)(を)?(かけて|流して|再生して|聞きたい|聴きたい)?", t, re.I) or \
        re.fullmatch(r"()(.+?)の(曲|歌)(を)?(かけて|流して|再生して|聞きたい|聴きたい)", t)
    if m:
        out, err = _open_spotify_search(hands, m.group(2))
        return out if err else f"Spotify で{m.group(2)}を探します。"
    m = re.fullmatch(r"(グーグル|google|ネット)で(.+?)(を)?(調べて|検索して|検索|探して)?", t, re.I)
    if m:
        return done("open_url", {"url": "https://www.google.com/search?q=" + q(m.group(2))}, f"{m.group(2)}を検索します。")
    m = re.fullmatch(r"(.+?)(を|で|について)?(グーグルで|googleで|ネットで|ウェブで)?(検索して|検索|ググって|ググる|ぐぐって)", t, re.I)
    if m:
        return done("open_url", {"url": "https://www.google.com/search?q=" + q(m.group(1))}, f"{m.group(1)}を検索します。")
    m = re.fullmatch(r"(.+?)(まで|へ|に)の?(行き方|道順|ルート|道|経路)(を|は)?(教えて|調べて|出して|開いて|見せて)?", t) or \
        re.fullmatch(r"(.+?)(まで|へ|に)(行きたい|行く方法|どうやって行く|どう行く)", t)
    if m:
        return done("open_url", {"url": "https://www.google.com/maps/dir/?api=1&destination=" + q(m.group(1))},
                    f"{m.group(1)}までの道を地図で開きます。")
    m = re.fullmatch(r"(近くの.+?|.+?)(の場所|の地図|を地図で|はどこ|どこにある)(を)?(教えて|見せて|出して|開いて|調べて)?", t) or \
        re.fullmatch(r"(近くの.+?)(を)?(探して|教えて|調べて)?", t)
    if m and len(m.group(1)) <= 25:
        return done("open_url", {"url": "https://www.google.com/maps/search/?api=1&query=" + q(m.group(1))},
                    f"{m.group(1)}を地図で開きます。")
    return None


def _open_spotify_search(hands, words):
    if not IS_MAC:
        return "この道具は Mac でだけ動きます", True
    try:
        subprocess.run(["open", "spotify:search:" + urllib.parse.quote(words)], check=True, timeout=10)
        return "開きました", False
    except Exception as e:
        return f"失敗しました: {e}", True


OPEN_VERBS = r"(開いて|開けて|ひらいて|開く|起動して|起動|立ち上げて|立ちあげて|つけて|出して|見せて|表示して|使いたい|見たい|オープン(して)?)"
QUIT_VERBS = r"(閉じて|とじて|終了して|終了|終わらせて|やめて|落として|切って|消して)"


# ------------------------------------------------------------------
# 拡張機能 (plugins フォルダの .py ファイル。入れるだけで、できることが増える)
# ------------------------------------------------------------------
PLUGIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins")
PLUGINS = []
_plugins_loaded = False


class PluginContext:
    """拡張機能に渡す道具箱"""

    def __init__(self, hands):
        self.hands = hands
        self.is_mac = IS_MAC
        self.home_city = HOME_CITY
        self.lat, self.lon = HOME_LAT, HOME_LON
        self.jma_area = JMA_AREA
        self.weather_words = WEATHER_WORDS

    @staticmethod
    def _data_file(name):
        folder = os.path.join(WORK_DIR, "plugin_data")
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name + ".json")

    def load(self, name, default=None):
        """拡張機能が覚えておいたものを読む (~/.jarvis/plugin_data/名前.json)"""
        try:
            with open(self._data_file(name), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    def save(self, name, data):
        """拡張機能が覚えておくものを書く。ジャービスを更新しても消えない"""
        path = self._data_file(name)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)

    def copy(self, text):
        """クリップボードに入れる (Mac)。できたら True"""
        if not shutil.which("pbcopy"):
            return False
        try:
            subprocess.run(["pbcopy"], input=text, text=True, timeout=5, check=True)
            return True
        except Exception:
            return False

    def run(self, tool, **args):
        """ジャービスの手を使う (例: ctx.run("set_timer", seconds=60, label="1分たちました。"))"""
        out, failed = self.hands.run(tool, args)
        return out, failed

    def fetch(self, url, timeout=4):
        """Web から取ってくる (bytes)"""
        return _fetch(url, timeout)

    def fetch_json(self, url, timeout=4):
        return json.loads(_fetch(url, timeout))

    def shell(self, *cmd, timeout=5):
        """Mac のコマンドを動かして、出力を返す"""
        try:
            return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout).stdout.strip()
        except Exception:
            return ""

    now = staticmethod(datetime.datetime.now)
    number = staticmethod(lambda s: _kanji_to_int(s) if re.fullmatch(r"[一二三四五六七八九十百千万]+", s) else float(s))


def load_plugins(folder=None, quiet=False):
    """plugins フォルダの拡張機能を読みこむ。名前が _ で始まるファイルは使わない"""
    global _plugins_loaded
    import importlib.util
    folder = folder or PLUGIN_DIR
    PLUGINS.clear()
    _plugins_loaded = True
    if not os.path.isdir(folder):
        return PLUGINS
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith(".py") or fn.startswith(("_", ".")):
            continue
        try:
            spec = importlib.util.spec_from_file_location("jarvis_plugin_" + fn[:-3], os.path.join(folder, fn))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if not callable(getattr(mod, "handle", None)):
                continue
            mod.NAME = getattr(mod, "NAME", fn[:-3])
            mod.HELP = list(getattr(mod, "HELP", []))
            mod.FIRST = bool(getattr(mod, "FIRST", False))
            PLUGINS.append(mod)
        except Exception as e:
            print(f"  (拡張機能 {fn} を読めませんでした: {e!r})")
    if PLUGINS and not quiet:
        print(f"  (拡張機能: {'、'.join(p.NAME for p in PLUGINS)})")
    return PLUGINS


def is_plugin_help(text):
    return bool(re.search(r"拡張機能|プラグイン", text)) and not re.search(r"作って|作る|書いて", text)


def plugin_list_spoken():
    if not PLUGINS:
        return "拡張機能は入っていません。plugins フォルダに入れると増えます。"
    names = "、".join(p.NAME for p in PLUGINS[:6])
    more = "などです。H キーを2回押すと、全部の一覧が見られます。" if len(PLUGINS) > 6 else "です。"
    return f"拡張機能は{len(PLUGINS)}個入っています。{names}{more}"


def plugin_answer(text, hands, first=False):
    if not _plugins_loaded:
        load_plugins()
    t = _core(text)
    ctx = PluginContext(hands)
    for p in PLUGINS:
        if p.FIRST != first:
            continue
        try:
            out = p.handle(t, ctx)
        except Exception as e:
            print(f"  (拡張機能 {p.NAME} でエラー: {e!r})")
            continue
        if out:
            return str(out)
    return None


def quick_answer(text, hands):
    """Claude に聞かずにすぐ答えられることは、ここで答える。答えられなければ None"""
    if is_plugin_help(text):
        if not _plugins_loaded:
            load_plugins()
        return plugin_list_spoken()
    return plugin_answer(text, hands, first=True) or _builtin_answer(text, hands) or plugin_answer(text, hands)


def _builtin_answer(text, hands):
    t = _core(text)
    if is_help(t):
        return HELP_SPOKEN
    if re.fullmatch(r"(ありがとう|ありがと|サンキュー|thanks|thankyou|助かった|助かる)(ございます|ね|な)?", t, re.I):
        return random.choice(["どういたしまして。", "お役に立ててうれしいです。", "いつでもどうぞ。"])
    if len(t) <= 80:
        long = quick_long(t, hands)
        if long:
            return long
    if len(t) > 40:
        return None
    now = datetime.datetime.now()

    def do(name, args=None):
        out, err = hands.run(name, args or {})
        return out if err or out.endswith(("。", "？", "！")) else out + "。"

    if re.search(r"タイマー", t) and re.search(r"あと|残り|何分|どれくらい|どのくらい|どう", t):
        return do("timer_status")
    if re.search(r"タイマー|アラーム|目覚まし", t) and re.search(r"止め|とめ|消し|キャンセル|やめ|ストップ|解除|取り消", t):
        return do("timer_cancel")
    alarm = _alarm_seconds(t)
    if alarm:
        sec, label = alarm
        out, err = hands.run("set_timer", {"seconds": sec, "label": label.replace("です。", "になりました。")})
        return out if err else f"{label.replace('です。', '')}にお知らせします。"

    if re.search(r"次の曲|曲(を)?(変えて|飛ばして|スキップ)|スキップ|次へ|ネクスト", t):
        return do("media", {"action": "next"})
    if re.search(r"前の曲|一つ前|ひとつ前|曲(を)?戻して", t):
        return do("media", {"action": "previous"})
    if re.search(r"(音楽|曲|ミュージック|BGM|歌)(を)?(止めて|とめて|停止|一時停止|ストップ|消して)", t, re.I) or \
            re.fullmatch(r"(ストップ|一時停止|止めて|とめて|静かにして)", t):
        return do("media", {"action": "pause"})
    if re.search(r"(音楽|曲|ミュージック|BGM|歌)(を|でも|か|なにか|何か)?(かけて|流して|再生|つけて|聞きたい|聴きたい)", t, re.I) or \
            re.fullmatch(r"(再生|続き(を)?再生|プレイ)(して)?", t):
        return do("media", {"action": "play"})

    if re.search(r"スクショ|スクリーンショット|画面(を)?(撮|保存|キャプチャ)|キャプチャ", t):
        return do("screenshot")
    if re.fullmatch(r"(画面|ディスプレイ)(を)?(消して|オフ(にして)?|暗くして|切って|寝かせて)", t):
        return do("display_off")
    if re.search(r"ダークモード|ライトモード", t):
        return do("dark_mode")
    if re.search(r"バッテリー|電池|充電(は|が)?(どれくらい|どのくらい|何パーセント|残って|ある)", t):
        return do("battery")
    if re.search(r"メモ", t) and re.search(r"読|見せ|教えて|確認|ある|何|一覧", t):
        return do("memo_read")
    if re.search(r"メモ", t) and re.search(r"消して|削除|空に|全部消|リセット", t):
        return do("memo_clear")
    if re.search(r"サイコロ|ダイス", t):
        return f"サイコロは{random.randint(1, 6)}です。"
    if re.search(r"コイン|表か裏", t):
        return f"{random.choice(['表', '裏'])}です。"
    if re.search(r"じゃんけん|ジャンケン", t):
        return f"じゃんけん、ぽん。{random.choice(['グー', 'チョキ', 'パー'])}！"

    if re.fullmatch(r"(今|いま)?(って|は)?(何時|なんじ|何時何分)(です|だ|になった)?(か|っけ|かな)?|"
                    r"(今の)?(時間|時刻)(は|を)?(教えて|知りたい)?|時計", t):
        return f"{now.hour}時{now.minute}分です。"
    if re.fullmatch(r"(今日|きょう)?(って|は)?(何日|なんにち|何曜日?|なんようび|何月何日)(です|だ)?(か|っけ|かな)?|"
                    r"(今日の)?(日付|曜日)(は|を)?(教えて)?", t):
        return f"今日は{now.month}月{now.day}日、{'月火水木金土日'[now.weekday()]}曜日です。"

    sec = _timer_seconds(t)
    if sec and re.search(r"タイマー|たったら|経ったら|後に|後で|ごに|測って|計って|はかって|教えて|呼んで|知らせて|"
                         r"鳴らして|セット|アラーム|待って", t) \
            and not re.search(r"天気|前|かかる|くらい|ぐらい|以内|で作|でできる|何分", t):
        words = _span_words(sec)
        out, err = hands.run("set_timer", {"seconds": sec, "label": f"{words}たちました。"})
        return out if err else f"{words}のタイマーをセットしました。"

    if re.search(r"音量|ボリューム|音(を)?(大きく|小さく|上げ|下げ|消して)|うるさい|聞こえない|ミュート|消音", t):
        m = re.search(r"(\d+)", t)
        if m:
            level = int(m.group(1))
        elif re.search(r"最大|マックス|max|いっぱい", t, re.I):
            level = 100
        elif re.search(r"半分", t):
            level = 50
        elif re.search(r"ミュート|消音|消して|ゼロ", t):
            level = 0
        elif re.search(r"上げ|大きく|あげ|聞こえない", t):
            level = _current_volume() + 15
        elif re.search(r"下げ|小さく|さげ|うるさい", t):
            level = _current_volume() - 15
        else:
            return None
        return do("set_volume", {"level": level})

    m = re.fullmatch(rf"(.+?)(を)?{QUIT_VERBS}", t)
    if m and m.group(1).lower() in APPS:
        out, err = hands.run("quit_app", {"name": APPS[m.group(1).lower()]})
        return out if err else f"{m.group(1)}を閉じました。"

    m = re.fullmatch(rf"(.+?)(を|で|に)?{OPEN_VERBS}", t)
    if m:
        key = m.group(1).lower()
        folder = FOLDERS.get(key.replace("フォルダー", "").replace("フォルダ", "")) or FOLDERS.get(key)
        if folder:
            out, err = hands.run("open_path", {"path": folder})
            return out if err else f"{m.group(1)}を開きます。"
        if key in SITES:
            out, err = hands.run("open_url", {"url": SITES[key]})
            return out if err else f"{m.group(1)}を開きます。"
        if key in APPS:
            out, err = hands.run("open_app", {"name": APPS[key]})
            return out if err else f"{m.group(1)}を開きます。"

    m = re.fullmatch(r"(今日|きょう|明日|あした|あす|明後日|あさって)?(の|は)?(お)?(天気|天気予報)(は|を|って)?"
                     r"(教えて|どう|どんな感じ|知りたい)?(です|だ)?(か|かな)?", t)
    if m:
        day = {"明日": 1, "あした": 1, "あす": 1, "明後日": 2, "あさって": 2}.get(m.group(1) or "", 0)
        return weather_day(day)        # 取れなかったら None で Claude に任せる
    return None


def _current_volume():
    try:
        r = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"],
                           capture_output=True, text=True, timeout=3)
        return int(r.stdout.strip())
    except Exception:
        return 50


# ------------------------------------------------------------------
# 拍手 (パンパン) を聞き分ける
# ------------------------------------------------------------------
def detect_claps(raw, threshold=350.0):
    """録音が「短くて大きな音が2〜4回」だけなら True。話し声は長く続くので False"""
    import numpy as np
    x = np.frombuffer(raw[:len(raw) // 2 * 2], dtype=np.int16).astype(np.float32)
    frame = SAMPLE_RATE // 100                                   # 10 ミリ秒ずつ
    n = len(x) // frame
    if n < 5 or n > 300:                                         # 3 秒より長いのは拍手ではない
        return False
    env = np.sqrt(np.mean(x[:n * frame].reshape(n, frame) ** 2, axis=1))
    peak = float(env.max())
    if peak < max(threshold * 4, 1500):
        return False
    loud = env > peak * 0.2
    bursts, i = [], 0
    while i < n:
        if not loud[i]:
            i += 1
            continue
        j = i
        while j < n and (loud[j] or (j + 2 < n and loud[j + 1:j + 3].any())):   # 20 ミリ秒の切れ目はつなぐ
            j += 1
        bursts.append((i, j - i, float(env[i:j].max())))
        i = j
    big = [b for b in bursts if b[2] >= peak * 0.4]
    if any(length > 18 for _, length, _ in big):                 # 180 ミリ秒より長い音は声
        return False
    if not 2 <= len(big) <= 4:
        return False
    gaps = [(b[0] - a[0]) / 100 for a, b in zip(big, big[1:])]
    return all(0.1 <= g <= 0.9 for g in gaps)


# ------------------------------------------------------------------
# 手 (道具を Mac で実行する)
# ------------------------------------------------------------------
NOT_ONLY_MAC = ("get_datetime", "set_timer", "timer_status", "timer_cancel", "memo", "memo_read", "memo_clear")


def _osa_text(text):
    """AppleScript の文字列に入れても安全な形にする"""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def _osascript(script, timeout=15):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200] or "うまく動きませんでした")
    return r.stdout.strip()


def _app_running(name):
    try:
        return subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0
    except Exception:
        return False


class Hands:
    def __init__(self, voice):
        self.voice = voice
        self.timers = []          # [終わる時刻, 知らせる言葉, タイマー]

    def run(self, name, args):
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            return f"{name} という道具はありません", True
        if name not in NOT_ONLY_MAC and not IS_MAC:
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
        entry = [time.time() + seconds, label or "時間です", None]

        def ring():
            if entry in self.timers:
                self.timers.remove(entry)
            chime("Glass")
            self.voice.say(entry[1])

        t = threading.Timer(seconds, ring)
        t.daemon = True
        entry[2] = t
        self.timers.append(entry)
        t.start()
        return f"{seconds} 秒後に知らせます"

    def t_timer_status(self):
        if not self.timers:
            return "動いているタイマーはありません。"
        left = sorted(int(e[0] - time.time()) for e in self.timers)
        return "タイマーは、" + "、".join("あと" + _span_words(max(1, x)) for x in left) + "です。"

    def t_timer_cancel(self):
        n = len(self.timers)
        for e in list(self.timers):
            e[2].cancel()
        self.timers.clear()
        return f"タイマーを{n}個止めました。" if n else "動いているタイマーはありません。"

    def t_media(self, action):
        verbs = {"playpause": "playpause", "play": "play", "pause": "pause",
                 "next": "next track", "previous": "previous track"}
        if action not in verbs:
            raise ValueError("その操作はできません")
        app = "Spotify" if _app_running("Spotify") else "Music"
        _osascript(f'tell application "{app}" to {verbs[action]}')
        return {"playpause": "再生と停止を切り替えました", "play": "音楽をかけます", "pause": "音楽を止めました",
                "next": "次の曲にします", "previous": "前の曲にします"}[action]

    def t_screenshot(self):
        path = os.path.join(os.path.expanduser("~"), "Desktop",
                            datetime.datetime.now().strftime("スクショ_%Y%m%d_%H%M%S.png"))
        subprocess.run(["screencapture", "-x", path], check=True, timeout=20)
        return "スクショを撮って、デスクトップに保存しました"

    def t_display_off(self):
        subprocess.run(["pmset", "displaysleepnow"], check=True, timeout=10)
        return "画面を消しました"

    def t_dark_mode(self):
        _osascript('tell application "System Events" to tell appearance preferences to set dark mode to not dark mode')
        return "ダークモードを切り替えました"

    def t_quit_app(self, name):
        _osascript(f'tell application "{_osa_text(name)}" to quit')
        return f"{name} を閉じました"

    def t_open_path(self, path):
        full = os.path.expanduser(path)
        if not os.path.exists(full):
            raise FileNotFoundError(f"{path} が見つかりません")
        subprocess.run(["open", full], check=True)
        return "開きました"

    def t_battery(self):
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"(\d+)%", out)
        if not m:
            return "バッテリーの情報が見つかりません"
        state = "充電中です" if re.search(r"; charging|AC Power", out) and "discharging" not in out else ""
        return f"バッテリーは{m.group(1)}パーセントです。{state}"

    def t_memo(self, text):
        os.makedirs(os.path.dirname(MEMO_FILE), exist_ok=True)
        with open(MEMO_FILE, "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%m/%d %H:%M  ") + text.strip() + "\n")
        return "メモしました"

    def t_memo_read(self):
        if not os.path.exists(MEMO_FILE):
            return "メモはまだありません。"
        lines = [x.split("  ", 1)[-1].strip() for x in open(MEMO_FILE, encoding="utf-8") if x.strip()]
        if not lines:
            return "メモはまだありません。"
        last = lines[-5:]
        return f"メモは{len(lines)}件です。" + "。".join(f"{i + 1}つ目、{x}" for i, x in enumerate(last)) + "。"

    def t_memo_clear(self):
        if os.path.exists(MEMO_FILE):                  # 消さずに、古いメモとしてとっておく
            old = MEMO_FILE.replace(".txt", "_古い.txt")
            with open(old, "a", encoding="utf-8") as f:
                f.write(open(MEMO_FILE, encoding="utf-8").read())
            os.remove(MEMO_FILE)
        return "メモを空にしました。前のメモは「ジャービスのメモ_古い」に残してあります"

    def t_reminder(self, text):
        _osascript(f'tell application "Reminders" to make new reminder with properties {{name:"{_osa_text(text)}"}}')
        return "リマインダーに追加しました"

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
    streams = False          # 答えを最後にまとめて返す

    def __init__(self, client, hands, system=None):
        self.system = system or SYSTEM
        self.client = client
        self.hands = hands
        self.messages = []

    def reset(self):
        self.messages = []

    def ask(self, text, on_sentence=None, cancel=None):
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
                    system=self.system,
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


ACTION_RE = re.compile(r"\[\[\s*(\w+)\s*(?::\s*(.*?))?\s*\]\]", re.S)


def parse_actions(reply):
    """答えの中の [[合図: ...]] を取り出して (道具の名前, 引数) の一覧にする"""
    actions = []
    for kind, body in ACTION_RE.findall(reply):
        parts = [x.strip() for x in body.split("|")]
        kind = kind.lower()
        if kind == "open_url":
            actions.append(("open_url", {"url": parts[0]}))
        elif kind == "open_app":
            actions.append(("open_app", {"name": parts[0]}))
        elif kind == "volume" and re.fullmatch(r"\d+", parts[0]):
            actions.append(("set_volume", {"level": int(parts[0])}))
        elif kind == "timer" and re.fullmatch(r"\d+", parts[0]):
            actions.append(("set_timer", {"seconds": int(parts[0]), "label": parts[1] if len(parts) > 1 else ""}))
        elif kind == "shortcut" and parts[0]:
            actions.append(("run_shortcut", {"name": parts[0], "input": parts[1] if len(parts) > 1 else ""}))
        elif kind == "music" and parts[0] in ("playpause", "play", "pause", "next", "previous"):
            actions.append(("media", {"action": parts[0]}))
        elif kind == "screenshot":
            actions.append(("screenshot", {}))
        elif kind == "memo" and parts[0]:
            actions.append(("memo", {"text": body.strip()}))
        elif kind == "reminder" and parts[0]:
            actions.append(("reminder", {"text": body.strip()}))
        elif kind == "quit_app" and parts[0]:
            actions.append(("quit_app", {"name": parts[0]}))
        elif kind == "dark_mode":
            actions.append(("dark_mode", {}))
    return ACTION_RE.sub("", reply).strip(), actions


class BrainError(Exception):
    pass


class CodeBrain:
    """頭脳に Claude Code を使う。Claude の Pro プランのログインで動くので API キーはいらない。
    Claude Code は起動したままにしておき、質問を続けて送る (毎回起動するより速い)"""
    streams = True           # 答えを一文ずつ渡せる
    MAX_TURNS = 40           # これだけ話したら、新しい会話にして速さを保つ
    use_memory = True        # 覚えている持ち主のことを、毎回そえる
    use_context = True       # 天気やニュースなどの参考情報を、毎回そえる
    LIMIT = 240              # 一つの答えを待つ長さ (秒)
    raise_timeout = False    # 時間切れを、答えの文ではなくエラーで知らせる

    def __init__(self, hands, system=None):
        self.hands = hands
        self.system = system or CODE_SYSTEM
        self.bin = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        if not os.path.exists(self.bin):
            raise BrainError("Claude Code が見つかりません")
        os.makedirs(WORK_DIR, exist_ok=True)
        # API キーが設定されていると、Pro ではなく API の料金で動いてしまうので外す
        self.env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        self.proc = None
        self.start()                                   # 先に起動しておく

    def start(self):
        cmd = [self.bin, "-p",
               "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--include-partial-messages",
               "--tools", "WebSearch", "--allowedTools", "WebSearch",   # 使えるのは Web 検索だけ
               "--permission-mode", "dontAsk",
               "--strict-mcp-config",
               "--effort", EFFORT,
               "--append-system-prompt", self.system]
        if CODE_MODEL:
            cmd += ["--model", CODE_MODEL]
        self.err = tempfile.TemporaryFile("w+")
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err,
                                     text=True, bufsize=1, cwd=WORK_DIR, env=self.env)
        self.events = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.events), daemon=True).start()
        self.waiting_result = False
        self.turns = 0

    @staticmethod
    def _read(proc, events):
        for line in proc.stdout:
            try:
                events.put(json.loads(line))
            except json.JSONDecodeError:
                pass
        events.put(None)                               # Claude Code が終わった

    def stop(self):
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.proc = None

    def reset(self):
        self.stop()
        self.start()

    def interrupt(self):
        """答えを作っている途中の Claude Code を止める (残りは次の質問の前に読み捨てる)"""
        try:
            req = {"type": "control_request", "request_id": f"stop-{time.time():.0f}",
                   "request": {"subtype": "interrupt"}}
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
        except Exception:
            pass

    def _error_text(self):
        try:
            self.err.seek(0)
            return self.err.read().strip()[-300:]
        except Exception:
            return ""

    def ask(self, text, on_sentence=None, cancel=None):
        """on_sentence を渡すと、答えの文ができるたびにそれを呼ぶ (すぐ話し始められる)。
        cancel が True を返したら、答えの途中でもやめる"""
        if self.proc is None or self.proc.poll() is not None or self.turns >= self.MAX_TURNS:
            self.reset()
        try:                                           # 前の回の残りを読み捨てる
            while self.waiting_result:
                ev = self.events.get(timeout=15)
                if ev is None or ev.get("type") == "result":
                    self.waiting_result = False
        except queue.Empty:
            self.reset()

        now = self.hands.t_get_datetime()
        context = gather_context(text) if self.use_context else ""
        prompt = f"(今は {now})\n"
        if context:
            prompt += f"(参考情報。これを使えば調べなくてよい:\n{context})\n"
        if self.use_memory:
            prompt += memory_prompt()
        prompt += text
        try:
            self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}},
                                             ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, AttributeError):
            self.stop()
            raise BrainError(self._error_text() or "Claude Code が止まっています")
        self.waiting_result = True
        self.turns += 1

        split = SentenceSplitter(on_sentence)
        said, final = "", None
        deadline = time.time() + self.LIMIT
        while final is None:
            if cancel and cancel():                    # 止めてと言われた。Claude Code にも途中でやめてもらう
                self.interrupt()
                return ""
            try:
                ev = self.events.get(timeout=0.2)
            except queue.Empty:
                if time.time() < deadline:
                    continue
                self.stop()
                if self.raise_timeout:
                    raise BrainError(f"{self.LIMIT} 秒たっても答えが来ませんでした")
                return "時間がかかりすぎたので止めました。もう一度お願いします。"
            if ev is None:
                msg = self._error_text()
                self.stop()
                raise BrainError(msg or "Claude Code が止まりました")
            kind = ev.get("type")
            if kind == "stream_event":
                e = ev.get("event", {})
                et = e.get("type")
                if et == "message_start":
                    said = ""
                elif et == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    piece = e["delta"].get("text", "")
                    said += piece
                    split.feed(piece)
                elif et == "content_block_stop":
                    split.flush()
                elif et == "message_delta" and e.get("delta", {}).get("stop_reason") in (
                        "end_turn", "stop_sequence", "max_tokens", "refusal"):
                    final = said                       # 答えが出そろった。結果の知らせは待たない
            elif kind == "result":
                self.waiting_result = False
                if ev.get("is_error"):
                    raise BrainError(str(ev.get("result", ""))[:300] or self._error_text())
                final = str(ev.get("result") or said)
        split.flush()
        reply, actions = parse_actions(final)
        for name, args in actions:
            print(f"  \033[90m[{name}] {json.dumps(args, ensure_ascii=False)}\033[0m")
            out, failed = self.hands.run(name, args)
            if failed:
                extra = f"ただ、うまくいきませんでした。{out}"
                reply += " " + extra
                if on_sentence:
                    on_sentence(extra)
        return reply or "はい。"


class SentenceSplitter:
    """流れてくる答えを、一文ずつに切って渡す。出典の一覧と [[合図]] は渡さない"""

    def __init__(self, out):
        self.out = out
        self.buf = ""
        self.stopped = False

    def feed(self, piece):
        if not self.out or self.stopped:
            return
        self.buf += piece
        while not self.stopped:
            cut = None
            for i, ch in enumerate(self.buf):
                if ch in "。！？!?\n" and self.buf[:i].count("[[") == self.buf[:i].count("]]"):
                    cut = i + 1
                    break
            if cut is None:
                return
            self._send(self.buf[:cut])
            self.buf = self.buf[cut:]

    def flush(self):
        if self.out and not self.stopped and self.buf.strip():
            self._send(self.buf)
        self.buf = ""

    def _send(self, sentence):
        if re.match(r"\s*\**\s*(Sources|出典|参考)\s*\**\s*[:：]", sentence):
            self.stopped = True                     # ここから下は出典の一覧なので読まない
            return
        if clean_for_speech(sentence):
            self.out(sentence)


# ------------------------------------------------------------------
# メイン
# ------------------------------------------------------------------
def _around(text, i, w):
    """呼び名のあとの言葉。あとに何もなければ前の言葉 (「今何時、ジャービス」)"""
    after = re.sub(r"^(さん|くん|ちゃん)", "", text[i + len(w):]).lstrip(" 、,。!！?？")
    return after or text[:i].rstrip(" 、,。!！?？")


def strip_wake(text, words=WAKE_WORDS):
    """呼び名があれば、残りの言葉を返す。呼ばれていなければ None"""
    for w in words:
        i = text.find(w)
        if i >= 0:
            return _around(text, i, w)
    return None


def who_called(text, assistants=None):
    """いちばん先に呼ばれた人の番号 (ASSISTANTS の何番目か) と、残りの言葉。
    誰も呼ばれていなければ (None, None)"""
    best = None
    for k, a in enumerate(assistants or ASSISTANTS):
        for w in a["wake"]:
            i = text.find(w)
            if i >= 0 and (best is None or i < best[0]):
                best = (i, k, w)
    if best is None:
        return None, None
    i, k, w = best
    return k, _around(text, i, w)


def without_names(text, assistants=None):
    """「ジャービスとアイリス、〜」から名前を全部外す"""
    for a in assistants or ASSISTANTS:
        for w in sorted(a["wake"], key=len, reverse=True):
            text = re.sub(re.escape(w) + r"(さん|くん|ちゃん)?(と|も|、|,)*", "", text)
    return text.strip(" 、,。!！?？")


# ------------------------------------------------------------------
# 記憶と学習 (会話から持ち主のことを覚えて、次から答えに生かす)
# ------------------------------------------------------------------
MEMORY_FILE = os.path.join(WORK_DIR, "memory.json")
MEMORY_MAX = 40                    # 覚えておく数。超えたら古いものから忘れる
LEARN_EVERY = 4                    # これだけ話したら、覚えることがないか振り返る
_memory_lock = threading.Lock()


def memory_load():
    try:
        with open(MEMORY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("facts"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"facts": []}


def memory_save(data):
    os.makedirs(WORK_DIR, exist_ok=True)
    tmp = MEMORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MEMORY_FILE)


def memory_facts():
    return [str(x.get("text", "")) for x in memory_load()["facts"] if x.get("text")]


def memory_prompt():
    facts = memory_facts()[-20:]
    if not facts:
        return ""
    return "(あなたが覚えている持ち主のこと。役に立つときだけ使う: " + " / ".join(facts) + ")\n"


def memory_add(text, source="会話"):
    text = re.sub(r"\s+", " ", str(text)).strip()[:120]
    if len(text) < 3:
        return False
    with _memory_lock:
        data = memory_load()
        if any(x.get("text") == text for x in data["facts"]):
            return False
        data["facts"].append({"text": text, "t": int(time.time()), "from": source})
        data["facts"] = data["facts"][-MEMORY_MAX:]
        memory_save(data)
    return True


def memory_remove(index):
    with _memory_lock:
        data = memory_load()
        if 0 <= index < len(data["facts"]):
            data["facts"].pop(index)
            memory_save(data)
            return True
    return False


SIDE_SYSTEM = """あなたは、持ち主専用の AI アシスタントたちの裏方です。
指示されたとおりの文章や JSON だけを書きます。前置き、説明、マークダウン、絵文字は書きません。"""


class SideBrain:
    """裏方の仕事 (学習や掲示板) をする Claude。一度に一つずつ、必要になってから起動する"""

    def __init__(self, limit=120):
        self.brain = None
        self.limit = limit
        self.lock = threading.Lock()

    def ask(self, text):
        if not self.lock.acquire(timeout=self.limit):
            raise BrainError("前の仕事がまだ終わっていません")
        try:
            if self.brain is None:
                self.brain = CodeBrain(Hands(None), system=SIDE_SYSTEM)
                self.brain.use_memory = False
                self.brain.use_context = False
                self.brain.LIMIT = self.limit
                self.brain.raise_timeout = True
            try:
                return self.brain.ask(text)
            except BrainError:
                self.stop()                        # 次は新しく起動しなおす
                self.brain = None
                raise
        finally:
            self.lock.release()

    def stop(self):
        if self.brain:
            self.brain.stop()


class Learner:
    """会話を少しずつためて、ときどき「持ち主について覚えておくこと」を Claude に選んでもらう"""

    def __init__(self, side):
        self.side = side
        self.buf = []
        self.lock = threading.Lock()
        self.busy = False
        self.last = ""             # 最後に学んだ結果 (画面に出す)

    def observe(self, user, reply):
        if not user or not reply:
            return
        with self.lock:
            self.buf.append(f"持ち主: {str(user)[:300]}\nAI: {clean_for_speech(str(reply))[:300]}")
            ready = len(self.buf) >= LEARN_EVERY
        if ready:
            self.learn_async()

    def feedback(self, reply, good):
        with self.lock:
            self.buf.append(f"(持ち主はこの答えを「{'良い' if good else 'いまいち'}」と言いました: {clean_for_speech(str(reply))[:200]})")
        self.learn_async()

    def pending(self):
        return len(self.buf)

    def learn_async(self):
        with self.lock:
            if self.busy or not self.buf:
                return
            self.busy = True
        threading.Thread(target=self._learn, daemon=True).start()

    def _learn(self):
        try:
            with self.lock:
                convo, self.buf = self.buf, []
            facts = memory_facts()
            known = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(facts)) or "(まだ何もない)"
            prompt = f"""(学習の仕事)
今わかっている持ち主のこと:
{known}

最近の会話:
{chr(10).join(convo)}

この会話から、これから先も役に立つ「持ち主についての事実、好み、習慣、答え方の好み」だけを選んでください。
- 新しく覚えることは、短い1文で「持ち主は〜」の形にする
- 古くなったことや間違っていたことは、番号で消す
- パスワード、カード番号、住所、電話番号などの秘密は覚えない
- 天気を聞いただけ、のような、その場かぎりのことは覚えない
- 覚えることがなければ空にする
JSON だけを書く: {{"add": ["..."], "remove": [番号]}}"""
            out = self.side.ask(prompt)
            m = re.search(r"\{.*\}", out, re.S)
            data = json.loads(m.group(0)) if m else {}
            removed = 0
            for n in sorted({int(x) for x in data.get("remove", []) if str(x).isdigit()}, reverse=True):
                if 1 <= n <= len(facts) and memory_remove(memory_facts().index(facts[n - 1])):
                    removed += 1
            added = [t for t in data.get("add", []) if isinstance(t, str) and memory_add(t)]
            self.last = f"{len(added)}個覚えて、{removed}個忘れました" if added or removed else "新しく覚えることはありませんでした"
            if added:
                print(f"  \033[90m(覚えました: {' / '.join(added)})\033[0m")
        except Exception as e:
            self.last = f"うまく学習できませんでした ({str(e)[:60]})"
        finally:
            self.busy = False


_SIDE = None
_LEARNER = None


def side_brain():
    global _SIDE
    if _SIDE is None:
        _SIDE = SideBrain()
    return _SIDE


def learner():
    global _LEARNER
    if _LEARNER is None:
        _LEARNER = Learner(side_brain())
    return _LEARNER


def main():
    ap = argparse.ArgumentParser(description="声で話せる自分専用 AI アシスタント")
    ap.add_argument("--wake", action="store_true", help="ずっと聞いていて「ジャービス」と呼ばれたら動く")
    ap.add_argument("--text", action="store_true", help="マイクを使わず文字だけでやりとりする")
    ap.add_argument("--brain", choices=["code", "api"], default="code",
                    help="code = Claude Code (Pro プランで動く) / api = Claude API (API キーが必要)")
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
    hands = Hands(voice)
    if args.brain == "api":
        import anthropic
        brain = Brain(anthropic.Anthropic(), hands)
        brain_name = f"Claude API ({MODEL})"
    else:
        try:
            brain = CodeBrain(hands)
        except BrainError:
            print("Claude Code が入っていません。ターミナルで次のコマンドを実行して入れてから、")
            print("claude と打ってログインし、もう一度起動してください。")
            print("  curl -fsSL https://claude.ai/install.sh | bash")
            return
        brain_name = "Claude Code (Pro プラン)"

    voice_name = {"voicevox": "VOICEVOX", "say": "Mac の声", "print": "なし (文字だけ)"}[voice.engine]
    print(f"[{NAME}] 声: {voice_name} / 耳: {'マイク' if ears else '文字'} / 頭脳: {brain_name}")
    if ears and args.wake:
        print(f"  「{NAME}、今何時？」のように呼びかけてください。Ctrl+C で終了")
    elif ears:
        print("  Enter を押してから話してください (文字を打って Enter でも OK)。Ctrl+C で終了")
    start_prefetch()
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

            if is_quit(text):
                voice.say("おやすみなさい。")
                break
            if is_reset(text):
                brain.reset()
                voice.say("会話を忘れました。")
                continue

            quick = quick_answer(text, hands)
            if quick:
                voice.say(quick)
                continue
            if args.brain == "code":
                print("  (考えています)", flush=True)
            if brain.streams:
                brain.ask(text, on_sentence=voice.say_async)       # できた文から話し始める
                voice.wait()
            else:
                voice.say(brain.ask(text))
        except KeyboardInterrupt:
            print()
            break
        except BrainError as e:
            msg = str(e)
            print(f"  (Claude Code のエラー: {msg})")
            if re.search(r"login|log in|/login|auth|credential|API key", msg, re.I):
                print("  Claude Code にログインできていません。ターミナルで claude と打ち、/login でログインしてください。")
                break
            voice.say("うまく答えられませんでした。")
        except Exception as e:
            if args.brain != "api":
                brain_stop(brain)
                raise
            handle_api_error(e, voice)
    brain_stop(brain)


def brain_stop(brain):
    """起動したままの Claude Code を止める"""
    if hasattr(brain, "stop"):
        brain.stop()


def handle_api_error(e, voice):
    import anthropic
    if isinstance(e, anthropic.AuthenticationError):
        print("\nClaude API にログインできていません。ANTHROPIC_API_KEY を設定してから、もう一度起動してください。")
        sys.exit(1)
    elif isinstance(e, anthropic.RateLimitError):
        voice.say("少し混み合っています。少し待ってからもう一度お願いします。")
    elif isinstance(e, anthropic.APIStatusError):
        print(f"  (Claude API のエラー {e.status_code}: {e.message})")
        voice.say("うまく答えられませんでした。")
    elif isinstance(e, anthropic.APIConnectionError):
        voice.say("インターネットにつながりません。")
    else:
        raise e


if __name__ == "__main__":
    main()
