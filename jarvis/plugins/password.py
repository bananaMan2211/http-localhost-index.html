"""拡張機能: パスワードを作る (声には出さず、クリップボードに入れる)
「パスワード作って」「20文字のパスワード作って」"""
import re
import secrets
import string

NAME = "パスワード作成"
HELP = ["パスワード作って", "20文字のパスワード作って"]


def make(n):
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_!#%+"]
    while True:
        pw = "".join(secrets.choice("".join(pools)) for _ in range(n))
        if all(any(c in p for c in pw) for p in pools):
            return pw


def handle(text, ctx):
    if not re.search(r"パスワード", text) or not re.search(r"作|生成|考えて|決めて", text):
        return None
    m = re.search(r"(\d+)(文字|桁|けた)", text)
    n = max(8, min(64, int(m.group(1)))) if m else 16
    if ctx.copy(make(n)):
        return f"{n}文字のパスワードを作って、コピーしておきました。使いたいところに貼り付けてください。"
    return "パスワードをコピーできませんでした。Mac で使ってください。"
