"""拡張機能: 日の出、日の入り、月 (計算で出すので、ネットがなくても使える)
「日の出は何時？」「日の入りは？」「今日の月は？」「次の満月はいつ？」"""
import datetime
import math
import re

NAME = "太陽と月"
HELP = ["日の出は何時？", "日の入りは何時？", "今日の月は？", "次の満月はいつ？"]

SYNODIC = 29.530588853
NEW_MOON = datetime.datetime(2000, 1, 6, 18, 14, tzinfo=datetime.timezone.utc)


def sun_times(date, lat, lon, offset_h):
    """その日の日の出と日の入り (分。0 時からの)。白夜などで出なければ None"""
    g = 2 * math.pi / 365 * (date.timetuple().tm_yday - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                   - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(decl)) - math.tan(la) * math.tan(decl)
    if abs(x) > 1:
        return None
    ha = math.degrees(math.acos(x))
    rise = 720 - 4 * (lon + ha) - eq + offset_h * 60
    sett = 720 - 4 * (lon - ha) - eq + offset_h * 60
    return rise % 1440, sett % 1440


def hm(minutes):
    m = int(round(minutes))
    return f"{m // 60}時{m % 60}分"


def moon_age(now_utc):
    return ((now_utc - NEW_MOON).total_seconds() / 86400) % SYNODIC


def moon_name(age):
    for limit, name in ((1.5, "新月で、ほとんど見えません"), (5.5, "細い三日月"), (9.0, "上弦の半月"),
                        (13.3, "満月に近い、ふくらんだ月"), (16.3, "満月"), (20.5, "満月を少し過ぎた月"),
                        (24.0, "下弦の半月"), (28.0, "明け方に見える細い月"), (99, "新月で、ほとんど見えません")):
        if age < limit:
            return name


def handle(text, ctx):
    now = ctx.now().astimezone()
    offset = now.utcoffset().total_seconds() / 3600
    if re.search(r"日の出|日の入り|日没|夕日|朝日|日が(沈む|昇る|暮れる)", text):
        day = now.date() + datetime.timedelta(days=1 if "明日" in text else 0)
        t = sun_times(day, ctx.lat, ctx.lon, offset)
        if not t:
            return "その日は日の出か日の入りがありません。"
        word = "明日" if "明日" in text else "今日"
        if re.search(r"日の出|朝日|昇る", text) and not re.search(r"日の入り|日没|夕日|沈む|暮れる", text):
            return f"{word}の{ctx.home_city}の日の出は、{hm(t[0])}ごろです。"
        if re.search(r"日の入り|日没|夕日|沈む|暮れる", text) and not re.search(r"日の出|朝日|昇る", text):
            return f"{word}の{ctx.home_city}の日の入りは、{hm(t[1])}ごろです。"
        return f"{word}の{ctx.home_city}は、日の出が{hm(t[0])}ごろ、日の入りが{hm(t[1])}ごろです。"
    if re.search(r"満月|新月|(今日|今夜|今晩)の月|月の形|月齢|お月様", text):
        utc = now.astimezone(datetime.timezone.utc)
        age = moon_age(utc)
        if "満月" in text and re.search(r"次|いつ|何日", text):
            d = now + datetime.timedelta(days=(SYNODIC / 2 - age) % SYNODIC)
            return f"次の満月は{d.month}月{d.day}日ごろです。"
        if "新月" in text and re.search(r"次|いつ|何日", text):
            d = now + datetime.timedelta(days=SYNODIC - age)
            return f"次の新月は{d.month}月{d.day}日ごろです。"
        return f"今夜の月は{moon_name(age)}です。月齢は{age:.0f}です。"
    return None
