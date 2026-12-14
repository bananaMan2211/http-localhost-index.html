"""拡張機能: 何曜日、何日後
「2027年1月1日は何曜日？」「来週の金曜日は何日？」「100日後は何日？」"""
import datetime
import re

NAME = "曜日と日付"
HELP = ["2027年1月1日は何曜日？", "来週の金曜日は何日？", "100日後は何日？", "3日前は何日？"]

YOUBI = "月火水木金土日"


def say_date(d, today):
    y = f"{d.year}年" if d.year != today.year else ""
    return f"{y}{d.month}月{d.day}日、{YOUBI[d.weekday()]}曜日"


def handle(text, ctx):
    today = ctx.now().date()
    m = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日(は|って)?(何曜日|なんようび|何曜)", text)
    if m:
        y = int(m.group(1)) if m.group(1) else today.year
        try:
            d = datetime.date(y, int(m.group(2)), int(m.group(3)))
        except ValueError:
            return "その日はカレンダーにありません。"
        return f"{d.year}年{d.month}月{d.day}日は、{YOUBI[d.weekday()]}曜日です。"
    m = re.search(r"(\d+)(日|週間)(後|あと|前)(は|って)?(何日|なんにち|何曜日|いつ)", text)
    if m:
        n = int(m.group(1)) * (7 if m.group(2) == "週間" else 1)
        d = today + datetime.timedelta(days=-n if m.group(3) == "前" else n)
        return f"{m.group(1)}{m.group(2)}{m.group(3)}は、{say_date(d, today)}です。"
    m = re.search(r"(今週|来週|再来週|次|先週)の([月火水木金土日])曜(日)?(は|って)?(何日|なんにち|いつ)", text)
    if m:
        want = YOUBI.index(m.group(2))
        monday = today - datetime.timedelta(days=today.weekday())
        if m.group(1) == "次":
            ahead = (want - today.weekday()) % 7 or 7
            d = today + datetime.timedelta(days=ahead)
        else:
            weeks = {"今週": 0, "来週": 1, "再来週": 2, "先週": -1}[m.group(1)]
            d = monday + datetime.timedelta(days=7 * weeks + want)
        return f"{m.group(1)}の{m.group(2)}曜日は、{d.month}月{d.day}日です。"
    return None
