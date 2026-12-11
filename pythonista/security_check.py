# -*- coding: utf-8 -*-
"""
最強セキュリティチェッカー（Pythonista 3 用）

自分のパスワード・届いたリンク・よく使うサイトの安全度を調べるツール。
メニューから選ぶだけで使える。PC の Python でも動く（入力は文字で受け付ける）。

1. パスワード漏洩チェック  : 過去の流出データに含まれていないか調べる
                              （パスワードそのものは送らない。SHA-1 の先頭5文字だけ
                               Have I Been Pwned に送る）
2. リンク安全チェック      : SMS やメールで届いた URL がフィッシングっぽいか判定
3. サイト安全チェック      : SSL 証明書の期限・セキュリティ設定（ヘッダー）を調べる
4. 強いパスワードを作る    : ランダムで強いパスワードを作ってコピー

※ どの判定も「既知の危険サインがあるか」を見る目安で、安全を保証するものではない。
"""

import hashlib
import ipaddress
import re
import secrets
import socket
import ssl
import string
import time
from urllib.parse import urljoin, urlsplit

try:
    import requests
except ImportError:  # requests が無い環境向け
    requests = None

try:
    import clipboard
    import console
    import dialogs
    PYTHONISTA = True
except ImportError:
    PYTHONISTA = False

UA = {"User-Agent": "SecurityCheck/1.0 (Pythonista)"}
TIMEOUT = 10


# ============================================================
# 画面まわり（Pythonista とそれ以外で切り替え）
# ============================================================
class Cancelled(Exception):
    pass


def ask_text(title, placeholder=""):
    if PYTHONISTA:
        try:
            value = dialogs.input_alert(title, "", placeholder, "OK")
        except KeyboardInterrupt:
            raise Cancelled()
    else:
        value = input(title + ": ")
    value = (value or "").strip()
    if not value:
        raise Cancelled()
    return value


def ask_password(title):
    if PYTHONISTA:
        try:
            value = dialogs.password_alert(
                title, "パスワードそのものは送りません（暗号化した値の先頭5文字だけ照会）", "", "チェック")
        except KeyboardInterrupt:
            raise Cancelled()
    else:
        import getpass
        value = getpass.getpass(title + ": ")
    if not value:
        raise Cancelled()
    return value


def choose(title, items):
    if PYTHONISTA:
        try:
            return dialogs.list_dialog(title, items)
        except KeyboardInterrupt:
            return None
    print("\n" + title)
    for i, item in enumerate(items, 1):
        print("  {}. {}".format(i, item))
    raw = input("番号 (空で終了): ").strip()
    if raw.isdigit() and 1 <= int(raw) <= len(items):
        return items[int(raw) - 1]
    return None


def confirm(title, message):
    if PYTHONISTA:
        try:
            return dialogs.alert(title, message, "はい", "いいえ", hide_cancel_button=True) == 1
        except KeyboardInterrupt:
            return False
    return input("{} {} (y/n): ".format(title, message)).strip().lower().startswith("y")


def copy(text):
    if PYTHONISTA:
        clipboard.set(text)
        console.hud_alert("コピーしました")
        return True
    return False


COLORS = {
    "safe": (0.1, 0.65, 0.3),
    "warn": (0.9, 0.6, 0.0),
    "danger": (0.9, 0.15, 0.15),
    "info": (0.3, 0.5, 0.95),
}
ANSI = {"safe": "\033[32m", "warn": "\033[33m", "danger": "\033[31m", "info": "\033[34m"}
MARK = {"safe": "✅", "warn": "⚠️", "danger": "🚨", "info": "ℹ️"}


def say(level, text):
    line = "{} {}".format(MARK[level], text)
    if PYTHONISTA:
        console.set_color(*COLORS[level])
        print(line)
        console.set_color()
    else:
        print(ANSI[level] + line + "\033[0m")


def heading(text):
    print("\n" + "=" * 32)
    print(text)
    print("=" * 32)


def busy(on):
    if PYTHONISTA:
        (console.show_activity if on else console.hide_activity)()


def need_requests():
    if requests is None:
        say("danger", "requests モジュールが無いのでネット検索ができません")
        return False
    return True


# ============================================================
# 1. パスワード漏洩チェック + 強さ
# ============================================================
COMMON_WORDS = [
    "password", "passw0rd", "qwerty", "iloveyou", "admin", "letmein", "welcome",
    "monkey", "dragon", "master", "login", "abc123", "111111", "123456", "000000",
    "pokemon", "sakura", "roblox", "minecraft", "baseball", "soccer",
]
SEQUENCES = [
    "0123456789", "abcdefghijklmnopqrstuvwxyz", "qwertyuiop", "asdfghjkl", "zxcvbnm",
]


def has_sequence(pw, length=4):
    low = pw.lower()
    for seq in SEQUENCES:
        for src in (seq, seq[::-1]):
            for i in range(len(src) - length + 1):
                if src[i:i + length] in low:
                    return True
    return False


def password_strength(pw):
    """(点数 0-100, 指摘リスト) を返す"""
    notes = []
    pools = [
        (string.ascii_lowercase, 26, "小文字"),
        (string.ascii_uppercase, 26, "大文字"),
        (string.digits, 10, "数字"),
    ]
    size = 0
    missing = []
    for chars, n, name in pools:
        if any(c in chars for c in pw):
            size += n
        else:
            missing.append(name)
    if any(not c.isalnum() for c in pw):
        size += 32
    else:
        missing.append("記号")
    if any(ord(c) > 127 for c in pw):
        size += 100

    import math
    bits = len(pw) * math.log2(size) if size else 0

    if len(pw) < 8:
        notes.append("短すぎます（最低12文字がおすすめ）")
    elif len(pw) < 12:
        notes.append("もう少し長く（12文字以上）すると安心です")
    if missing:
        notes.append("入っていない種類: " + "・".join(missing))
    low = pw.lower()
    if any(w in low for w in COMMON_WORDS):
        notes.append("よく使われる単語が入っています")
        bits *= 0.5
    if has_sequence(pw):
        notes.append("1234 や abcd のような並びが入っています")
        bits *= 0.7
    if re.search(r"(.)\1\1", pw):
        notes.append("同じ文字が3回以上続いています")
        bits *= 0.8
    if re.search(r"(19|20)\d{2}", pw) or re.search(r"(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", pw):
        notes.append("誕生日や年号っぽい数字が入っています")
        bits *= 0.85

    score = max(0, min(100, int(bits / 80 * 100)))
    return score, notes


def pwned_count(pw):
    """流出回数を返す。確認できなければ None"""
    digest = hashlib.sha1(pw.encode("utf-8")).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    headers = dict(UA)
    headers["Add-Padding"] = "true"
    r = requests.get("https://api.pwnedpasswords.com/range/" + prefix,
                     headers=headers, timeout=TIMEOUT)
    r.raise_for_status()
    for line in r.text.splitlines():
        part, _, count = line.partition(":")
        if part.strip() == suffix:
            n = int(count.strip() or 0)
            return n  # パディング行は 0
    return 0


def check_password(pw):
    """パスワードを受け取って結果だけ返す（パスワードはこの関数の外に持ち出さない）"""
    score, notes = password_strength(pw)
    count, error = None, None
    if requests is not None:
        try:
            count = pwned_count(pw)
        except Exception as e:
            error = type(e).__name__
    return score, notes, count, error


def run_password_check():
    heading("🔑 パスワード漏洩チェック")
    busy(True)
    try:
        score, notes, count, error = check_password(ask_password("調べたいパスワード"))
    finally:
        busy(False)

    if count:
        score = min(score, 5)
        notes.insert(0, "流出済みのパスワードは、見た目が強くても辞書攻撃ですぐ破られます")
    if score >= 75:
        say("safe", "強さの目安: {}/100 かなり強い".format(score))
    elif score >= 45:
        say("warn", "強さの目安: {}/100 ふつう".format(score))
    else:
        say("danger", "強さの目安: {}/100 弱い".format(score))
    for n in notes:
        say("info", n)

    if requests is None:
        need_requests()
    elif error:
        say("warn", "漏洩チェックに失敗しました: {}".format(error))
    elif count:
        say("danger", "このパスワードは過去の流出データに {:,} 回出ています".format(count))
        say("danger", "このパスワードを使っているサービスで、今すぐ別のものに変えてください")
    else:
        say("safe", "既知の流出データには見つかりませんでした")
        say("info", "見つからない＝絶対安全、ではありません。使い回しはしないでください")
    if count is not None:
        say("info", "送ったのは暗号化した値（SHA-1）の先頭5文字だけです")


# ============================================================
# 2. リンク安全チェック（フィッシング判定）
# ============================================================
SHORTENERS = {
    "bit.ly", "t.co", "tinyurl.com", "goo.gl", "is.gd", "ow.ly", "buff.ly",
    "cutt.ly", "rebrand.ly", "shorturl.at", "x.gd", "t.ly", "lin.ee", "amzn.to",
}
RISKY_TLDS = {
    "zip", "mov", "xyz", "top", "click", "tk", "ml", "ga", "cf", "gq", "work",
    "loan", "icu", "cn", "buzz", "rest", "cyou", "sbs", "shop", "live", "vip",
}
# ブランド名: 本物のドメイン
BRANDS = {
    "amazon": ["amazon.co.jp", "amazon.com", "amazon.jp", "amazonaws.com", "amazon-adsystem.com"],
    "apple": ["apple.com", "icloud.com", "apple.co", "mzstatic.com"],
    "icloud": ["icloud.com", "apple.com"],
    "google": ["google.com", "google.co.jp", "googleusercontent.com", "gstatic.com",
               "googleapis.com", "youtube.com"],
    "rakuten": ["rakuten.co.jp", "rakuten.com", "rakuten.ne.jp", "rakuten-card.co.jp",
                "rakuten-bank.co.jp", "rakuten-sec.co.jp"],
    "paypay": ["paypay.ne.jp", "paypay-card.co.jp", "paypay-bank.co.jp"],
    "mufg": ["mufg.jp", "bk.mufg.jp"],
    "smbc": ["smbc.co.jp", "smbc-card.com"],
    "mizuho": ["mizuhobank.co.jp", "mizuho-fg.co.jp"],
    "japanpost": ["japanpost.jp"],
    "jppost": ["japanpost.jp"],
    "sagawa": ["sagawa-exp.co.jp"],
    "yamato": ["kuronekoyamato.co.jp", "yamato-hd.co.jp"],
    "kuroneko": ["kuronekoyamato.co.jp"],
    "docomo": ["docomo.ne.jp", "nttdocomo.co.jp"],
    "softbank": ["softbank.jp", "softbank.co.jp"],
    "microsoft": ["microsoft.com", "live.com", "office.com", "microsoftonline.com", "outlook.com"],
    "paypal": ["paypal.com"],
    "netflix": ["netflix.com"],
    "instagram": ["instagram.com"],
    "facebook": ["facebook.com"],
    "roblox": ["roblox.com", "rbxcdn.com"],
    "line": ["line.me", "line-apps.com"],
    "nintendo": ["nintendo.com", "nintendo.co.jp", "nintendo.net"],
    "playstation": ["playstation.com", "sony.com"],
    "aeon": ["aeon.co.jp", "aeon.com"],
    "jcb": ["jcb.co.jp"],
    "etc": ["etc-meisai.jp"],
    "nta": ["nta.go.jp"],
}
SECOND_LEVEL = {
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "ed.jp", "ad.jp", "gr.jp", "lg.jp",
    "co.uk", "org.uk", "ac.uk", "com.au", "net.au", "com.cn", "com.tw", "co.kr",
    "com.br", "co.in",
}
BAIT_WORDS = [
    "login", "signin", "verify", "account", "secure", "update", "confirm",
    "support", "billing", "wallet", "unlock", "suspend", "kakunin", "ninsho",
]


URL_IN_TEXT = re.compile(
    r"(?i)(?:https?://|javascript:|data:|vbscript:|file:|intent:|www\.)"
    r"[^\s\"'<>「」『』（）()\[\]、。]+")
WRAPPERS = " \t\r\n\"'`<>「」『』（）()[]【】、。"


def clean_url(text):
    """SMS の文章ごと貼られても、引用符で囲まれていても、リンク部分だけ取り出す"""
    text = (text or "").strip()
    m = URL_IN_TEXT.search(text)
    if m:
        return m.group(0).rstrip(".,!?！？")
    return text.strip(WRAPPERS)


def registered_domain(host):
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_official(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def analyze_url(url):
    """(危険度点数, 指摘[(level, text)], host) を返す"""
    findings = []
    risk = 0
    raw = clean_url(url)
    no_scheme = not (re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw) or
                     re.match(r"^(javascript|data|vbscript|file|mailto|tel|sms|intent):", raw, re.I))
    if no_scheme:
        raw = "http://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return 100, [("danger", "URL の形がおかしいです（わざと崩している可能性）")], ""

    if parts.scheme in ("javascript", "data", "vbscript", "file"):
        return 100, [("danger", "{}: リンクです。開くと命令が実行されます".format(parts.scheme))], ""

    if parts.scheme in ("mailto", "tel", "sms"):
        return 10, [("info", "{}: リンクです。宛先: {}（知らない相手なら連絡しないで）".format(
            parts.scheme, parts.path))], ""

    if not host:
        return 100, [("danger", "URL として読み取れません")], ""

    if parts.scheme not in ("http", "https"):
        risk += 40
        findings.append(("danger", "{}: で始まる特殊なリンクです".format(parts.scheme)))
    elif parts.scheme == "http" and not no_scheme:
        risk += 15
        findings.append(("warn", "https ではなく http（通信が暗号化されない）"))

    if parts.username or parts.password or "@" in parts.netloc:
        risk += 50
        findings.append(("danger", "@ を使って本当の行き先を隠す手口が使われています"))

    try:
        ipaddress.ip_address(host)
        risk += 35
        findings.append(("danger", "ドメイン名ではなく IP アドレス直打ちです"))
        return risk, findings, host
    except ValueError:
        pass

    if "." not in host:
        risk += 30
        findings.append(("warn", "ドメインとして不完全です（{}）".format(host)))

    if "xn--" in host:
        risk += 25
        try:
            shown = host.encode("ascii").decode("idna")
        except Exception:
            shown = "読み取れない文字"
        findings.append(("warn", "英字以外の文字を使ったドメインです。実際の表示: {}".format(shown)))
        if re.search(r"[a-z]", shown) and re.search(r"[^\x00-\x7f]", shown):
            risk += 20
            findings.append(("danger", "英字に似た別の文字が混ざっています（そっくりさん詐欺の手口）"))

    if port and port not in (80, 443):
        risk += 15
        findings.append(("warn", "ふつう使わないポート番号 {} です".format(port)))

    reg = registered_domain(host)
    tld = host.rsplit(".", 1)[-1]

    if host in SHORTENERS or reg in SHORTENERS:
        risk += 20
        findings.append(("warn", "短縮URLです。本当の行き先が見えません"))

    if tld in RISKY_TLDS:
        risk += 20
        findings.append(("warn", ".{} は詐欺サイトによく使われるドメインです".format(tld)))

    if host.count(".") >= 4:
        risk += 15
        findings.append(("warn", "サブドメインが多すぎます（{}）".format(host)))

    if len(host) > 40:
        risk += 10
        findings.append(("warn", "ドメイン名が不自然に長いです"))

    if host.count("-") >= 3:
        risk += 10
        findings.append(("warn", "ハイフンが多いドメインです"))

    # ブランドなりすまし
    words = re.split(r"[.\-]", host)
    path = (parts.path + "?" + parts.query).lower()
    bait = [w for w in BAIT_WORDS if w in host or w in path]
    suspicious = bool(bait) or tld in RISKY_TLDS
    official_hit = None
    for brand, domains in BRANDS.items():
        # 「amazon-login.xyz」のように単語として入っていれば名乗りとみなす。
        # 「amazonjp.xyz」のようなくっつけ型は、他の危険サインがあるときだけ数える
        # （pineapple.com が apple 扱いされるのを防ぐため）
        hit = brand in words
        if not hit and len(brand) >= 5 and suspicious:
            hit = any(brand in w for w in words)
        if not hit:
            continue
        if is_official(host, domains):
            official_hit = brand
            continue
        risk += 45
        findings.append(("danger", "「{}」を名乗っていますが公式ドメイン（{}）ではありません".format(
            brand, " / ".join(domains))))
        break

    if bait and not official_hit:
        risk += 10
        findings.append(("warn", "ログイン・確認を急がせる言葉: " + ", ".join(bait[:4])))

    if official_hit and risk == 0:
        findings.append(("safe", "{} の公式ドメインと一致しました".format(official_hit)))

    return min(risk, 100), findings, host


def is_inside_address(host):
    """家のルーターなど、ネットの内側のアドレスか"""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def expand_redirects(url, max_hops=10):
    """1回ずつ転送をたどる。内側のアドレスに向かう転送にはつながない"""
    url = clean_url(url)
    if not re.match(r"^https?://", url, re.I):
        url = "http://" + url
    chain = [url]
    for _ in range(max_hops):
        host = urlsplit(url).hostname or ""
        if "." not in host and ":" not in host:
            raise RuntimeError("ドメインとして不完全な名前（{}）には接続しません".format(host or "空"))
        if is_inside_address(host):
            raise RuntimeError("内側のアドレス（{}）には接続しません".format(host))
        r = requests.get(url, headers=UA, timeout=TIMEOUT, allow_redirects=False, stream=True)
        try:
            loc = r.headers.get("Location")
            if r.status_code not in (301, 302, 303, 307, 308) or not loc:
                return chain
        finally:
            r.close()
        url = urljoin(url, loc)
        if not re.match(r"^https?://", url, re.I):
            chain.append(url)
            return chain
        chain.append(url)
    chain.append("（転送が多すぎるので途中でやめました）")
    return chain


def report_url(url):
    risk, findings, host = analyze_url(url)
    print("行き先: {}".format(host or url))
    for level, text in findings:
        say(level, text)
    if risk >= 50:
        say("danger", "判定: 危険（危険度 {}）開かないでください".format(risk))
    elif risk >= 20:
        say("warn", "判定: 注意（危険度 {}）公式アプリやブックマークから確認するのが安全です".format(risk))
    else:
        say("safe", "判定: 目立つ危険サインはありません（危険度 {}）".format(risk))
        say("info", "それでも、パスワードやカード番号を入れる前に送り主を確かめてください")
    return risk


def run_url_check():
    heading("🔗 リンク安全チェック")
    default = ""
    if PYTHONISTA:
        m = URL_IN_TEXT.search(clipboard.get() or "")
        if m:
            default = clean_url(m.group(0))
    url = clean_url(ask_text("調べたいリンク（SMS の文ごと貼っても OK）", default))
    risk = report_url(url)

    if risk >= 50 or requests is None:
        return
    if confirm("転送先の確認（任意）",
               "リンク先に実際につないで、最後にたどり着く場所を調べますか？\n\n"
               "画面には表示しませんが、相手のサーバーには「このリンクにアクセスがあった」と"
               "伝わります。詐欺の場合、あなたの番号が「反応あり」と記録されることがあります。\n"
               "迷ったら「いいえ」"):
        busy(True)
        try:
            chain = expand_redirects(url)
        except RuntimeError as e:
            say("warn", str(e))
            return
        except Exception as e:
            say("warn", "つながりませんでした: {}".format(type(e).__name__))
            return
        finally:
            busy(False)
        if len(chain) > 1:
            say("info", "{} 回転送されました".format(len(chain) - 1))
            for i, u in enumerate(chain):
                print("  {}{}".format("→ " if i else "  ", u))
            print("\n最終的な行き先をもう一度チェック:")
            report_url(next(u for u in reversed(chain) if not u.startswith("（")))
        else:
            say("info", "転送はありませんでした")


# ============================================================
# 3. サイト安全チェック（SSL + セキュリティヘッダー）
# ============================================================
SEC_HEADERS = [
    ("strict-transport-security", "HSTS（常に https を使わせる）"),
    ("content-security-policy", "CSP（不正なスクリプトを防ぐ）"),
    ("x-content-type-options", "ファイル種類の偽装を防ぐ"),
    ("x-frame-options", "クリックジャッキング対策"),
    ("referrer-policy", "閲覧元の情報を漏らしにくくする"),
    ("permissions-policy", "カメラ・位置情報などの勝手な利用を制限"),
]


def check_ssl(host, port=443):
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=TIMEOUT) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as s:
            cert = s.getpeercert()
            version = s.version()
    expires = ssl.cert_time_to_seconds(cert["notAfter"])
    days = int((expires - time.time()) // 86400)
    issuer = dict(x[0] for x in cert.get("issuer", ()))
    return days, issuer.get("organizationName", "不明"), version


def run_site_check():
    heading("🌐 サイト安全チェック")
    target = ask_text("サイトのアドレス", "example.com")
    if not re.match(r"^https?://", target, re.I):
        target = "https://" + target
    parts = urlsplit(target)
    host = (parts.hostname or "").lower()
    if not host:
        say("danger", "アドレスとして読み取れません")
        return
    print("対象: {}".format(host))

    score = 100
    partial = False
    busy(True)
    try:
        # SSL 証明書
        try:
            days, issuer, version = check_ssl(host, parts.port or 443)
            if days < 0:
                score -= 50
                say("danger", "SSL証明書の期限が切れています")
            elif days < 14:
                score -= 15
                say("warn", "SSL証明書の期限まであと {} 日".format(days))
            else:
                say("safe", "SSL証明書 OK（あと {} 日 / 発行: {}）".format(days, issuer))
            if version in ("TLSv1", "TLSv1.1", "SSLv3"):
                score -= 20
                say("warn", "古い暗号方式 {} を使っています".format(version))
            else:
                say("safe", "暗号方式: {}".format(version))
        except ssl.SSLCertVerificationError as e:
            score -= 60
            say("danger", "SSL証明書が正しくありません（なりすましの可能性）: {}".format(
                getattr(e, "verify_message", "") or "検証失敗"))
        except Exception as e:
            score -= 40
            say("danger", "https でつながりません: {}".format(type(e).__name__))

        if not need_requests():
            partial = True
            raise StopIteration

        # http → https の転送
        try:
            r = requests.get("http://" + host, headers=UA, timeout=TIMEOUT, allow_redirects=False)
            loc = urljoin("http://" + host + "/", r.headers.get("Location", ""))
            if r.status_code in (301, 302, 303, 307, 308) and loc.lower().startswith("https://"):
                say("safe", "http で開いても https に切り替わります")
            else:
                score -= 10
                say("warn", "http のまま表示できてしまいます")
        except Exception:
            say("info", "http での確認はできませんでした")

        # セキュリティヘッダー
        try:
            r = requests.get("https://" + host, headers=UA, timeout=TIMEOUT)
            h = {k.lower(): v for k, v in r.headers.items()}
            csp = h.get("content-security-policy", "")
            print("\nセキュリティ設定（トップページの応答 {}）:".format(r.status_code))
            if urlsplit(r.url).hostname != host:
                say("info", "{} に転送されたので、そちらの設定を見ています".format(
                    urlsplit(r.url).hostname))
            if r.status_code >= 400:
                raise RuntimeError("ページがエラー {} を返しました".format(r.status_code))
            for key, label in SEC_HEADERS:
                ok = key in h or (key == "x-frame-options" and "frame-ancestors" in csp)
                if ok:
                    say("safe", label)
                else:
                    score -= 6
                    say("warn", label + " が未設定")
            server = h.get("server", "")
            if re.search(r"\d", server) or "x-powered-by" in h:
                score -= 4
                say("info", "サーバーのソフト名・バージョンが見えています: {}".format(
                    h.get("x-powered-by") or server))
        except RuntimeError as e:
            say("info", "{}。設定の判定はしません".format(e))
            partial = True
        except Exception as e:
            score -= 10
            say("warn", "ページを読み込めませんでした: {}".format(type(e).__name__))
    except StopIteration:
        pass
    finally:
        busy(False)

    score = max(0, score)
    level = "safe" if score >= 80 else "warn" if score >= 50 else "danger"
    say(level, "設定チェックの目安: {}/100{}".format(score, "（セキュリティ設定は未判定）" if partial else ""))
    say("info", "サイトの中身が安全かどうかまでは分かりません")


# ============================================================
# 4. 強いパスワードを作る
# ============================================================
SYMBOLS = "!@#$%^&*-_=+?"
AMBIGUOUS = set("Il1O0o")


def make_password(length=20):
    length = max(8, int(length))
    lower = [c for c in string.ascii_lowercase if c not in AMBIGUOUS]
    upper = [c for c in string.ascii_uppercase if c not in AMBIGUOUS]
    digits = [c for c in string.digits if c not in AMBIGUOUS]
    symbols = list(SYMBOLS)
    allchars = lower + upper + digits + symbols
    while True:
        pw = [secrets.choice(lower), secrets.choice(upper),
              secrets.choice(digits), secrets.choice(symbols)]
        pw += [secrets.choice(allchars) for _ in range(length - 4)]
        secrets.SystemRandom().shuffle(pw)
        pw = "".join(pw)
        if not re.search(r"(.)\1\1", pw):
            return pw


def run_generator():
    heading("🎲 強いパスワードを作る")
    choice = choose("長さ", ["16文字", "20文字（おすすめ）", "32文字"])
    if not choice:
        raise Cancelled()
    length = int(re.match(r"\d+", choice).group())
    pw = make_password(length)
    if copy(pw):
        pw = None
        say("safe", "{}文字のパスワードをコピーしました（画面には出しません）".format(length))
        say("info", "パスワード管理アプリ（iPhone の「パスワード」）に貼って保存してください")
        if confirm("保存できましたか？", "「はい」でクリップボードを空にします（他のアプリに読まれないように）"):
            clipboard.set("")
            say("safe", "クリップボードを空にしました")
    else:
        print(pw)


# ============================================================
# メイン
# ============================================================
MENU = [
    ("🔑 パスワード漏洩チェック", run_password_check),
    ("🔗 リンク安全チェック", run_url_check),
    ("🌐 サイト安全チェック", run_site_check),
    ("🎲 強いパスワードを作る", run_generator),
]


def main():
    if PYTHONISTA:
        console.clear()
    print("🛡 最強セキュリティチェッカー")
    while True:
        picked = choose("何を調べますか？", [m[0] for m in MENU] + ["終了"])
        if not picked or picked == "終了":
            print("\nおつかれさまでした")
            return
        func = dict(MENU)[picked]
        try:
            func()
        except Cancelled:
            say("info", "キャンセルしました")
        except Exception as e:
            say("danger", "エラー: {}: {}".format(type(e).__name__, e))


if __name__ == "__main__":
    main()
