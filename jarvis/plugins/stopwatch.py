"""拡張機能: ストップウォッチ
「ストップウォッチスタート」「ストップウォッチ何秒？」「ストップウォッチ止めて」"""
import re
import time

NAME = "ストップウォッチ"
HELP = ["ストップウォッチスタート", "ストップウォッチ何秒？", "ストップウォッチ止めて"]
FIRST = True             # 「止めて」が音楽の一時停止と取りちがえられないように、先に調べる

_sw = {"start": None, "held": 0.0}


def span(sec):
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    out = (f"{h}時間" if h else "") + (f"{m}分" if m else "")
    return out + f"{s}秒" if (s or not out) else out


def elapsed():
    return _sw["held"] + (time.time() - _sw["start"] if _sw["start"] else 0)


def handle(text, ctx):
    if not re.search(r"ストップウォッチ|ストップウオッチ|計測", text):
        return None
    if re.search(r"スタート|開始|始め|押して|動かして|測って|計って|再開", text):
        if _sw["start"]:
            return f"もう動いています。今{span(elapsed())}です。"
        _sw["start"] = time.time()
        return "ストップウォッチをスタートしました。" if not _sw["held"] else "ストップウォッチを再開しました。"
    if re.search(r"止め|とめ|ストップ$|終了|終わり|おしまい", text):
        if not _sw["start"]:
            return f"止まっています。{span(_sw['held'])}です。" if _sw["held"] else "ストップウォッチは動いていません。"
        _sw["held"], _sw["start"] = elapsed(), None
        return f"止めました。{span(_sw['held'])}でした。"
    if re.search(r"リセット|ゼロ|消して", text):
        _sw.update(start=None, held=0.0)
        return "ストップウォッチをリセットしました。"
    if _sw["start"] or _sw["held"]:
        return f"今{span(elapsed())}です。" + ("" if _sw["start"] else " 止まっています。")
    return "ストップウォッチは動いていません。スタートと言ってください。"
