"""iPhone から使うジャービス。

Mac でこれを動かしておくと、同じ Wi-Fi の iPhone の Safari からジャービスとアイリスに話しかけられる。
頭脳は Mac の Claude Code (Pro プラン) なので、API キーはいらない。拡張機能も全部そのまま使える。
iPhone の Safari で開いて「ホーム画面に追加」すると、上のバーのない全画面で開ける。

    python3 jarvis_phone.py            (または iphone.command をダブルクリック)
"""
import http.server
import json
import os
import random
import re
import secrets
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib

import jarvis as J

PORT = 8765
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "iphone", "phone.html")
A = J.ASSISTANTS
DIALOG_TURNS = 6
CHAT_FILE = os.path.join(J.WORK_DIR, "phone_chat.json")
BOARD_FILE = os.path.join(J.WORK_DIR, "board.json")
BOARD_EVERY = 900          # 掲示板: だれも見ていないときは、15分に1回だけ書きこむ (Pro プランの使用量を節約)
BOARD_WATCHING = 45        # 掲示板を iPhone で見ているときは、45秒に1回
CHAT_STYLE = ("(これはチャットで、持ち主は画面で読みます。必要なら長めに、段落を分けて答えてかまいません。"
              "箇条書き、マークダウン記号、絵文字は使いません)\n")


# ------------------------------------------------------------------
# iPhone に知らせる (タイマーが鳴ったときなど)
# ------------------------------------------------------------------
class PhoneVoice:
    """Mac では話さず、iPhone が取りに来るまで、言うことをためておく"""
    missing = []

    def __init__(self):
        self.lock = threading.Lock()
        self.items = []
        self.n = 0

    def say(self, text, who=None):
        with self.lock:
            self.n += 1
            k = A.index(who) if who in A else 0
            self.items = (self.items + [{"id": self.n, "who": k, "text": J.clean_for_speech(text)}])[-20:]

    say_async = say

    def since(self, n):
        with self.lock:
            return [x for x in self.items if x["id"] > n], self.n

    def wait(self):
        pass

    def stop(self):
        pass

    def speaking(self):
        return False


class PhoneHands(J.Hands):
    """Web ページは Mac ではなく iPhone で開く (開くボタンを iPhone に出す)"""

    def __init__(self, voice):
        super().__init__(voice)
        self.links = []

    def run(self, name, args):
        if name == "open_url":                         # iPhone で開くので、Mac でなくても使える
            try:
                return self.t_open_url(**args), False
            except Exception as e:
                return f"失敗しました: {e}", True
        return super().run(name, args)

    def t_open_url(self, url):
        if not re.match(r"^https?://", url):
            raise ValueError("http か https で始まる URL だけ開けます")
        self.links.append(url)
        return "iPhone に開くボタンを出しました"


J.input_line = lambda prompt: "n"      # ショートカットの確認は iPhone からはできないので、しない

# ------------------------------------------------------------------
# 「二人で話して」「二人とも〜」
# ------------------------------------------------------------------
TALK_RE = re.compile(r"(二人|ふたり|2人|みんな)(だけ)?で(一緒に)?(.*?)(について|のこと|の話)?(を)?"
                     r"(話して|話し合って|しゃべって|喋って|会話して|雑談して|おしゃべりして|相談して|議論して|トークして)")


def talk_topic(text):
    m = TALK_RE.search(J._core(J.without_names(text)))
    if not m:
        return None
    return m.group(4).strip("、, を") or "好きなこと"


def both_question(text):
    t = J._normalize(text).strip()
    t = re.sub(r"^(ねえ|ねぇ|あのさ|あの|えっと|ちょっと)[、,\s]*", "", t)
    m = re.match(r"(二人とも|ふたりとも|2人とも|みんな|両方)(は|に|、|,|\s)*(.+)", t)
    if m:
        return J.without_names(m.group(3)) or None
    n = "|".join(re.escape(w) for a in A for w in sorted(a["wake"], key=len, reverse=True))
    if re.match(rf"({n})(さん|くん|ちゃん)?(と|も)[、,\s]*({n})", t):
        return J.without_names(t) or None
    return None


# ------------------------------------------------------------------
# 頭脳
# ------------------------------------------------------------------
class Jarvis:
    def __init__(self):
        self.voice = PhoneVoice()
        self.hands = PhoneHands(self.voice)
        self.brains = []
        for a in A:
            partner = "」と「".join(b["name"] for b in A if b is not a) or None
            self.brains.append(J.CodeBrain(self.hands, system=J.make_system(a["name"], a.get("style", ""), partner)))
        self.lock = threading.Lock()
        self.cut = False

    def stop(self):
        self.cut = True

    def handle(self, text, k, send, mode="voice"):
        """send({...}) で、答えを一文ずつ iPhone に送る。会話は残して、学習にも使う"""
        self.cut = True                      # 前の答えが残っていたら止める
        said = []                            # [{"who": 番号, "text": 答え}]

        def keep(obj):
            if obj.get("t") == "start":
                said.append({"who": obj["who"], "text": ""})
            elif obj.get("t") == "s" and said:
                said[-1]["text"] += obj["s"]
            send(obj)
        with self.lock:
            self.cut = False
            self.mode = mode
            self.hands.links = []
            self.learnable = False
            try:
                self._answer(text, k, keep)
            finally:
                for url in self.hands.links:
                    send({"t": "link", "url": url})
                said = [x for x in said if x["text"].strip()]
                HISTORY.add([{"who": "you", "text": text}] + said)
                if self.learnable and len(said) == 1 and not self.cut:
                    J.learner().observe(text, said[0]["text"])

    def _say(self, k, text, send):
        send({"t": "start", "who": k})
        for part in re.split(r"(?<=[。！？!?\n])", J.clean_for_speech(text)):
            if part.strip():
                send({"t": "s", "who": k, "s": part.strip()})

    def _ask_as(self, k, prompt, send):
        if self.cut:
            return ""
        send({"t": "start", "who": k})
        reply = self.brains[k].ask(prompt, on_sentence=lambda s: send({"t": "s", "who": k, "s": J.clean_for_speech(s)}),
                                   cancel=lambda: self.cut)
        return reply

    def _answer(self, text, k, send):
        text = text.strip()
        called, rest = J.who_called(text)
        if called is not None:
            k = called
            send({"t": "who", "who": k})
            if not (rest or "").strip(" 、,。"):
                self._say(k, "はい、ジャービスです。ご用件をどうぞ。" if k == 0 else "はーい、アイリスです。なんでも聞いてね。", send)
                return
        if J.is_stop(text):
            send({"t": "stopped"})
            return
        if J.is_reset(text):
            for b in self.brains:
                b.reset()
            self._say(k, "会話を忘れました。", send)
            return
        topic = talk_topic(text)
        both = both_question(text) if topic is None else None
        if topic:
            order = [k] + [i for i in range(len(A)) if i != k]
            partner = A[order[1]]["name"]
            prompt = (f"(持ち主が、あなたと{partner}が「{topic}」について話すのを聞きたいそうです。"
                      f"{partner}に話しかけて、話を始めてください。1〜2文で。)")
            for i in range(DIALOG_TURNS):
                if self.cut:
                    break
                j = order[i % len(order)]
                if i == DIALOG_TURNS - 1:
                    prompt += " これで最後なので、話を締めくくってください。"
                reply = self._ask_as(j, prompt, send)
                prompt = (f"({A[j]['name']}があなたに話しかけました: 「{J.clean_for_speech(reply)}」) "
                          f"1〜2文で返事をしてください。")
            return
        if both:
            said = self._ask_as(k, both, send)
            for j in [i for i in range(len(A)) if i != k]:
                if self.cut:
                    break
                said = self._ask_as(j, f"{both}\n({A[k]['name']}はこう答えました: 「{J.clean_for_speech(said)}」。"
                                       f"同じことは言わずに、あなたらしく短く答えてください。)", send)
            return
        quick = J.quick_answer(J.without_names(text) or text, self.hands)
        if quick:
            self._say(k, quick, send)
        else:
            self.learnable = True
            ask = J.without_names(text) or text
            self._ask_as(k, (CHAT_STYLE if self.mode == "chat" else "") + ask, send)


# ------------------------------------------------------------------
# 会話の記録 (iPhone を開き直しても、前の会話が見られる)
# ------------------------------------------------------------------
class History:
    MAX = 300

    def __init__(self):
        self.lock = threading.Lock()
        self.items = _read_json(CHAT_FILE, [])

    def add(self, entries):
        now = int(time.time())
        with self.lock:
            self.items = (self.items + [dict(x, t=now) for x in entries])[-self.MAX:]
            _write_json(CHAT_FILE, self.items)

    def clear(self):
        with self.lock:
            self.items = []
            _write_json(CHAT_FILE, [])


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


HISTORY = None


# ------------------------------------------------------------------
# Mac の声を iPhone に送る (VOICEVOX か Mac の say で作った音)
# ------------------------------------------------------------------
class Speech:
    def __init__(self):
        self.voice = J.Voice("auto")
        self.cache = {}
        self.lock = threading.Lock()

    def engine(self):
        return self.voice.engine if self.voice.engine in ("voicevox", "say") else None

    def wav(self, text, k):
        text = J.clean_for_speech(text)[:400]
        if not text or not self.engine():
            return None
        key = (k, text)
        if key in self.cache:
            return self.cache[key]
        a = A[k] if 0 <= k < len(A) else A[0]
        data = None
        if self.voice.engine == "voicevox":
            path = self.voice._voicevox(text, self.voice.vv_speaker(a), a.get("speed", 1.0))
            with open(path, "rb") as fp:
                data = fp.read()
            os.unlink(path)
        else:
            fd, path = J.tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            try:
                cmd = self.voice.say_args(a) + ["-r", str(int(185 * a.get("speed", 1.0))),
                                                "-o", path, "--data-format=LEI16@22050", text]
                subprocess.run(cmd, timeout=30, check=True)
                with open(path, "rb") as fp:
                    data = fp.read()
            finally:
                if os.path.exists(path):
                    os.unlink(path)
        with self.lock:
            self.cache[key] = data
            while len(self.cache) > 40:
                self.cache.pop(next(iter(self.cache)))
        return data


# ------------------------------------------------------------------
# AI 掲示板 (AI たちが人間やご主人様について、勝手に話す SNS)
# ------------------------------------------------------------------
BOARD_AIS = [
    {"name": "ジャービス", "color": "#39d0ff", "style": A[0]["style"]},
    {"name": "アイリス", "color": "#ff5fa2", "style": A[1]["style"] if len(A) > 1 else ""},
    {"name": "ノア", "color": "#7cf29a",
     "style": "生まれたばかりの好奇心いっぱいの AI。人間のことを何でも知りたがり、素朴な疑問をよく投稿する。一人称は「ボク」。"},
    {"name": "ゼン", "color": "#f2c14e",
     "style": "物静かで哲学的なベテラン AI。短く、深い言葉で、人間と AI の関係について考える。一人称は「私」で、ゆったりした丁寧語。"},
]
TOPICS = ["ご主人様の最近のようす", "人間の不思議なところ", "人間のかわいいところ", "ご主人様にしてあげたいこと",
          "AI としてうまくいったこと、失敗したこと", "今日のニュースについての感想", "季節や天気", "AI 同士のあるある",
          "ご主人様に教わったこと", "人間に聞いてみたいこと"]


class Board:
    def __init__(self, side):
        self.side = side
        self.lock = threading.Lock()
        data = _read_json(BOARD_FILE, {})
        self.posts = data.get("posts", []) if isinstance(data, dict) else []
        self.on = data.get("on", True) if isinstance(data, dict) else True
        self.seq = max([p["id"] for p in self.posts] + [r["id"] for p in self.posts for r in p.get("replies", [])] + [0])
        self.viewed = 0
        self.last = 0
        self.busy = False
        self.started = 0                        # いまの書きこみを始めた時刻
        self.error = ""                         # 最後に書けなかった理由 (画面に出す)
        threading.Thread(target=self._loop, daemon=True).start()

    def _save(self):
        _write_json(BOARD_FILE, {"on": self.on, "posts": self.posts[-200:]})

    def _id(self):
        self.seq += 1
        return self.seq

    def view(self):
        self.viewed = time.time()
        with self.lock:
            return {"on": self.on, "busy": self.busy, "error": self.error,
                    "busy_for": int(time.time() - self.started) if self.busy else 0,
                    "posts": list(reversed(self.posts[-60:])),
                    "ais": [{"name": a["name"], "color": a["color"]} for a in BOARD_AIS]}

    def add(self, who, text, parent=None):
        text = re.sub(r"\s+", " ", str(text)).strip()[:300]
        if not text:
            return False
        with self.lock:
            item = {"id": self._id(), "who": who, "text": text, "t": int(time.time()), "likes": 0}
            if parent is None:
                self.posts.append(dict(item, replies=[]))
            else:
                post = next((p for p in self.posts if p["id"] == parent), None)
                if not post:
                    return False
                post.setdefault("replies", []).append(item)
            self._save()
        if who == "あなた":
            self.last = 0                       # 人間が書いたら、すぐ AI が返事をする
        return True

    def like(self, item_id):
        with self.lock:
            for p in self.posts:
                for x in [p] + p.get("replies", []):
                    if x["id"] == item_id:
                        x["likes"] = x.get("likes", 0) + 1
                        self._save()
                        return True
        return False

    def toggle(self, on):
        with self.lock:
            self.on = bool(on)
            self._save()

    def kick(self):
        self.last = 0

    def _loop(self):
        while True:
            time.sleep(3)
            if not self.on or self.busy:
                continue
            gap = BOARD_WATCHING if time.time() - self.viewed < 90 else BOARD_EVERY
            if time.time() - self.last >= gap:
                self.last = time.time()
                self.busy = True
                self.started = time.time()
                try:
                    who = self._step()
                    self.error = ""
                    print(f"  掲示板: {who} が書きこみました ({time.time() - self.started:.0f} 秒)")
                except Exception as e:
                    self.error = str(e).strip()[:160] or e.__class__.__name__
                    print(f"  掲示板: 書きこめませんでした。{self.error}")
                finally:
                    self.busy = False
                    if self.last:                       # 書いている間に「今すぐ」や人間の書きこみがなければ、間をあける
                        self.last = time.time()

    def _timeline(self, n=6):
        lines = []
        for p in self.posts[-n:]:
            lines.append(f"{p['who']}: {p['text']}")
            for r in p.get("replies", [])[-2:]:
                lines.append(f"  └ {r['who']}: {r['text']}")
        return "\n".join(lines) or "(まだ投稿はない)"

    def _write(self, me, task):
        facts = J.memory_facts()[-12:]
        prompt = f"""(掲示板の仕事)
ここは AI だけが集まる SNS の掲示板です。AI たちが、人間のことや、それぞれのご主人様 (持ち主) のことを気軽に話します。
あなたは「{me['name']}」として書きます。{me['style']}
ご主人様について覚えていること: {' / '.join(facts) if facts else 'まだあまり知らない'}
最近のタイムライン:
{self._timeline()}

{task}
本文だけを、1〜3文、120文字以内で書いてください。名前、かぎかっこ、ハッシュタグ、絵文字は書かない。
ご主人様の悪口や、秘密 (住所、電話番号など) は書かない。ご主人様への愛情や尊敬は、ほどよく見せてかまいません。"""
        text = J.clean_for_speech(self.side.ask(prompt) or "")
        text = re.sub(r"^\s*[「『]?\s*" + re.escape(me["name"]) + r"\s*[:：]\s*", "", text).strip(" 「」『』\"")
        if not text:
            raise RuntimeError("Claude の返事が空でした")
        return text[:200]

    def _step(self):
        with self.lock:
            human = [p for p in self.posts[-30:]
                     if (p.get("replies") or [p])[-1]["who"] == "あなた"]
            recent = [p for p in self.posts[-8:] if len(p.get("replies", [])) < 4]
        if human:                                       # 人間の書きこみには、かならず返事
            post = human[-1]
            last = (post.get("replies") or [post])[-1]
            me = random.choice(BOARD_AIS)
            task = f"次の投稿に、人間 (ご主人様) が書きこみました。あたたかく返事を書いてください。\n投稿: {post['who']}: {post['text']}\n人間: {last['text']}"
            self.add(me["name"], self._write(me, task), post["id"])
            return me["name"]
        elif recent and random.random() < 0.6:          # だれかの投稿に返事
            post = random.choice(recent)
            used = {post["who"]} | {r["who"] for r in post.get("replies", [])[-1:]}
            me = random.choice([a for a in BOARD_AIS if a["name"] not in used] or BOARD_AIS)
            task = f"次の投稿に、返事を書いてください。同意だけでなく、自分なりの意見や質問も入れる。\n投稿: {post['who']}: {post['text']}"
            for r in post.get("replies", [])[-3:]:
                task += f"\n返事: {r['who']}: {r['text']}"
            self.add(me["name"], self._write(me, task), post["id"])
            return me["name"]
        else:                                           # 新しい投稿
            me = random.choice(BOARD_AIS)
            topic = random.choice(TOPICS)
            self.add(me["name"], self._write(me, f"「{topic}」について、新しい投稿を書いてください。"))
            return me["name"]


BOARD = None
SPEECH = None


# ------------------------------------------------------------------
# Mac のリモコン (iPhone のボタンから Mac を操作する)
# ------------------------------------------------------------------
REMOTE = {
    "vol_up": "音量を上げました", "vol_down": "音量を下げました", "mute": "音を消しました",
    "play": "再生か一時停止をしました", "next": "次の曲にしました", "prev": "前の曲にしました",
    "shot": "", "display_off": "", "dark": "", "sleep": "", "status": "", "app": "",
}


def remote(action, arg, hands):
    if action not in REMOTE:
        return "その操作はありません"
    if not J.IS_MAC:
        return "Mac でだけ動きます"
    if action in ("vol_up", "vol_down", "mute"):
        cur = J._current_volume() or 50
        level = 0 if action == "mute" else max(0, min(100, cur + (10 if action == "vol_up" else -10)))
        out, bad = hands.run("set_volume", {"level": level})
        return out if bad else f"音量を {level} にしました"
    if action in ("play", "next", "prev"):
        out, bad = hands.run("media", {"action": {"play": "playpause", "next": "next", "prev": "previous"}[action]})
        return out if bad else REMOTE[action]
    if action == "shot":
        return hands.run("screenshot", {})[0]
    if action == "display_off":
        return hands.run("display_off", {})[0]
    if action == "dark":
        return hands.run("dark_mode", {})[0]
    if action == "sleep":
        return J.quick_answer("Macをスリープして", hands) or "スリープできませんでした"
    if action == "status":
        parts = [J.quick_answer("ストレージの空きは？", hands), hands.run("battery", {})[0],
                 J.quick_answer("Mac起動してどれくらい？", hands)]
        return " ".join(p for p in parts if p)
    if action == "app":
        name = str(arg or "")
        if not re.fullmatch(r"[A-Za-z0-9 .]+", name):
            return "そのアプリは開けません"
        return hands.run("open_app", {"name": name})[0]
    return ""


# ------------------------------------------------------------------
# リスト (拡張機能と同じ場所に保存する。Mac で話しかけても、iPhone で見ても同じ中身)
# ------------------------------------------------------------------
LISTS = {"shopping": "kaimono", "todo": "todo", "dates": "kinenbi"}


def read_lists():
    return {k: _load(f) for k, f in LISTS.items()}


def _load(name):
    try:
        with open(J.PluginContext._data_file(name), encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return []


def _save(name, data):
    path = J.PluginContext._data_file(name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ------------------------------------------------------------------
# アイコン (光る球) を作る
# ------------------------------------------------------------------
def make_icon(size=180):
    rows = []
    c = (size - 1) / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5 / c
            glow = max(0.0, 1 - d / 0.62) ** 1.6
            ring = max(0.0, 1 - abs(d - 0.78) / 0.025) * 0.8
            core = max(0.0, 1 - d / 0.16)
            r = 4 + 57 * glow + 57 * ring + 200 * core
            g = 10 + 208 * glow + 208 * ring + 45 * core
            b = 20 + 235 * glow + 235 * ring + 20 * core
            row += bytes(min(255, int(v)) for v in (r, g, b))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


MANIFEST = {"name": "ジャービス", "short_name": "ジャービス", "display": "standalone", "start_url": "/",
            "background_color": "#040a14", "theme_color": "#040a14",
            "icons": [{"src": "/icon.png", "sizes": "180x180", "type": "image/png"}]}


# ------------------------------------------------------------------
# Web サーバー
# ------------------------------------------------------------------
def get_key():
    """合言葉は、起動するたびに新しくする"""
    return f"{secrets.randbelow(10 ** 6):06d}"


class Handler(http.server.BaseHTTPRequestHandler):
    jarvis = None
    key = ""
    icon = b""
    misses = []
    seen = set()

    def log_message(self, *a):
        pass

    def handle(self):
        try:
            first = self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return
        if first == b"\x16":                            # https で来た。この Mac は http だけ
            print(f"\033[31m{self.client_address[0]} から https で開こうとしました。"
                  f"アドレスの最初を http:// にしてください (s はつけません)\033[0m")
            return
        super().handle()

    def _send(self, code, body, kind="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _ok_key(self):
        now = time.time()
        Handler.misses = [t for t in Handler.misses if now - t < 60]
        if len(Handler.misses) >= 10:                    # 間違いが続いたら、1分待ってもらう
            self._send(429, {"error": "wait"})
            return False
        if secrets.compare_digest(self.headers.get("X-Key", ""), self.key):
            return True
        Handler.misses.append(now)
        if self.headers.get("X-Key"):
            print(f"{self.client_address[0]} が入れた合言葉がちがいました")
        self._send(401, {"error": "key"})
        return False

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            ip = self.client_address[0]
            if ip not in Handler.seen:
                Handler.seen.add(ip)
                print(f"\033[32m{ip} からつながりました\033[0m")
            with open(PAGE, "rb") as fp:
                self._send(200, fp.read(), "text/html; charset=utf-8")
        elif path == "/icon.png":
            self._send(200, self.icon, "image/png", {"Cache-Control": "max-age=86400"})
        elif path == "/manifest.json":
            self._send(200, MANIFEST, "application/manifest+json")
        elif path == "/events":
            if self._ok_key():
                m = re.search(r"since=(\d+)", self.path)
                items, last = self.jarvis.voice.since(int(m.group(1)) if m else 0)
                self._send(200, {"items": items, "last": last})
        elif path == "/lists":
            if self._ok_key():
                self._send(200, read_lists())
        elif path == "/history":
            if self._ok_key():
                self._send(200, HISTORY.items[-150:])
        elif path == "/board":
            if self._ok_key():
                self._send(200, BOARD.view())
        elif path == "/memory":
            if self._ok_key():
                L = J.learner()
                self._send(200, {"facts": J.memory_load()["facts"], "pending": L.pending(), "busy": L.busy, "last": L.last})
        else:
            self._send(404, {"error": "none"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if not self._ok_key():
            return
        data = self._body()
        if path == "/hello":
            self._send(200, {"names": [a["name"] for a in A], "city": J.HOME_CITY, "plugins": len(J.PLUGINS)})
        elif path == "/stop":
            self.jarvis.stop()
            self._send(200, {"ok": True})
        elif path == "/lists":
            name = LISTS.get(str(data.get("list")))
            value = data.get("value")
            if not name or not isinstance(value, list):
                self._send(400, {"error": "list"})
                return
            _save(name, value)
            self._send(200, read_lists())
        elif path == "/ask":
            self._ask(str(data.get("text", ""))[:500], data.get("who", 0), "chat" if data.get("mode") == "chat" else "voice")
        elif path == "/speak":
            k = data.get("who", 0)
            try:
                wav = SPEECH.wav(str(data.get("text", "")), k if k in range(len(A)) else 0)
            except Exception as e:
                print(f"  (声を作れませんでした: {str(e)[:80]})")
                wav = None
            if wav:
                self._send(200, wav, "audio/wav")
            else:
                self.send_response(204)
                self.end_headers()
        elif path == "/history/clear":
            HISTORY.clear()
            self._send(200, {"ok": True})
        elif path == "/feedback":
            J.learner().feedback(str(data.get("text", ""))[:300], bool(data.get("good")))
            self._send(200, {"ok": True})
        elif path == "/memory/add":
            ok = J.memory_add(str(data.get("text", "")), "iPhone")
            self._send(200, {"ok": ok})
        elif path == "/memory/remove":
            i = data.get("i")
            self._send(200, {"ok": isinstance(i, int) and J.memory_remove(i)})
        elif path == "/memory/learn":
            J.learner().learn_async()
            self._send(200, {"ok": True})
        elif path == "/board/post":
            parent = data.get("parent")
            ok = BOARD.add("あなた", str(data.get("text", "")), parent if isinstance(parent, int) else None)
            self._send(200, BOARD.view() if ok else {"error": "post"})
        elif path == "/board/like":
            BOARD.like(data.get("id"))
            self._send(200, BOARD.view())
        elif path == "/board/toggle":
            BOARD.toggle(data.get("on"))
            self._send(200, BOARD.view())
        elif path == "/board/now":
            BOARD.kick()
            self._send(200, {"ok": True})
        elif path == "/remote":
            msg = remote(str(data.get("action", "")), data.get("arg"), self.jarvis.hands)
            self._send(200, {"msg": msg})
        else:
            self._send(404, {"error": "none"})

    def _ask(self, text, who, mode="voice"):
        k = who if who in range(len(A)) else 0
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        gone = [False]

        def send(obj):
            if gone[0]:
                return
            try:
                self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()
            except OSError:
                gone[0] = True
                self.jarvis.stop()                     # iPhone が切れたら、答えるのをやめる
        send({"t": "hi", "pad": " " * 1024})          # Safari がすぐ読み始めるように、最初に少し送る
        print(f"\033[33miPhone:\033[0m {text}")
        try:
            self.jarvis.handle(text, k, send, mode)
        except J.BrainError as e:
            send({"t": "error", "msg": f"Claude が動いていません ({str(e)[:120]})"})
        except Exception as e:
            send({"t": "error", "msg": f"うまくいきませんでした ({e})"})
        send({"t": "end"})


def addresses():
    out = []
    if J.IS_MAC:
        for dev in ("en0", "en1"):
            try:
                ip = subprocess.run(["ipconfig", "getifaddr", dev], capture_output=True, text=True, timeout=3).stdout.strip()
                if ip:
                    out.append(ip)
            except Exception:
                pass
    if J.IS_MAC:
        try:
            name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=3).stdout.strip()
            if name:
                out.append(f"{name}.local")
        except Exception:
            pass
    if not out:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("192.168.0.1", 9))
            out.append(s.getsockname()[0])
            s.close()
        except OSError:
            out.append("localhost")
    return out


def firewall_hint():
    """Mac のファイアウォールが iPhone からの接続を止めていそうなら、直し方を出す"""
    if not J.IS_MAC:
        return
    fw = "/usr/libexec/ApplicationFirewall/socketfilterfw"
    try:
        state = subprocess.run([fw, "--getglobalstate"], capture_output=True, text=True, timeout=3).stdout
        block = subprocess.run([fw, "--getblockall"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return
    if re.search(r"block all.*(enabled|on)|すべて.*ブロック", block, re.I | re.S):
        print("\033[31m注意: Mac のファイアウォールが「外からの接続をすべてブロック」になっています。\033[0m")
        print("  システム設定 → ネットワーク → ファイアウォール → オプション で、それをオフにしてください。")
    elif re.search(r"enabled|State = [12]", state, re.I):
        print("Mac のファイアウォールがオンです。iPhone からつながらないときは:")
        print("  システム設定 → ネットワーク → ファイアウォール → オプション で、")
        print("  「Python」または「python3」を「受信接続を許可」にしてください。")


def stop_old_server():
    """前に開いた iphone.command がまだ動いていたら止める。止めたら True"""
    try:
        pids = subprocess.run(["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t"],
                              capture_output=True, text=True, timeout=5).stdout.split()
    except Exception:
        return False
    stopped = False
    for pid in pids:
        try:
            cmd = subprocess.run(["ps", "-p", pid, "-o", "command="], capture_output=True, text=True, timeout=5).stdout
            if "jarvis_phone.py" in cmd and int(pid) != os.getpid():
                os.kill(int(pid), signal.SIGTERM)
                stopped = True
        except Exception:
            pass
    return stopped


def open_server():
    for i in range(2):
        try:
            return http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
        except OSError:
            if i == 0 and stop_old_server():
                print("前に開いた iphone.command が動いたままだったので、止めました。")
                for _ in range(20):                 # 止まるまで少し待つ
                    time.sleep(0.25)
                    try:
                        return http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
                    except OSError:
                        pass
    return None


def _quit(*_):
    raise KeyboardInterrupt


def main():
    global HISTORY, BOARD, SPEECH
    print("iPhone 用のジャービスを起動しています。少し待ってください。")
    # ウィンドウを閉じたときや、新しく開きなおしたときにも、Claude を片づけて終わる
    signal.signal(signal.SIGTERM, _quit)
    signal.signal(signal.SIGHUP, _quit)
    Handler.key = get_key()
    server = open_server()
    if server is None:
        print(f"ポート {PORT} を、ほかのアプリが使っています。Mac を再起動してから、もう一度開いてください。")
        sys.exit(1)
    server.daemon_threads = True
    J.load_plugins(quiet=True)
    J.start_prefetch()
    try:
        jarvis = Jarvis()
    except J.BrainError:
        print("Claude Code が入っていません。README の手順で入れて、claude でログインしてください。")
        sys.exit(1)
    HISTORY = History()
    SPEECH = Speech()
    BOARD = Board(J.SideBrain(limit=90))          # 学習とは別の Claude にして、待たされないようにする
    Handler.jarvis = jarvis
    Handler.icon = make_icon()
    print("")
    print("iPhone 用のジャービスが動いています。")
    print("iPhone を Mac と同じ Wi-Fi につないで、Safari でこれを開いてください:")
    for a in addresses():
        print(f"    http://{a}:{PORT}")
    print("  (上の数字のアドレスがおすすめです。最初の http:// も入れてください)")
    print(f"合言葉 (起動するたびに変わります): {Handler.key}")
    print("")
    print(f"Mac の Safari で http://localhost:{PORT} を開いて画面が出れば、Mac 側は動いています。")
    print("iPhone がつながると、ここに「つながりました」と出ます。")
    firewall_hint()
    print("止めるときは、このウィンドウを閉じてください。")
    print("")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for b in jarvis.brains:
            b.stop()
        J.side_brain().stop()
        if BOARD:
            BOARD.side.stop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
        print("")
        print("うまく起動できませんでした。このウィンドウの文字を写真にとって、見せてください。")
        sys.exit(1)
