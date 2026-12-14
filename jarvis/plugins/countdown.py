"""拡張機能: あと何日
「クリスマスまであと何日？」「お正月まで」「12月31日まであと何日」「誕生日まで」「今年あと何日」"""
import datetime
import re

NAME = "あと何日"
HELP = ["クリスマスまであと何日？", "お正月まであと何日？", "8月10日まであと何日？", "今年あと何日？"]

BIRTHDAY = None          # 誕生日。ふつうは「8月3日は私の誕生日って覚えて」と言えば、記念日の拡張機能が覚える

EVENTS = {
    "クリスマスイブ": (12, 24), "クリスマス": (12, 25), "大晦日": (12, 31), "おおみそか": (12, 31),
    "お正月": (1, 1), "正月": (1, 1), "元旦": (1, 1), "新年": (1, 1),
    "バレンタイン": (2, 14), "ホワイトデー": (3, 14), "ひな祭り": (3, 3), "こどもの日": (5, 5),
    "七夕": (7, 7), "ハロウィン": (10, 31), "夏休み": (7, 20), "冬休み": (12, 25), "春休み": (3, 25),
}


def days_until(month, day, today):
    d = datetime.date(today.year, month, day)
    if d < today:
        d = datetime.date(today.year + 1, month, day)
    return (d - today).days, d


def handle(text, ctx):
    today = ctx.now().date()
    if re.search(r"今年(は|も)?(あと|残り)(何日|なんにち)", text):
        left = (datetime.date(today.year, 12, 31) - today).days
        return f"今年はあと{left}日です。"
    m = re.search(r"(.+?)(まで|までは)(あと|残り)?(何日|なんにち|どれくらい|どのくらい|何日ある)", text)
    if not m:
        return None
    what = m.group(1).replace("の", "") if m.group(1) not in EVENTS else m.group(1)
    if re.search(r"誕生日", what):
        if not BIRTHDAY or not re.fullmatch(r"(私|わたし|僕|ぼく|俺|おれ|自分)?誕生日", what):
            return None                  # 記念日の拡張機能が答える (「8月3日は私の誕生日って覚えて」)
        target, name = BIRTHDAY, "誕生日"
    else:
        dm = re.search(r"(\d{1,2})月(\d{1,2})日", m.group(1))
        if dm:
            target, name = (int(dm.group(1)), int(dm.group(2))), f"{dm.group(1)}月{dm.group(2)}日"
        else:
            name = next((k for k in EVENTS if k in m.group(1)), None)
            if not name:
                return None
            target = EVENTS[name]
    try:
        n, d = days_until(target[0], target[1], today)
    except ValueError:
        return None
    if n == 0:
        return f"今日が{name}です！"
    youbi = "月火水木金土日"[d.weekday()]
    return f"{name}まで、あと{n}日です。{d.month}月{d.day}日は{youbi}曜日です。"
