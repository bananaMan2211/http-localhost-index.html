"""拡張機能: 祝日 (内閣府の祝日をまとめた無料のデータ)
「次の祝日は？」「今日は祝日？」「次の連休は？」"""
import datetime
import re
import time

NAME = "祝日"
HELP = ["次の祝日は？", "今日は祝日？", "次の三連休は？"]

YOUBI = "月火水木金土日"
_cache = {"t": 0, "d": None}


def holidays(ctx):
    if _cache["d"] and time.time() - _cache["t"] < 86400:
        return _cache["d"]
    data = ctx.fetch_json("https://holidays-jp.github.io/api/v1/date.json", timeout=5)
    d = {datetime.date.fromisoformat(k): v for k, v in data.items()}
    _cache.update(t=time.time(), d=d)
    return d


def is_off(d, hol):
    return d.weekday() >= 5 or d in hol


def handle(text, ctx):
    if not re.search(r"祝日|祭日|休日|連休", text) or re.search(r"仕事|営業", text):
        return None
    try:
        hol = holidays(ctx)
    except Exception:
        return "祝日の情報を取れませんでした。"
    today = ctx.now().date()
    if re.search(r"(今日|明日)(は|って)?(祝日|祭日|休日)", text):
        d = today + datetime.timedelta(days=1 if "明日" in text else 0)
        word = "明日" if "明日" in text else "今日"
        return f"{word}は{hol[d]}で、祝日です。" if d in hol else f"{word}は祝日ではありません。"
    if re.search(r"連休", text):
        d = today
        for _ in range(400):
            d += datetime.timedelta(days=1)
            if is_off(d, hol) and not is_off(d - datetime.timedelta(days=1), hol):
                end = d
                while is_off(end + datetime.timedelta(days=1), hol):
                    end += datetime.timedelta(days=1)
                days = (end - d).days + 1
                if days >= 3:
                    return (f"次の連休は、{d.month}月{d.day}日の{YOUBI[d.weekday()]}曜日から"
                            f"{end.month}月{end.day}日まで、{days}連休です。")
        return "しばらく三連休はありません。"
    upcoming = sorted(x for x in hol if x > today)
    if not upcoming:
        return "次の祝日の情報がありません。"
    d = upcoming[0]
    return f"次の祝日は{d.month}月{d.day}日、{YOUBI[d.weekday()]}曜日の{hol[d]}です。あと{(d - today).days}日です。"
