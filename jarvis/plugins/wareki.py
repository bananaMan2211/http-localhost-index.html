"""拡張機能: 和暦、年齢、干支
「令和7年は西暦何年？」「2000年は平成何年？」「2000年生まれは何歳？」「今年の干支は？」"""
import re

NAME = "和暦と年齢"
HELP = ["令和7年は西暦何年？", "2000年は平成何年？", "2000年生まれは何歳？", "今年の干支は？"]

ERAS = [("令和", 2019), ("平成", 1989), ("昭和", 1926), ("大正", 1912), ("明治", 1868)]
ETO = ["子 (ね)", "丑 (うし)", "寅 (とら)", "卯 (う)", "辰 (たつ)", "巳 (み)",
       "午 (うま)", "未 (ひつじ)", "申 (さる)", "酉 (とり)", "戌 (いぬ)", "亥 (い)"]


def to_wareki(year):
    """西暦 -> 和暦 (その年に始まった元号は両方言う)"""
    names = []
    for era, start in ERAS:
        if year >= start:
            n = year - start + 1
            names.append(f"{era}{'元' if n == 1 else n}年")
            if n != 1:
                break
    return "、".join(names[::-1]) if len(names) > 1 else names[0]


def eto(year):
    return ETO[(year - 4) % 12]


def handle(text, ctx):
    this_year = ctx.now().year
    m = re.search(r"(令和|平成|昭和|大正|明治)(元|\d+)年(は|って)?(西暦)?(何年|なんねん)?", text)
    if m and (m.group(4) or m.group(5)):
        start = dict(ERAS)[m.group(1)]
        n = 1 if m.group(2) == "元" else int(m.group(2))
        return f"{m.group(1)}{m.group(2)}年は、西暦{start + n - 1}年です。"
    m = re.search(r"(\d{4})年(生まれ)?(は|って)?(令和|平成|昭和|大正|明治|和暦)(で)?(何年|なんねん)", text)
    if m:
        y = int(m.group(1))
        if y < 1868:
            return None
        return f"{y}年は、{to_wareki(y)}です。"
    m = re.search(r"((令和|平成|昭和|大正)(元|\d+)|(\d{4}))年生まれ(の人)?(は|って)?(今年)?(何歳|なんさい|いくつ)", text)
    if m:
        if m.group(4):
            y = int(m.group(4))
        else:
            y = dict(ERAS)[m.group(2)] + (0 if m.group(3) == "元" else int(m.group(3)) - 1)
        age = this_year - y
        if age < 0:
            return None
        return f"{y}年生まれの人は、今年の誕生日で{age}歳です。誕生日の前なら{age - 1}歳です。"
    m = re.search(r"(今年|来年|去年|(\d{4})年)の干支", text)
    if m:
        y = {"今年": this_year, "来年": this_year + 1, "去年": this_year - 1}.get(m.group(1)) or int(m.group(2))
        return f"{y}年の干支は、{eto(y)}です。"
    m = re.search(r"(\d{4})年生まれ(の人)?の干支", text)
    if m:
        return f"{m.group(1)}年生まれの干支は、{eto(int(m.group(1)))}です。"
    if re.fullmatch(r"(今年|今)(は|って)?(令和|和暦で)(何年|なんねん)", text):
        return f"今年は{to_wareki(this_year)}です。"
    return None
