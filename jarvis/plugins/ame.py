"""拡張機能: 雨と天気のくわしい情報
「傘いる？」「何時から雨？」「週間天気は？」「今の気温は？」「紫外線どう？」"""
import datetime
import re
import time

NAME = "雨と天気"
HELP = ["傘いる？ / 明日傘いる？", "何時から雨？", "週間天気は？", "今の気温は？ / 紫外線どう？"]

YOUBI = "月火水木金土日"
_cache = {}


def get(ctx, key, url, ttl=600):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    data = ctx.fetch_json(url, timeout=5)
    _cache[key] = (time.time(), data)
    return data


def meteo(ctx):
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={ctx.lat}&longitude={ctx.lon}"
           "&hourly=precipitation_probability&daily=weather_code,temperature_2m_max,temperature_2m_min,"
           "precipitation_probability_max,uv_index_max&current=temperature_2m,relative_humidity_2m,"
           "apparent_temperature,wind_speed_10m&timezone=auto&forecast_days=7")
    return get(ctx, "meteo", url)


def jma(ctx):
    return get(ctx, "jma", f"https://www.jma.go.jp/bosai/forecast/data/forecast/{ctx.jma_area}.json")


def hourly_pops(ctx, day):
    """その日の (時, 降水確率) の一覧。Open-Meteo が使えなければ気象庁の6時間ごと"""
    try:
        h = meteo(ctx)["hourly"]
        return [(int(t[11:13]), p) for t, p in zip(h["time"], h["precipitation_probability"])
                if t.startswith(day.isoformat()) and p is not None], 1
    except Exception:
        d = jma(ctx)[0]["timeSeries"][1]
        return [(int(t[11:13]), int(p)) for t, p in zip(d["timeDefines"], d["areas"][0]["pops"])
                if t.startswith(day.isoformat()) and p.isdigit()], 6


def umbrella(ctx, text):
    now = ctx.now()
    tomorrow = "明日" in text
    day = now.date() + datetime.timedelta(days=1 if tomorrow else 0)
    pops, step = hourly_pops(ctx, day)
    start = 6 if tomorrow else now.hour
    pops = [(h, p) for h, p in pops if h + step > start and h <= 22]
    word = "明日" if tomorrow else "今日"
    if not pops:
        return f"{word}の雨の予報が取れませんでした。"
    top = max(p for _, p in pops)
    rainy = [h for h, p in pops if p >= 50]
    when = f"{rainy[0]}時ごろから雨になりそうです。" if rainy else ""
    if top >= 50:
        return f"{word}は傘を持っていったほうがいいです。雨の確率は最大{top}パーセントで、{when}"
    if top >= 30:
        return f"{word}は雨の確率が最大{top}パーセントです。折りたたみ傘があると安心です。"
    return f"{word}は傘はいらなそうです。雨の確率は最大{top}パーセントです。"


def rain_when(ctx, text):
    now = ctx.now()
    for i in (0, 1):
        day = now.date() + datetime.timedelta(days=i)
        pops, step = hourly_pops(ctx, day)
        for h, p in pops:
            if (i or h + step > now.hour) and p >= 50:
                word = "今日" if i == 0 else "明日"
                return f"{word}の{h}時ごろから、雨の確率が{p}パーセントになります。"
    return "今日と明日は、雨が降りそうな時間はありません。"


def week(ctx):
    try:
        d = meteo(ctx)["daily"]
        parts = []
        for t, code, hi, pop in zip(d["time"], d["weather_code"], d["temperature_2m_max"],
                                    d["precipitation_probability_max"]):
            day = datetime.date.fromisoformat(t)
            parts.append(f"{YOUBI[day.weekday()]}曜は{ctx.weather_words.get(code, '不明')}、{round(hi)}度")
        return "これから1週間の天気です。" + "。".join(parts) + "。"
    except Exception:
        ts = jma(ctx)[1]["timeSeries"]
        parts = []
        for k, t in enumerate(ts[0]["timeDefines"]):
            day = datetime.date.fromisoformat(t[:10])
            code = ts[0]["areas"][0]["weatherCodes"][k]
            sky = {"1": "晴れ", "2": "くもり", "3": "雨", "4": "雪"}.get(code[:1], "不明")
            hi = ts[1]["areas"][0]["tempsMax"][k] if k < len(ts[1]["areas"][0]["tempsMax"]) else ""
            parts.append(f"{YOUBI[day.weekday()]}曜は{sky}" + (f"、{hi}度" if hi else ""))
        return "これから1週間の天気です。" + "。".join(parts) + "。"


def current(ctx, text):
    c = meteo(ctx)["current"]
    if re.search(r"湿度", text):
        return f"今の湿度は{c['relative_humidity_2m']}パーセントです。"
    if re.search(r"風", text):
        return f"今の風の速さは、秒速{c['wind_speed_10m'] / 3.6:.1f}メートルです。"
    out = f"今の{ctx.home_city}の気温は{c['temperature_2m']:.0f}度です。"
    if abs(c["apparent_temperature"] - c["temperature_2m"]) >= 2:
        out += f"体感では{c['apparent_temperature']:.0f}度くらいです。"
    return out


def uv(ctx):
    v = meteo(ctx)["daily"]["uv_index_max"][0]
    for limit, word in ((3, "弱い"), (6, "ふつう"), (8, "強い"), (11, "とても強い"), (99, "ものすごく強い")):
        if v < limit:
            tip = "日焼け止めがあると安心です。" if v >= 3 else ""
            return f"今日の紫外線は{word}です。いちばん強いときで{v:.0f}です。{tip}"


def handle(text, ctx):
    try:
        if re.search(r"傘", text) and re.search(r"いる|要る|必要|持って", text):
            return umbrella(ctx, text)
        if re.search(r"(何時|いつ)から雨|雨(は|って)?(いつ|何時)|雨降る|雨が降る|雨ふる", text):
            return rain_when(ctx, text) if not re.search(r"今日|明日", text) or "何時" in text or "いつ" in text \
                else umbrella(ctx, text)
        if re.search(r"週間天気|一週間の天気|1週間の天気|今週の天気|週末の天気", text):
            return week(ctx)
        if re.fullmatch(r"(今の)?(外の)?(気温|湿度|風)(は|って)?(何度|どう|どれくらい|強い)?|今何度|外は寒い|外は暑い", text):
            return current(ctx, text)
        if re.search(r"紫外線|UV", text, re.I):
            return uv(ctx)
    except Exception:
        return "天気の情報を取れませんでした。少したってから、もう一度聞いてください。"
    return None
