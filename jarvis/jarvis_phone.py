"""iPhone から使うジャービス。

Mac でこれを動かしておくと、同じ Wi-Fi の iPhone の Safari からジャービスとアイリスに話しかけられる。
頭脳は Mac の Claude Code (Pro プラン) なので、API キーはいらない。拡張機能も全部そのまま使える。
iPhone の Safari で開いて「ホーム画面に追加」すると、上のバーのない全画面で開ける。

    python3 jarvis_phone.py            (または iphone.command をダブルクリック)
"""
import http.server
import json
import os
import re
import secrets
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
KEY_FILE = os.path.join(J.WORK_DIR, "phone_key.txt")
A = J.ASSISTANTS
DIALOG_TURNS = 6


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

    def handle(self, text, k, send):
        """send({...}) で、答えを一文ずつ iPhone に送る"""
        self.cut = True                      # 前の答えが残っていたら止める
        with self.lock:
            self.cut = False
            self.hands.links = []
            try:
                self._answer(text, k, send)
            finally:
                for url in self.hands.links:
                    send({"t": "link", "url": url})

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
            self._ask_as(k, J.without_names(text) or text, send)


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
    try:
        with open(KEY_FILE) as fp:
            key = fp.read().strip()
        if re.fullmatch(r"\d{6}", key):
            return key
    except OSError:
        pass
    os.makedirs(J.WORK_DIR, exist_ok=True)
    key = f"{secrets.randbelow(10 ** 6):06d}"
    with open(KEY_FILE, "w") as fp:
        fp.write(key)
    return key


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
            self._ask(str(data.get("text", ""))[:500], data.get("who", 0))
        else:
            self._send(404, {"error": "none"})

    def _ask(self, text, who):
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
            self.jarvis.handle(text, k, send)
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


def main():
    J.load_plugins(quiet=True)
    J.start_prefetch()
    try:
        jarvis = Jarvis()
    except J.BrainError:
        print("Claude Code が入っていません。README の手順で入れて、claude でログインしてください。")
        sys.exit(1)
    Handler.jarvis = jarvis
    Handler.key = get_key()
    Handler.icon = make_icon()
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print(f"ポート {PORT} が使われています。iphone.command がもう動いていないか、ほかのウィンドウを確かめてください。")
        sys.exit(1)
    server.daemon_threads = True
    print("")
    print("iPhone 用のジャービスが動いています。")
    print("iPhone を Mac と同じ Wi-Fi につないで、Safari でこれを開いてください:")
    for a in addresses():
        print(f"    http://{a}:{PORT}")
    print("  (上の数字のアドレスがおすすめです。最初の http:// も入れてください)")
    print(f"合言葉 (最初の1回だけ入れます): {Handler.key}")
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


if __name__ == "__main__":
    main()
