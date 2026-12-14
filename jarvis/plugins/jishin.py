"""拡張機能: 最近の地震 (P2P地震情報。気象庁の発表をもとにした無料の情報)
「最近の地震は？」「さっきの地震どこ？」「地震情報」"""
import re

NAME = "地震情報"
HELP = ["最近の地震は？", "さっきの地震どこ？", "地震情報を3つ"]

SCALE = {10: "1", 20: "2", 30: "3", 40: "4", 45: "5弱", 50: "5強", 55: "6弱", 60: "6強", 70: "7"}
TSUNAMI = {"Warning": "津波警報が出ています。", "MajorWarning": "大津波警報が出ています。", "Watch": "津波注意報が出ています。"}


def say_one(q):
    eq = q.get("earthquake", {})
    hypo = eq.get("hypocenter") or {}
    t = eq.get("time", "")
    m = re.match(r"\d{4}/(\d{2})/(\d{2}) (\d{2}):(\d{2})", t)
    when = f"{int(m.group(1))}月{int(m.group(2))}日{int(m.group(3))}時{int(m.group(4))}分" if m else "最近"
    place = hypo.get("name") or "震源はまだ調査中"
    scale = SCALE.get(eq.get("maxScale"))
    mag = hypo.get("magnitude")
    out = f"{when}、{place}で"
    out += f"最大震度{scale}" if scale else "地震"
    if mag and mag > 0:
        out += f"、マグニチュード{mag}"
    out += "。"
    out += TSUNAMI.get(eq.get("domesticTsunami"), "")
    return out


def handle(text, ctx):
    if not re.search(r"地震", text) or re.search(r"(備え|対策|起きたら|どうすれば|仕組み|なぜ)", text):
        return None
    m = re.search(r"(\d+)(つ|個|件)", text)
    n = min(5, int(m.group(1))) if m else 1
    try:
        data = ctx.fetch_json(f"https://api.p2pquake.net/v2/history?codes=551&limit={n + 3}", timeout=5)
    except Exception:
        return "地震の情報を取れませんでした。"
    quakes = [q for q in data if q.get("issue", {}).get("type") in ("DetailScale", "Destination", "ScaleAndDestination")]
    quakes = (quakes or data)[:n]
    if not quakes:
        return "最近の地震の情報はありません。"
    return "最近の地震です。" + "".join(say_one(q) for q in quakes) if n > 1 else say_one(quakes[0])
